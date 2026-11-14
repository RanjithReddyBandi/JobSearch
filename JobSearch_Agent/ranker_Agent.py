"""
Ranker step – Phase 5.

Applies a deterministic scoring model to the classified jobs.  The weight
matrix from `5.JobRelevanceRanking_Prompting.MD` is implemented in a compact
form:

* Category match (weight 25)
* Title similarity (weight 25)
* Seniority alignment (weight 15)
* Location / remote match (weight 15)
* Recency (weight 10)
* Source trust (weight 5)
* Salary (weight 5)

The function returns the jobs sorted by descending score, the per‑job scores,
and an empty ``ranking_explanation`` placeholder (replace with richer text
later if desired).
"""

import logging
from typing import Dict, List

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Simple token‑based title similarity (intersection over union).
# --------------------------------------------------------------------------- #
def _title_similarity(query: str, title: str) -> float:
    """Compare ``query`` tokens with ``title`` tokens using intersection-over-union.

    ``query`` is the search phrase and ``title`` is the job title being matched.
    """
    q_set = set(query.lower().split())
    t_set = set(title.lower().split())
    if not q_set or not t_set:
        return 0.0
    intersect = len(q_set & t_set)
    union = len(q_set | t_set)
    return intersect / union


# --------------------------------------------------------------------------- #
# Scoring helper – combines all weighted components.
# --------------------------------------------------------------------------- #
def _score_job(job: Dict, view: Dict) -> float:
    """
    Compute a deterministic score for *job* based on the weighted model.

    Parameters
    ----------
    job : dict
        Classified job record whose fields contribute to the score.
    view : dict
        Pipeline inputs used for target category, preferences, search, date,
        and source-trust comparisons.

    The function looks at:
    * ``category`` vs the target category (derived from the Normalizer)
    * title similarity to the original search queries
    * seniority field (matched against ``flags.seniority``)
    * location / remote flags
    * recency (days since ``posted_date``)
    * source trust (looked up in ``view['scrape_config']['source_trust']``)
    * salary presence (simple heuristic)
    """
    # Weights (must sum to 100)
    weights = {
        "category": 25,
        "title": 25,
        "seniority": 15,
        "location": 15,
        "recency": 10,
        "source_trust": 5,
        "salary": 5,
    }

    total = 0.0

    # 1️⃣ Category match
    target_cat = view.get("target_category", "other")
    total += weights["category"] if job.get("category") == target_cat else 0

    # 2️⃣ Title similarity – take the best match among all search queries
    queries = view.get("search_queries", [])
    best_sim = max((_title_similarity(q, job.get("title", "")) for q in queries), default=0.0)
    total += weights["title"] * best_sim  # similarity already in 0‑1 range

    # 3️⃣ Seniority alignment
    job_sen = job.get("seniority", "unspecified")
    flag_sen = view.get("flags", {}).get("seniority", "unspecified")
    if job_sen != "unspecified" and flag_sen != "unspecified":
        total += weights["seniority"] if job_sen == flag_sen else 0

    # 4️⃣ Location / remote match
    remote_flag = view.get("user_preferences", {}).get("remote", False)
    job_loc = job.get("location", "").lower()
    if remote_flag and "remote" in job_loc:
        total += weights["location"]
    elif not remote_flag and job_loc:
        total += weights["location"] * 0.8  # slight penalty for non‑remote when user wants onsite

    # 5️⃣ Recency (newer jobs get higher score)
    posted = job.get("posted_date")
    if posted:
        try:
            from datetime import datetime, timezone
            posted_at = datetime.fromisoformat(posted)
            if posted_at.tzinfo is None:
                posted_at = posted_at.replace(tzinfo=timezone.utc)
            posted_ts = posted_at.timestamp()
            now_ts = datetime.now(timezone.utc).timestamp()
            days_old = (now_ts - posted_ts) / (24 * 60 * 60)
            window = view.get("effective_date_window", 14)
            # Full score if within half the window, linearly decay afterwards
            if days_old <= window / 2:
                recency_score = 1.0
            elif days_old <= window:
                recency_score = 0.5
            else:
                recency_score = 0.0
            total += weights["recency"] * recency_score
        except Exception:  # pragma: no cover – malformed date
            pass

    # 6️⃣ Source trust (derived from scrape_config)
    source_trust = view.get("scrape_config", {}).get("source_trust", {})
    trust = source_trust.get(job.get("source", ""), "medium")
    trust_points = {"high": 5, "medium": 3, "low": 1}.get(trust, 3)
    total += weights["source_trust"] * (trust_points / 5)  # normalise to 0‑1

    # 7️⃣ Salary presence (simple binary check)
    if job.get("salary_min") is not None or job.get("salary_max") is not None:
        total += weights["salary"]

    return total


# --------------------------------------------------------------------------- #
# Main entry point.
# --------------------------------------------------------------------------- #
def run_ranker(view: Dict) -> Dict:
    """
    Rank the classified jobs.

    Parameters
    ----------
    view : dict
        Contains classified jobs and the search, category, preference, date,
        and source-trust context used to score them.

    Returns
    -------
    dict
        * ``ranked_jobs`` – list sorted by descending score (each job gets a
          ``score`` field).
        * ``ranking_scores`` – mapping ``job_id`` → numeric score.
        * ``ranking_explanation`` – placeholder dict (empty for now).
    """
    jobs = view.get("classified_jobs", [])
    scores: Dict[str, float] = {}
    ranked_jobs: List[Dict] = []

    for job in jobs:
        sc = _score_job(job, view)
        job_copy = job.copy()
        job_copy["score"] = round(sc, 2)
        scores[job_copy.get("job_id", f"tmp_{len(ranked_jobs)}")] = sc
        ranked_jobs.append(job_copy)

    ranked_jobs.sort(key=lambda j: j.get("score", 0), reverse=True)

    return {
        "ranked_jobs": ranked_jobs,
        "ranking_scores": scores,
        "ranking_explanation": {},  # placeholder – can be filled with per‑job notes
    }