# Job Pipeline Diagrams

Architecture and flow diagrams for the seven-step LangGraph job-search pipeline, matching the v2 specification files.

[Architecture](#architecture)[Main flow](#flow)[Scraper](#scraper)[Classifier](#classifier)[Ranker](#ranker)[State fields](#state)

Python stepPython with LLM fallbackLLM stepData fileStore or cacheExternal serviceOutputWarning or default

## System architecture

Each step reads from data files and stores, calls external services only where shown, and passes results through one shared state. LLM calls happen in three places: normalizer fallback, classifier fallback and the summarizer.

## Main flow with bounded retry

The only loop is the scrape retry. It widens the date window when a source answered with zero results, at most twice, and never when every source failed.

## Scraper internals

Candidates are capped at 300 before ranking so relevance, not only recency, decides which jobs reach the export.

## Classifier decisions

Alias matches on the job's own title carry the most confidence. The LLM only sees ambiguous jobs, in batches, up to a cap.

## Ranker scoring

Title similarity and salary are new in v2. Unknown values earn neutral points so missing data does not push a job down.

| Component | Max | Points | Unknown values |
| --- | --- | --- | --- |
| **Category / domain** | 25 | Same as target 25 · related 15 · other 5 · unrelated 0 | Target unknown: 12 |
| **Title similarity** | 25 | Best F-score of job title tokens against title and synonyms; a contiguous phrase counts as at least 0.90 | None |
| **Seniority** | 15 | Same rung 15 · one apart 10 · two apart 4 · else 0 | User unspecified 8 · job unspecified 7 |
| **Location / remote** | 15 | Remote match 15 · location match 12 to 15 · hybrid 8 · other 3 | No preference 8 · unknown 6 |
| **Recency** | 10 | Age within W/2 gives 10 · within W 7 · older 2 (W is the effective window) | Missing date 4 |
| **Source** | 5 | Adzuna, JSearch, USAJobs 5 · boards and The Muse 4 · other 2 | None |
| **Salary** | 5 | Job max at or above target 5 · within 10% below 3 · lower 0 | User none 3 · job unknown 2 |

## Who reads and writes which state field

W means the step writes the field and R means it reads it. List fields that carry a reducer are appended to, never overwritten.

| State field | Entry | Step 1 | Step 2 | Step 3 | widen | Step 4 | Step 5 | Step 6 | Step 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| raw_role_title · raw_description | W | R |  |  |  |  |  |  |  |
| user_preferences | W | R | R | R |  |  | R |  | R |
| effective_date_window · retry_count | W |  |  | R | W |  | R |  | R |
| normalized_role_title |  | W | R |  |  |  | R | R | R |
| expanded_synonyms |  | W | R |  |  |  | R |  |  |
| search_queries |  | W |  | R |  |  |  |  |  |
| flags |  | W | R | R |  |  | R | R | R |
| target_category |  | W | R |  |  | R | R | R | R |
| active_job_sources · source_reasoning |  |  | W | R |  |  |  |  | R |
| scrape_config |  |  | W | R |  |  |  |  |  |
| scraped_jobs |  |  |  | W |  | R | R | R | R |
| classified_jobs |  |  |  |  |  | W | R | R | R |
| ranked_jobs · ranking\_\* |  |  |  |  |  |  | W | R | R |
| summarized_jobs |  |  |  |  |  |  |  | W | R |
| excel_file_path · export_summary |  |  |  |  |  |  |  |  | W |
| pipeline_warnings · pipeline_errors |  | W | W | W | W | W |  | W | W · R |
| step_metrics |  | W | W | W |  | W | W | W | W · R |

Source files: unifiedstateschema_Plan.MD for fields and defaults, the numbered step files for rules and thresholds, UnifiedLangGraphWorkflow.MD for the graph.

## v3 additions

### MCP client and servers
```mermaid
flowchart LR
  O[run_pipeline] -->|opens lazily, closes in finally| P[McpPool]
  S3[Step 3 Scraper] --> A[McpAdapter]
  A -->|allowlisted tool call| P
  P -->|stdio| M1[adzuna server]
  P -->|stdio| M2[jsearch server]
  P -->|stdio| M3[usajobs server - own]
  P -->|stdio| M4[the_muse server - own]
  P -->|stdio| M5[ats_boards server - own]
  S3 -->|fallback when MCP fails| R[REST adapters]
  M1 & M2 & M3 & M4 & M5 --> API[(provider APIs)]
  R --> API
```

### Source selection (Step 2) and access plan
```mermaid
flowchart TD
  Reg[sources.yaml + sources.d + sources.local] --> G{gates in order}
  G -->|enabled / not excluded| G2{category, breadth, include}
  G2 --> G3{flag / country}
  G3 --> G4{credentials present? count key sets}
  G4 --> G5{company list if needed}
  G5 --> G6{usable access: mcp then rest}
  G6 -->|none| Skip[skipped: reason]
  G6 -->|some| Sel[selected: access plan, key pool size, trust]
  Sel --> Cap[max_active_sources: trust, then order]
```

### LangSmith
Root run `job_pipeline:<title>` → node runs (chain) → LLM runs and `mcp:`/`rest:` tool runs; inputs and outputs scrubbed before export; trace URL returned by `run_pipeline`.

### New or changed state fields
`source_access`, `mcp_servers_required` (written by Step 2, read by Step 3 and Step 7); `scrape_config.key_pool_sizes` and `scrape_config.source_trust` (Step 2 → Steps 5 and 7); `tracing` (entry / run_pipeline → Step 7).
