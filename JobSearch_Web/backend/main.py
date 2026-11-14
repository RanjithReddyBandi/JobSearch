"""Local FastAPI API for the existing JobSearch_Agent pipeline."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator

APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parent
OUTPUT_ROOT = APP_ROOT / "output"
sys.path.insert(0, str(PROJECT_ROOT))

from JobSearch_Agent.wrappers import (  # noqa: E402
    classifier_node,
    exporter_node,
    normalizer_node,
    ranker_node,
    scraper_node,
    source_discovery_node,
    summarizer_node,
)

logger = logging.getLogger("jobsearch_web")
_exports_by_run: dict[str, Path] = {}
_RUN_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class RunRequest(BaseModel):
    """Validated request fields accepted by the create-run endpoint."""

    model_config = ConfigDict(extra="forbid")

    role_title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=12000)
    location: str = Field(default="New York, NY", max_length=200)
    remote: bool = True
    date_window: int = Field(default=14, ge=1, le=365)
    max_results: int = Field(default=100, ge=1, le=500)
    max_active_sources: int = Field(default=20, ge=1, le=50)
    country: str = Field(default="us", min_length=2, max_length=2)
    sources_exclude: str = Field(default="", max_length=1000)

    @field_validator("role_title", "description")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        """Trim required text inputs and reject values containing only spaces."""
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("country")
    @classmethod
    def normalize_country(cls, value: str) -> str:
        """Normalize the country code to lowercase and require two letters."""
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z]{2}", value):
            raise ValueError("Country must be a two-letter code.")
        return value


async def run_node(node: Any, state: dict[str, Any]) -> dict[str, Any]:
    """Run a pipeline node with ``state`` and merge its update.

    The three reducer fields accumulate new list entries, matching the demo
    runner; other fields are replaced by the node's output.
    """
    update = await node(state)
    combined = dict(state)
    for key in ("pipeline_warnings", "pipeline_errors", "scrape_errors"):
        if key in update:
            combined[key] = combined.get(key, []) + update.pop(key)
    combined.update(update)
    return combined


def _initial_state(request: RunRequest, run_id: str, started_at: str) -> dict[str, Any]:
    """Convert the validated ``request`` and run metadata into pipeline state."""
    excluded = [item.strip() for item in request.sources_exclude.split(",") if item.strip()]
    return {
        "raw_role_title": request.role_title,
        "raw_description": request.description,
        "user_preferences": {
            "location": request.location.strip(),
            "remote": request.remote,
            "date_window": request.date_window,
            "max_results": request.max_results,
            "max_active_sources": request.max_active_sources,
            "country": request.country,
            "sources_exclude": excluded,
        },
        "run_id": run_id,
        "started_at": started_at,
        "search_queries": [],
        "active_job_sources": [],
        "source_access": {},
        "scrape_config": {},
    }


def _safe_export_path(path_value: str) -> Path:
    """Resolve ``path_value`` and reject exports outside the app JSON output folder."""
    path = Path(path_value).resolve()
    root = OUTPUT_ROOT.resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".json":
        raise HTTPException(status_code=500, detail="The pipeline returned an invalid export path.")
    return path


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Prepare app-local export folders and anchor relative writes to ``APP_ROOT``."""
    # The existing exporter writes to ``./output``. Anchor its relative path
    # to this app so runs never write outside JobSearch_Web.
    APP_ROOT.mkdir(parents=True, exist_ok=True)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    os.chdir(APP_ROOT)
    logger.info("JobSearch API started; JSON exports are stored under %s.", OUTPUT_ROOT)
    yield
    logger.info("JobSearch API stopped.")


def _log_pipeline_failure(run_id: str, stage: str, error: Exception) -> None:
    """Log failure context and stack frames without exception text or user inputs."""
    frames = traceback.extract_tb(error.__traceback__)
    locations = " <- ".join(
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames
    )
    logger.error(
        "Pipeline run %s failed at %s (%s); stack=%s",
        run_id,
        stage,
        type(error).__name__,
        locations or "unavailable",
    )


app = FastAPI(title="JobSearch Local Pipeline", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
async def health() -> dict[str, str]:
    """Return a simple readiness response for local UI/API connectivity checks."""
    return {"status": "ok"}


@app.post("/api/runs")
async def create_run(request: RunRequest) -> dict[str, Any]:
    """Run all pipeline nodes for validated ``request`` and return exported jobs."""
    run_id = uuid.uuid4().hex
    started_at = datetime.now(timezone.utc).isoformat()
    run_started = time.perf_counter()
    stage = "initialization"
    state = _initial_state(request, run_id, started_at)
    nodes = (
        ("normalizer", normalizer_node),
        ("source_discovery", source_discovery_node),
        ("scraper", scraper_node),
        ("classifier", classifier_node),
        ("ranker", ranker_node),
        ("summarizer", summarizer_node),
        ("exporter", exporter_node),
    )
    logger.info("Pipeline run %s started.", run_id)
    try:
        for stage, node in nodes:
            step_started = time.perf_counter()
            logger.debug("Pipeline run %s starting step %s.", run_id, stage)
            state = await run_node(node, state)
            logger.debug(
                "Pipeline run %s completed step %s in %.3f seconds.",
                run_id,
                stage,
                time.perf_counter() - step_started,
            )
        stage = "export validation"
        json_path = _safe_export_path(state.get("json_file_path", ""))
        if not json_path.is_file():
            raise FileNotFoundError("The exporter did not create its JSON file.")
        stage = "export JSON parsing"
        exported = json.loads(json_path.read_text(encoding="utf-8"))
        if not isinstance(exported, dict) or not isinstance(exported.get("jobs"), list):
            raise ValueError("The exporter JSON has an unexpected shape.")
        run_info = exported.get("run_info")
        if not isinstance(run_info, dict):
            raise ValueError("The exporter JSON is missing run metadata.")
        _exports_by_run[run_id] = json_path
        logger.info(
            "Pipeline run %s completed in %.3f seconds with %d jobs.",
            run_id,
            time.perf_counter() - run_started,
            len(exported["jobs"]),
        )
        return {
            "run_id": run_id,
            "started_at": started_at,
            "run_info": run_info,
            "jobs": exported["jobs"],
            "pipeline_warnings": state.get("pipeline_warnings", []),
            "pipeline_errors": state.get("pipeline_errors", []),
            "scrape_errors": state.get("scrape_errors", []),
            "export": {
                "filename": json_path.name,
                "download_url": f"/api/runs/{run_id}/export",
            },
        }
    except HTTPException as exc:
        logger.error(
            "Pipeline run %s stopped at %s with HTTP status %d.",
            run_id,
            stage,
            exc.status_code,
        )
        raise
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        _log_pipeline_failure(run_id, stage, exc)
        raise HTTPException(
            status_code=500,
            detail=f"Pipeline run failed ({type(exc).__name__}). Check the local server output.",
        ) from None
    except Exception as exc:
        # Do not return exception details: they may contain local paths or
        # credentials from third-party clients.
        _log_pipeline_failure(run_id, stage, exc)
        raise HTTPException(
            status_code=500,
            detail=f"Pipeline run failed ({type(exc).__name__}). Check the local server output.",
        ) from None


@app.get("/api/runs/{run_id}/export")
async def download_export(run_id: str):
    """Serve the JSON export associated with ``run_id`` after path validation."""
    from fastapi.responses import FileResponse

    if not _RUN_ID_PATTERN.fullmatch(run_id):
        logger.debug("Rejected export request with malformed run ID.")
        raise HTTPException(status_code=404, detail="Export not found.")
    path = _exports_by_run.get(run_id)
    if path is None or not path.is_file():
        logger.debug("No JSON export is available for run %s.", run_id)
        raise HTTPException(status_code=404, detail="Export not found.")
    path = _safe_export_path(str(path))
    logger.info("Serving JSON export for run %s.", run_id)
    return FileResponse(path, media_type="application/json", filename=path.name)
