# Wrapper Functions — Plan (v3)

> **v3:** nodes are async; Step 2 also returns `source_access` / `mcp_servers_required`; Step 3 also reads `source_access`; Step 5 reads `source_trust`; Step 7 also reads `source_access`, a safe subset of `scrape_config`, and `tracing`. The MCP pool and credentials are context variables, never state.

> **Status:** explains the wrapper *pattern*. The code is in `WrapperFunctions_UnifiedState_AgentState_.MD`, which is canonical. The earlier version of this file had Step 6/7 swapped, `flags` defaulting to a list, and missing inputs (preferences, `scrape_config`, `scraped_jobs`, `target_category`); do not copy code from old versions.

## Why wrappers
Each step defines two functions:
- `extract_<step>_state(state)` — builds the step's narrow input from `UnifiedState`
- `merge_<step>_state(state, output)` — turns the step's output into a **partial state update**

Benefits: steps never depend on the whole state; the schema can grow without touching step code; each step can be tested with a small dict.

## Rules
1. `extract_*` only reads (`state.get(key, default)`); defaults match the schema types (`{}` for dicts, `[]` for lists, `"other"` for `target_category`).
2. `merge_*` returns a dict and **never mutates** `state`.
3. Reducer fields (`pipeline_warnings`, `pipeline_errors`, `scrape_errors`) are returned as new items only.
4. `merge_*` enforces invariants (e.g. categories in `CANONICAL_CATEGORIES`).
5. Steps receive only what they need; the classifier deliberately does **not** receive the user's flags.
6. Naming is fixed: `extract_normalizer_state`, `extract_source_discovery_state`, `extract_scraper_state`, `extract_classifier_state`, `extract_ranker_state`, `extract_summarizer_state`, `extract_exporter_state` (and the matching `merge_*`).

## Step numbering (corrected)
1 Normalizer · 2 Source Discovery · 3 Scraper · 4 Classifier · 5 Ranker · **6 Summarizer · 7 Exporter**

## What each wrapper reads and writes
| Step | extract reads | merge writes |
|---|---|---|
| 1 | raw_role_title, raw_description, user_preferences | normalized_role_title, expanded_synonyms, search_queries, flags, target_category |
| 2 | normalized_role_title, expanded_synonyms, flags, target_category, user_preferences | active_job_sources, source_reasoning, **source_access, mcp_servers_required**, preferred_query_mode, scrape_config |
| 3 | active_job_sources, **source_access, mcp_servers_required**, search_queries, flags, user_preferences, scrape_config (+ effective_date_window) | scraped_jobs, scrape_summary, scrape_errors, pipeline_warnings |
| 4 | scraped_jobs, target_category | classified_jobs, classification_summary |
| 5 | classified_jobs, scraped_jobs, normalized_role_title, expanded_synonyms, flags, target_category, user_preferences, effective_date_window, **source_trust** | ranked_jobs, ranking_scores, ranking_explanation, ranking_breakdown |
| 6 | top-N ranked_jobs, classified_jobs, scraped_jobs, normalized_role_title, flags, target_category, summary_top_n | summarized_jobs |
| 7 | ranked, summarized, classified, scraped, ranking_*, run metadata, **source_access, scrape_config subset, tracing** for Run Info | excel_file_path, export_summary |

## Test each wrapper
- `extract_*` on an empty dict returns valid defaults
- `merge_*` does not modify its input state (compare before/after)
- reducer fields contain only the new items
- invalid category from a step is coerced to `other` by `merge_classifier_state`
- no extract wrapper returns a credential, pool object or client
- `run_scraper` works when no MCP pool is set (REST only)
