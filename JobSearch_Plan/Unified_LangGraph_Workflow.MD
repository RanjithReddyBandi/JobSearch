# Unified LangGraph Workflow — Master Specification (v3)

> One-page-per-topic master spec. Details live in the step files; shared types and defaults in `unifiedstateschema_Plan.MD`; wrappers in `WrapperFunctions_UnifiedState_AgentState_.MD`; graph code in `UnifiedLangGraphWorkflow.MD`. v3 adds Steps 8–10 as cross-cutting specs: MCP integration, MCP server build prompts, LangSmith observability.

## 1. Pipeline at a glance
```
run_pipeline (init tracing, open MCP pool)
Entry → 1 Normalizer → 2 Source Discovery → 3 Scraper ⇄ (widen date window) → 4 Classifier
      → 5 Ranker → 6 Summarizer (top N) → 7 Exporter → Excel (Jobs + Run Info)
run_pipeline (close MCP pool, flush traces)
```
Order is fixed: **Step 6 = Summarizer, Step 7 = Exporter**. The only loop is the scrape-retry edge (a graph with one bounded loop, not a pure DAG).

## 2. Step responsibilities
| Step | Does | Type |
|---|---|---|
| Entry | validate input and preferences, init run metadata, load run history | Python |
| 1 Normalizer | clean title; seniority + domain; safe synonyms; ≤ 8 queries; `target_category` once | Python (+ capped LLM fallback) |
| 2 Source Discovery | **registry-driven** selection (YAML + drop-ins + local), reason for every source, **access plan (mcp→rest)**, credential-pool counts, trust, `scrape_config` | Python, no network |
| 3 Scraper | **MCP client (McpAdapter) / RestAdapter / GenericRestAdapter**, fallback down the access plan, key rotation, retries, normalize, `job_id`, 3-pass dedupe, date window, `candidate_cap` | async Python, no LLM |
| 4 Classifier | alias-first, job-derived signals only, title seniority, capped LLM fallback | Python (+ LLM fallback) |
| 5 Ranker | 7-component 0–100 score incl. title similarity; **source points from registry `trust`**; neutral for unknowns | Python |
| 6 Summarizer | top-N, chunked, validated, grounded, cached, optional | LLM |
| 7 Exporter | merge by `job_id`, sanitize, Jobs + Run Info (**access, fallbacks, key-pool sizes, trace**), always writes a file | Python |
| 8 MCP Integration | servers, client pool, provider survey, security | infrastructure |
| 9 MCP Server Build Prompts | prompts to create missing servers, vetting prompt | prompts |
| 10 LangSmith | tracing, redaction, datasets, evaluations, alerts | infrastructure |

## 3. Key decisions
v2 decisions (kept):
1. `job_id` excludes the URL, so one job on two sources collapses to one record.
2. `max_results` is applied **after ranking**; scraper keeps up to `candidate_cap` (300).
3. Retry widens the date window only when widening can help (a source answered with zero results).
4. Job classification never uses the user's flags.
5. Ranker weights 25/25/15/15/10/5/5 = 100; unknowns get neutral points.
6. Summaries only for top N, grounded, cached.
7. Greenhouse/Lever need a curated company list; skipped (with reason) without it.
8. Real prompts for exactly three places: Step 1 fallback, Step 4 fallback, Step 6.

v3 decisions (new):
9. **MCP is used as a deterministic client layer.** The scraper calls allowlisted tool names with computed arguments; no LLM chooses tools.
10. **REST is always the fallback** (`access: [mcp, rest]`); a broken server never blocks a run, and a recovered fallback counts as a successful source (so it does not trigger "all sources failed").
11. **No first-party MCP servers were found for these providers (checked 2026-10-18).** Use community servers only when pinned and vetted; build your own for The Muse, USAJOBS and the public Greenhouse/Lever boards (see Steps 8–9).
12. **The source list is data.** Adding a provider, an extra API key (credential pool `_2`, `_3`, …) or a user filter (`sources_include/exclude`, `search_breadth`) needs no code change.
13. **State holds no objects or secrets.** The MCP pool and credentials live in context variables owned by `run_pipeline`; state stays serializable.
14. **Tracing is a pure side effect**: on or off, outputs are identical; secrets and long job text are scrubbed before export.

## 4. Reliability and failure handling
| Situation | Behavior |
|---|---|
| Some sources fail | log in `scrape_errors`, continue |
| MCP server won't start / hangs / bad schema | fall back to REST if planned; record `fallbacks_used`; else source fails |
| Rate limit on a key | rotate to next credential set; all exhausted → back off → source fails for this run |
| All sources fail | warning, empty candidate set, **no widening**, empty export |
| Zero jobs, ≥ 1 source OK | widen 14 → 30 → 60 days (max 2), then warn and continue |
| No API keys / no active sources | warning, empty export |
| LLM unavailable | Step 1/4 → `other`/default; Step 6 → fallback or blank; run completes |
| LangSmith unavailable | warning only; identical results |
| Exporter | always writes a workbook, even for zero jobs |
Every step is a **no-op on empty input**.

## 5. Deterministic vs LLM
Deterministic: Entry, Steps 2, 3 (including all MCP calls), 5, 7, and the deterministic parts of Steps 1 and 4.
LLM: Step 1 fallback (≤ 3), Step 4 fallback (≤ 30 jobs), Step 6 (top N). Temperature 0, schema-validated, cached, job text and MCP output treated as untrusted data.

## 6. Cross-cutting requirements
| Area | Requirement |
|---|---|
| Config & secrets | `.env` for keys incl. extra key sets (`NAME_2`…); never committed or logged; MCP children get only their `env_from` |
| State | `UnifiedState` TypedDict, `operator.add` reducers; nodes return partial updates; no objects/secrets |
| Validation | Pydantic: `UserPreferences`, `Job`, `ClassifiedJob`, `SummarizedJob`, `SourceSpec`, `McpServerSpec` |
| Data files | versioned YAML: aliases, synonyms, seniority, gazetteer, **sources.yaml + sources.d + sources.local**, **mcp_servers.yaml**, company boards, related categories, skills |
| Testing | unit tests per step; golden set (~50 titles); recorded API fixtures; **in-process fake MCP servers**; no live network/MCP/LangSmith in CI; weights-sum-to-100 test; secret-leak scan |
| Observability | structured logs with `run_id`; `step_metrics`; **LangSmith traces, datasets, evaluators, alerts (Step 10)** |
| Run history | persist `job_id`s → `new_since_last_run`; summary cache |
| Compliance | per-source `review` record (terms URL, date) in the registry; official APIs only; respect robots/ToS |
| Security | prompt-injection defence in LLM steps **and for MCP tool results**; MCP allowlist, pinning, vetting, frozen tool list; Excel formula-injection guard; sanitized file names |
| UX | CLI first (`--list-sources`, `--check-mcp`); final message states counts, access method, fallbacks, widening, warnings, trace |

## 7. Build order
1. `models.py`, `state.py`, `config.py`, entry node, CLI skeleton
2. Shared `text_utils` + YAML data (aliases, synonyms, seniority) — core of Steps 1, 4, 5
3. Step 1 + tests
4. **`registry.py` + Step 2 + `--list-sources`** (pure, testable early)
5. Step 3 with **REST adapter for one real source** + `job_id`, dedupe, date window, caching
6. Step 4 deterministic + golden set, then LLM fallback
7. Step 5 + golden ranking test
8. Step 7 (fixtures; empty-result path)
9. Step 6 summarizer + cache
10. **`mcp_client.py` (McpPool) + `McpAdapter` against an in-process fake server; then one real community server (pinned, vetted)**
11. **Build own servers from Step 9 prompts** (The Muse, USAJOBS, ATS boards); remaining adapters; credential pools + rotation
12. **LangSmith (`observability.py`), redaction, datasets and evaluators, alerts**
13. Retry edge, run history, README and sample run

## 8. Priorities
- **P0 (before coding):** adopt canonical files; fix `job_id`, taxonomy, ladder; title similarity in ranker; the three alias/synonym/seniority YAMLs; **registry schema and `.env.example`**.
- **P1 (during build):** adapters with retries; board company list; Pydantic models; reducers; Excel safeguards; LLM caching; **McpPool lifecycle, allowlist, env allowlist; redaction hooks**.
- **P2 (hardening):** golden datasets in LangSmith, run history, cost tracking, **vetting of third-party MCP servers, alerts on repeated fallbacks**, README and sample run.

## 9. One-line summary
Input → Normalizer → Source Discovery (registry, access plan) → Scraper (MCP client with REST fallback, key rotation, retry) → Classifier → Ranker → Summarizer (top N) → Exporter → Excel with Jobs and Run Info; stable cross-source `job_id`, canonical categories, relevance-aware deterministic ranking, grounded summaries, extensible sources and keys, fully traced in LangSmith, failure-aware and injection-safe.
