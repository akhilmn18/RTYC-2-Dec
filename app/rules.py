"""Fixed rules. Statuses, origin counting, conflict flags and positions are decided
here, in code, so the model cannot talk its way to a better-looking answer.

Statuses:
  STRONG        -> Validated      2+ independent origins agree, each with a page
  THIN          -> Partly backed  1 origin only, or every claim is older than OLD_DATA_YEARS
  CONFLICTED    -> Disputed       same measure, numbers > CONFLICT_RATIO apart, or opposite conclusions
  MISSING       -> No data        no sourced claim, even after a retry
  NOT_COVERING  -> Not covering   removed or marked by the user
"""
import datetime as _dt
import re
from typing import Dict, List, Optional, Tuple

from . import config

STATUS_LABEL = {
    "STRONG": "Validated",
    "THIN": "Partly backed",
    "CONFLICTED": "Disputed",
    "MISSING": "No data",
    "NOT_COVERING": "Not covering",
}

# ---------------------------------------------------------------- numbers

_SCALE = [
    (r"lakh\s*crore|lakh\s*cr", 1e12),
    (r"trillion|tn\b", 1e12),
    (r"billion|bn\b|b\b", 1e9),
    (r"crore|cr\b", 1e7),
    (r"million|mn\b|mio\b|m\b", 1e6),
    (r"lakh|lac\b", 1e5),
    (r"thousand|k\b", 1e3),
]
_CURRENCY = [
    (r"\$|\busd\b|dollar", "USD"),
    (r"₹|\binr\b|\brs\.?(?=\s|\d)|rupee", "INR"),
    (r"€|\beur\b|\beuros?\b", "EUR"),
    (r"£|\bgbp\b|\bpounds?\b", "GBP"),
]
_NUM = re.compile(r"(\d[\d,]*\.?\d*)")


def parse_value(value: Optional[str]) -> Optional[Tuple[float, str]]:
    """'$6 billion' -> (6e9, 'USD'); '₹9,000 crore' -> (9e10, 'INR'); '60-75%' -> (67.5, '%').
    Returns None when there is no number."""
    if not value or value.strip() in {"-", "—", "n/a", "N/A"}:
        return None
    v = value.lower().replace("–", "-").replace("—", "-")
    nums = [float(n.replace(",", "")) for n in _NUM.findall(v) if n.replace(",", "").replace(".", "")]
    if not nums:
        return None
    # A range like 60-75 becomes its midpoint. Ignore a trailing year in "$6B (2025)".
    nums = [n for n in nums if not (1900 <= n <= 2100 and len(nums) > 1)] or nums
    amount = (nums[0] + nums[1]) / 2 if len(nums) >= 2 and re.search(r"\d\s*(-|to)\s*\d", v) else nums[0]
    if "%" in v or "percent" in v:
        return amount, "%"
    kind = "count"
    for pat, cur in _CURRENCY:
        if re.search(pat, v):
            kind = cur
            break
    for pat, mult in _SCALE:
        if re.search(r"(\d|\s)(" + pat + r")", v):
            amount *= mult
            break
    return amount, kind


def ratio(a: float, b: float) -> float:
    lo, hi = sorted([abs(a), abs(b)])
    if lo == 0:
        return float("inf") if hi else 1.0
    return hi / lo


def flag_pairs(claims: List[dict]) -> List[dict]:
    """Every pair of usable claims on the same unit that is more than CONFLICT_RATIO apart."""
    parsed = [(c, parse_value(c.get("value"))) for c in claims]
    parsed = [(c, p) for c, p in parsed if p]
    out = []
    for i in range(len(parsed)):
        for j in range(i + 1, len(parsed)):
            (a, pa), (b, pb) = parsed[i], parsed[j]
            if pa[1] != pb[1]:
                continue
            r = ratio(pa[0], pb[0])
            if r > config.CONFLICT_RATIO:
                out.append({"a": a["id"], "b": b["id"], "ratio": round(r, 2)})
    return out


# ---------------------------------------------------------------- origins

_SUFFIX = re.compile(
    r"\b(the|inc|incorporated|ltd|limited|pvt|private|llp|llc|corp|corporation|co|company|"
    r"group|report|reports|research|survey|study|analysis|data|estimates?)\b"
)


def norm_origin(origin: Optional[str], sources: Optional[List[dict]] = None) -> str:
    """Five pages quoting one report count as one origin."""
    o = (origin or "").lower()
    o = re.sub(r"\(.*?\)", " ", o)
    o = re.sub(r"[^a-z0-9 ]", " ", o)
    o = _SUFFIX.sub(" ", o)
    o = re.sub(r"\s+", " ", o).strip()
    if not o or o in {"unknown", "na", "n a", "none"}:
        if sources:
            return (sources[0].get("domain") or "unknown").lower()
        return "unknown"
    return o


def year_of(c: dict) -> Optional[int]:
    m = re.search(r"(19|20)\d{2}", str(c.get("year") or ""))
    return int(m.group(0)) if m else None


def is_old(c: dict, now_year: Optional[int] = None) -> bool:
    y = year_of(c)
    now_year = now_year or _dt.date.today().year
    return y is not None and y < now_year - config.OLD_DATA_YEARS


def usable(claims: List[dict]) -> List[dict]:
    """Evidence needs a page. Flagged claims (group generalisations, or claims the checker
    labelled as not answering the question) never count."""
    return [c for c in claims if c.get("sourced") and not c.get("flag")]


# ---------------------------------------------------------------- status

def part_status(
    claims: List[dict],
    labelled_pairs: List[dict],
    opposed: List[dict],
    not_covering: bool = False,
    now_year: Optional[int] = None,
) -> str:
    if not_covering:
        return "NOT_COVERING"
    ok = usable(claims)
    if not ok:
        return "MISSING"
    ok_ids = {c["id"] for c in ok}
    real = [p for p in labelled_pairs if p.get("label", "REAL") == "REAL" and p["a"] in ok_ids and p["b"] in ok_ids]
    opp = [o for o in opposed if set(o.get("a", [])) & ok_ids and set(o.get("b", [])) & ok_ids]
    if real or opp:
        return "CONFLICTED"
    recent = [c for c in ok if not is_old(c, now_year)]
    origins = {norm_origin(c.get("origin"), c.get("sources")) for c in recent}
    if len(origins) >= 2:
        return "STRONG"
    return "THIN"


def merge_labels(flagged: List[dict], model_labels: List[dict]) -> List[dict]:
    """A pair the code flags and the model skips stays REAL."""
    by_key = {}
    for m in model_labels or []:
        a, b = m.get("a"), m.get("b")
        if a and b:
            by_key[frozenset([a, b])] = m
    out = []
    for p in flagged:
        m = by_key.get(frozenset([p["a"], p["b"]]))
        label = (m or {}).get("label", "REAL")
        label = "EXPLAINED" if str(label).upper() == "EXPLAINED" else "REAL"
        out.append({**p, "type": label, "label": label, "why": (m or {}).get("why", "")})
    return out


# ---------------------------------------------------------------- positions

def _cluster(claims: List[dict]) -> List[List[dict]]:
    vals = sorted(((parse_value(c["value"])[0], c) for c in claims), key=lambda x: x[0])
    groups: List[List[Tuple[float, dict]]] = []
    for v, c in vals:
        if groups and ratio(groups[-1][0][0], v) <= config.CONFLICT_RATIO:
            groups[-1].append((v, c))
        else:
            groups.append([(v, c)])
    return [[c for _, c in g] for g in groups]


def _position(pid: str, group: List[dict], tag: str, why: str) -> dict:
    first = group[0]
    urls = {s["url"] for c in group for s in c.get("sources", [])}
    origins = {norm_origin(c.get("origin"), c.get("sources")) for c in group}
    who = ", ".join(sorted({c.get("origin") or "Unknown" for c in group}))
    measure = ", ".join(x for x in [first.get("scope"), first.get("year")] if x and x != "-")
    return {
        "id": pid,
        "value": first.get("value") or first.get("text", ""),
        "is_text": not first.get("value"),
        "measure": measure,
        "who": who,
        "type": first.get("type") or "News",
        "claims": [c["id"] for c in group],
        "pages": len(urls),
        "origins": len(origins),
        "why": why,
        "tag": tag,
    }


def build_positions(claims: List[dict], pairs: List[dict], opposed: List[dict]) -> List[dict]:
    """Claims within CONFLICT_RATIO of each other on the same unit form one position.
    Claims linked only by EXPLAINED pairs become their own position, tagged EXPLAINED."""
    ok = usable(claims)
    by_id = {c["id"]: c for c in ok}
    real_ids = set()
    why_by_id: Dict[str, str] = {}
    for p in pairs:
        if p["a"] in by_id and p["b"] in by_id:
            if p["type"] == "REAL":
                real_ids |= {p["a"], p["b"]}
            for k in (p["a"], p["b"]):
                if p.get("why"):
                    why_by_id.setdefault(k, p["why"])
    groups: List[Tuple[List[dict], str]] = []
    kinds: Dict[str, List[dict]] = {}
    for c in ok:
        pv = parse_value(c.get("value"))
        if pv:
            kinds.setdefault(pv[1], []).append(c)
    for kind_claims in kinds.values():
        clusters = _cluster(kind_claims)
        if len(clusters) < 2:
            continue
        for g in clusters:
            tag = "REAL" if any(c["id"] in real_ids for c in g) else "EXPLAINED"
            groups.append((g, tag))
    if any(t == "REAL" for _, t in groups):
        # Figures on another unit (say, revenue in INR next to GMV in USD) are listed, tagged Explained.
        used = {c["id"] for g, _ in groups for c in g}
        for kind_claims in kinds.values():
            rest = [c for c in kind_claims if c["id"] not in used]
            if rest and len(_cluster(rest)) == 1:
                groups.append((rest, "EXPLAINED"))
    if not any(t == "REAL" for _, t in groups):
        groups = []
        for o in opposed:
            for side in ("a", "b"):
                g = [by_id[i] for i in o.get(side, []) if i in by_id]
                if g:
                    groups.append((g, "REAL"))
                    for c in g:
                        why_by_id.setdefault(c["id"], o.get("why", ""))
    groups.sort(key=lambda x: (x[1] != "REAL", -len(x[0]), -len({s["url"] for c in x[0] for s in c.get("sources", [])})))
    groups = groups[:4]
    out = []
    for i, (g, tag) in enumerate(groups):
        why = next((why_by_id[c["id"]] for c in g if why_by_id.get(c["id"])), "")
        out.append(_position(chr(65 + i), g, tag, why))
    return out


def spread(positions: List[dict]) -> Optional[float]:
    vals = []
    for p in positions:
        if p["tag"] != "REAL" or p.get("is_text"):
            continue
        pv = parse_value(p["value"])
        if pv:
            vals.append(pv)
    if len(vals) < 2:
        return None
    kind = vals[0][1]
    same = [v for v, k in vals if k == kind]
    return round(max(same) / min(same), 1) if len(same) >= 2 and min(same) > 0 else None


def evidence_line(status: str, claims: List[dict], positions: List[dict], retried: bool) -> str:
    ok = usable(claims)
    origins = {norm_origin(c.get("origin"), c.get("sources")) for c in ok}
    pages = {s["url"] for c in ok for s in c.get("sources", [])}
    if status == "NOT_COVERING":
        return "Not covering"
    if status == "MISSING":
        return "Nothing sourced after %d searches" % (3 if retried else 2)
    if status == "CONFLICTED":
        sp = spread(positions)
        n = len([p for p in positions if p["tag"] == "REAL"]) or len(positions)
        return "%d positions%s" % (n, ", %sx apart" % sp if sp else "")
    if status == "THIN" and len(origins) <= 1:
        line = "1 origin"
    else:
        line = "%d independent origins" % len(origins)
    if len(pages) > len(origins) and len(origins) == 1 and len(pages) >= 3:
        line = "%d pages, all from 1 origin" % len(pages)
    return line
