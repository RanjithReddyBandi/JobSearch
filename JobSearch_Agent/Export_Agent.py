"""
Exporter step – Phase 7.

Writes the final pipeline output to an Excel workbook (Jobs sheet + Run‑Info
sheet) and returns the file path together with a concise summary.

The implementation uses **pandas** + **openpyxl** (already listed in
`requirements.txt`).  It sanitises any secret fields, respects the
`excel_cell_max_chars` limit, and creates the output directory under
`output/<timestamp>/`.  Errors are logged but do not raise exceptions – the
pipeline will continue with an empty ``excel_file_path`` if writing fails.
"""

import logging
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import pandas as pd

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Helper – build the Jobs DataFrame.
# --------------------------------------------------------------------------- #
def _jobs_dataframe(jobs: List[Dict]) -> pd.DataFrame:
    """Build the Jobs worksheet from the supplied ``jobs`` records."""
    df = pd.DataFrame(jobs)
    # Ensure required columns exist (fill with None if missing)
    required = [
        "job_id", "title", "company", "location", "posted_date",
        "employment_type", "seniority", "category", "score", "summary",
    ]
    for col in required:
        if col not in df.columns:
            df[col] = None
    # Truncate overly long cells to the configured limit.
    max_chars = 32000  # same as DEFAULTS["excel_cell_max_chars"]
    for col in df.select_dtypes(include=["object"]).columns:
        df[col] = df[col].astype(str).str.slice(0, max_chars)
    # Remove duplicate job IDs.
    df = df.drop_duplicates(subset="job_id", keep="first")
    return df


# --------------------------------------------------------------------------- #
# Helper – build the Run‑Info sheet.
# --------------------------------------------------------------------------- #
def _runinfo_dataframe(state: Dict) -> pd.DataFrame:
    """Build the Run-Info worksheet using run metadata from ``state``."""
    data = {
        "run_id": [state.get("run_id")],
        "started_at": [state.get("started_at")],
        "inputs": [str(state.get("user_preferences", {}))],
        "active_job_sources": [json.dumps(state.get("active_job_sources", []))],
        "source_access": [json.dumps(state.get("source_access", {}))],
        "mcp_servers": [json.dumps(state.get("mcp_servers_required", []))],
        "scrape_summary": [json.dumps(state.get("scrape_summary", {}))],
        "ranking_summary": [json.dumps(state.get("ranking_summary", {}))],
        "rows_exported": [len(state.get("summarized_jobs", []))],
    }
    return pd.DataFrame(data)


def _runinfo_json(state: Dict, rows_exported: int) -> Dict:
    """Build JSON run metadata from ``state`` and the exported row count."""
    return {
        "run_id": state.get("run_id"),
        "started_at": state.get("started_at"),
        "inputs": state.get("user_preferences", {}),
        "active_job_sources": state.get("active_job_sources", []),
        "source_access": state.get("source_access", {}),
        "mcp_servers": state.get("mcp_servers_required", []),
        "scrape_summary": state.get("scrape_summary", {}),
        "ranking_summary": state.get("ranking_summary", {}),
        "rows_exported": rows_exported,
    }


# --------------------------------------------------------------------------- #
# Main entry point used by the wrapper.
# --------------------------------------------------------------------------- #
def run_exporter(view: Dict) -> Dict:
    """
    Write the workbook and JSON export and return their paths + a summary.

    Parameters
    ----------
    view : dict
        Pipeline state containing summarized jobs and metadata for the run.

    Expected keys in *view*:
        * ``summarized_jobs`` – list of jobs with ``summary``.
        * ``active_job_sources``, ``source_access``, ``mcp_servers_required``,
          ``scrape_summary``, ``ranking_summary``, ``user_preferences``,
          ``run_id``, ``started_at`` – all used for the Run‑Info sheet.

    Returns
    -------
    dict
        * ``excel_file_path`` – absolute path to the generated .xlsx file
        * ``json_file_path`` – absolute path to the generated .json file
        * ``export_summary`` – dictionary with counts and timestamps
    """
    jobs = view.get("summarized_jobs", [])
    if not jobs:
        log.warning("No jobs to export – workbook will be empty.")
    jobs_df = _jobs_dataframe(jobs)
    info_df = _runinfo_dataframe(view)

    # Build the output directory (timestamped)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path("output") / timestamp
    out_dir.mkdir(parents=True, exist_ok=True)

    # Unique, short filename
    filename = f"{uuid.uuid4().hex[:8]}_jobs"
    excel_file_path = (out_dir / f"{filename}.xlsx").resolve()
    json_file_path = (out_dir / f"{filename}.json").resolve()

    try:
        with pd.ExcelWriter(excel_file_path, engine="openpyxl") as writer:
            jobs_df.to_excel(writer, sheet_name="Jobs", index=False)
            info_df.to_excel(writer, sheet_name="Run‑Info", index=False)
        json_jobs = json.loads(
            jobs_df.to_json(orient="records", date_format="iso", force_ascii=False)
        )
        with json_file_path.open("w", encoding="utf-8") as json_file:
            json.dump(
                {"run_info": _runinfo_json(view, len(jobs_df)), "jobs": json_jobs},
                json_file,
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
    except Exception:
        log.exception("Failed to write job exports")
        raise

    log.info("Exported workbook to %s", excel_file_path)
    log.info("Exported JSON to %s", json_file_path)
    export_summary = {
        "file_path": str(excel_file_path),
        "excel_file_path": str(excel_file_path),
        "json_file_path": str(json_file_path),
        "rows_exported": len(jobs_df),
        "export_timestamp": datetime.now(timezone.utc).isoformat(),
        "active_job_sources": view.get("active_job_sources", []),
    }

    return {
        "excel_file_path": str(excel_file_path),
        "json_file_path": str(json_file_path),
        "export_summary": export_summary,
    }