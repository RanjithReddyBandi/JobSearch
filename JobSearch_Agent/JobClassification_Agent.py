"""
Classifier step – Phase 4.

Assigns a canonical category (one of ``CANONICAL_CATEGORIES``) and a confidence
score to each scraped job.  The implementation is deterministic and uses the
same alias map (`data/category_aliases.yaml`) as the normalizer, falling back
to the ``flags.domain`` when no match is found.  An LLM fallback is stubbed out
but can be replaced with a guarded call later.

Outputs:
    * ``classified_jobs`` – list of jobs enriched with ``category`` and
      ``confidence`` fields.
    * ``classification_summary`` – mapping category → count of jobs.
"""

import logging
from typing import Dict, List

from .models import CANONICAL_CATEGORIES, CATEGORY_ALIASES

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Helper – map a job title to a canonical category.
# --------------------------------------------------------------------------- #
def _map_category(title: str, domain_flag: str) -> str:
    """
    Return the best matching category for *title*.

    Parameters
    ----------
    title : str
        Job title searched for category aliases.
    domain_flag : str
        Normalizer-derived category used when the title has no alias match.

    Preference order:
    1. Exact match against the alias map.
    2. Longest multi‑word alias match.
    3. Single‑token alias match.
    4. ``domain_flag`` (from the Normalizer) if it is a known category.
    5. ``other`` as a final fallback.
    """
    lowered = title.lower()
    # Exact match
    if lowered in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[lowered]

    # Longest phrase first
    longest = ""
    cat = "other"
    for phrase, c in CATEGORY_ALIASES.items():
        if " " in phrase and phrase in lowered and len(phrase) > len(longest):
            longest, cat = phrase, c
    if longest:
        return cat

    # Single token
    for token in lowered.split():
        if token in CATEGORY_ALIASES:
            return CATEGORY_ALIASES[token]

    # Domain flag fallback
    if domain_flag in CANONICAL_CATEGORIES:
        return domain_flag

    return "other"


# --------------------------------------------------------------------------- #
# Main entry point used by the wrapper.
# --------------------------------------------------------------------------- #
def run_classifier(view: Dict) -> Dict:
    """
    Classify each scraped job.

    Parameters
    ----------
    view : dict
        Contains ``scraped_jobs`` and ``flags.domain`` for category fallback.

    Returns
    -------
    dict
        * ``classified_jobs`` – enriched job list (category + confidence)
        * ``classification_summary`` – count per category
    """
    jobs: List[Dict] = view.get("scraped_jobs", [])
    domain_flag = view.get("flags", {}).get("domain", "unspecified")

    classified: List[Dict] = []
    summary = {cat: 0 for cat in CANONICAL_CATEGORIES}

    for job in jobs:
        title = job.get("title", "")
        category = _map_category(title, domain_flag)
        confidence = 0.8 if category != "other" else 0.3  # deterministic scores
        job_enriched = job.copy()
        job_enriched["category"] = category
        job_enriched["confidence"] = confidence
        classified.append(job_enriched)
        summary[category] = summary.get(category, 0) + 1

    return {
        "classified_jobs": classified,
        "classification_summary": summary,
    }