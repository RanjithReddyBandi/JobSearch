# Project Phase Summary

## Phase 0 – Foundation complete
- Python implementation files live under `JobSearch_Agent/` (`config.py`, `models.py`, `state.py`, `wrappers.py`, step modules, and demo). Shared data resources live under `JobSearch_Agent/data/`.
- Project-level setup remains at the repository root (`.gitignore`, `requirements.txt`, and local `.env`).
- All files contain detailed docstrings, type hints, logging, and guard‑rails.
- No code execution yet; ready for Phase 1.

## Phase 1 – Role & Query Normalizer (complete)
- Implemented full normalizer (`steps/normalizer.py`) with:
  * Unicode NFKC hygiene, protected‑token handling, punctuation stripping.
  * Seniority extraction (YAML‑driven regex ladder).
  * Domain extraction using category aliases, ambiguity tracking.
  * “pm” disambiguation based on description cues.
  * Synonym expansion (bidirectional map, capped at 6).
  * Search‑query generation (max 8, ordered per spec).
  * Target‑category classification with deterministic fallback to a stub LLM.
- Updated `wrappers.py` to call the real normalizer.
- Added resource YAML files (`data/seniority_map.yaml`,
  `data/synonym_map.yaml`, `data/category_aliases.yaml`).

## Phase 2 – Implemented (source selection)
- Loads and merges source registry YAML files, applies category/country/credential/company-board gates, and returns access plans.
- Scraping is still an offline stub; configure real adapters before expecting job results.

## Phase 3 – In progress
- Source discovery checks each registered provider's required environment variables; the demo no longer restricts selection to CareerOneStop.
- CareerOneStop JobSearch v2 and SerpApi Google Jobs have REST adapters. SerpApi is paid and is skipped unless `ENABLE_PAID_JOB_SOURCES=true`.
- Other registered source adapters are not implemented yet and are excluded from REST access plans until implemented. Sources requiring company board slugs also need entries in `JobSearch_Agent/data/company_boards.yaml`.

## Phase 4 – Pending
- Classifier implementation.

## Phase 5 – Pending
- Ranker implementation.

## Phase 6 – In progress
- Summarizer and normalizer can call Groq or Gemini using environment-selected model IDs.
- Without an enabled provider, summaries fall back to title and company.

## Phase 7 – Complete
- Exports jobs and run metadata as both `.xlsx` and `.json`.

## Phase 8 – Pending
- MCP client and adapters.

## Phase 9 – Pending
- Orchestration (graph) and observability (LangSmith).

## Run the offline demo
From the project root, install `requirements.txt` into the selected Python environment and run:

```powershell
python -m JobSearch_Agent.run_pipeline_demo
```

The demo exercises each node and writes both an Excel workbook and a JSON file. It discovers all eligible registered sources using the credentials in the project-root `.env`; configure a provider's required variables before it is selected. Paid sources are opt-in with `ENABLE_PAID_JOB_SOURCES=true` and may consume paid quota.

The package loads `.env` when imported without printing or putting credential values into pipeline state. For LLM use, set `GROQ_BOOLEAN=true`, `GEMINI_BOOLEAN=false`, and select one Groq model with `GROQ_OPENAI_MODEL=true` or `GROQ_QWEN_MODEL_NAME=true`. Set its model ID in `GROQ_OPENAI_MODEL_NAME` or optionally `GROQ_QWEN_MODEL`. The API key remains in `GROQ_API_KEY`.
