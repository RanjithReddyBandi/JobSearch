import asyncio
import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main


def test_run_node_accumulates_demo_reducer_fields():
    """Verify reducer lists append to state while regular output fields update."""
    async def node(_state):
        """Return a representative node update without using its input state."""
        return {
            "pipeline_warnings": ["next warning"],
            "pipeline_errors": ["next error"],
            "scrape_errors": ["next scrape error"],
            "result": "updated",
        }

    state = {
        "pipeline_warnings": ["old warning"],
        "pipeline_errors": ["old error"],
        "scrape_errors": ["old scrape error"],
    }

    combined = asyncio.run(main.run_node(node, state))

    assert combined["pipeline_warnings"] == ["old warning", "next warning"]
    assert combined["pipeline_errors"] == ["old error", "next error"]
    assert combined["scrape_errors"] == ["old scrape error", "next scrape error"]
    assert combined["result"] == "updated"
    assert state["pipeline_warnings"] == ["old warning"]


def test_pipeline_runs_all_seven_nodes_and_returns_exporter_json(monkeypatch, tmp_path):
    """Verify all seven pipeline nodes run and exported JSON is exposed safely."""
    calls = []
    initial_states = []
    export_path = tmp_path / "run.json"
    export_path.write_text(
        json.dumps(
            {
                "run_info": {"rows_exported": 1},
                "jobs": [
                    {
                        "job_id": "internal-only",
                        "title": "Engineer",
                        "description": "A useful role.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path)
    monkeypatch.setattr(main, "_exports_by_run", {})

    def make_node(name, update):
        """Create a test node that records invocation and returns ``update``."""
        async def node(state):
            """Record the received state and return the configured output."""
            calls.append(name)
            initial_states.append(state)
            return {**update}

        return node

    monkeypatch.setattr(main, "normalizer_node", make_node("normalizer", {"pipeline_warnings": ["one"]}))
    monkeypatch.setattr(main, "source_discovery_node", make_node("discovery", {"pipeline_warnings": ["two"]}))
    monkeypatch.setattr(main, "scraper_node", make_node("scraper", {"scrape_errors": ["scrape note"]}))
    monkeypatch.setattr(main, "classifier_node", make_node("classifier", {}))
    monkeypatch.setattr(main, "ranker_node", make_node("ranker", {}))
    monkeypatch.setattr(main, "summarizer_node", make_node("summarizer", {}))
    monkeypatch.setattr(
        main,
        "exporter_node",
        make_node("exporter", {"json_file_path": str(export_path)}),
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/api/runs",
            json={
                "role_title": "Engineer",
                "description": "Build software",
                "location": "New York, NY",
                "remote": True,
                "date_window": 14,
                "max_results": 100,
                "max_active_sources": 20,
                "country": "US",
                "sources_exclude": "",
            },
        )
        download = client.get(response.json()["export"]["download_url"])

    assert response.status_code == 200
    result = response.json()
    assert calls == [
        "normalizer",
        "discovery",
        "scraper",
        "classifier",
        "ranker",
        "summarizer",
        "exporter",
    ]
    assert result["pipeline_warnings"] == ["one", "two"]
    assert result["scrape_errors"] == ["scrape note"]
    assert result["jobs"][0]["description"] == "A useful role."
    assert result["run_id"]
    assert result["started_at"]
    assert result["export"]["download_url"].endswith("/export")
    assert download.status_code == 200
    assert download.json()["jobs"][0]["description"] == "A useful role."
    assert initial_states[0]["raw_role_title"] == "Engineer"
    assert initial_states[0]["raw_description"] == "Build software"
    assert initial_states[0]["user_preferences"] == {
        "location": "New York, NY",
        "remote": True,
        "date_window": 14,
        "max_results": 100,
        "max_active_sources": 20,
        "country": "us",
        "sources_exclude": [],
    }


def test_request_validation_and_unknown_export():
    """Check health, required-field validation, and unknown export handling."""
    with TestClient(main.app) as client:
        health = client.get("/api/health")
        invalid = client.post(
            "/api/runs",
            json={"role_title": " ", "description": "A description"},
        )
        unknown_export = client.get(f"/api/runs/{'a' * 32}/export")

    assert health.json() == {"status": "ok"}
    assert invalid.status_code == 422
    assert unknown_export.status_code == 404


def test_export_path_must_stay_under_output_directory(tmp_path, monkeypatch):
    """Reject an exporter path that resolves outside the configured output root."""
    monkeypatch.setattr(main, "OUTPUT_ROOT", tmp_path / "output")
    main.OUTPUT_ROOT.mkdir()

    with pytest.raises(HTTPException):
        main._safe_export_path(str(tmp_path / "outside.json"))
