# run_pipeline_demo.py
"""
Demonstration script for the entire Job‑Search pipeline.

It constructs an initial state dictionary, then sequentially invokes the
individual LangGraph nodes that we implemented (Normalizer,
SourceDiscovery, Scraper, Classifier, Ranker, Summarizer, Exporter).
The script prints key elements of each step’s output so you can verify that
the stubs are being executed correctly.

An actual production system would use LangGraph to orchestrate the flow, but
this serial execution is sufficient for unit‑testing the logic.
"""

import asyncio
import logging
from datetime import datetime, timezone

# Configure basic logging so we can see progress
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

# Import the nodes we built in the earlier phases
from .wrappers import (
    normalizer_node,
    source_discovery_node,
    scraper_node,
    classifier_node,
    ranker_node,
    summarizer_node,
    exporter_node,
)

# --------------------------------------------------------------------------- #
# Helper to run a node synchronously (the nodes are async under the hood)
# --------------------------------------------------------------------------- #
async def run_node(node, state):
    """Run ``node`` with ``state`` and return the combined state after its update."""
    update = await node(state)
    combined = dict(state)
    for key in ("pipeline_warnings", "pipeline_errors", "scrape_errors"):
        if key in update:
            combined[key] = combined.get(key, []) + update.pop(key)
    combined.update(update)
    return combined

# --------------------------------------------------------------------------- #
# Build an example start‑state
# --------------------------------------------------------------------------- #
initial_state = {
    "raw_role_title": "Forward Deployed Engineer - Acme Corp (Remote)",
    "raw_description": (
        "We are looking for a Forward Deployed Engineer with experience "
        "in distributed systems. Must be comfortable working with GenAI models and cloud"
        "infrastructure and collaborative development tools."
    ),
    "user_preferences": {
        "location": "New York, NY",
        "remote": True,
        "date_window": 14,
        "max_results": 100,
        "max_active_sources": 20,
        "country": "us",
        "sources_exclude": [],      # empty means no exclusions
    },
    "run_id": "demo_run_001",
    "started_at": datetime.now(timezone.utc).isoformat(),
    # Optional: add placeholders for downstream fields that will be overwritten
    "search_queries": [],
    "active_job_sources": [],
    "source_access": {},
    "scrape_config": {},
}

async def main():
    """Run the demo pipeline using the module-level example initial state."""
    state = initial_state.copy()

    # 1️⃣ Normalizer
    state.update(await run_node(normalizer_node, state))
    logging.info("After Normalizer: %s", {
        k: state[k] for k in ("normalized_role_title", "expanded_synonyms",
                              "search_queries", "flags", "target_category")
    })

    # 2️⃣ Source Discovery
    state.update(await run_node(source_discovery_node, state))
    logging.info("After Source Discovery: %s", {
        k: state[k] for k in ("active_job_sources", "source_access",
                              "preferred_query_mode")
    })
    logging.info("Source readiness: %s", state.get("source_reasoning", {}))

    # 3️⃣ Scraper (placeholder – returns empty job list)
    state.update(await run_node(scraper_node, state))
    logging.info("After Scraper: %d jobs scraped", len(state.get("scraped_jobs", [])))

    # 4️⃣ Classifier
    state.update(await run_node(classifier_node, state))
    logging.info("After Classifier: %d jobs classified", len(state.get("classified_jobs", [])))

    # 5️⃣ Ranker
    state.update(await run_node(ranker_node, state))
    top_job = state.get("ranked_jobs", [])
    logging.info("After Ranker: top job %s", top_job[0].get("job_id") if top_job else "none")

    # 6️⃣ Summarizer
    state.update(await run_node(summarizer_node, state))
    logging.info("After Summarizer: %d summarized jobs", len(state.get("summarized_jobs", [])))

    # 7️⃣ Exporter – writes Excel and JSON, including when there are no jobs.
    state.update(await run_node(exporter_node, state))
    logging.info("After Exporter: excel file path: %s", state.get("excel_file_path"))
    logging.info("After Exporter: JSON file path: %s", state.get("json_file_path"))

if __name__ == "__main__":
    asyncio.run(main())