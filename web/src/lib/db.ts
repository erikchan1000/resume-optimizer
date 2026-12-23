import { Pool, type PoolClient, type QueryResult, type QueryResultRow } from "pg";
import path from "node:path";

const DEFAULT_DATABASE_URL =
  "postgresql://jobswarm:jobswarm@127.0.0.1:5432/jobswarm";

const globalForPg = globalThis as unknown as {
  __jobswarmPool?: Pool;
};

export function getDatabaseUrl(): string {
  return process.env.DATABASE_URL?.trim() || DEFAULT_DATABASE_URL;
}

export function getRepoRoot(): string {
  return (
    process.env.JOBSWARM_REPO_ROOT?.trim() ||
    path.resolve(process.cwd(), "..")
  );
}

export function getPool(): Pool {
  if (!globalForPg.__jobswarmPool) {
    globalForPg.__jobswarmPool = new Pool({
      connectionString: getDatabaseUrl(),
      max: 10,
      idleTimeoutMillis: 30_000,
      connectionTimeoutMillis: 5_000,
      statement_timeout: 15_000,
    });
  }
  return globalForPg.__jobswarmPool;
}

export async function query<T extends QueryResultRow = QueryResultRow>(
  text: string,
  params: unknown[] = [],
): Promise<QueryResult<T>> {
  return getPool().query<T>(text, params);
}

export async function queryOne<T extends QueryResultRow = QueryResultRow>(
  text: string,
  params: unknown[] = [],
): Promise<T | null> {
  const res = await getPool().query<T>(text, params);
  return res.rows[0] ?? null;
}

export async function withTransaction<T>(
  fn: (client: PoolClient) => Promise<T>,
): Promise<T> {
  const client = await getPool().connect();
  try {
    await client.query("BEGIN");
    const result = await fn(client);
    await client.query("COMMIT");
    return result;
  } catch (err) {
    await client.query("ROLLBACK");
    throw err;
  } finally {
    client.release();
  }
}
