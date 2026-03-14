# Resume Optimizer

A Next.js app that lets you upload a resume (docx), parse it, compare with job descriptions for missing keywords, and export an ATS-optimized version.

## Setup

### Node version (especially Windows + DuckDB)

The **`duckdb`** package ships **prebuilt binaries** only for certain Node ABIs. On **Windows**, if your Node version has no prebuild, install falls back to **compiling from source**, which needs **Visual Studio** with the **Desktop development with C++** workload (MSVC toolset). That workload is often missing even when VS is installed.

**Recommended (no C++ toolchain):** Use a Node version that has a DuckDB Windows prebuild for this package (verified for `duckdb@1.4.4`):

| Node major | Typical ABI | Windows prebuild `@1.4.4` |
|------------|-------------|---------------------------|
| 20.19+     | v115        | Yes                       |
| 22.x       | v127        | Yes                       |
| 24.x       | v137        | Yes                       |
| 25+        | v141        | No (404 → compile)        |

This repo pins **`node-gyp@^12`** so that if you *do* compile (e.g. Node 25), **VS 2022/2026** is more likely to be detected—still requires the **C++** workload.

1. **Match Node before installing:** `nvm install 22.14.0` then `nvm use 22.14.0` (or use the version in `.nvmrc`). Then run **`yarn install`**.
2. Install dependencies: `yarn install` or `npm install`
2. (Optional) Copy `.env.example` to `.env` or `.env.local` and set **one** LLM API key to enable keyword extraction (LLM) and **Optimize for this job**:
   - `OPENAI_API_KEY` — OpenAI (e.g. gpt-4o-mini)
   - `MOONSHOT_API_KEY` — Moonshot / Kimi K2 ([console](https://platform.moonshot.ai/console/api-keys))
   - `OPENROUTER_API_KEY` — OpenRouter ([keys](https://openrouter.ai/keys)); supports Kimi K2 and others
3. Run the dev server: `npm run dev`

## Usage

1. **Upload** a `.docx` resume. It is saved under `data/uploads/` and parsed into structured data stored locally (`data/resume.duckdb`).
2. **Upload resume template (recommended):** In the app, use **Upload & parse template** with the **same styled .docx** (usually the file you uploaded). The server replaces your text with `{{placeholders}}` using the current parsed resume and saves `data/templates/{resumeId}.docx`. **Export** then uses that file so layout/fonts match. Re-upload after big edits to parsed content so placeholders stay aligned.
3. **Preview** the parsed sections (contact, education, experience, projects, skills).
4. **Paste a job description** and click **Analyze keywords** to see missing vs matched keywords. By default this uses word-level tokenization. Check **Use LLM to extract keywords** to get phrase-aware keywords (e.g. "data structures", "financial markets", "growth mindset") and to exclude the company name; requires `OPENAI_API_KEY`.
5. (Optional) Click **Optimize for this job (LLM)** to get suggested bullet/keyword edits (requires one of the LLM API keys above). Missing keywords from the analyze step are passed to the LLM to weave in.
6. **Download resume (.docx)** to get the current resume as a docx file (includes optimizations if you ran Optimize).

## Data

- Uploads: `data/uploads/`
- Database: `data/resume.duckdb` (DuckDB, created on first use)
- **Per-resume template:** `data/templates/{resumeId}.docx` — Created when you **upload & parse template** in the UI (or via `POST /api/template` with `file` + `resumeId`). Export prefers this over `public/template.docx`.
- **Static template:** `public/template.docx` — Optional. Run `npm run generate-template` from a source .docx (`RESUME_SOURCE_PATH`) to build it. Export falls back to programmatic docx if no template is available.

## Keyword detection

- **Default (word-level)**: Job description is tokenized into single words (length > 2); each token is checked against the resume text. Multi-word phrases like "data structures" or "financial markets" are not detected as single keywords.
- **LLM extraction** (optional): When "Use LLM to extract keywords" is checked and an LLM API key is set, the app asks the LLM to extract important keywords and phrases from the job description (including multi-word phrases), then checks each against the resume. The extraction prompt instructs the LLM not to include the hiring company name (e.g. Kalshi) in the keyword list.

## Testing

Tests use **Vitest**. Use Node 20 (e.g. `nvm use 20` or `nvm use` with the project’s `.nvmrc`), then:

- `npm run test` — run all tests once  
- `npm run test:watch` — watch mode  

## Todo

- **Browser extension**: Build an extension that (1) parses the job description from the rendered job page (e.g. LinkedIn, Indeed), (2) lets the user edit their resume, and (3) opens or sends the user to the Resume Optimizer app with the job description pre-filled and supports uploading the resume into the upload section so they can analyze and optimize in one flow.

## Tech

- **Next.js 15** (App Router), **Tailwind 4**, **TypeScript**
- **mammoth** – parse docx to HTML then to structured resume data
- **DuckDB** – local DB for parsed (and optimized) resume
- **docx** – generate the exported .docx file
- **OpenAI** – optional LLM step for keyword insertion and bullet suggestions
