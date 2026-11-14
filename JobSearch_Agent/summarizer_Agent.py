"""
Summarizer step – Phase 6.

Generates a concise, human-readable summary for each ranked job using the
configured Groq or Gemini provider, or a deterministic fallback when disabled.

Returned keys:
    * ``summarized_jobs`` – list of jobs with an added ``summary`` field.
    * ``pipeline_warnings`` – optional warnings (none in the stub).
"""
import json
import logging
from typing import Dict, List

from .llm_client import LLMRateLimitError, generate_text, selected_provider

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Choose the LLM provider for summarisation (same logic as the normalizer).
# --------------------------------------------------------------------------- #
def _choose_summariser():
    """Choose the configured provider and return its prompt-call function."""
    provider, _ = selected_provider()
    if provider == "none":
        return provider, lambda prompt: json.dumps({"summary": "LLM provider disabled"})
    return provider, lambda _prompt: generate_text(
        _prompt,
        system_prompt="Return only valid JSON with a one-sentence summary field.",
        temperature=0,
    )


# --------------------------------------------------------------------------- #
# Provider-backed summary generation.
# --------------------------------------------------------------------------- #
async def _llm_summarise(job: Dict) -> str:
    """
    Produce a one‑sentence summary for *job* using the selected LLM.

    Parameters
    ----------
    job : dict
        Job record whose title, company, location, and description form the prompt.

    Provider credentials, selected model, and endpoint come from the project
    environment configuration.
    """
    provider, call = _choose_summariser()
    log.info("Summariser provider selected: %s", provider)
    if provider == "none":
        return f"{job.get('title', '')} at {job.get('company', '')}".strip()

    # Build a concise prompt containing only the data we want the model to use.
    prompt = (
        f"Summarise the following job posting in one short sentence.\n"
        f"Title: {job.get('title','')}\n"
        f"Company: {job.get('company','')}\n"
        f"Location: {job.get('location','')}\n"
        f"Description: {job.get('description','')[:200]}..."
    )
    raw = call(prompt)

    try:
        payload = json.loads(raw)
        return payload.get("summary", f"{job.get('title','')} at {job.get('company','')}")
    except Exception:
        log.warning("Summariser %s returned non‑JSON output.", provider)
        # Fallback to the deterministic fallback used before.
        return f"{job.get('title','')} at {job.get('company','')}"


def _fallback_summary(job: Dict) -> str:
    """Build a deterministic summary from the job's ``title`` and ``company``."""
    return f"{job.get('title', '')} at {job.get('company', '')}".strip()


# --------------------------------------------------------------------------- #
# Main entry point.
# --------------------------------------------------------------------------- #
async def run_summarizer(view: Dict) -> Dict:
    """
    Produce summaries for the ranked jobs.

    Parameters
    ----------
    view : dict
        Contains the ``ranked_jobs`` list to summarize.

    Returns
    -------
    dict
        * ``summarized_jobs`` – each job now has a ``summary`` field.
        * ``pipeline_warnings`` – empty list in the stub.
    """
    jobs: List[Dict] = view.get("ranked_jobs", [])
    summarized: List[Dict] = []
    warnings: List[str] = []
    rate_limited = False

    for job in jobs:
        if rate_limited:
            summary = _fallback_summary(job)
        else:
            try:
                summary = await _llm_summarise(job)
            except LLMRateLimitError:
                rate_limited = True
                warning = (
                    "summarizer_rate_limited: LLM provider returned HTTP 429; "
                    "using deterministic summaries for this and remaining jobs"
                )
                log.warning(warning)
                warnings.append(warning)
                summary = _fallback_summary(job)
        job_copy = job.copy()
        job_copy["summary"] = summary
        summarized.append(job_copy)

    return {
        "summarized_jobs": summarized,
        "pipeline_warnings": warnings,
    }