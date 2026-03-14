import path from "path";
import fs from "fs/promises";
import duckdb from "duckdb";
import type { ParsedResume } from "./types";
import { DEFAULT_RESUME_ID } from "./types";

/** Derive resume primary key from parsed phone (digits only). Same phone => same id => override. No phone => default. */
export function resumeIdFromPhone(phone: string | undefined): string {
  if (!phone || typeof phone !== "string") return DEFAULT_RESUME_ID;
  const digits = phone.replace(/\D/g, "");
  return digits.length >= 10 ? digits : DEFAULT_RESUME_ID;
}

const DATA_DIR = path.join(process.cwd(), "data");
const DB_PATH = path.join(DATA_DIR, "resume.duckdb");
const UPLOADS_DIR = path.join(DATA_DIR, "uploads");
const TEMPLATES_DIR = path.join(DATA_DIR, "templates");

type Connection = duckdb.Connection;

/**
 * Next.js dev (Turbopack) may evaluate `@/lib/db` in more than one server chunk.
 * Module-level singletons then duplicate → second `new duckdb.Database(samePath)` fails on
 * Windows ("file is being used by another process", same PID). One process-global handle fixes it.
 */
type DuckdbGlobal = {
  db: duckdb.Database | null;
  connection: Connection | null;
  initPromise: Promise<Connection> | null;
};

const globalForDuckdb = globalThis as unknown as { __resumeOptimizerDuckdb?: DuckdbGlobal };

function duckdbStore(): DuckdbGlobal {
  if (!globalForDuckdb.__resumeOptimizerDuckdb) {
    globalForDuckdb.__resumeOptimizerDuckdb = {
      db: null,
      connection: null,
      initPromise: null,
    };
  }
  return globalForDuckdb.__resumeOptimizerDuckdb;
}

function runAsync(con: Connection, sql: string, ...params: unknown[]): Promise<void> {
  return new Promise((resolve, reject) => {
    con.run(sql, ...params, (err: duckdb.DuckDbError | null) => {
      if (err) reject(err);
      else resolve();
    });
  });
}

function allAsync(con: Connection, sql: string, ...params: unknown[]): Promise<duckdb.RowData[]> {
  return new Promise((resolve, reject) => {
    con.all(sql, ...params, (err: duckdb.DuckDbError | null, rows: duckdb.TableData) => {
      if (err) reject(err);
      else resolve(rows ?? []);
    });
  });
}

async function getConnection(): Promise<Connection> {
  const s = duckdbStore();
  if (s.connection) return s.connection;
  if (s.initPromise) return s.initPromise;
  s.initPromise = (async () => {
    await fs.mkdir(DATA_DIR, { recursive: true });
    await fs.mkdir(UPLOADS_DIR, { recursive: true });
    await fs.mkdir(TEMPLATES_DIR, { recursive: true });
    const dbInstance = await new Promise<duckdb.Database>((resolve, reject) => {
      const d = new duckdb.Database(DB_PATH, (err: duckdb.DuckDbError | null) => {
        if (err) reject(err);
        else resolve(d);
      });
    });
    s.db = dbInstance;
    s.connection = s.db.connect();
    return s.connection;
  })();
  return s.initPromise;
}

export async function init(): Promise<void> {
  const con = await getConnection();
  await runAsync(
    con,
    `CREATE TABLE IF NOT EXISTS resumes (
      id VARCHAR PRIMARY KEY,
      file_path VARCHAR,
      parsed_json VARCHAR,
      optimized_json VARCHAR,
      created_at TIMESTAMP DEFAULT now()
    )`
  );
  try {
    await runAsync(con, `ALTER TABLE resumes ADD COLUMN template_path VARCHAR`);
  } catch {
    /* already present */
  }
}

export interface StoredResumeRow {
  id: string;
  file_path: string | null;
  parsed_json: string;
  optimized_json: string | null;
  template_path: string | null;
  created_at: string;
}

export async function saveResume(
  id: string,
  data: { parsed: ParsedResume; filePath?: string }
): Promise<void> {
  await init();
  const con = await getConnection();
  const parsedJson = JSON.stringify(data.parsed);
  const filePath = data.filePath ?? null;
  await runAsync(
    con,
    `INSERT INTO resumes (id, file_path, parsed_json, created_at)
     VALUES (?, ?, ?, now())
     ON CONFLICT (id) DO UPDATE SET
       file_path = EXCLUDED.file_path,
       parsed_json = EXCLUDED.parsed_json,
       created_at = now()`,
    id,
    filePath,
    parsedJson
  );
}

export async function getResume(
  id: string
): Promise<{ parsed: ParsedResume; filePath: string | null; optimized?: ParsedResume } | null> {
  await init();
  const con = await getConnection();
  const rows = await allAsync(
    con,
    "SELECT id, file_path, parsed_json, optimized_json, template_path FROM resumes WHERE id = ?",
    id
  );
  if (rows.length === 0) return null;
  const row = rows[0] as unknown as StoredResumeRow;
  const parsed = JSON.parse(row.parsed_json) as ParsedResume;
  const result: {
    parsed: ParsedResume;
    filePath: string | null;
    templatePath: string | null;
    optimized?: ParsedResume;
  } = {
    parsed,
    filePath: row.file_path,
    templatePath: row.template_path ?? null,
  };
  if (row.optimized_json) {
    result.optimized = JSON.parse(row.optimized_json) as ParsedResume;
  }
  return result;
}

export async function saveOptimized(id: string, optimized: ParsedResume): Promise<void> {
  await init();
  const con = await getConnection();
  const optimizedJson = JSON.stringify(optimized);
  await runAsync(con, "UPDATE resumes SET optimized_json = ? WHERE id = ?", optimizedJson, id);
}

export async function saveTemplatePath(id: string, templatePath: string): Promise<void> {
  await init();
  const con = await getConnection();
  await runAsync(con, "UPDATE resumes SET template_path = ? WHERE id = ?", templatePath, id);
}

export function getUploadsDir(): string {
  return UPLOADS_DIR;
}

export function getTemplatesDir(): string {
  return TEMPLATES_DIR;
}

export { DEFAULT_RESUME_ID };
