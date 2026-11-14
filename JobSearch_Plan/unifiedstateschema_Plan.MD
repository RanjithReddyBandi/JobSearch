# Unified State Schema (v3, canonical)

> **Status:** canonical. This file owns the shared constants, config defaults, data models and `UnifiedState`. Every step file refers back to it.
> **Changes vs v2:** MCP client/server settings, flexible source registry models (`SourceSpec`, `McpServerSpec`), credential pools, new `UserPreferences` fields, source-access state fields, LangSmith tracing settings and state, project layout additions.

---

## 1. Constants

```python
CANONICAL_CATEGORIES = [
    "engineering", "data", "product", "design", "it",
    "business", "sales", "marketing", "hr", "finance",
    "leadership",
    "operations", "customer_support", "legal", "healthcare", "education", "government",
    "other",   # fallback — never "unknown"
]

# One flat ladder. "manager" is NOT a rung: it is a role noun (product manager,
# account manager). Management seniority is expressed as lead/director/executive.
SENIORITY_LADDER = {
    "intern": 0, "entry": 1, "junior": 2, "mid": 3,
    "senior": 4, "lead": 5, "principal": 6, "director": 7, "executive": 8,
}
SENIORITY_UNSPECIFIED = "unspecified"   # means "no preference" / "not stated"

# v3: source trust -> ranker "source confidence" points (Step 5, max 5)
TRUST_POINTS = {"high": 5, "medium": 4, "low": 2}
SOURCE_KINDS = ["aggregator", "ats_board", "government", "niche"]
ACCESS_METHODS = ["mcp", "rest"]
```

## 2. Config defaults (`config.py`, overridable via env)

```python
DEFAULTS = {
    "date_window": 14,            # days
    "max_results": 100,           # rows exported (applied AFTER ranking)
    "candidate_cap": 300,         # max jobs kept by the scraper before ranking
    "summary_top_n": 25,          # jobs sent to the LLM summarizer
    "max_retries": 2,             # scrape widening retries
    "widen_steps": [30, 60],      # date windows tried on zero results
    "max_search_queries": 8,
    "max_synonyms": 6,
    "classifier_llm_cap": 30,     # max LLM-classified jobs per run
    "classifier_llm_batch": 15,
    "summarizer_chunk": 10,
    "description_max_chars_store": 20000,
    "description_max_chars_llm": 3500,
    "excel_cell_max_chars": 32000,
    "llm_model": "<set in .env>",     # never hard-code a model in step files
    "llm_temperature": 0.0,

    # ---- v3: sources / MCP ----
    "max_active_sources": 8,          # cap on sources used per run (Step 2)
    "per_source_page_cap": 3,
    "mcp_connect_s": 15,              # connect/handshake timeout per MCP server
    "mcp_call_s": 30,                 # per tool call timeout
    "mcp_max_response_bytes": 2_000_000,
    "allow_unvetted_mcp": False,      # env ALLOW_UNVETTED_MCP=true to override
    "allow_remote_mcp": False,        # streamable_http servers are off unless enabled
    "max_parallel_sources": 4,
    "http_cache_ttl_hours": 6,

    # ---- v3: observability ----
    "tracing_enabled": False,         # env LANGSMITH_TRACING
    "trace_sample_rate": 1.0,         # env TRACE_SAMPLE_RATE (suggest 0.2 in prod); failed runs always traced
    "trace_description_max_chars": 500,
}
```

## 3. Data models (Pydantic v2)

```python
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

class UserPreferences(BaseModel):
    location: str = ""
    remote: bool = False
    salary: Optional[int] = Field(default=None, ge=0)      # annual, USD
    date_window: int = Field(default=14, ge=1, le=90)
    max_results: int = Field(default=100, ge=1, le=500)
    country: str = "us"                                     # drives Adzuna/USAJobs eligibility
    include_government: bool = False
    # ---- v3: control the breadth of the search ----
    sources_include: List[str] = []                         # force-consider these source ids
    sources_exclude: List[str] = []                         # never use these source ids
    search_breadth: Literal["standard", "wide"] = "standard"
    max_active_sources: int = Field(default=8, ge=1, le=20)

class Flags(BaseModel):
    seniority: str = "unspecified"      # key of SENIORITY_LADDER or "unspecified"
    domain: str = "unspecified"         # a CANONICAL_CATEGORIES value or "unspecified"
    ambiguities: List[str] = []         # e.g. ["pm"]

class Job(BaseModel):
    job_id: str
    title: str
    company: str
    location: str = ""
    is_remote: Optional[bool] = None
    posted_date: Optional[str] = None       # ISO date (YYYY-MM-DD) or None if unknown
    description: str = ""                   # plain text, HTML stripped
    url: str                                # canonical (tracking params removed)
    source: str                             # registry id (not the access method)
    also_seen_on: List[str] = []            # other sources that listed the same job
    salary: Optional[str] = None            # display string
    salary_min: Optional[float] = None      # annualised, if parseable
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    employment_type: Optional[str] = None   # full-time|part-time|contract|internship|temporary
    seniority: Optional[str] = None         # only if the source supplies it
    description_truncated: bool = False     # v3.1: True when the source only supplies a snippet

class ClassifiedJob(BaseModel):
    job_id: str
    title: str
    company: str
    category: str                            # in CANONICAL_CATEGORIES
    confidence: float                        # 0-1
    classification_source: str               # alias|domain|llm_fallback|default
    seniority: str = "unspecified"           # extracted from title (Step 4)
    seniority_source: str = "none"           # title|source|none

class SummarizedJob(BaseModel):
    job_id: str
    summary: str
    responsibilities: List[str]
    skills: List[str]
    seniority: str
    employment_type: str
    summary_source: str = "llm"              # llm|fallback|none
    prompt_version: str = ""

# ---------------- v3: flexible source registry ----------------
class McpMapping(BaseModel):
    server: str                                  # key in data/mcp_servers.yaml
    search_tool: str                             # ONLY these tool names may be called (allowlist)
    detail_tool: Optional[str] = None
    arg_map: Dict[str, str] = {}                 # our arg name -> tool arg name; targets may be dotted ("params.q")
    static_args: Dict[str, Any] = {}             # v3.1: constant arguments merged into every call
    response_map: Dict[str, Any] = {}            # our field -> dotted path OR {path, transform, key?, fallback_template?}; "jobs_path" required unless contract v1
    next_page_path: Optional[str] = None         # v3.1: dotted path to a next-page token in the result

class RestMapping(BaseModel):
    adapter: str                                 # built-in (adzuna|jsearch|usajobs|themuse|greenhouse|lever|ashby|serpapi_google_jobs|techmap|careeronestop|arbeitsagentur|careerjet) or "generic"
    base_url: Optional[str] = None
    static_headers: Dict[str, str] = {}          # v3.1: non-secret headers (secrets use {env.NAME} templates)
    params_static: Dict[str, str] = {}           # v3.1: constant query params
    request: Optional[Dict[str, Any]] = None     # generic only: method, url, params, headers, page_param, results_per_page
    response_map: Optional[Dict[str, Any]] = None  # path or {path, transform,...}
    # Adapter-specific keys written directly under `rest:` in YAML (path_template, search_path, detail_path, locale_map, auth_style,
    # max_offset, description_truncated, max_published_days, query_static, defaults, ...) are collected by a `model_validator(mode="before")`
    # into this dict, so YAML stays flat while the model stays strict.
    options: Dict[str, Any] = {}

class AuthSpec(BaseModel):
    env: List[str] = []                          # ALL must be present for one credential set
    optional_env: List[str] = []
    pool: bool = False                           # also read NAME_2, NAME_3, ... as extra credential sets

class Eligibility(BaseModel):
    countries: Optional[List[str]] = None        # None = any
    categories: List[str] = ["all"]              # "all" or CANONICAL_CATEGORIES values
    wide_only: bool = False                      # v3.1: only used when search_breadth == "wide" or explicitly included
    requires_company_list: bool = False
    company_list_key: Optional[str] = None       # v3.1: greenhouse | lever | ashby
    requires_flag: Optional[str] = None          # e.g. "include_government"

class SourceSpec(BaseModel):
    id: str
    enabled: bool = True
    display_name: str = ""
    kind: Literal["aggregator", "ats_board", "government", "niche"] = "aggregator"
    trust: Literal["high", "medium", "low"] = "medium"
    access: List[Literal["mcp", "rest"]] = ["rest"]   # ordered preference
    mcp: Optional[McpMapping] = None
    rest: Optional[RestMapping] = None
    auth: AuthSpec = AuthSpec()
    eligibility: Eligibility = Eligibility()
    limits: Dict[str, Any] = {}                  # requests_per_second, daily_quota, v3.1: paid, max_requests_per_run, max_queries_per_run, detail_cap
    query_locale: Optional[str] = None           # v3.1: e.g. "de" -> translated queries from data/synonym_map_de.yaml
    detail: Optional[Dict[str, Any]] = None      # v3.1: lazy detail enrichment spec (path/tool + description_path)
    review: Dict[str, Any] = {}                  # status (approved|pending), terms_url, reviewed_on, notes (compliance record)

class McpServerSpec(BaseModel):
    id: str
    transport: Literal["stdio", "streamable_http"]
    command: Optional[str] = None                # stdio
    args: List[str] = []
    url: Optional[str] = None                    # streamable_http
    headers_from: Dict[str, str] = {}            # header -> "{env.NAME}" template
    remote_approved: bool = False                # v3.1: per-server approval for streamable_http (else ALLOW_REMOTE_MCP)
    env_from: List[str] = []                     # ALLOWLIST of env names passed to the child process
    env_rename: Dict[str, str] = {}              # parent name -> name the server expects
    vetted: Optional[Dict[str, Any]] = None      # by, on, commit|version, notes (required for third-party)
    local: bool = False                          # True = first-party server in this repo (no `vetted` needed)
    env_fixed: Dict[str, str] = {}               # non-secret fixed settings passed to the child (e.g. BOARDS_FILE)
```

## 4. `UnifiedState`

```python
import operator
from typing import Annotated, TypedDict

class UnifiedState(TypedDict, total=False):
    # ---- Entry / run metadata (set by the entry node) ----
    run_id: str
    started_at: str                         # ISO timestamp
    raw_role_title: str
    raw_description: str
    user_preferences: Dict[str, Any]        # validated UserPreferences.model_dump()
    summary_top_n: int
    effective_date_window: int              # starts = date_window; widened by retries
    retry_count: int
    seen_job_ids: List[str]                 # from previous runs (run history)
    tracing: Dict[str, Any]                 # v3: {"enabled","project","trace_url"}  (no secrets)

    # ---- Step 1 — Normalizer ----
    normalized_role_title: str
    expanded_synonyms: List[str]
    search_queries: List[str]
    flags: Dict[str, Any]                   # Flags.model_dump()
    target_category: str                    # in CANONICAL_CATEGORIES

    # ---- Step 2 — Source discovery ----
    active_job_sources: List[str]
    source_reasoning: Dict[str, str]        # EVERY registry source, selected AND skipped, with reasons
    source_access: Dict[str, List[str]]     # v3: ordered access plan per selected source, e.g. {"adzuna_api": ["mcp","rest"]}
    mcp_servers_required: List[str]         # v3: server ids the scraper should connect to first
    preferred_query_mode: str               # "api" | "keyword" | "semantic"
    scrape_config: Dict[str, Any]           # {date_window, max_results, candidate_cap, query_mode_by_source,
                                            #  per_source_page_cap, timeouts{connect_s,read_s,per_source_total_s,mcp_call_s},
                                            #  key_pool_sizes, source_trust}

    # ---- Step 3 — Scraper ----
    scraped_jobs: List[Dict[str, Any]]      # Job.model_dump(); each has job_id
    scrape_summary: Dict[str, Any]          # sources_*, per_source_access, mcp_calls, mcp_failures,
                                            # fallbacks_used, key_rotations, ...
    scrape_errors: Annotated[List[str], operator.add]

    # ---- Step 4 — Classifier ----
    classified_jobs: List[Dict[str, Any]]   # ClassifiedJob.model_dump()
    classification_summary: Dict[str, Any]

    # ---- Step 5 — Ranker ----
    ranked_jobs: List[Dict[str, Any]]       # FULL list, score desc; exporter applies max_results
    ranking_scores: Dict[str, float]
    ranking_explanation: Dict[str, str]
    ranking_breakdown: Dict[str, Dict[str, float]]   # job_id -> component points

    # ---- Step 6 — Summarizer ----
    summarized_jobs: List[Dict[str, Any]]   # SummarizedJob.model_dump(); top N only

    # ---- Step 7 — Exporter ----
    excel_file_path: str
    export_summary: Dict[str, Any]

    # ---- Reliability / observability ----
    pipeline_warnings: Annotated[List[str], operator.add]
    pipeline_errors: Annotated[List[str], operator.add]
    step_metrics: Dict[str, Dict[str, Any]]  # {step: {seconds, in_count, out_count, llm_calls, tokens}}
```

**Reducer rule:** fields annotated with `operator.add` are returned as *only the new items*. All other fields are overwritten by whatever the node returns.

### 4a. What must NEVER be in state
`McpPool`, MCP sessions or subprocess handles, credentials or credential pools, LangSmith client objects, HTTP clients. They are not serializable (checkpointers would fail) and, for credentials, are secrets. They live in run-scoped context variables:
```python
import contextvars
MCP_POOL: contextvars.ContextVar["McpPool | None"] = contextvars.ContextVar("mcp_pool", default=None)
CREDENTIALS: contextvars.ContextVar["CredentialStore | None"] = contextvars.ContextVar("credentials", default=None)
```
`key_pool_sizes` (a count) and masked labels (`…ab12`) are the only credential-derived values allowed in state.

## 5. Field ownership (who writes what)

| Field | Written by | Read by |
|---|---|---|
| run_id, started_at, effective_date_window, retry_count, summary_top_n, seen_job_ids, tracing | entry node / widen node / `run_pipeline` (trace_url) | scraper, exporter, router |
| normalized_role_title, expanded_synonyms, search_queries, flags, target_category | Step 1 | Steps 2–6 |
| active_job_sources, source_reasoning, **source_access, mcp_servers_required**, preferred_query_mode, scrape_config | Step 2 | Step 3, Step 5 (`source_trust`), exporter |
| scraped_jobs, scrape_summary, scrape_errors | Step 3 | Steps 4–7 |
| classified_jobs, classification_summary | Step 4 | Steps 5–7 |
| ranked_jobs, ranking_scores, ranking_explanation, ranking_breakdown | Step 5 | Steps 6–7 |
| summarized_jobs | Step 6 | Step 7 |
| excel_file_path, export_summary | Step 7 | caller |
| pipeline_warnings, pipeline_errors, step_metrics | any | exporter (Run Info) |

## 6. Design corrections kept from v1/v2

- `job_id` is required in `scraped_jobs`, carried through every step; the hash excludes the URL.
- `target_category` is classified once in Step 1. `other` is the only fallback category.
- `flags` is a dict with `ambiguities`; seniority/domain default to `"unspecified"`.
- LLM use stays limited to: Step 1 fallback, Step 4 fallback, Step 6. **No LLM selects MCP tools.**
- `max_results` limits exported rows *after ranking*; the scraper keeps up to `candidate_cap`.
- **v3:** the source list is data (`sources.yaml` + drop-ins), not code; source *trust* lives in the registry and feeds Step 5.

## 7. Suggested project layout

```
job_pipeline/
  config.py            # DEFAULTS, env loading
  models.py            # sections 1 and 3 of this file
  state.py             # UnifiedState + context vars
  graph.py             # build_graph() + async run_pipeline() — see UnifiedLangGraphWorkflow.MD
  wrappers.py          # extract_* / merge_* — see WrapperFunctions file
  text_utils.py        # normalize_title(), tokenize(), shared by Steps 1, 4, 5
  registry.py          # NEW: load/merge/validate sources.yaml + sources.d + sources.local; credential discovery (pools)
  mcp_client.py        # NEW: McpPool (MultiServerMCPClient wrapper), McpUnavailable, env allowlist
  observability.py     # NEW: init_tracing(), scrub(), trace_config(), flush(), trace_url()
  steps/               # normalizer.py source_discovery.py scraper.py classifier.py ranker.py summarizer.py exporter.py
  adapters/            # base.py mcp_adapter.py generic_rest.py adzuna.py jsearch.py usajobs.py themuse.py greenhouse.py lever.py
  mcp_servers/         # NEW: job_mcp_servers/{the_muse,usajobs,ats_boards,(adzuna),(jsearch)} built from 9.MCP_Server_Build_Prompts.MD
  data/                # category_aliases.yaml synonym_map.yaml seniority_map.yaml gazetteer.yaml
                       # sources.yaml  sources.d/*.yaml  sources.local.yaml (git-ignored)
                       # mcp_servers.yaml  company_boards.yaml related_categories.yaml skills.yaml
  store/               # run_history.sqlite, llm_cache.sqlite, http_cache/
  tests/               # unit tests + golden/ + fixtures/ + fake_mcp/ (in-process FastMCP servers)
  .env.example         # API keys, extra key sets, LangSmith (never committed)
  .gitignore           # .env, data/sources.local.yaml, store/, output/
  README.md
  main.py              # CLI: run, --list-sources (no network), --check-mcp (health tools only)
```

## 8. Open decisions for you

1. Should `ml engineer` / `ai engineer` classify as `data` or `engineering`? (Default: `data`.)
2. Keep `government` as a category (default) or only a routing rule?
3. Run history persistence: SQLite (default) or JSON?
4. **v3:** for Adzuna and JSearch, use the community MCP servers (pinned and vetted) or build your own with `9.MCP_Server_Build_Prompts.MD`?
5. **v3:** trace successful runs at 100% or sample (`TRACE_SAMPLE_RATE`)? Are job titles and locations allowed in a hosted LangSmith project?
