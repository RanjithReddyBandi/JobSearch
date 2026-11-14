# Unified LangGraph Workflow — Topology and Graph Code (v3)

## 1. Topology
```
 run_pipeline()  ── init tracing ── open McpPool (lazy) ── set MCP_POOL contextvar
        │
        ▼
                      ┌─────────────────────────────┐
                      │ Entry: validate, init run   │
                      │ (run_id, windows, history)  │
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │ Step 1: Normalizer          │
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │ Step 2: Source Discovery    │  registry + access plan (mcp→rest); no network
                      └──────────────┬──────────────┘
                                     ▼
                ┌───────────────────────────────────────┐
         ┌─────▶│ Step 3: Scraper  (async)              │  MCP client ⇄ McpPool, REST fallback
         │      └──────────────────┬────────────────────┘
         │                         ▼
         │          route_after_scrape(state)
         │      ┌──────── "retry" ─┴─ "continue" ───────┐
         │      │  zero jobs AND ≥1 source answered OK   │
         │      │  AND retry_count < MAX_RETRIES         │
         │      │  AND a wider window exists             │
         │      ▼                                        │
         │ ┌────────────────────────┐                    │
         └─┤ widen_window           │                    │
           │ 14→30→60, retry_count+1│                    │
           │ + pipeline_warning     │                    │
           └────────────────────────┘                    │
                                                         ▼
                      ┌─────────────────────────────┐
                      │ Step 4: Classifier          │  (no-op on empty input)
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │ Step 5: Ranker              │  (no-op on empty input)
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │ Step 6: Summarizer          │  top summary_top_n only; optional
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │ Step 7: Exporter            │  always writes a file
                      │ (Jobs + Run Info sheets)    │
                      └──────────────┬──────────────┘
                                     ▼
        finally: McpPool.aclose() · flush LangSmith · collect trace URL
                                     ▼
                      ┌─────────────────────────────┐
                      │ Final output                │
                      │ excel_file_path + summary   │
                      └─────────────────────────────┘
```
Each step box is `extract_* → step implementation → merge_*` (see the wrapper file). No short-circuit edge to export: after the retry limit, Steps 4–6 receive an empty list and return empty outputs.

## 2. Graph code (async)
```python
from langgraph.graph import StateGraph, START, END

def build_graph(checkpointer=None):
    g = StateGraph(UnifiedState)

    g.add_node("entry",            entry_node)                      # sync is fine
    g.add_node("normalizer",       make_node("normalizer",       extract_normalizer_state,       run_normalizer,       merge_normalizer_state))
    g.add_node("source_discovery", make_node("source_discovery", extract_source_discovery_state, run_source_discovery, merge_source_discovery_state))
    g.add_node("scraper",          make_node("scraper",          extract_scraper_state,          run_scraper,          merge_scraper_state))   # run_scraper is async
    g.add_node("widen_window",     widen_window)
    g.add_node("classifier",       make_node("classifier",       extract_classifier_state,       run_classifier,       merge_classifier_state))
    g.add_node("ranker",           make_node("ranker",           extract_ranker_state,           run_ranker,           merge_ranker_state))
    g.add_node("summarizer",       make_node("summarizer",       extract_summarizer_state,       run_summarizer,       merge_summarizer_state))
    g.add_node("exporter",         make_node("exporter",         extract_exporter_state,         run_exporter,         merge_exporter_state))

    g.add_edge(START, "entry")
    g.add_edge("entry", "normalizer")
    g.add_edge("normalizer", "source_discovery")
    g.add_edge("source_discovery", "scraper")

    g.add_conditional_edges("scraper", route_after_scrape,
                            {"retry": "widen_window", "continue": "classifier"})
    g.add_edge("widen_window", "scraper")

    g.add_edge("classifier", "ranker")
    g.add_edge("ranker", "summarizer")
    g.add_edge("summarizer", "exporter")
    g.add_edge("exporter", END)

    return g.compile(checkpointer=checkpointer)      # state is JSON-serializable by design (no pool, no creds in state)

GRAPH = build_graph()
```
`make_node`, wrappers, `route_after_scrape`, `widen_window` and `entry_node` are in `WrapperFunctions_UnifiedState_AgentState_.MD`. `run_*` are the step implementations in `steps/`.

## 3. `run_pipeline` — MCP pool scope, tracing, final message
```python
import contextvars
from observability import init_tracing, trace_config, flush_tracing, current_trace_url
from mcp_client import McpPool, load_mcp_servers
from state import MCP_POOL, CREDENTIALS
from registry import discover_credentials

async def run_pipeline(raw_role_title: str, raw_description: str = "", user_preferences: dict | None = None) -> dict:
    tracing = init_tracing()                                  # best effort: returns {"enabled","project","trace_url":None}; never raises
    pool = McpPool(load_mcp_servers(), timeouts={"connect_s": DEFAULTS["mcp_connect_s"], "call_s": DEFAULTS["mcp_call_s"]})
    t_pool = MCP_POOL.set(pool)                               # lazy: nothing is started yet
    t_cred = CREDENTIALS.set(discover_credentials())          # values live only here; counts go to state
    try:
        initial = {
            "raw_role_title": raw_role_title,
            "raw_description": raw_description,
            "user_preferences": user_preferences or {},
            "tracing": tracing,
        }
        final = await GRAPH.ainvoke(initial, config=trace_config(initial))
        final["tracing"] = {**final.get("tracing", {}), "trace_url": current_trace_url()}
        final["final_message"] = format_final_message(final)
        return final
    finally:
        await pool.aclose()                                   # always — even when the graph raised
        MCP_POOL.reset(t_pool)
        CREDENTIALS.reset(t_cred)
        flush_tracing()                                       # short-lived CLI must not drop traces
```
CLI: `asyncio.run(run_pipeline(...))` in `main.py`. In Jupyter or other running loops, `await run_pipeline(...)` directly.

Notes:
- The trace URL is only known after the run (the Exporter has already written Run Info). The Exporter therefore writes **project and run_id** in Run Info; the **URL** appears in the CLI final message and in the returned state. If you want the URL inside the workbook too, create the root run id up front (pass `run_id` into `trace_config`) and build the URL from it before invoking the graph, when the installed `langsmith` version supports it.
- `format_final_message` is pure code (the format is in `0.Orchestrator_Prompting.MD`).
- Check the installed `langgraph`, `langsmith` and `langchain-mcp-adapters` docs for exact import paths and the async context-manager behaviour of the MCP client; the spec depends only on `GRAPH.ainvoke`, `pool.ensure/tool/aclose`, and `traceable`.

## 4. Execution example (state transitions)
| # | Node | Writes |
|---|---|---|
| — | run_pipeline | tracing, pool (context var, not state) |
| 0 | entry | run_id, started_at, validated prefs, effective_date_window=14, retry_count=0, summary_top_n, seen_job_ids |
| 1 | normalizer | normalized_role_title, expanded_synonyms, search_queries, flags, target_category |
| 2 | source_discovery | active_job_sources, source_reasoning, **source_access, mcp_servers_required**, preferred_query_mode, scrape_config |
| 3 | scraper | scraped_jobs, scrape_summary (access, fallbacks, rotations), scrape_errors (+), pipeline_warnings (+) |
| 3a | route → widen_window *(only if zero jobs and widening can help)* | effective_date_window 30, retry_count 1, warning |
| 3b | scraper (again, same pool) | scraped_jobs … |
| 4 | classifier | classified_jobs, classification_summary |
| 5 | ranker | ranked_jobs, ranking_scores, ranking_explanation, ranking_breakdown |
| 6 | summarizer | summarized_jobs (top N) |
| 7 | exporter | excel_file_path, export_summary |
| — | run_pipeline (finally) | pool closed, traces flushed, trace_url returned |

## 5. Error policy
- A node raising an unexpected exception is caught by the node factory, logged to `pipeline_errors`, and (Steps 4–6) replaced by empty/neutral outputs so the exporter runs. Entry validation errors stop the run.
- MCP problems (start failure, timeout, schema drift, unexpected tools) are handled **inside Step 3** by the access-plan fallback; they never surface as node exceptions.
- `finally` guarantees pool shutdown and trace flush; failures there are logged as warnings, never raised over the real result.
- Never swallow silently: every degradation appears in `pipeline_warnings`/`pipeline_errors` and therefore in Run Info.

## 6. Tests for the graph
- happy path with fixture adapters → file with expected rows
- zero results then results after widening → `retry_count == 1`, window 30; **the pool connects once** across both scraper attempts
- zero results after all retries → empty workbook, warning
- all sources failing (MCP + REST) → no widening, empty workbook
- LLM disabled → run completes with fallbacks
- reducers: warnings from several nodes accumulate
- **graph raises → `pool.aclose()` still called**
- **checkpointer round-trip:** state serializes (no pool, no credentials)
- **`MCP_POOL` unset → REST-only run succeeds**
- **tracing on/off → identical `excel_file_path` content and `export_summary`**
