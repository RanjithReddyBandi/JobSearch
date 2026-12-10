# JobSearch

A local, end-to-end job-search pipeline that discovers, scrapes, classifies, ranks, summarizes, and exports job opportunities for any requested role. Built on LangChain/LangGraph agents with MCP-backed job sources, plus a FastAPI backend and a React (Vite) web UI.

## AI technologies used

- **LangChain** — agent framework, tool calling, and document loaders.
- **LangGraph** — stateful multi-agent orchestration with shared unified state and reducer fields.
- **MCP (Model Context Protocol)** — client/server integration for job providers (Adzuna, JSearch, USAJobs, The Muse, ATS boards), with REST fallback.
- **LLM** — role normalizer fallback, classifier fallback, and summarizer steps (via `JobSearch_Agent/llm_client.py`).
- **LangSmith** — tracing/observability for pipeline runs (root run `job_pipeline:<title>` with node, LLM, and MCP/REST tool spans).

## What it does

- Accepts a role title, optional description/location, and search filters.
- Normalizes the role and expands synonyms.
- Discovers active job sources based on gates (enabled, category, credentials, access plan).
- Scrapes jobs via MCP servers (Adzuna, JSearch, USAJobs, The Muse, ATS boards) with REST fallback.
- Classifies jobs by type, seniority, and technical/non-technical.
- Ranks jobs with a multi-factor scoring model.
- Summarizes ranked jobs.
- Exports results as JSON (and Excel per the original spec) plus pipeline warnings/errors.

## Project layout

- `JobSearch_Agent/` — Python agent package
  - `RoleQueryNormalizer_Agent.py`, `JobSourceDiscovery_Agent.py`, `JobScraper_Agent.py`, `JobClassification_Agent.py`, `ranker_Agent.py`, `summarizer_Agent.py`, `Export_Agent.py`
  - `state.py`, `wrappers.py`, `models.py`, `config.py`, `llm_client.py`
  - `data/` — sources, synonyms, aliases, seniority maps, MCP server config
- `JobSearch_Web/backend/` — FastAPI local API (`main.py`) wrapping the agent nodes
- `JobSearch_Web/frontend/` — React + Vite web UI (`src/App.tsx`)
- `JobSearch_Plan/` — architecture and flow diagrams
- `Plan.MD.txt` — original orchestrator specification

## Requirements

- Python 3.10+ (virtualenv recommended)
- Node.js 18+ (for the frontend)
- API credentials for job providers (configured via `.env` / `data/sources*.yaml`)

## Environment

Copy `.env` and fill in provider keys (Adzuna, JSearch, USAJobs, etc.) as needed. Sources are gated on credential availability.

## Running the backend

```bash
cd JobSearch_Web/backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The API exposes:
- `GET /api/health`
- `POST /api/runs` — run the full pipeline
- `GET /api/runs/{run_id}/export` — download the JSON export

## Running the frontend

```bash
cd JobSearch_Web/frontend
npm install
npm run dev
```

The Vite dev server proxies `/api` to `http://127.0.0.1:8000`.

## Running the pipeline directly (CLI)

```bash
cd JobSearch_Agent
python run_pipeline_demo.py
```

## Notes

- All runs execute locally; no data leaves your machine beyond provider API calls.
- Outputs are written under `JobSearch_Web/output/` (JSON) for web runs.