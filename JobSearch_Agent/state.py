# state.py
"""Unified state definition and runtime context variables.

The orchestrator and each LangGraph node operate on a single ``UnifiedState``
dictionary.  All fields are serialisable and deliberately avoid secrets or
runtime objects such as network clients.

Reducer fields (lists that accumulate across nodes) are annotated with
``operator.add`` – the wrapper utilities treat these specially and only
append new items.
"""

import contextvars
import operator
from typing import Annotated, Any, Dict, List, TypedDict

# ---------------------------------------------------------------------------
# UnifiedState TypedDict – mirrors the schema in unifiedstateschema_Plan.MD
# ---------------------------------------------------------------------------
class UnifiedState(TypedDict, total=False):
    # Core inputs / metadata ---------------------------------------------------
    run_id: str
    started_at: str
    raw_role_title: str
    raw_description: str
    user_preferences: Dict[str, Any]
    effective_date_window: int
    retry_count: int
    summary_top_n: int
    seen_job_ids: List[str]
    tracing: Dict[str, Any]

    # Normalizer outputs ------------------------------------------------------
    normalized_role_title: str
    expanded_synonyms: List[str]
    search_queries: List[str]
    flags: Dict[str, Any]
    target_category: str

    # Source discovery --------------------------------------------------------
    active_job_sources: List[str]
    source_reasoning: Dict[str, Any]
    source_access: Dict[str, Any]
    mcp_servers_required: List[str]
    preferred_query_mode: str
    scrape_config: Dict[str, Any]

    # Scraper ---------------------------------------------------------------
    scraped_jobs: List[Dict[str, Any]]
    scrape_summary: Dict[str, Any]
    scrape_errors: Annotated[List[str], operator.add]

    # Classifier ------------------------------------------------------------
    classified_jobs: List[Dict[str, Any]]
    classification_summary: Dict[str, Any]

    # Ranker ---------------------------------------------------------------
    ranked_jobs: List[Dict[str, Any]]
    ranking_scores: Dict[str, float]
    ranking_explanation: Dict[str, Any]
    ranking_breakdown: Dict[str, Any]
    source_trust: Dict[str, str]

    # Summarizer -----------------------------------------------------------
    summarized_jobs: List[Dict[str, Any]]

    # Exporter --------------------------------------------------------------
    excel_file_path: str
    json_file_path: str
    export_summary: Dict[str, Any]

    # Global reducer fields ---------------------------------------------------
    pipeline_warnings: Annotated[List[str], operator.add]
    pipeline_errors: Annotated[List[str], operator.add]
    step_metrics: Dict[str, Any]

# ---------------------------------------------------------------------------
# Context variables – hold runtime objects that must NOT be stored in state.
# ---------------------------------------------------------------------------
MCP_POOL: contextvars.ContextVar = contextvars.ContextVar("mcp_pool", default=None)
CREDENTIALS: contextvars.ContextVar = contextvars.ContextVar("credentials", default=None)
