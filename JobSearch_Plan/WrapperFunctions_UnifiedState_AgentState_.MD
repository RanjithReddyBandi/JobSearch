# Wrapper Functions (UnifiedState ↔ AgentState) — v3, CANONICAL

> This is the **single source of truth** for wrappers. `WrapperFunctions_Plan.MD` and the wrapper snippets inside the step files only explain the pattern and point here.
> **v3:** nodes are **async** (Step 3 awaits MCP/REST calls); the node factory adds tracing and metrics; Steps 2, 3, 5 and 7 gain MCP/source-access/trace fields; the MCP pool and credentials are read from context variables, never from state.

## Pattern
Each step has two wrappers:
- `extract_<step>_state(state) -> dict` — a **narrow view** of `UnifiedState`
- `merge_<step>_state(state, output) -> dict` — returns a **partial update**. It does **not** mutate `state`.

**Reducer fields** (`pipeline_warnings`, `pipeline_errors`, `scrape_errors`) are returned as *new items only*. All other keys overwrite.

Node factory (async; supports sync and async `run`):
```python
import asyncio, inspect, time
from langsmith import traceable            # no-op when tracing is off

def make_node(step_name, extract, run, merge, *, on_error="neutral"):
    @traceable(name=f"node:{step_name}", run_type="chain")   # narrow view only, scrubbed by hide_inputs
    async def _run(view):
        out = run(view)
        return await out if inspect.isawaitable(out) else out

    async def node(state):
        t0 = time.perf_counter()
        view = extract(state)
        try:
            out = await _run(view)
        except Exception as exc:                              # never swallow silently
            return error_update(step_name, exc, state, on_error)
        update = merge(state, out)
        update["step_metrics"] = {**state.get("step_metrics", {}),
            step_name: {"seconds": round(time.perf_counter() - t0, 3), **out.get("metrics", {})}}
        return update
    return node
```
`error_update` implements the orchestrator's error policy: append `f"{step_name}_failed: {type(exc).__name__}"` to `pipeline_errors` (never the message if it may contain secrets; scrub it first) and return neutral outputs for Steps 4–6; Step 7 is retried once by the caller; Entry errors propagate.

---

## Entry node
```python
def entry_node(state):
    prefs = UserPreferences(**state.get("user_preferences", {}))          # validates + applies defaults
    title = (state.get("raw_role_title") or "").strip()
    if not title:
        raise ValueError("raw_role_title is required")
    return {
        "run_id": state.get("run_id") or uuid.uuid4().hex[:12],
        "started_at": datetime.now(timezone.utc).isoformat(),
        "raw_role_title": title[:200],
        "raw_description": (state.get("raw_description") or "")[:5000],
        "user_preferences": prefs.model_dump(),
        "effective_date_window": prefs.date_window,
        "retry_count": 0,
        "summary_top_n": DEFAULTS["summary_top_n"],
        "seen_job_ids": load_seen_job_ids(),                 # from run history store
        "tracing": state.get("tracing") or {"enabled": False, "project": None, "trace_url": None},
    }
```
The `tracing` dict is initialised by `run_pipeline()` (see `observability.py`); the entry node only preserves it. Empty title raises **before** the MCP pool opens any connection (the pool connects lazily).

## Step 1 — Normalizer (unchanged from v2)
```python
def extract_normalizer_state(state):
    return {
        "raw_role_title": state.get("raw_role_title", ""),
        "raw_description": state.get("raw_description", ""),
        "user_preferences": state.get("user_preferences", {}),
    }

def merge_normalizer_state(state, output):
    return {
        "normalized_role_title": output["normalized_role_title"],
        "expanded_synonyms": output["expanded_synonyms"],
        "search_queries": output["search_queries"],
        "flags": output["flags"],
        "target_category": output["target_category"] if output["target_category"] in CANONICAL_CATEGORIES else "other",
        "pipeline_warnings": output.get("warnings", []),
    }
```

## Step 2 — Source Discovery (v3: registry + access plan)
```python
def extract_source_discovery_state(state):
    return {
        "normalized_role_title": state.get("normalized_role_title", ""),
        "expanded_synonyms": state.get("expanded_synonyms", []),
        "flags": state.get("flags", {}),
        "target_category": state.get("target_category", "other"),
        "user_preferences": state.get("user_preferences", {}),     # incl. sources_include/exclude, search_breadth
    }
    # registry files, mcp_servers.yaml and environment are read INSIDE the step (pure, no network, no subprocess)

def merge_source_discovery_state(state, output):
    return {
        "active_job_sources": output["active_job_sources"],
        "source_reasoning": output["source_reasoning"],
        "source_access": output["source_access"],                    # NEW
        "mcp_servers_required": output["mcp_servers_required"],      # NEW
        "preferred_query_mode": output["preferred_query_mode"],
        "scrape_config": output["scrape_config"],                    # incl. key_pool_sizes, source_trust, timeouts.mcp_call_s
        "pipeline_warnings": output.get("warnings", []),
    }
```

## Step 3 — Scraper (v3: async, MCP client)
```python
def extract_scraper_state(state):
    cfg = dict(state.get("scrape_config") or {"date_window": 14, "max_results": 100, "candidate_cap": 300})
    cfg["date_window"] = state.get("effective_date_window", cfg["date_window"])   # honors widening retries
    return {
        "active_job_sources": state.get("active_job_sources", []),
        "source_access": state.get("source_access", {}),                           # NEW
        "mcp_servers_required": state.get("mcp_servers_required", []),             # NEW
        "search_queries": state.get("search_queries", []),
        "flags": state.get("flags", {}),
        "user_preferences": state.get("user_preferences", {}),
        "scrape_config": cfg,
    }
    # the McpPool and credential sets are obtained inside run_scraper via MCP_POOL.get() / CREDENTIALS.get()

def merge_scraper_state(state, output):
    return {
        "scraped_jobs": output["scraped_jobs"],                 # overwritten on each (re)try
        "scrape_summary": output["scrape_summary"],             # incl. per_source_access, mcp_calls, fallbacks_used, key_rotations
        "scrape_errors": output.get("scrape_errors", []),       # reducer: new items only
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }
```
`run_scraper` is `async def`. It must work when `MCP_POOL.get()` is `None` (tests, or MCP disabled): every `mcp` entry in `source_access` is then treated as unavailable and the REST fallback is used.

## Step 4 — Classifier (unchanged)
```python
def extract_classifier_state(state):
    return {
        "scraped_jobs": state.get("scraped_jobs", []),
        "target_category": state.get("target_category", "other"),   # reporting only
    }
    # NOTE: flags / normalized_role_title / synonyms are intentionally NOT passed.

def merge_classifier_state(state, output):
    for job in output["classified_jobs"]:
        if job["category"] not in CANONICAL_CATEGORIES:
            job["category"] = "other"
    return {
        "classified_jobs": output["classified_jobs"],
        "classification_summary": output["classification_summary"],
        "pipeline_warnings": output.get("warnings", []),
    }
```

## Step 5 — Ranker (v3: source trust from the registry)
```python
def extract_ranker_state(state):
    cfg = state.get("scrape_config") or {}
    return {
        "classified_jobs": state.get("classified_jobs", []),
        "scraped_jobs": state.get("scraped_jobs", []),
        "normalized_role_title": state.get("normalized_role_title", ""),
        "expanded_synonyms": state.get("expanded_synonyms", []),
        "flags": state.get("flags", {}),
        "target_category": state.get("target_category", "other"),
        "user_preferences": state.get("user_preferences", {}),
        "effective_date_window": state.get("effective_date_window", 14),
        "source_trust": cfg.get("source_trust", {}),               # NEW: {"adzuna_api": "high", ...}; unknown id -> "low"
    }

def merge_ranker_state(state, output):
    return {
        "ranked_jobs": output["ranked_jobs"],
        "ranking_scores": output["ranking_scores"],
        "ranking_explanation": output["ranking_explanation"],
        "ranking_breakdown": output["ranking_breakdown"],
    }
```

## Step 6 — Summarizer (unchanged)
```python
def extract_summarizer_state(state):
    n = state.get("summary_top_n", 25)
    return {
        "ranked_jobs": state.get("ranked_jobs", [])[:n],
        "classified_jobs": state.get("classified_jobs", []),
        "scraped_jobs": state.get("scraped_jobs", []),
        "normalized_role_title": state.get("normalized_role_title", ""),
        "flags": state.get("flags", {}),
        "target_category": state.get("target_category", "other"),
        "summary_top_n": n,
    }

def merge_summarizer_state(state, output):
    return {
        "summarized_jobs": output["summarized_jobs"],
        "pipeline_warnings": output.get("warnings", []),
    }
```

## Step 7 — Exporter (v3: access and tracing in Run Info)
```python
def extract_exporter_state(state):
    keys = [
        "ranked_jobs", "summarized_jobs", "classified_jobs", "scraped_jobs",
        "ranking_scores", "ranking_explanation", "ranking_breakdown",
        # Run Info sheet
        "run_id", "started_at", "raw_role_title", "normalized_role_title", "target_category", "flags",
        "user_preferences", "active_job_sources", "source_reasoning", "source_access", "mcp_servers_required",
        "scrape_config", "scrape_summary", "classification_summary", "effective_date_window", "retry_count",
        "step_metrics", "pipeline_warnings", "pipeline_errors", "scrape_errors", "seen_job_ids", "tracing",
    ]
    list_keys = {"ranked_jobs", "summarized_jobs", "classified_jobs", "scraped_jobs", "active_job_sources",
                 "mcp_servers_required", "pipeline_warnings", "pipeline_errors", "scrape_errors", "seen_job_ids"}
    scalar_keys = {"run_id", "started_at", "raw_role_title", "normalized_role_title", "target_category"}
    return {k: state.get(k, [] if k in list_keys else ("" if k in scalar_keys else {})) for k in keys}

def merge_exporter_state(state, output):
    return {
        "excel_file_path": output["excel_file_path"],
        "export_summary": output["export_summary"],
        "pipeline_warnings": output.get("warnings", []),
    }
```
The exporter must never write credential values into Run Info. `scrape_config` is passed only so it can show `key_pool_sizes` (counts) and `source_trust`; any other key whose name contains `key`, `secret`, `token`, `password` is dropped (see `7.ExcelExport_Prompting.MD`). Persist this run's `job_id`s to run history after a successful export.

## Retry helpers (used by the graph)
```python
def next_window(state):
    cur = state.get("effective_date_window", 14)
    bigger = [w for w in DEFAULTS["widen_steps"] if w > cur]
    return bigger[0] if bigger else None

def route_after_scrape(state) -> str:
    if state.get("scraped_jobs"):
        return "continue"
    ok = state.get("scrape_summary", {}).get("sources_succeeded", [])
    if not ok:                                              # every source failed (MCP and REST) → widening can't help
        return "continue"
    if state.get("retry_count", 0) >= DEFAULTS["max_retries"] or next_window(state) is None:
        return "continue"
    return "retry"

def widen_window(state):
    new = next_window(state)
    return {
        "effective_date_window": new,
        "retry_count": state.get("retry_count", 0) + 1,
        "pipeline_warnings": [f"zero results; widening date window to {new} days"],
    }
```
(`route_after_scrape` and `widen_window` stay synchronous and pure; LangGraph accepts mixed sync/async nodes.)

## Differences from v2
| v2 | v3 |
|---|---|
| sync `make_node` | async `make_node` with `@traceable`, error policy, awaits sync or async steps |
| Step 2 returns 4 fields | also `source_access`, `mcp_servers_required`; `scrape_config` carries `key_pool_sizes`, `source_trust` |
| Step 3 extract: sources, queries, flags, prefs, config | also `source_access`, `mcp_servers_required`; MCP pool via context var |
| Step 5 source points hard-coded by name | `source_trust` from registry |
| Step 7 Run Info lacked access/trace | `source_access`, `scrape_config` (safe subset), `tracing` |
| Entry: no tracing info | preserves `tracing` dict |

## Test each wrapper
- `extract_*` on an empty dict returns valid defaults (including the new fields)
- `merge_*` does not modify its input state
- reducer fields contain only the new items
- invalid category from a step is coerced to `other`
- **no extract wrapper returns a credential, pool object or client**
- `make_node` converts an exception into `pipeline_errors` + neutral output without leaking the exception text if it contains a key value
- `run_scraper` with `MCP_POOL = None` falls back to REST for all sources
