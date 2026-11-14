"""
Scraper step – Phase 3.

The scraper contacts either an MCP server or a REST endpoint for each selected
source, applies per‑source limits, handles pagination, de‑duplicates jobs,
filters by the effective date window, and respects the candidate cap.

CareerOneStop and SerpApi are queried through their REST APIs. Other registered
REST adapters remain unavailable until implemented and are excluded during
source discovery.

The signature and returned keys match the contract expected by the
orchestrator and wrapper utilities.
"""

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from urllib.parse import quote

import requests

from .JobSourceDiscovery_Agent import _load_registry
from .config import DEFAULTS

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# CareerOneStop REST adapter.
# --------------------------------------------------------------------------- #
def _careerone_stop_jobs(view: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Fetch CareerOneStop jobs using query, location, and limits from ``view``."""
    source = next(
        (item for item in _load_registry() if item.get("id") == "careeronestop_api"),
        None,
    )
    if source is None:
        raise RuntimeError("CareerOneStop source is missing from the source registry")

    rest_config = source.get("rest") or {}
    user_id = os.getenv("CAREERONESTOP_USER_ID", "").strip()
    api_token = os.getenv("CAREERONESTOP_API_TOKEN", "").strip()
    missing = [
        name for name, value in (
            ("CAREERONESTOP_USER_ID", user_id),
            ("CAREERONESTOP_API_TOKEN", api_token),
        ) if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required credentials: {', '.join(missing)}")

    preferences = view.get("user_preferences", {})
    location = str(preferences.get("location") or "US").strip()
    queries = view.get("search_queries") or [view.get("normalized_role_title", "")]
    queries = list(dict.fromkeys(str(query).strip() for query in queries if str(query).strip()))
    if not queries:
        raise ValueError("CareerOneStop search requires a non-empty job query")

    defaults = rest_config.get("defaults", {})
    page_size = min(int(defaults.get("page_size", 100)), 250)
    max_start = min(int(defaults.get("max_start_record", 500)), 500)
    page_cap = max(1, int(view.get("scrape_config", {}).get("per_source_page_cap", 3)))
    query_cap = max(1, int(DEFAULTS["max_search_queries"]))
    date_window = max(1, int(view.get("effective_date_window", DEFAULTS["date_window"])))
    radius = int(defaults.get("radius", 25))
    static_params = rest_config.get("query_static", {})
    base_url = str(rest_config.get("base_url", "")).rstrip("/")
    if not base_url:
        raise RuntimeError("CareerOneStop REST base URL is not configured")

    jobs: List[Dict[str, Any]] = []
    last_request_at = 0.0
    for query in queries[:query_cap]:
        for page in range(page_cap):
            start = page * page_size
            if start > max_start:
                break

            path = "/".join(quote(str(part), safe="") for part in (
                user_id, query, location, radius, "acquisitiondate", "DESC",
                start, page_size, date_window,
            ))
            elapsed = time.monotonic() - last_request_at
            if last_request_at and elapsed < 0.5:
                time.sleep(0.5 - elapsed)
            try:
                response = requests.get(
                    f"{base_url}/{path}",
                    headers={
                        "Authorization": f"Bearer {api_token}",
                        "Accept": "application/json",
                    },
                    params=static_params,
                    timeout=30,
                )
                last_request_at = time.monotonic()
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                payload = response.json()
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                suffix = f" (HTTP {status})" if status is not None else ""
                raise RuntimeError(f"CareerOneStop request failed{suffix}") from None
            except ValueError as exc:
                raise RuntimeError("CareerOneStop returned invalid JSON") from exc

            if not isinstance(payload, dict):
                raise RuntimeError("CareerOneStop returned an unexpected response shape")
            page_jobs = payload.get("Jobs", [])
            if not isinstance(page_jobs, list):
                raise RuntimeError("CareerOneStop response field 'Jobs' is not a list")
            for item in page_jobs:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("JobTitle") or "").strip()
                company = str(item.get("Company") or "").strip()
                if not title or not company:
                    continue
                external_id = item.get("JvId")
                job_id = str(external_id) if external_id else (
                    f"careeronestop:{title}:{company}:{item.get('URL', '')}"
                )
                jobs.append({
                    "job_id": job_id,
                    "title": title,
                    "company": company,
                    "location": str(item.get("Location") or ""),
                    "posted_date": item.get("AcquisitionDate"),
                    "description": str(item.get("DescriptionSnippet") or "")[:250],
                    "url": str(item.get("URL") or ""),
                    "source": "careeronestop_api",
                    "description_truncated": True,
                })

            if len(page_jobs) < page_size:
                break

    return jobs


def _relative_posted_date(value: Any) -> str | None:
    """Convert the relative or ISO date in ``value`` to a UTC ISO date string."""
    if not value:
        return None
    text = str(value).strip().lower()
    now = datetime.now(timezone.utc)
    if text in {"just posted", "today", "yesterday"}:
        delta = timedelta(days=1) if text == "yesterday" else timedelta()
        return (now - delta).date().isoformat()
    for unit, day_count in (("hour", 0), ("day", 1), ("week", 7), ("month", 30)):
        if unit in text:
            digits = "".join(character for character in text if character.isdigit())
            count = int(digits) if digits else 1
            return (now - timedelta(days=count * day_count)).date().isoformat()
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date().isoformat()


def _serpapi_jobs(view: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Fetch SerpApi jobs using queries and preferences provided in ``view``."""
    source = next(
        (item for item in _load_registry() if item.get("id") == "serpapi_google_jobs"),
        None,
    )
    if source is None:
        raise RuntimeError("SerpApi source is missing from the source registry")
    api_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing required credentials: SERPAPI_API_KEY")

    preferences = view.get("user_preferences", {})
    rest_config = source.get("rest") or {}
    base_url = str(rest_config.get("base_url", "")).rstrip("/")
    if not base_url:
        raise RuntimeError("SerpApi REST base URL is not configured")
    queries = view.get("search_queries") or [view.get("normalized_role_title", "")]
    queries = list(dict.fromkeys(str(query).strip() for query in queries if str(query).strip()))
    if not queries:
        raise ValueError("SerpApi search requires a non-empty job query")

    limits = source.get("limits") or {}
    max_requests = max(1, int(limits.get("max_requests_per_run", 8)))
    max_queries = max(1, int(limits.get("max_queries_per_run", 2)))
    page_cap = max(1, int(view.get("scrape_config", {}).get("per_source_page_cap", 2)))
    max_pages = min(page_cap, max_requests)
    query_count = min(len(queries), max_queries, max_requests)
    static_params = rest_config.get("params_static") or {}
    location = str(preferences.get("location") or "").strip()
    country = str(preferences.get("country") or "us").strip().lower()
    jobs: List[Dict[str, Any]] = []
    requests_made = 0

    for query in queries[:query_count]:
        next_page_token = None
        for _ in range(max_pages):
            params = {
                **static_params,
                "q": query,
                "api_key": api_key,
                "gl": country,
            }
            if location:
                params["location"] = location
            if next_page_token:
                params["next_page_token"] = next_page_token
            try:
                response = requests.get(base_url, params=params, timeout=30)
                requests_made += 1
                response.raise_for_status()
                payload = response.json()
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                suffix = f" (HTTP {status})" if status is not None else ""
                raise RuntimeError(f"SerpApi request failed{suffix}") from None
            except ValueError as exc:
                raise RuntimeError("SerpApi returned invalid JSON") from exc

            if not isinstance(payload, dict):
                raise RuntimeError("SerpApi returned an unexpected response shape")
            if payload.get("error"):
                raise RuntimeError("SerpApi returned an API error")
            page_jobs = payload.get("jobs_results", [])
            if not isinstance(page_jobs, list):
                raise RuntimeError("SerpApi response field 'jobs_results' is not a list")
            for item in page_jobs:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                company = str(item.get("company_name") or "").strip()
                if not title or not company:
                    continue
                apply_options = item.get("apply_options") or []
                job_url = next(
                    (
                        str(option.get("link")).strip()
                        for option in apply_options
                        if isinstance(option, dict) and option.get("link")
                    ),
                    "",
                )
                extensions = item.get("detected_extensions") or {}
                jobs.append({
                    "job_id": str(item.get("job_id") or f"serpapi:{title}:{company}:{job_url}"),
                    "title": title,
                    "company": company,
                    "location": str(item.get("location") or ""),
                    "posted_date": _relative_posted_date(extensions.get("posted_at")),
                    "description": str(item.get("description") or ""),
                    "url": job_url,
                    "employment_type": str(extensions.get("schedule_type") or ""),
                    "is_remote": bool(extensions.get("work_from_home", False)),
                    "source": "serpapi_google_jobs",
                })

            pagination = payload.get("serpapi_pagination") or {}
            next_page_token = pagination.get("next_page_token")
            if not next_page_token or requests_made >= max_requests:
                break

    return jobs


# --------------------------------------------------------------------------- #
# Main async scraper entry point.
# --------------------------------------------------------------------------- #
async def run_scraper(view: Dict) -> Dict:
    """
    Execute the scraping phase.

    Parameters
    ----------
    view : dict
        Contains selected source IDs, access plans, scrape configuration,
        search queries, date window, and user preferences.

    Expected keys in *view*:
        * ``active_job_sources`` – list of source IDs to query.
        * ``source_access``       – mapping ID → list of ordered methods.
        * ``scrape_config``       – dict produced by the Source Discovery step.
        * ``search_queries``      – list of query strings generated by the
                                   Normalizer.
        * ``effective_date_window`` – integer number of days to filter recent
                                   postings.
        * ``user_preferences`` – may contain API‑key overrides (handled by the
                                   source adapters, not here).

    Returns a dict with:
        * ``scraped_jobs``      – list of normalized job dicts.
        * ``scrape_summary``    – dict summarising successes / failures.
        * ``scrape_errors``     – source failure identifiers, without secrets.
        * ``pipeline_warnings`` – source warnings.
    """
    log.info("Scraper invoked for %d sources", len(view.get("active_job_sources", [])))
    jobs: List[Dict] = []
    successes: List[str] = []
    failures: List[str] = []

    for source_id in view.get("active_job_sources", []):
        try:
            methods = view.get("source_access", {}).get(source_id, [])
            if "rest" not in methods:
                raise RuntimeError("unsupported_adapter")
            adapters = {
                "careeronestop_api": _careerone_stop_jobs,
                "serpapi_google_jobs": _serpapi_jobs,
            }
            adapter = adapters.get(source_id)
            if adapter is None:
                raise RuntimeError("unsupported_adapter")
            source_jobs = await asyncio.to_thread(adapter, view)
            jobs.extend(source_jobs)
            successes.append(source_id)
        except Exception as exc:  # pragma: no cover – defensive
            error_detail = (
                str(exc)
                if isinstance(exc, RuntimeError)
                else type(exc).__name__
            )
            log.error("Error scraping source %s: %s", source_id, error_detail)
            failures.append(f"{source_id}: {error_detail}")

    # De‑duplication – use ``job_id`` if present, otherwise a hash of title+url.
    seen = set()
    deduped: List[Dict] = []
    for job in jobs:
        jid = job.get("job_id") or f"{job.get('title','')}_{job.get('url','')}"
        if jid not in seen:
            seen.add(jid)
            deduped.append(job)

    # Apply the candidate cap (max number of jobs kept before ranking).
    candidate_cap = view.get("scrape_config", {}).get("candidate_cap", 300)
    deduped = deduped[:candidate_cap]

    # Filter by date window (keep only jobs posted within the window).
    window_days = view.get("effective_date_window", 14)
    cutoff = datetime.now(timezone.utc).timestamp() - window_days * 24 * 60 * 60
    filtered: List[Dict] = []
    for job in deduped:
        posted = job.get("posted_date")
        if posted:
            try:
                # Assume ISO‑8601 format; fallback to 0 if parsing fails.
                parsed = datetime.fromisoformat(posted)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                ts = parsed.timestamp()
                if ts >= cutoff:
                    filtered.append(job)
            except Exception:  # pragma: no cover – ignore bad dates
                continue
        else:
            # No date – keep it (could be an older posting, but the spec says
            # keep if date missing).
            filtered.append(job)

    summary = {
        "sources_succeeded": successes,
        "sources_failed": failures,
        "total_fetched": len(jobs),
        "total_deduped": len(deduped),
        "total_after_window": len(filtered),
    }

    return {
        "scraped_jobs": filtered,
        "scrape_summary": summary,
        "scrape_errors": failures,
        "pipeline_warnings": [f"source_failed:{failure}" for failure in failures],
    }