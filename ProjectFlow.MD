# Job Search Project Flow

## Flowchart

![Job Search Project Flow](./ProjectFlow.svg)

The diagram above shows the end-to-end project flow. The pipeline starts with
the role title, description, and user preferences, then processes jobs through
seven steps and exports the results as Excel and JSON.

## Step responsibilities

| Step | Module | Main input | Main output |
|---|---|---|---|
| 1. Normalize | `RoleQueryNormalizer_Agent.py` | Raw role title, description, user preferences | Normalized title, synonyms, search queries, role flags, target category |
| 2. Discover sources | `JobSourceDiscovery_Agent.py` | User preferences, target category | Eligible source IDs, access plans, source reasoning, scrape configuration |
| 3. Scrape | `JobScraper_Agent.py` | Selected sources, queries, access plans, date window | Normalized job records, scrape summary, source failures |
| 4. Classify | `JobClassification_Agent.py` | Scraped jobs, role domain flag | Categorized jobs and category counts |
| 5. Rank | `ranker_Agent.py` | Classified jobs, queries, role and preference context | Descending-ranked jobs and per-job scores |
| 6. Summarize | `summarizer_Agent.py` | Ranked jobs selected for summarization | Jobs with summary text and any provider warnings |
| 7. Export | `Export_Agent.py` | Summarized jobs and run metadata | Excel and JSON file paths plus export summary |

`wrappers.py` defines each node's state extraction and merge behavior. The
demo's `run_node` helper accumulates warning and error lists as it advances
through the pipeline.

## Current integration notes

- The scraper currently implements the CareerOneStop JobSearch and SerpApi
  Google Jobs REST adapters. SerpApi is a paid source and must be opted into
  with `ENABLE_PAID_JOB_SOURCES=true`.
- Source discovery may describe MCP access, but the current scraper requires
  REST access for a source; MCP scraping is not wired into this execution path.
- LLM-backed summarization and the normalizer's fallback use the configured
  Groq or Gemini provider. Summaries fall back to job title and company if no
  provider is enabled.
- The default node error policy raises step-level exceptions. The scraper
  separately records source-level failures and continues processing other
  sources.

## Run the demo

From the project root:

```powershell
python -m JobSearch_Agent.run_pipeline_demo
```

The exporter creates both files under `output/<timestamp>/`.
