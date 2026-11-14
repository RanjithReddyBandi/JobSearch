"""LangGraph-compatible wrappers for the job-search pipeline steps."""

import inspect
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from langsmith import traceable

from . import (
    Export_Agent,
    JobClassification_Agent,
    JobScraper_Agent,
    JobSourceDiscovery_Agent,
    RoleQueryNormalizer_Agent,
    ranker_Agent,
    summarizer_Agent,
)

log = logging.getLogger(__name__)
State = dict[str, Any]
StepOutput = Mapping[str, Any]
StepRun = Callable[[Mapping[str, Any]], StepOutput | Awaitable[StepOutput]]


def make_node(
    step_name: str,
    extract: Callable[[State], Mapping[str, Any]],
    run: StepRun,
    merge: Callable[[State, StepOutput], Mapping[str, Any]],
    *,
    on_error: str = "raise",
) -> Callable[[State], Awaitable[State]]:
    """Create an async node that passes a narrow view to a sync or async step.

    By default, failures propagate to the caller. ``on_error="neutral"`` is
    available for callers that explicitly want an empty step result; errors are
    then recorded in ``pipeline_errors`` and ``pipeline_warnings``.

    Parameters
    ----------
    step_name : str
        Name used for tracing, logging, and step metrics.
    extract : callable
        Selects the step-specific input view from the full state.
    run : callable
        Executes the step with the extracted view; may be synchronous or async.
    merge : callable
        Combines the step output with the state fields the step owns.
    on_error : str
        Chooses whether failures are raised or converted to a neutral result.
    """

    @traceable(name=f"node:{step_name}", run_type="chain")
    async def traced_run(view: Mapping[str, Any]) -> StepOutput:
        """Execute ``run`` with the extracted step ``view`` and await if needed."""
        result = run(view)
        if inspect.isawaitable(result):
            return await result
        return result

    async def node(state: State) -> State:
        """Run this step using ``state`` and return its merged state update."""
        started = time.perf_counter()
        view = extract(state)
        failed = False
        failure_name = ""
        try:
            output = await traced_run(view)
        except Exception as exc:
            log.error("%s failed: %s", step_name, type(exc).__name__)
            if on_error == "raise":
                raise
            if on_error != "neutral":
                raise ValueError(f"Unsupported error policy: {on_error!r}") from exc
            failed = True
            failure_name = type(exc).__name__
            output = {
                "pipeline_warnings": [f"{step_name}_failed:{failure_name}"],
            }

        update = dict(merge(state, output))
        update["step_metrics"] = {
            **state.get("step_metrics", {}),
            step_name: {
                "seconds": round(time.perf_counter() - started, 3),
                **output.get("metrics", {}),
            },
        }
        if failed:
            update["pipeline_errors"] = [f"{step_name}_failed:{failure_name}"]
        return update

    return node


def extract_normalizer_state(state: State) -> Mapping[str, Any]:
    """Select raw role, description, and preferences from the pipeline ``state``."""
    return {
        "raw_role_title": state.get("raw_role_title", ""),
        "raw_description": state.get("raw_description", ""),
        "user_preferences": state.get("user_preferences", {}),
    }


def merge_normalizer_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map normalizer ``output`` to the pipeline fields; ``state`` is unused."""
    return {
        "normalized_role_title": output.get("normalized_role_title", ""),
        "expanded_synonyms": output.get("expanded_synonyms", []),
        "search_queries": output.get("search_queries", []),
        "flags": output.get("flags", {}),
        "target_category": output.get("target_category", "other"),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


normalizer_node = make_node(
    "1_normalizer",
    extract_normalizer_state,
    RoleQueryNormalizer_Agent.run_normalizer,
    merge_normalizer_state,
)


def extract_source_discovery_state(state: State) -> Mapping[str, Any]:
    """Select normalized role and preference fields from the pipeline ``state``."""
    return {
        "normalized_role_title": state.get("normalized_role_title", ""),
        "expanded_synonyms": state.get("expanded_synonyms", []),
        "flags": state.get("flags", {}),
        "target_category": state.get("target_category", "other"),
        "user_preferences": state.get("user_preferences", {}),
    }


def merge_source_discovery_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map discovery ``output`` to pipeline fields; ``state`` is unused."""
    return {
        "active_job_sources": output.get("active_job_sources", []),
        "source_reasoning": output.get("source_reasoning", {}),
        "source_access": output.get("source_access", {}),
        "mcp_servers_required": output.get("mcp_servers_required", []),
        "preferred_query_mode": output.get("preferred_query_mode", "keyword"),
        "scrape_config": output.get("scrape_config", {}),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


source_discovery_node = make_node(
    "2_source_discovery",
    extract_source_discovery_state,
    JobSourceDiscovery_Agent.run_source_discovery,
    merge_source_discovery_state,
)


def extract_scraper_state(state: State) -> Mapping[str, Any]:
    """Build the scraper input view from the pipeline ``state`` and date window."""
    scrape_config = dict(state.get("scrape_config", {}))
    scrape_config["date_window"] = state.get(
        "effective_date_window",
        scrape_config.get("date_window", 14),
    )
    return {
        "active_job_sources": state.get("active_job_sources", []),
        "source_access": state.get("source_access", {}),
        "mcp_servers_required": state.get("mcp_servers_required", []),
        "search_queries": state.get("search_queries", []),
        "flags": state.get("flags", {}),
        "user_preferences": state.get("user_preferences", {}),
        "scrape_config": scrape_config,
        "effective_date_window": scrape_config["date_window"],
    }


def merge_scraper_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map scraper ``output`` to job and status fields; ``state`` is unused."""
    return {
        "scraped_jobs": output.get("scraped_jobs", []),
        "scrape_summary": output.get("scrape_summary", {}),
        "scrape_errors": output.get("scrape_errors", []),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


scraper_node = make_node(
    "3_scraper",
    extract_scraper_state,
    JobScraper_Agent.run_scraper,
    merge_scraper_state,
)


def extract_classifier_state(state: State) -> Mapping[str, Any]:
    """Select scraped jobs and normalizer flags from the pipeline ``state``."""
    return {
        "scraped_jobs": state.get("scraped_jobs", []),
        "flags": state.get("flags", {}),
    }


def merge_classifier_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map classifier ``output`` to result fields; ``state`` is unused."""
    return {
        "classified_jobs": output.get("classified_jobs", []),
        "classification_summary": output.get("classification_summary", {}),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


classifier_node = make_node(
    "4_classifier",
    extract_classifier_state,
    JobClassification_Agent.run_classifier,
    merge_classifier_state,
)


def extract_ranker_state(state: State) -> Mapping[str, Any]:
    """Select classified jobs and ranking inputs from the pipeline ``state``."""
    return {
        "classified_jobs": state.get("classified_jobs", []),
        "search_queries": state.get("search_queries", []),
        "target_category": state.get("target_category", "other"),
        "flags": state.get("flags", {}),
        "user_preferences": state.get("user_preferences", {}),
        "effective_date_window": state.get("effective_date_window", 14),
        "scrape_config": state.get("scrape_config", {}),
    }


def merge_ranker_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map ranker ``output`` to result fields; ``state`` is unused."""
    return {
        "ranked_jobs": output.get("ranked_jobs", []),
        "ranking_scores": output.get("ranking_scores", {}),
        "ranking_explanation": output.get("ranking_explanation", {}),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


ranker_node = make_node(
    "5_ranker",
    extract_ranker_state,
    ranker_Agent.run_ranker,
    merge_ranker_state,
)


def extract_summarizer_state(state: State) -> Mapping[str, Any]:
    """Select ranked jobs from ``state``, limiting them by ``summary_top_n``."""
    ranked_jobs = state.get("ranked_jobs", [])
    top_n = state.get("summary_top_n")
    return {"ranked_jobs": ranked_jobs[:top_n] if top_n else ranked_jobs}


def merge_summarizer_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map summarizer ``output`` to result fields; ``state`` is unused."""
    return {
        "summarized_jobs": output.get("summarized_jobs", []),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


summarizer_node = make_node(
    "6_summarizer",
    extract_summarizer_state,
    summarizer_Agent.run_summarizer,
    merge_summarizer_state,
)


def extract_exporter_state(state: State) -> Mapping[str, Any]:
    """Select summarized jobs and run metadata from the pipeline ``state``."""
    return {
        "summarized_jobs": state.get("summarized_jobs", []),
        "active_job_sources": state.get("active_job_sources", []),
        "source_access": state.get("source_access", {}),
        "mcp_servers_required": state.get("mcp_servers_required", []),
        "scrape_summary": state.get("scrape_summary", {}),
        "ranking_summary": state.get("ranking_summary", {}),
        "user_preferences": state.get("user_preferences", {}),
        "run_id": state.get("run_id"),
        "started_at": state.get("started_at"),
    }


def merge_exporter_state(state: State, output: StepOutput) -> Mapping[str, Any]:
    """Map exporter ``output`` to result fields; ``state`` is unused."""
    return {
        "excel_file_path": output.get("excel_file_path", ""),
        "json_file_path": output.get("json_file_path", ""),
        "export_summary": output.get("export_summary", {}),
        "pipeline_warnings": output.get("pipeline_warnings", []),
    }


exporter_node = make_node(
    "7_exporter",
    extract_exporter_state,
    Export_Agent.run_exporter,
    merge_exporter_state,
)
