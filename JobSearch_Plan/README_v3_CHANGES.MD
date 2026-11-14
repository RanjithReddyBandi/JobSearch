# Job Pipeline Specs — v3.1 (MCP + LangSmith + flexible sources + eight named providers)

## What you asked for → where it is
| Request | Where |
|---|---|
| Use MCP servers and MCP clients | `8.MCP_Integration_Prompting.MD` (architecture, `McpPool`, security), `3.JobScraper_Prompting.MD` (`McpAdapter` = the MCP client), `UnifiedLangGraphWorkflow.MD` (pool lifecycle) |
| Check whether providers have MCP servers | `8.MCP_Integration_Prompting.MD` §2 (survey dated 2026-10-18) |
| If not, a prompt to create one | `9.MCP_Server_Build_Prompts.MD` (Common Prompt + The Muse, USAJOBS, Greenhouse/Lever, optional Adzuna/JSearch, any new provider, vetting prompt) |
| LangSmith | `10.LangSmith_Observability_Prompting.MD`, plus hooks in the orchestrator, wrappers and graph |
| More API keys / wider search criteria in source discovery | `2.JobSourceDiscovery_Prompting.MD` (registry, credential pools `_2/_3`, drop-in providers, `sources_include/exclude`, `search_breadth`), `data/sources.yaml`, `.env.example` |

## Survey result in one table (2026-10-18; re-verify before adopting)
| Provider | First-party MCP server | Existing third-party | Decision |
|---|---|---|---|
| Adzuna | none found | several community servers, one hosted gateway | use a pinned, vetted community server, or build (P-ADZUNA) |
| JSearch (RapidAPI) | none found | auto-generated community server on PyPI | pinned+vetted, or build (P-JSEARCH) |
| USAJOBS | none found | third-party hosted gateway only | **build** (P-USAJOBS) |
| The Muse | none found | only paid Apify wrappers / multi-source servers | **build** (P-MUSE) |
| Greenhouse boards | none found | servers target the customer (Harvest) API, not public boards | **build** (P-ATS-BOARDS) |
| Lever boards | none found | small fragmented projects | **build** (P-ATS-BOARDS) |

## File index
**New:** `8.MCP_Integration_Prompting.MD`, `9.MCP_Server_Build_Prompts.MD`, `10.LangSmith_Observability_Prompting.MD`, `data/sources.yaml`, `data/mcp_servers.yaml`, `data/company_boards.yaml`, `data/sources.d/EXAMPLE_new_provider.yaml.disabled`, `.env.example`, `.gitignore`.
**Rewritten for v3:** `0.Orchestrator_Prompting.MD`, `2.JobSourceDiscovery_Prompting.MD`, `3.JobScraper_Prompting.MD`, `unifiedstateschema_Plan.MD`, `WrapperFunctions_UnifiedState_AgentState_.MD`, `UnifiedLangGraphWorkflow.MD`, `Unified_LangGraph_Workflow.MD`, `UnifiedLangGraph_Workflow_Plan.MD`.
**Patched:** `5.JobRelevanceRanking_Prompting.MD` (source points from registry trust), `7.ExcelExport_Prompting.MD` (Run Info: access, fallbacks, key-pool sizes, trace), `WrapperFunctions_Plan.MD`, `Job Pipeline Diagrams.md` (v3 diagrams appended).
**Unchanged:** `1.RoleQueryNormalizer_Prompting.MD`, `4.JobClassification_Prompting.MD`, `6.JobSummarization_Prompting.MD`.

## Behaviour that did not change
Step order (6 = Summarizer, 7 = Exporter), weights 25/25/15/15/10/5/5, `job_id` rule, one bounded retry loop, LLM only in Steps 1/4/6 fallbacks, exporter always writes a workbook. With the shipped registry and no MCP servers configured, the pipeline behaves like v2 (REST only).

## Decisions you still need to make
1. Adzuna and JSearch: community server (pin + vet) or build your own?
2. Which extra providers to enable first (candidates are listed in Step 2 §C, all unverified).
3. LangSmith: sampling rate in production, and whether job titles/locations may be stored in a hosted project.
4. Fill `review.reviewed_on` in `sources.yaml` after reading each provider's terms.

## Caveats
- Provider endpoints, parameters, limits and terms are listed "as known at writing time"; every build prompt tells the coding agent to verify them against current docs.
- The MCP client library (`langchain-mcp-adapters`), `langgraph` and `langsmith` change between releases; the specs depend only on stable operations and tell the implementer to check installed-version docs.
- Third-party MCP servers run with your keys: pin, vet, and keep the REST fallback.


---

# v3.1 update — scraper enhanced with eight providers

New document: **`11.Provider_Adapters_Catalog.MD`** (per-provider endpoint, auth, request/response mapping, quirks, budgets, compliance, MCP status, tests). New YAML drop-ins in `data/sources.d/`: `serpapi_google_jobs`, `techmap_api`, `careeronestop_api`, `ashby_board`, `arbeitsagentur_api`, `careerjet_api`. Adzuna and Lever (already in v3) were enhanced in `data/sources.yaml`. Also new: `data/synonym_map_de.yaml`, `ashby` list in `company_boards.yaml`, new keys in `.env.example`.

| Provider | Access | Key needed | Cost | MCP status (searched 2026-10-21) | Open points |
|---|---|---|---|---|---|
| Adzuna | MCP+REST | yes (pool) | free tier | community servers | multi-country, `what_phrase` (verify) |
| SerpApi (Google Jobs) | MCP+REST | yes | **paid per search** (budget 8) | **official server exists** | terms review; verify MCP output mode |
| Techmap | REST | RapidAPI key | **paid per job** (budget 5) | none found | verify params and the URL field |
| CareerOneStop | REST | user id + token | free | none found | US only, 250-char snippets |
| Ashby | MCP+REST | no | free | `mcp-ashby` or own | needs a company list |
| Lever | MCP+REST | no | free | own `ats_boards` | EU host: verify |
| Arbeitsamt | REST | no (public client key) | free | none dedicated | German queries, detail calls, verify response fields |
| Careerjet | REST | yes + real IP/UA | free | community servers ignore required fields | **publisher-program terms** |

Shared mechanics added to Step 3: per-source request budgets (`max_requests_per_run`, `max_queries_per_run`), lazy detail enrichment (`detail_cap`), response transforms (`relative_date`, `epoch_ms`, ...), `query_locale` for German, `description_truncated`. Step 2 gains per-board company lists, `wide_only`, `review.status` (`REQUIRE_REVIEW_APPROVAL`), and `scrape_config.source_limits`. Step 7 Run Info gains paid requests, exhausted budgets, review status and citation rows.

## Things to decide or check before enabling
1. **Careerjet** — its API is a publisher program (site-bound key, revenue share, live visitor IP/user agent). Confirm your use is allowed; never spoof the IP or user agent.
2. **SerpApi** — returns Google Jobs results that aggregate third-party sites; confirm this fits your "official API or explicit permission" rule. Each page is a billed search.
3. **Arbeitsamt** — documented by a community project; the search response format and v4 vs v6 path must be confirmed from a recorded fixture; no terms were found on the page read.
4. **Techmap** — confirm the keyword/date/pagination parameters and which field holds the posting URL.
5. German aliases for Step 4 (`data/category_aliases.yaml`) if you use Arbeitsamt.
6. Set `review.status` to `approved` per source after you have read its terms.
