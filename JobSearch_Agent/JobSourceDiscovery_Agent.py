"""
Source Discovery step – Phase 2 implementation (full spec).

Loads the source registry (main file, drop‑ins, optional local override),
applies every gate described in `2.JobSourceDiscovery_Prompting.MD`,
and produces the data structures required by the orchestrator.

Key outputs:
* active_job_sources – ordered list of selected source IDs
* source_reasoning   – human‑readable explanation for **every** source
* source_access      – mapping source ID → ordered list of usable access methods
* mcp_servers_required – unique list of MCP server IDs needed for the run
* preferred_query_mode – "api" if any source uses MCP, otherwise "keyword"
* scrape_config – dictionary with defaults, key‑pool sizes, trust levels,
                  per‑source limits, review status, and timeout values
"""

import os
import logging
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

# Project‑wide defaults – see `config.py`
from .config import DEFAULTS

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Helper: load YAML registry files (main + drop‑ins + optional local)
# --------------------------------------------------------------------------- #
def _load_registry() -> List[Dict]:
    """
    Return a flat list of all source dicts from:
        data/sources.yaml
        data/sources.d/*.yaml   (alphabetical order, later files win)
        data/sources.local.yaml (git‑ignored, highest priority)

    This function takes no parameters; registry paths are resolved relative to
    this module.
    """
    def _load_file(path: Path) -> List[Dict]:
        """Load and return source entries from the registry file at ``path``."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
                return data.get("sources", [])
        except (OSError, yaml.YAMLError) as exc:
            log.error("Failed to read source registry %s: %s", path, type(exc).__name__)
            raise RuntimeError(f"Unable to load source registry: {path}") from exc

    base = Path(__file__).parent / "data"
    sources_by_id: Dict[str, Dict] = {}

    # 1️⃣ Main shipped registry
    for source in _load_file(base / "sources.yaml"):
        sources_by_id[source["id"]] = source

    # 2️⃣ Drop‑in overrides – alphabetical order so later files overwrite earlier
    for path in sorted(base.glob("sources.d/*.yaml")):
        for source in _load_file(path):
            sources_by_id[source["id"]] = source

    # 3️⃣ Optional local override (git‑ignored)
    local = base / "sources.local.yaml"
    if local.exists():
        for source in _load_file(local):
            sources_by_id[source["id"]] = source

    return list(sources_by_id.values())


# --------------------------------------------------------------------------- #
# Credential handling
# --------------------------------------------------------------------------- #
def _credential_pool_size(auth: Dict) -> int:
    """
    Return the number of credential sets available for a source.

    Parameters
    ----------
    auth : dict
        Authentication configuration; ``env`` names the required credential
        variables and ``pool`` controls whether numbered credential sets count.

    If `auth.pool` is True we look for env var groups like:
        ADZUNA_APP_ID, ADZUNA_APP_ID_2, ADZUNA_APP_ID_3, …
    The base variable (without a suffix) always counts as the first set.
    """
    env_names = auth.get("env", [])
    if not env_names:
        return 1

    pool_size = 1 if all(os.getenv(name) for name in env_names) else 0
    if not auth.get("pool", False):
        return pool_size

    index = 2
    while all(os.getenv(f"{name}_{index}") for name in env_names):
        pool_size += 1
        index += 1
    return pool_size


# --------------------------------------------------------------------------- #
# Eligibility checks (country, category, required flag, company list)
# --------------------------------------------------------------------------- #
def _eligible(source: Dict, prefs: Dict, target_category: str) -> Tuple[bool, str]:
    """
    Evaluate the eligibility gates for a source.

    Parameters
    ----------
    source : dict
        Registry entry whose eligibility and review settings are checked.
    prefs : dict
        User preferences used for country, required flags, and company lists.
    target_category : str
        Normalized job category compared with the source's supported categories.

    Returns (is_eligible, reason).  The reason is a short human‑readable
    explanation that is stored in `source_reasoning` when the source is
    skipped.
    """
    # 1️⃣ Enabled flag (already handled before calling this helper)
    # 2️⃣ Category match
    cat = target_category
    elig = source.get("eligibility", {})
    categories = elig.get("categories", ["all"])
    if "all" not in categories and cat not in categories:
        return False, f"category mismatch (needs {categories})"

    # 3️⃣ Required flag (e.g. include_government)
    req_flag = elig.get("requires_flag")
    if req_flag and not prefs.get(req_flag, False):
        return False, f"requires flag '{req_flag}' not set"

    # 4️⃣ Country restriction
    allowed_countries = elig.get("countries")
    if allowed_countries:
        user_country = prefs.get("country", "us").lower()
        if user_country not in [c.lower() for c in allowed_countries]:
            return False, f"country '{user_country}' not allowed"

    # 5️⃣ Company list requirement
    if elig.get("requires_company_list"):
        key = elig.get("company_list_key")
        # The company list files live under data/company_boards.yaml
        # For the placeholder we just check that the key exists in the file.
        # A real implementation would load the YAML and verify non‑empty.
        if not key:
            return False, "requires_company_list but no key specified"
        boards_path = Path(__file__).parent / "data" / "company_boards.yaml"
        try:
            with boards_path.open("r", encoding="utf-8") as file:
                boards = yaml.safe_load(file) or {}
        except OSError as exc:
            log.warning("Unable to read company board registry: %s", type(exc).__name__)
            return False, "company board registry unavailable"
        if not boards.get(key):
            return False, f"company list '{key}' is empty"
        # Minimal check – assume the list exists; you can replace with a real read.
        # (Skipping file I/O here to keep the step pure and fast.)
        # If you later load the file, make sure to handle missing keys gracefully.

    # 6️⃣ Review status gating
    review = source.get("review", {})
    review_status = review.get("status", "pending")  # "pending" or "approved"
    require_approval = os.getenv("REQUIRE_REVIEW_APPROVAL", "false").lower() in {"true", "1", "yes"}
    if require_approval and review_status != "approved":
        return False, f"review status '{review_status}' (REQUIRE_REVIEW_APPROVAL=true)"

    # Passed all checks
    return True, "selected"


def _mcp_server_available(server_id: str) -> bool:
    """Check whether the registry entry for ``server_id`` is configured and permitted."""
    registry_path = Path(__file__).parent / "data" / "mcp_servers.yaml"
    try:
        with registry_path.open("r", encoding="utf-8") as file:
            servers = (yaml.safe_load(file) or {}).get("servers", {})
    except (OSError, yaml.YAMLError) as exc:
        log.warning("Unable to read MCP registry: %s", type(exc).__name__)
        return False

    if not isinstance(servers, dict):
        return False
    server = servers.get(server_id)
    if not isinstance(server, dict):
        return False

    transport = server.get("transport", "stdio")
    if transport == "streamable_http" and not (
        DEFAULTS["allow_remote_mcp"] or server.get("remote_approved", False)
    ):
        return False
    if not (
        server.get("local", False)
        or server.get("vetted")
        or DEFAULTS["allow_unvetted_mcp"]
    ):
        return False

    args = server.get("args") or []
    if server.get("local") and "-m" in args:
        module_name = args[args.index("-m") + 1]
        if module_name.startswith("job_mcp_servers."):
            module_path = Path(__file__).parent.joinpath(
                *module_name.split(".")
            ).with_suffix(".py")
            if not module_path.is_file():
                return False
    return True


# --------------------------------------------------------------------------- #
# Access‑plan construction (ordered list, filter to usable methods)
# --------------------------------------------------------------------------- #
def _build_access_plan(source: Dict) -> List[str]:
    """
    Return an ordered list of access methods that are usable for *source*.

    Parameters
    ----------
    source : dict
        Registry entry containing declared access methods and adapter settings.

    * Prefer the order declared in `source['access']`.
    * Keep a method only if the required configuration exists:
        - mcp → source must have a non‑empty `mcp.server` that also appears in
                `data/mcp_servers.yaml` (the stub just checks the key exists).
        - rest → the adapter must be implemented by the scraper.
    * If none are usable, return an empty list (the source will be skipped later).
    """
    usable: List[str] = []
    mcp_config = source.get("mcp") or {}
    rest_config = source.get("rest") or {}
    for method in source.get("access", []):
        mcp_server = mcp_config.get("server")
        if method == "mcp" and mcp_server and _mcp_server_available(mcp_server):
            usable.append("mcp")
        elif (
            method == "rest"
            and rest_config.get("adapter") in DEFAULTS["supported_rest_adapters"]
        ):
            usable.append("rest")
    return usable


# --------------------------------------------------------------------------- #
# Main entry point – called by the wrappers
# --------------------------------------------------------------------------- #
def run_source_discovery(view: Dict) -> Dict:
    """
    Produce the source‑discovery payload for the orchestrator.

    Parameters
    ----------
    view : dict
        Pipeline input; ``user_preferences`` controls source filters, while
        normalized role and category fields are available for future filtering.

    Expected keys in ``view``:
        * user_preferences (full ``UserPreferences`` dict)
        * normalized_role_title, expanded_synonyms, flags, target_category
          – these are not used directly here but are useful for future
          extensions (e.g., category‑based source filtering).

    Returns a dict containing:
        * active_job_sources
        * source_reasoning
        * source_access
        * mcp_servers_required
        * preferred_query_mode
        * scrape_config (filled with defaults and per‑source data)
        * pipeline_warnings (if no sources survive)
    """
    prefs: Dict = view.get("user_preferences", {})
    target_category = view.get("target_category", "other")

    # ------------------------------------------------------------------- #
    # Load the full registry and start building the result containers.
    # ------------------------------------------------------------------- #
    all_sources = _load_registry()
    reasoning: Dict[str, str] = {}
    selected: List[Dict] = []

    # ------------------------------------------------------------------- #
    # 1️⃣ Basic enable / include / exclude filtering
    # ------------------------------------------------------------------- #
    include_set = set(prefs.get("sources_include", []))
    exclude_set = set(prefs.get("sources_exclude", []))

    for src in all_sources:
        sid = src.get("id")
        if not src.get("enabled", False):
            reasoning[sid] = "skipped: disabled"
            continue
        if sid in exclude_set:
            reasoning[sid] = "skipped: explicitly excluded"
            continue
        if include_set and sid not in include_set:
            reasoning[sid] = "skipped: not in include list"
            continue
        if (src.get("limits") or {}).get("paid") and not DEFAULTS["enable_paid_job_sources"]:
            reasoning[sid] = "skipped: paid source; set ENABLE_PAID_JOB_SOURCES=true to opt in"
            continue

        # -------------------------------------------------------------------
        # 2️⃣ Eligibility gating (category, flag, country, company list, review)
        # -------------------------------------------------------------------
        ok, reason = _eligible(src, prefs, target_category)
        if not ok:
            reasoning[sid] = f"skipped: {reason}"
            continue

        # -------------------------------------------------------------------
        # 3️⃣ Credential pool – we need at least one valid credential set.
        # -------------------------------------------------------------------
        cred_pool = _credential_pool_size(src.get("auth", {}))
        if cred_pool == 0:
            reasoning[sid] = "skipped: no credentials available"
            continue

        # -------------------------------------------------------------------
        # 4️⃣ Access‑method determination – keep only usable methods.
        # -------------------------------------------------------------------
        access_methods = _build_access_plan(src)
        if not access_methods:
            reasoning[sid] = "skipped: no usable access method"
            continue

        # -------------------------------------------------------------------
        # If we reach here the source is *selected*.
        # -------------------------------------------------------------------
        selected.append(src)
        reasoning[sid] = f"selected: {reason}; access={access_methods}; keys={cred_pool}"
        # Store auxiliary data needed later
        src["_selected_access"] = access_methods
        src["_cred_pool"] = cred_pool

    # ------------------------------------------------------------------- #
    # 5️⃣ Trust‑based ordering and max‑active‑sources limit
    # ------------------------------------------------------------------- #
    trust_rank = {"high": 0, "medium": 1, "low": 2}
    selected.sort(key=lambda s: trust_rank.get(s.get("trust", "medium"), 1))
    max_active = prefs.get("max_active_sources", DEFAULTS["max_active_sources"])
    if len(selected) > max_active:
        # Trim excess sources – mark them as skipped with a reason.
        for excess in selected[max_active:]:
            sid = excess["id"]
            reasoning[sid] = "skipped: over max_active_sources"
        selected = selected[:max_active]

    # ------------------------------------------------------------------- #
    # 6️⃣ Build the final structures expected by the orchestrator.
    # ------------------------------------------------------------------- #
    active_job_sources = [s["id"] for s in selected]
    source_access = {s["id"]: s["_selected_access"] for s in selected}
    mcp_servers_required = sorted({
        s["mcp"]["server"]
        for s in selected
        if "mcp" in s["_selected_access"] and (s.get("mcp") or {}).get("server")
    })
    preferred_query_mode = "api" if any("mcp" in acc for acc in source_access.values()) else "keyword"

    # ------------------------------------------------------------------- #
    # 7️⃣ scrape_config – collect defaults + per‑source data.
    # ------------------------------------------------------------------- #
    scrape_config: Dict = {
        "date_window": prefs.get("date_window", DEFAULTS["date_window"]),
        "max_results": prefs.get("max_results", DEFAULTS["max_results"]),
        "candidate_cap": DEFAULTS["candidate_cap"],
        "per_source_page_cap": DEFAULTS["per_source_page_cap"],
        "key_pool_sizes": {s["id"]: s["_cred_pool"] for s in selected},
        "source_trust": {s["id"]: s.get("trust", "medium") for s in selected},
        # per‑source limits are copied verbatim (they may be empty dicts)
        "source_limits": {s["id"]: s.get("limits", {}) for s in selected},
        "review_status": {s["id"]: s.get("review", {}).get("status", "pending") for s in selected},
        "timeouts": {
            "connect_s": DEFAULTS["mcp_connect_s"],
            "read_s": DEFAULTS.get("http_timeout_s", 30),  # not defined in defaults, fallback
            "per_source_total_s": DEFAULTS.get("http_total_timeout_s", 60),
            "mcp_call_s": DEFAULTS["mcp_call_s"],
        },
    }

    # ------------------------------------------------------------------- #
    # 8️⃣ Warnings if no sources survived.
    # ------------------------------------------------------------------- #
    warnings: List[str] = []
    if not active_job_sources:
        warnings.append(
            "no active job sources after applying include/exclude, eligibility, "
            "credential, and access checks"
        )

    return {
        "active_job_sources": active_job_sources,
        "source_reasoning": reasoning,
        "source_access": source_access,
        "mcp_servers_required": mcp_servers_required,
        "preferred_query_mode": preferred_query_mode,
        "scrape_config": scrape_config,
        "pipeline_warnings": warnings,
    }