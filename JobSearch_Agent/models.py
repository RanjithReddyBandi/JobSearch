# models.py
"""Data models and constants for the JobSearch pipeline.

Models use Pydantic v2. The canonical category aliases are loaded from this
package's data directory so normalization and classification share one map.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field
import yaml

log = logging.getLogger(__name__)

with (Path(__file__).parent / "data" / "category_aliases.yaml").open(
    "r", encoding="utf-8"
) as _category_alias_file:
    CATEGORY_ALIASES: Dict[str, str] = yaml.safe_load(_category_alias_file) or {}

# ---------------------------------------------------------------------------
# Canonical enums / constants (mirrored from unifiedstateschema_Plan.MD)
# ---------------------------------------------------------------------------
CANONICAL_CATEGORIES = [
    "engineering",
    "data",
    "product",
    "design",
    "it",
    "business",
    "sales",
    "marketing",
    "hr",
    "finance",
    "leadership",
    "operations",
    "customer_support",
    "legal",
    "healthcare",
    "education",
    "government",
    "other",
]

# Ladder maps seniority string ? numeric rank. Used for scoring & comparisons.
SENIORITY_LADDER = {
    "intern": 0,
    "entry": 1,
    "junior": 2,
    "mid": 3,
    "senior": 4,
    "lead": 5,
    "principal": 6,
    "director": 7,
    "executive": 8,
}
SENIORITY_UNSPECIFIED = "unspecified"

TRUST_POINTS = {"high": 5, "medium": 4, "low": 2}
ACCESS_METHODS = ["mcp", "rest"]

# ---------------------------------------------------------------------------
# Core user-facing models
# ---------------------------------------------------------------------------
class UserPreferences(BaseModel):
    """Validated user configuration passed to the orchestrator.

    Defaults are applied by the model; the CLI (or a test) can supply a plain
    ``dict`` which will be validated here.
    """

    location: str = ""
    remote: bool = False
    salary: Optional[int] = Field(default=None, ge=0)
    date_window: int = Field(default=14, ge=1, le=90)
    max_results: int = Field(default=100, ge=1, le=500)
    country: str = "us"
    include_government: bool = False
    sources_include: List[str] = []
    sources_exclude: List[str] = []
    search_breadth: Literal["standard", "wide"] = "standard"
    max_active_sources: int = Field(default=8, ge=1, le=20)


class Flags(BaseModel):
    """Derived flags from the role normalizer.

    ``seniority`` and ``domain`` are either a valid entry from the respective
    ladders or ``unspecified``. ``ambiguities`` records tokens that could not be
    resolved uniquely (e.g. ``pm``).
    """

    seniority: str = SENIORITY_UNSPECIFIED
    domain: str = "unspecified"
    ambiguities: List[str] = []


class Job(BaseModel):
    """Raw scraped job record (pre-classification)."""

    job_id: str
    title: str
    company: str
    location: str = ""
    posted_date: Optional[str] = None  # ISO date (YYYY-MM-DD) or None
    description: str = ""
    url: str = ""
    source: str = ""  # registry id (e.g. adzuna_api)
    also_seen_on: List[str] = []
    salary: Optional[str] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    employment_type: Optional[str] = None
    seniority: Optional[str] = None
    description_truncated: bool = False


class ClassifiedJob(BaseModel):
    """Job after category / seniority classification."""

    job_id: str
    title: str
    company: str
    category: str  # must be in CANONICAL_CATEGORIES
    confidence: float = Field(ge=0, le=1)
    classification_source: str = "default"
    seniority: str = SENIORITY_UNSPECIFIED
    seniority_source: str = "none"


class SummarizedJob(BaseModel):
    """LLM-generated summary for a job."""

    job_id: str
    summary: str
    responsibilities: List[str] = []
    skills: List[str] = []
    seniority: str = SENIORITY_UNSPECIFIED
    employment_type: str = ""
    summary_source: str = "llm"
    prompt_version: str = ""

# ---------------------------------------------------------------------------
# Registry-related models (used by Source Discovery)
# ---------------------------------------------------------------------------
class AuthSpec(BaseModel):
    env: List[str] = []
    optional_env: List[str] = []
    pool: bool = False


class Eligibility(BaseModel):
    countries: Optional[List[str]] = None
    categories: List[str] = ["all"]
    wide_only: bool = False
    requires_company_list: bool = False
    company_list_key: Optional[str] = None
    requires_flag: Optional[str] = None


class McpMapping(BaseModel):
    server: str
    search_tool: str
    detail_tool: Optional[str] = None
    arg_map: Dict[str, str] = {}
    static_args: Dict[str, Any] = {}
    response_map: Dict[str, Any] = {}
    next_page_path: Optional[str] = None


class RestMapping(BaseModel):
    adapter: str
    base_url: Optional[str] = None
    static_headers: Dict[str, str] = {}
    params_static: Dict[str, str] = {}
    request: Optional[Dict[str, Any]] = None
    response_map: Optional[Dict[str, Any]] = None
    options: Dict[str, Any] = {}


class SourceSpec(BaseModel):
    id: str
    enabled: bool = True
    display_name: str = ""
    kind: Literal["aggregator", "ats_board", "government", "niche"] = "aggregator"
    trust: Literal["high", "medium", "low"] = "medium"
    access: List[Literal["mcp", "rest"]] = ["rest"]
    mcp: Optional[McpMapping] = None
    rest: Optional[RestMapping] = None
    auth: AuthSpec = AuthSpec()
    eligibility: Eligibility = Eligibility()
    limits: Dict[str, Any] = {}
    # Additional optional fields may be stored in ``extras``; they are ignored by the core.
    extras: Dict[str, Any] = {}

# Export symbols for ``from models import *`` convenience.
__all__ = [
    "CANONICAL_CATEGORIES",
    "CATEGORY_ALIASES",
    "SENIORITY_LADDER",
    "SENIORITY_UNSPECIFIED",
    "TRUST_POINTS",
    "ACCESS_METHODS",
    "UserPreferences",
    "Flags",
    "Job",
    "ClassifiedJob",
    "SummarizedJob",
    "AuthSpec",
    "Eligibility",
    "McpMapping",
    "RestMapping",
    "SourceSpec",
]
