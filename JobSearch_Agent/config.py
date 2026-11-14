# config.py
# Single source of truth for all tunable defaults and environment-variable overrides.
# Every value here can be changed at runtime via an environment variable of the same name
# (uppercased). The orchestrator and all steps read from DEFAULTS, never hard-code values.

import logging
import os
from typing import Any, Dict

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
# Structured, console-friendly logging. Callers (CLI, tests) may reconfigure.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("job_pipeline")


def _env_bool(name: str, default: bool) -> bool:
    """Read a boolean env var.

    ``name`` selects the environment variable and ``default`` is used when it
    is unset.

    Accepts 1/true/yes/on (True) and 0/false/no/off (False).
    Returns the default when the variable is unset.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """Read an integer env var, falling back to default on parse failure.

    ``name`` selects the environment variable and ``default`` is used when it
    is unset or cannot be parsed.

    Logs a warning when the value cannot be parsed so misconfigurations are visible.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        log.warning("env %s=%r is not an int; using default %s", name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    """Read a float env var, falling back to default on parse failure.

    ``name`` selects the environment variable and ``default`` is used when it
    is unset or cannot be parsed.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw.strip())
    except (TypeError, ValueError):
        log.warning("env %s=%r is not a float; using default %s", name, raw, default)
        return default


def _env_list(name: str, default: list) -> list:
    """Read a comma-separated env var into a list of stripped, non-empty strings.

    ``name`` selects the environment variable; ``default`` is copied if unset.
    """
    raw = os.environ.get(name)
    if raw is None:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
# These values match the canonical spec in unifiedstateschema_Plan.MD section 2.
# They are intentionally flat and serialisable (no callables, no secrets).
DEFAULTS: Dict[str, Any] = {
    # --- Search behaviour ---
    "date_window": 14,                       # initial look-back window in days
    "max_results": 100,                      # rows exported AFTER ranking
    "candidate_cap": 300,                    # max jobs kept by the scraper before ranking
    "summary_top_n": 25,                     # jobs sent to the LLM summarizer
    "max_retries": 2,                        # scrape widening retries
    "widen_steps": [30, 60],                 # date windows tried on zero results
    "max_search_queries": 8,
    "max_synonyms": 6,
    "classifier_llm_cap": 30,                # max LLM-classified jobs per run
    "classifier_llm_batch": 15,              # jobs per LLM call inside the classifier
    "summarizer_chunk": 10,                  # jobs per LLM call inside the summarizer
    "description_max_chars_store": 20000,    # max description length kept in state
    "description_max_chars_llm": 3500,       # max description length sent to an LLM
    "excel_cell_max_chars": 32000,           # Excel cell limit (openpyxl truncates beyond)
    "llm_model": os.environ.get("LLM_MODEL", ""),   # never hard-code a model in step files
    "llm_temperature": 0.0,

    # --- Sources / MCP ---
    "max_active_sources": 8,                 # cap on sources used per run (Step 2)
    "per_source_page_cap": 3,                # max pages fetched per source
    "mcp_connect_s": 15,                     # connect/handshake timeout per MCP server
    "mcp_call_s": 30,                        # per tool call timeout
    "mcp_max_response_bytes": 2_000_000,     # reject oversized MCP responses
    "allow_unvetted_mcp": _env_bool("ALLOW_UNVETTED_MCP", False),
    "allow_remote_mcp": _env_bool("ALLOW_REMOTE_MCP", False),
    "enable_paid_job_sources": _env_bool("ENABLE_PAID_JOB_SOURCES", False),
    "max_parallel_sources": 4,               # concurrent REST/MCP calls inside the scraper
    "http_cache_ttl_hours": 6,
    "supported_rest_adapters": ["careeronestop", "serpapi_google_jobs"],

    # --- Observability ---
    "tracing_enabled": _env_bool("LANGSMITH_TRACING", False),
    "trace_sample_rate": _env_float("TRACE_SAMPLE_RATE", 1.0),
    "trace_description_max_chars": 500,
}


def get_defaults() -> Dict[str, Any]:
    """Return a fresh copy of the DEFAULTS dict.

    This function takes no parameters. The returned dict is a snapshot; callers
    must not mutate it. If they need to
    override values (tests, CLI flags), they should copy and update.
    """
    return dict(DEFAULTS)


def get_langsmith_env() -> Dict[str, str]:
    """Return LangSmith-related environment variables as a dict.

    This function takes no parameters. It is used by observability.py to build
    the LangSmith client without hard-coding
    env var names in multiple places. Values are raw strings; callers decide
    whether to use them.
    """
    return {
        "api_key": os.environ.get("LANGSMITH_API_KEY", ""),
        "project": os.environ.get("LANGSMITH_PROJECT", ""),
        "endpoint": os.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"),
        "workspace_id": os.environ.get("LANGSMITH_WORKSPACE_ID", ""),
    }


def get_secret(name: str, default: str = "") -> str:
    """Read a single secret from the environment.

    Parameters
    ----------
    name : str
        Environment variable name (e.g. "ADZUNA_APP_KEY").
    default : str
        Value returned when the variable named by ``name`` is unset or empty.

    Returns
    -------
    str
        The secret value, or default.
    """
    return os.environ.get(name, default) or default
