"""Role & Query Normalizer (Phase 1).

Implements the deterministic pipeline from `1.RoleQueryNormalizer_Prompting.MD`.
All functions are pure, type‑annotated, logged and protected against bad input.
The module exposes a single `run_normalizer(view: dict) -> dict` function which
is imported by `wrappers.py` via `importlib` (the file name starts with a digit).
"""

import logging
import re
import json
from pathlib import Path

from typing import Dict, List, Tuple

import yaml

from .llm_client import generate_text, selected_provider

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Helper – decide which LLM provider to call based on .env flags.
# --------------------------------------------------------------------------- #
def _choose_llm_provider():
    """
    Returns a tuple *(provider_name, call_function)*.

    Takes no parameters; provider settings are read from the environment.

    * ``provider_name`` – "groq", "gemini" or "none".
    * ``call_function`` – a callable that accepts a prompt string and returns
      the raw JSON response.
    """
    provider, _ = selected_provider()
    if provider == "none":
        return provider, lambda _prompt: json.dumps({"expansion": "unknown", "category": "other"})
    return provider, lambda _prompt: generate_text(
        _prompt,
        system_prompt="Return only valid JSON with expansion and category fields.",
        temperature=0,
    )


# ---------------------------------------------------------------------------
# Load static resources (YAML) – defensive; missing files yield empty dicts.
# ---------------------------------------------------------------------------
def _load_yaml(relative_path: str) -> Dict:
    """Load a normalizer resource from the path relative to this module."""
    try:
        full = Path(__file__).parent / relative_path
        with open(full, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError) as exc:
        log.error("Failed to load normalizer resource %s: %s", relative_path, type(exc).__name__)
        raise RuntimeError(f"Unable to load normalizer resource: {relative_path}") from exc

_SYNONYM_MAP = _load_yaml("data/synonym_map.yaml")
_CATEGORY_ALIASES = _load_yaml("data/category_aliases.yaml")
_SENIORITY_MAP = _load_yaml("data/seniority_map.yaml")

PROTECTED_TOKENS = {"c++", "c#", "f#", ".net", "node.js", "vue.js", "react.js", "ci/cd"}

# ---------------------------------------------------------------------------
# Helper functions – each returns a pure value and logs important steps.
# ---------------------------------------------------------------------------
def _unicode_normalize(txt: str) -> str:
    """Normalize whitespace and Unicode text in ``txt``."""
    if not isinstance(txt, str):
        raise TypeError("Input must be a string")
    from unicodedata import normalize
    normalized = normalize("NFKC", txt)
    return re.sub(r"\s+", " ", normalized).strip()

def _protect_tokens(txt: str) -> str:
    """Replace protected technology tokens found in ``txt`` with placeholders."""
    for token in sorted(PROTECTED_TOKENS, key=len, reverse=True):
        placeholder = token.replace(".", "_").replace("/", "_")
        txt = re.sub(re.escape(token), placeholder, txt, flags=re.IGNORECASE)
    return txt

def _strip_punctuation(txt: str) -> str:
    """Replace punctuation in ``txt`` with spaces."""
    return re.sub(r"[^a-z0-9\s]", " ", txt, flags=re.IGNORECASE)

def _extract_seniority(title: str) -> str:
    """Find the configured seniority level expressed in ``title``."""
    for entry in _SENIORITY_MAP.get("seniority", []):
        if re.search(entry.get("pattern", ""), title, flags=re.IGNORECASE):
            return entry.get("level", "unspecified")
    return "unspecified"

def _extract_domain(title: str) -> Tuple[str, List[str]]:
    """Infer a role domain and unresolved ambiguity tokens from ``title``."""
    clean = re.sub(r"[^a-z\s]", " ", title.lower())
    tokens = clean.split()
    scores = {cat: 0 for cat in [
        "engineering","data","product","design","it","business","sales",
        "marketing","hr","finance","leadership","operations","customer_support",
        "legal","healthcare","education","government","other"]}
    ambiguities: List[str] = []
    for phrase, cat in _CATEGORY_ALIASES.items():
        if " " in phrase and phrase in clean:
            scores[cat] += 2
    for token in tokens:
        matched = [cat for phrase, cat in _CATEGORY_ALIASES.items() if phrase == token]
        if matched:
            for cat in matched:
                scores[cat] += 1
        elif token == "analyst":
            ambiguities.append(token)
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        best = "unspecified"
    return best, ambiguities

def _resolve_pm(title: str, description: str) -> Tuple[str, List[str]]:
    """Disambiguate ``PM`` in ``title`` using role cues from ``description``."""
    if "pm" not in title.lower():
        return "unspecified", []
    product_hits = sum(k in description.lower() for k in ["agile","scrum","backlog","roadmap","user stories"])
    project_hits = sum(k in description.lower() for k in ["budget","timeline","milestone","gantt","stakeholder"])
    if product_hits >= 2 and product_hits > project_hits:
        return "product", []
    if project_hits >= 2 and project_hits > product_hits:
        return "business", []
    return "business", ["pm"]

def _expand_synonyms(tokens: List[str]) -> List[str]:
    """Return unique forward and reverse synonym expansions for ``tokens``."""
    syns: List[str] = []
    for tok in tokens:
        for exp in _SYNONYM_MAP.get(tok, []):
            if exp not in syns:
                syns.append(exp)
        for key, vals in _SYNONYM_MAP.items():
            if tok in vals and key not in syns:
                syns.append(key)
    return syns[:6]

def _generate_queries(base: str, seniority: str, syns: List[str], location: str, remote: bool) -> List[str]:
    """Build search queries from the role, seniority, synonyms, and location preferences."""
    qs = [base]
    if seniority != "unspecified" and not re.match(
        rf"^{re.escape(seniority)}\b", base, flags=re.IGNORECASE
    ):
        qs.append(f"{seniority} {base}")
    qs.extend(syns[:3])
    if location and not remote:
        qs.append(f"{base} {location}")
    if remote:
        qs.append(f"{base} remote")
    seen = set()
    uniq: List[str] = []
    for q in qs:
        if q not in seen:
            uniq.append(q)
            seen.add(q)
        if len(uniq) >= 8:
            break
    return uniq

def _classify_target_category(title: str, domain_flag: str) -> str:
    """Choose a category from aliases in ``title``, falling back to ``domain_flag``."""
    if title in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[title]
    longest = ""
    cat = ""
    for phrase, c in _CATEGORY_ALIASES.items():
        if phrase in title and len(phrase) > len(longest):
            longest, cat = phrase, c
    if longest:
        return cat
    for tok in title.split():
        if tok in _CATEGORY_ALIASES:
            return _CATEGORY_ALIASES[tok]
    if domain_flag != "unspecified":
        return domain_flag
    return "other"

# --------------------------------------------------------------------------- #
# LLM fallback – now routes to the selected provider.
# --------------------------------------------------------------------------- #
def llm_fallback(token: str) -> tuple[str, str]:
    """
    Deterministic fallback that forwards the request to the chosen LLM
    (GROQ, Gemini or the original stub) and returns ``(expansion, category)``.

    ``token`` is the role title or phrase whose expansion and category are requested.
    """
    provider, call = _choose_llm_provider()
    log.info("LLM fallback selected provider: %s", provider)

    # Build the same system‑prompt used in the original spec.
    system_prompt = (
        "You are a job‑title expansion assistant. Return JSON only:\n"
        '{"expansion": "<expanded title or \"unknown\">", "category": "<one of the canonical categories>"}\n'
        "If you do not know, use \"unknown\" / \"other\"."
    )
    full_prompt = f"{system_prompt}\nToken: {token}"
    raw = call(full_prompt)

    # The stub (and any real provider) should return JSON text.
    try:
        data = json.loads(raw)
        return data.get("expansion", "unknown"), data.get("category", "other")
    except Exception:
        # If the provider returns malformed output, fall back to the deterministic case.
        log.warning("LLM provider %s returned non‑JSON output.", provider)
        return "unknown", "other"

# ---------------------------------------------------------------------------
# Public API – called by the wrapper.
# ---------------------------------------------------------------------------
def run_normalizer(view: Dict) -> Dict:
    """Normalize role and query data supplied in ``view`` for downstream steps."""
    raw_title = view.get("raw_role_title", "")
    raw_desc = view.get("raw_description", "")
    prefs = view.get("user_preferences", {})
    if not raw_title:
        raise ValueError("raw_role_title must be a non‑empty string")
    # 0️⃣ hygiene
    title = _unicode_normalize(raw_title)
    desc = _unicode_normalize(raw_desc)
    # 1️⃣ normalisation & protection
    title = title.lower().replace("&", " and ").replace("/", " ").replace("|", " ")
    title = _protect_tokens(title)
    title = re.sub(r"\s*\((?:remote|hybrid|onsite)\)\s*$", "", title, flags=re.IGNORECASE)
    title = re.sub(
        r"\s+-\s+.*\b(?:incorporated|corporation|corp|llc|ltd|limited|company)\b.*$",
        "",
        title,
        flags=re.IGNORECASE,
    )
    title = _strip_punctuation(title)
    title = re.sub(r"\b(contract|c2c|w2|1099|temp|freelance|part time|full time)\b", "", title)
    title = re.sub(r"\b(remote|hybrid|onsite)\b", "", title)
    title = re.sub(r"\s+", " ", title).strip()
    # 2️⃣ seniority
    seniority = _extract_seniority(title)
    # 3️⃣ domain + pm
    domain, amb = _extract_domain(title)
    pm_dom, pm_amb = _resolve_pm(title, desc)
    if pm_amb:
        amb.extend(pm_amb)
    if pm_dom != "unspecified":
        domain = pm_dom
    # 4️⃣ synonyms
    tokens = title.split()
    synonyms = _expand_synonyms(tokens)
    # 5️⃣ queries
    location = prefs.get("location", "")
    remote = prefs.get("remote", False)
    queries = _generate_queries(title, seniority, synonyms, location, remote)
    # 6️⃣ target category (LLM fallback if needed)
    target = _classify_target_category(title, domain)
    if target == "other" and "unknown" not in synonyms:
        exp, cat = llm_fallback(title)
        if cat != "other":
            target = cat
        if exp != "unknown":
            synonyms.append(exp)
    flags = {"seniority": seniority, "domain": domain, "ambiguities": amb}
    return {
        "normalized_role_title": title,
        "expanded_synonyms": synonyms,
        "search_queries": queries,
        "flags": flags,
        "target_category": target,
    }
