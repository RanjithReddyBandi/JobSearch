# Unified LangGraph Workflow — Orchestrator Plan (v3)

> **Status:** current plan. Authoritative schema: `unifiedstateschema_Plan.MD`; graph code: `UnifiedLangGraphWorkflow.MD`; orchestrator contract: `0.Orchestrator_Prompting.MD`. v3 adds the MCP client/server layer, the flexible source registry with extra API keys, and LangSmith.

## 1. The orchestrator in one view
7 steps, shared state, one bounded retry loop, wrapped by an async run that owns the MCP pool and tracing:
`run_pipeline → Entry → 1 Normalizer → 2 Source Discovery → 3 Scraper (⇄ widen window) → 4 Classifier → 5 Ranker → 6 Summarizer → 7 Exporter → close pool, flush traces`

## 2. Node reference
| Node | Reads | Writes | Purpose |
|---|---|---|---|
| Entry | raw inputs, preferences | run_id, started_at, validated prefs, effective_date_window, retry_count, summary_top_n, seen_job_ids, tracing | validate and initialize |
| 1 Normalizer | raw_role_title, raw_description, user_preferences | normalized_role_title, expanded_synonyms, search_queries, flags, target_category | clean input, seniority/domain, synonyms, queries, intent category |
| 2 Source Discovery | normalized_role_title, expanded_synonyms, flags, target_category, user_preferences | active_job_sources, source_reasoning, **source_access, mcp_servers_required**, preferred_query_mode, scrape_config | registry-driven selection with reasons, access plan, key-pool counts |
| 3 Scraper | active_job_sources, **source_access**, search_queries, flags, user_preferences, scrape_config, effective_date_window | scraped_jobs, scrape_summary, scrape_errors, pipeline_warnings | MCP/REST fetch with fallback and key rotation; normalize, dedupe, date-filter, cap |
| widen_window | effective_date_window, retry_count | effective_date_window, retry_count, pipeline_warnings | widen 14→30→60 on zero results (bounded) |
| 4 Classifier | scraped_jobs, target_category | classified_jobs, classification_summary | category + title seniority |
| 5 Ranker | classified_jobs, scraped_jobs, normalized_role_title, expanded_synonyms, flags, target_category, user_preferences, effective_date_window, **source_trust** | ranked_jobs, ranking_scores, ranking_explanation, ranking_breakdown | 0–100 deterministic score |
| 6 Summarizer | top-N ranked_jobs, classified_jobs, scraped_jobs, flags, target_category, summary_top_n | summarized_jobs | grounded structured summaries |
| 7 Exporter | everything above + run metadata, **source_access, tracing** | excel_file_path, export_summary | Excel with Jobs and Run Info |

## 3. Execution flow
1. `run_pipeline` initialises LangSmith (if enabled) and creates a lazy `McpPool`.
2. **Entry** validates and initializes. **Step 1** normalizes and classifies intent.
3. **Step 2** loads the registry, selects sources (with reasons for all), builds access plans and `scrape_config`. No network, no subprocess.
4. **Step 3** connects to MCP servers on demand, calls allowlisted tools, falls back to REST, rotates keys on 429. Zero jobs while at least one source answered → **widen_window** → Step 3 again (max 2; same pool). All sources failing → no widening.
5. **Step 4** classifies; **Step 5** ranks; **Step 6** summarizes the top N; **Step 7** writes the workbook.
6. `finally`: close the pool, flush traces, return the trace URL.

## 4. Implementation phases
| Phase | Scope | Exit criteria |
|---|---|---|
| 0 | schema, config, models, entry node, CLI skeleton, `.env.example`, `.gitignore` | state validates; entry rejects empty title |
| 1 | `text_utils` + YAML data + Step 1 | Step 1 test table passes |
| 2 | **`registry.py` + Step 2 + `--list-sources`** | registry tests pass; drop-in and key-pool tests pass; no network |
| 3 | Step 3 with one REST source + fixtures; caching; dedupe | dedupe and window tests pass; no live calls in CI |
| 4 | Step 4 deterministic + golden set, then LLM fallback | ≥ 90% golden agreement; LLM cap respected |
| 5 | Step 5 + golden ranking test | weights sum to 100; deterministic order; trust points from registry |
| 6 | Step 7 + empty path | opens in Excel; sanitization tests pass; Run Info shows access and key-pool sizes |
| 7 | Step 6 + cache | schema-valid output; zero calls on warm cache |
| 8 | **`mcp_client.py`, `McpAdapter`, fake MCP servers; one vetted community server** | allowlist, fallback, schema-drift, injection tests pass; no orphan processes |
| 9 | **Own MCP servers from Step 9 prompts; remaining adapters; rotation** | contract tests pass for each server; rotation test passes |
| 10 | **LangSmith: tracing, scrub hooks, datasets, evaluators, alerts** | tracing on/off identical; no secrets in payloads; golden evaluations in CI |
| 11 | retry edge end to end, run history, README | end-to-end graph tests pass |

## 5. Definition of done (whole project)
- one command runs the full pipeline and prints counts, access methods, fallbacks, widening, warnings and the trace link
- Run Info explains the run without reading logs
- adding a provider or an extra API key requires no Python change
- every MCP-backed source has a REST fallback or an explicit skip reason
- secrets never appear in logs, state, files or traces
- README documents setup, keys (including extra key sets), data files, MCP servers (existing vs built), LangSmith setup, and how to add a source
