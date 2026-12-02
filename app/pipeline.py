"""The harness loop.

plan -> (human edits plan) -> search main + counter -> extract claims -> check (code flags,
model labels) -> status (code) -> retry gaps -> pause on every dispute (human decides)
-> re-run dependent parts -> write -> (human approves) -> export
"""
import asyncio
import datetime as dt
import json
import re
import uuid
from typing import Any, Dict, List, Optional

from . import config, rules
from .brief import as_prompt, scope_flag
from .guardrails import NEUTRAL_RULES, flag_group_generalisation
from .model import get_model

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

RUNS: Dict[str, dict] = {}
_CONDS: Dict[str, asyncio.Condition] = {}
_LOCKS: Dict[str, asyncio.Lock] = {}
_TASKS: Dict[str, List[asyncio.Task]] = {}


def now() -> str:
    return dt.datetime.now(IST).isoformat(timespec="seconds")


# ================================================================ prompts

PLAN = """You are planning a research project BEFORE any search happens.
Topic: {topic}
Purpose: {purpose}

Break the topic into exactly {n} parts. Each part is one sub-question that public, sourced evidence could answer.
For each part give:
- "id": "p1", "p2", ...
- "name": 2 to 5 words
- "q": the sub-question, one sentence
- "why": why it matters for the purpose, one short sentence
- "best": the best kind of evidence (for example "Government statistics", "Company filings", "Industry research reports", "Academic studies", "Surveys")
- "depends_on": ids of other parts whose answer this part relies on (can be empty)
- "scope_note": "" for almost every part. Only if a research brief is given AND this part's main subject is one of the listed OUT OF SCOPE items, copy that item word for word
If a research brief is given, every part must serve its purpose and focus, and no part may cover an out-of-scope item.
{rules}
Return JSON: {{"parts": [ ... ]}}"""

ANGLES = {
    "main": "Look for primary evidence first: official statistics, regulatory filings, annual reports and established research firms.",
    "counter": "Look for evidence that could contradict the obvious answer: other estimates, critics, different definitions of the measure, independent or smaller studies.",
    "retry": "Earlier searches found little. Try other source types: government portals, academic papers, trade associations, regulator documents, earnings call transcripts.",
    "retry2": "Two searches found little. Try specialist sources: industry associations, conference talks by company executives, data journalism, international bodies.",
    "deeper": "Sources disagree on this. Find more independent sources that measure the same thing, and anything that explains why the numbers differ (year, definition, method, who paid for the study). Known positions: {context}",
}

SEARCH = """Research question: {q}
Wider topic: {topic}
{angle}

Use Google Search. Write only facts you found on web pages in THIS search. One claim per line, exactly in this format:
CLAIM: <one-sentence claim> || VALUE: <the number with its unit, or -> || YEAR: <year the data refers to, or -> || SCOPE: <what exactly is measured, and where> || ORIGIN: <organisation that ORIGINALLY produced the figure or finding, not the site that repeated it> || TYPE: <Official|Filing|Research firm|News|Blog|Academic>

Write 3 to 8 lines and nothing else. Do not add anything from memory. If you found nothing relevant, write exactly: NONE
{rules}"""

ANALYZE = """You are checking evidence for one research question. Do not resolve disagreements; label them.
Question: {q}
Claims (each has a source page):
{claims}

Code flagged these pairs as more than {pct}% apart on the same unit:
{pairs}

For EACH flagged pair, label it:
- "REAL" if both measure the same thing (same measure, similar scope and period) and still disagree
- "EXPLAINED" if they measure different things (different metric, year, geography or definition); say what differs
Also list any pairs of claims that reach OPPOSITE conclusions even without numbers.
List the ids of claims that do NOT help answer the question (off-topic, or about something nearby but not what was asked) under "off_question".
Then answer the question in one or two plain sentences using ONLY these claims. If they disagree, say so and do not pick one. Never write "most sources say".
Also give one practical way a person could get better evidence for this question.
{rules}
Return JSON: {{"pairs": [{{"a": "c1", "b": "c3", "label": "REAL", "why": "..."}}], "opposed": [{{"a": ["c2"], "b": ["c5"], "why": "..."}}], "off_question": ["c4"], "answer": "...", "how_to_get": "..."}}"""

RERUN = """The user chose a direction for the research part "{dep_name}": {choice}.
Re-answer this dependent question using only its own claims, and note in one sentence where the user's choice changes the answer (or say it does not).
Question: {q}
Claims:
{claims}
Previous answer: {answer}
{rules}
Return JSON: {{"answer": "...", "note": "..."}}"""

WRITE = """Write the summary of a research report. One plain sentence per part, using ONLY the answer given for that part.
Do not add facts. Do not change numbers. Do not remove uncertainty. If a part has a user's chosen position, state that value and mention the main alternative.
Parts:
{parts}
{rules}
Return JSON: {{"summary": [{{"part": "p1", "text": "..."}}]}}"""

BASELINE = """Research this thoroughly and give me a clear answer with key numbers: {q}"""


# ================================================================ run store

def _path(run_id: str):
    return config.RUNS_DIR / ("%s.json" % run_id)


def save(run: dict) -> None:
    _path(run["id"]).write_text(json.dumps(run, ensure_ascii=False, indent=1))


def get_run(run_id: str) -> Optional[dict]:
    if run_id in RUNS:
        return RUNS[run_id]
    if not re.fullmatch(r"[a-z0-9\-]{4,40}", run_id or ""):
        return None
    p = _path(run_id)
    if p.exists():
        RUNS[run_id] = json.loads(p.read_text())
        return RUNS[run_id]
    return None


def cond(run_id: str) -> asyncio.Condition:
    if run_id not in _CONDS:
        _CONDS[run_id] = asyncio.Condition()
    return _CONDS[run_id]


async def emit(run: dict, ev: dict) -> None:
    ev = {**ev, "t": now()}
    run["events"].append(ev)
    if ev["type"] == "stage":
        run["stage"] = ev["stage"]
    save(run)
    c = cond(run["id"])
    async with c:
        c.notify_all()


def _spawn(run: dict, coro) -> None:
    task = asyncio.create_task(_guarded(run, coro))
    _TASKS.setdefault(run["id"], []).append(task)


async def _guarded(run: dict, coro) -> None:
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as e:  # surface every failure, never fail silently
        run["error"] = str(e)
        await emit(run, {"type": "error", "message": str(e)})


def new_run(topic: str, purpose: str, depth: str, context: Optional[dict] = None) -> dict:
    run_id = uuid.uuid4().hex[:10]
    n = config.PARTS_BY_DEPTH.get(depth, config.PARTS_DEFAULT)
    run = {
        "id": run_id, "topic": topic.strip(), "purpose": (purpose or "").strip(), "depth": depth, "n_parts": n,
        "created": now(), "mock": config.MOCK, "model": "mock (sample data)" if config.MOCK else config.MODEL,
        "state": "planning", "stage": "plan", "parts": [], "removed": [],
        "claims": {}, "queries": {}, "results": {}, "decisions": {}, "deeper": {},
        "approvals": {}, "brief": None, "context": context or None, "done": None, "error": None,
        "stats": {"calls": 0, "started": dt.datetime.now(IST).timestamp()},
        "events": [],
    }
    if config.MOCK:
        from .model import SAMPLE_TOPIC
        run["asked_topic"], run["topic"] = run["topic"], SAMPLE_TOPIC
    RUNS[run_id] = run
    save(run)
    _spawn(run, plan(run))
    return run


async def call(run: dict, kind: str, prompt: str, search: bool = False, ctx: Optional[dict] = None):
    run["stats"]["calls"] += 1
    if run.get("context"):
        prompt = as_prompt(run["context"]) + "\n" + prompt
    m = get_model(run)
    if search:
        return await m.search(prompt, kind, ctx or {})
    return await m.ask_json(prompt, kind, ctx or {})


# ================================================================ steps

def part_by_id(run: dict, pid: str) -> Optional[dict]:
    for p in run["parts"]:
        if p["id"] == pid:
            return p
    return None


def active_parts(run: dict) -> List[dict]:
    return [p for p in run["parts"] if not p.get("not_covering")]


async def plan(run: dict) -> None:
    await emit(run, {"type": "stage", "stage": "plan"})
    out = await call(run, "plan", PLAN.format(topic=run["topic"], purpose=run["purpose"] or "not given",
                                              n=run["n_parts"], rules=NEUTRAL_RULES))
    raw = out.get("parts", []) if isinstance(out, dict) else out
    parts = []
    for i, p in enumerate(raw[: run["n_parts"]]):
        parts.append({
            "id": "p%d" % (i + 1), "name": str(p.get("name", "Part %d" % (i + 1)))[:60],
            "q": str(p.get("q", "")), "why": str(p.get("why", "")), "best": str(p.get("best", "")),
            "depends_on_raw": p.get("depends_on") or [], "not_covering": False, "nc_reason": "", "added": False,
            "scope_flag": str(p.get("scope_note") or "").strip(),
        })
    # Map model ids onto our ids and drop self or unknown references.
    idmap = {str(p.get("id", "p%d" % (i + 1))): "p%d" % (i + 1) for i, p in enumerate(raw[: run["n_parts"]])}
    for p in parts:
        deps = [idmap.get(str(d)) for d in p.pop("depends_on_raw")]
        p["depends_on"] = sorted({d for d in deps if d and d != p["id"]})
    if not parts:
        raise RuntimeError("The planner returned no parts. Try rephrasing the topic.")
    for p in parts:  # code double-checks the model against the brief
        p["scope_flag"] = scope_flag(p, run.get("context") or {}, p["scope_flag"])
    run["parts"] = parts
    run["state"] = "plan_ready"
    await emit(run, {"type": "plan", "parts": parts})


def edit_plan(run: dict, add: List[str], remove: List[str], not_covering: List[str], restore: List[str]) -> None:
    if run["state"] != "plan_ready":
        raise ValueError("The plan is locked once research starts.")
    for q in add:
        q = q.strip()
        if q:
            pid = "p%d" % (max([int(p["id"][1:]) for p in run["parts"] + run["removed"]] + [0]) + 1)
            np = {"id": pid, "name": q[:48], "q": q, "why": "Added by you", "best": "Any public source",
                  "depends_on": [], "not_covering": False, "nc_reason": "", "added": True}
            np["scope_flag"] = scope_flag(np, run.get("context") or {})
            run["parts"].append(np)
    for pid in remove:
        p = part_by_id(run, pid)
        if p:
            run["parts"].remove(p)
            p["not_covering"], p["nc_reason"] = True, "Removed by you"
            run["removed"].append(p)
    for pid in not_covering:
        p = part_by_id(run, pid)
        if p:
            p["not_covering"], p["nc_reason"] = True, "Marked not covering by you"
    for pid in restore:
        p = part_by_id(run, pid)
        if p:
            p["not_covering"], p["nc_reason"] = False, ""
    save(run)


def start(run: dict) -> None:
    if run["state"] != "plan_ready":
        raise ValueError("Research has already started.")
    if not active_parts(run):
        raise ValueError("Every part is marked not covering. Keep at least one.")
    run["state"] = "researching"
    run["plan_locked_at"] = now()
    _spawn(run, research(run))


def _fields(line: str) -> Dict[str, str]:
    out = {}
    for chunk in line.split("||"):
        if ":" in chunk:
            k, v = chunk.split(":", 1)
            out[k.strip().upper().lstrip("-* ").strip()] = v.strip()
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", s or "")).strip().lower()


def extract_claims(run: dict, pid: str, angle: str, res: dict) -> List[dict]:
    """Model writes claim lines; code links each line to pages through grounding supports.
    A line no support points at is kept, shown, and marked unsourced."""
    claims = []
    chunks = res.get("chunks", [])
    supports = [(_norm(s["text"]), s["chunks"]) for s in res.get("supports", []) if s.get("text")]
    existing = sum(len(v) for v in run["claims"].values())
    for line in (res.get("text") or "").splitlines():
        if "CLAIM:" not in line.upper():
            continue
        f = _fields(line[line.upper().index("CLAIM:"):])
        text = f.get("CLAIM", "").strip()
        if not text:
            continue
        nline, ntext = _norm(line), _norm(text)
        idx = set()
        for st, ch in supports:
            if len(st) < 12:
                continue
            if st in nline or ntext in st or (len(ntext) > 30 and ntext[:40] in st):
                idx |= set(ch)
        srcs, seen = [], set()
        for i in sorted(idx):
            if 0 <= i < len(chunks) and chunks[i]["url"] not in seen:
                seen.add(chunks[i]["url"])
                srcs.append(chunks[i])
        val = f.get("VALUE", "-")
        existing += 1
        c = {
            "id": "c%d" % existing, "part": pid, "angle": angle, "text": text,
            "value": "" if val in ("-", "") else val, "year": "" if f.get("YEAR", "-") == "-" else f.get("YEAR", ""),
            "scope": f.get("SCOPE", ""), "origin": f.get("ORIGIN", ""), "type": f.get("TYPE", "News"),
            "sources": srcs, "sourced": bool(srcs), "flag": "",
        }
        if flag_group_generalisation(text):
            c["flag"] = "group_generalisation"
        claims.append(c)
    return claims


async def search_part(run: dict, part: dict, angle: str, sem: asyncio.Semaphore, context: str = "") -> None:
    async with sem:
        prompt = SEARCH.format(q=part["q"], topic=run["topic"], angle=ANGLES[angle].format(context=context), rules=NEUTRAL_RULES)
        res = await call(run, "search", prompt, search=True, ctx={"part": part["id"], "angle": angle})
    claims = extract_claims(run, part["id"], angle, res)
    run["claims"].setdefault(part["id"], []).extend(claims)
    run["queries"].setdefault(part["id"], []).extend(res.get("queries", []))
    await emit(run, {"type": "claims", "part": part["id"], "angle": angle, "items": claims, "queries": res.get("queries", [])})


def _claims_block(claims: List[dict]) -> str:
    return "\n".join(
        "%s: %s | value: %s | year: %s | scope: %s | origin: %s" % (c["id"], c["text"], c["value"] or "-", c["year"] or "-", c["scope"], c["origin"])
        for c in claims
    ) or "(none)"


async def analyze_part(run: dict, part: dict, sem: asyncio.Semaphore) -> None:
    claims = run["claims"].get(part["id"], [])
    ok = rules.usable(claims)
    flagged = rules.flag_pairs(ok)
    model_out: Dict[str, Any] = {}
    if len(ok) >= 2:
        pairs_txt = "\n".join("%s vs %s (%.2fx)" % (p["a"], p["b"], p["ratio"]) for p in flagged) or "(none)"
        async with sem:
            model_out = await call(run, "analyze", ANALYZE.format(
                q=part["q"], claims=_claims_block(ok), pairs=pairs_txt, pct=int(round((config.CONFLICT_RATIO - 1) * 100)),
                rules=NEUTRAL_RULES), ctx={"part": part["id"], "claims": ok, "flagged": flagged})
        if not isinstance(model_out, dict):
            model_out = {}
    # The model labels claims that don't answer the question; code then stops counting them.
    off = {str(i) for i in (model_out.get("off_question") or [])}
    if off:
        for c in claims:
            if c["id"] in off and not c.get("flag"):
                c["flag"] = "off_question"
        ok = rules.usable(claims)
    ok_ids = {c["id"] for c in ok}
    flagged = [p for p in flagged if p["a"] in ok_ids and p["b"] in ok_ids]
    pairs = rules.merge_labels(flagged, model_out.get("pairs", []))
    opposed = []
    for o in model_out.get("opposed", []) or []:
        a = [i for i in o.get("a", []) if i in ok_ids]
        b = [i for i in o.get("b", []) if i in ok_ids]
        if a and b and not set(a) & set(b):
            opposed.append({"a": a, "b": b, "why": o.get("why", "")})
    status = rules.part_status(claims, pairs, opposed)
    positions = rules.build_positions(claims, pairs, opposed) if status == "CONFLICTED" else []
    if status == "CONFLICTED" and len(positions) < 2:
        status = "STRONG" if len({rules.norm_origin(c["origin"], c["sources"]) for c in ok}) >= 2 else "THIN"
        positions = []
    if len(ok) == 1:
        answer = ok[0]["text"]
    elif not ok:
        answer = ""
    else:
        answer = model_out.get("answer") or ""
    prev = run["results"].get(part["id"], {})
    origins = sorted({rules.norm_origin(c["origin"], c["sources"]) for c in ok})
    pages = {s["url"] for c in ok for s in c["sources"]}
    all_pages = {s["url"] for c in claims for s in c["sources"]}
    run["results"][part["id"]] = {
        "id": part["id"], "status": status, "answer": answer, "pages": len(pages), "all_pages": len(all_pages),
        "origins": origins, "claims": len(claims), "sourced": len(ok), "retried": prev.get("retried", False),
        "rounds": prev.get("rounds", 0), "pairs": pairs, "opposed": opposed, "positions": positions,
        "how_to_get": model_out.get("how_to_get") or prev.get("how_to_get") or
        ("Look for %s directly; the queries we ran are listed." % (part.get("best") or "primary sources").lower()),
        "evidence": rules.evidence_line(status, claims, positions, prev.get("retried", False)),
        "rerun_note": prev.get("rerun_note", ""),
    }


async def research(run: dict) -> None:
    sem = asyncio.Semaphore(config.MAX_PARALLEL)
    parts = active_parts(run)
    await emit(run, {"type": "stage", "stage": "search"})
    await asyncio.gather(*[search_part(run, p, a, sem) for p in parts for a in ("main", "counter")])

    await emit(run, {"type": "stage", "stage": "check"})
    await asyncio.gather(*[analyze_part(run, p, sem) for p in parts])
    await emit(run, {"type": "status", "parts": [run["results"][p["id"]] for p in parts]})

    for rnd in range(1, max(1, config.MAX_RETRY)):
        need = [p for p in parts if run["results"][p["id"]]["status"] in (("MISSING", "THIN") if rnd == 1 else ("MISSING",))]
        if not need:
            break
        await emit(run, {"type": "stage", "stage": "retry"})
        angle = "retry" if rnd == 1 else "retry2"
        await asyncio.gather(*[search_part(run, p, angle, sem) for p in need])
        for p in need:
            run["results"][p["id"]]["retried"] = True
            run["results"][p["id"]]["rounds"] = rnd
        await asyncio.gather(*[analyze_part(run, p, sem) for p in need])
        await emit(run, {"type": "status", "parts": [run["results"][p["id"]] for p in parts]})

    await check_pending(run)


def pending(run: dict) -> List[str]:
    return [p["id"] for p in active_parts(run)
            if run["results"].get(p["id"], {}).get("status") == "CONFLICTED"
            and p["id"] not in run["decisions"]]


async def check_pending(run: dict) -> None:
    waiting = pending(run)
    if waiting:
        for pid in waiting:
            if not run["deeper"].get(pid, {}).get("running"):
                r = run["results"][pid]
                await emit(run, {"type": "contention", "part": pid, "positions": r["positions"], "pairs": r["pairs"]})
        run["state"] = "awaiting_decisions"
        await emit(run, {"type": "stage", "stage": "decide"})
        await emit(run, {"type": "paused", "waiting_on": waiting})
        return
    await write(run)


async def decide(run: dict, pid: str, choice: str, position: Optional[str]) -> dict:
    if run["state"] not in ("awaiting_decisions", "rerunning", "ready_for_review"):
        raise ValueError("Decisions can only be made after research has paused.")
    res = run["results"].get(pid)
    if not res or res["status"] != "CONFLICTED":
        raise ValueError("That part has no point of contention.")
    if choice not in ("pick", "keep_all", "deeper", "not_covering"):
        raise ValueError("Unknown choice.")
    part = part_by_id(run, pid)
    if choice == "deeper":
        run["decisions"].pop(pid, None)
        run["deeper"][pid] = {"running": True, "count": run["deeper"].get(pid, {}).get("count", 0) + 1}
        run["state"] = "awaiting_decisions"
        save(run)
        _spawn(run, go_deeper(run, part))
        return {"part": pid, "choice": "deeper"}
    if choice == "pick" and position not in {p["id"] for p in res["positions"]}:
        raise ValueError("Pick one of the listed positions.")
    dec = {"part": pid, "choice": choice, "position": position if choice == "pick" else None, "at": now(), "by": "user"}
    run["decisions"][pid] = dec
    part["decided_not_covering"] = choice == "not_covering"
    await emit(run, {"type": "decision_saved", **dec})
    _spawn(run, after_decision(run, pid))
    return dec


async def go_deeper(run: dict, part: dict) -> None:
    sem = asyncio.Semaphore(config.MAX_PARALLEL)
    res = run["results"][part["id"]]
    ctx = "; ".join("%s: %s (%s, %s)" % (p["id"], p["value"], p["measure"], p["who"]) for p in res["positions"])
    await emit(run, {"type": "stage", "stage": "search"})
    await search_part(run, part, "deeper", sem, context=ctx)
    await emit(run, {"type": "stage", "stage": "check"})
    await analyze_part(run, part, sem)
    run["deeper"][part["id"]]["running"] = False
    await emit(run, {"type": "status", "parts": [run["results"][part["id"]]]})
    lock = _LOCKS.setdefault(run["id"], asyncio.Lock())
    async with lock:
        await check_pending(run)


def _choice_text(run: dict, pid: str) -> str:
    dec = run["decisions"].get(pid)
    res = run["results"][pid]
    if not dec:
        return "no choice yet"
    if dec["choice"] == "pick":
        p = next(p for p in res["positions"] if p["id"] == dec["position"])
        alts = [x for x in res["positions"] if x["id"] != p["id"]]
        return "Position %s: %s (%s, %s). Alternatives kept: %s" % (
            p["id"], p["value"], p["measure"], p["who"], "; ".join("%s %s" % (a["id"], a["value"]) for a in alts))
    if dec["choice"] == "keep_all":
        return "keep all positions side by side: " + "; ".join("%s %s (%s)" % (p["id"], p["value"], p["measure"]) for p in res["positions"])
    return "marked not covering"


async def after_decision(run: dict, pid: str) -> None:
    lock = _LOCKS.setdefault(run["id"], asyncio.Lock())
    async with lock:
        deps = [p for p in active_parts(run) if pid in p.get("depends_on", [])
                and run["results"].get(p["id"], {}).get("status") not in (None, "MISSING")]
        if deps:
            run["state"] = "rerunning"
            await emit(run, {"type": "stage", "stage": "rerun"})
            run["pending_rerun"] = [p["id"] for p in deps]
            await emit(run, {"type": "rerun", "parts": [p["id"] for p in deps]})
            src = part_by_id(run, pid)
            for p in deps:
                r = run["results"][p["id"]]
                out = await call(run, "rerun", RERUN.format(
                    dep_name=src["name"], choice=_choice_text(run, pid), q=p["q"],
                    claims=_claims_block(rules.usable(run["claims"].get(p["id"], []))), answer=r["answer"], rules=NEUTRAL_RULES),
                    ctx={"part": p["id"], "source": pid, "choice": run["decisions"][pid]})
                if isinstance(out, dict) and out.get("answer"):
                    if r["status"] != "CONFLICTED":
                        r["answer"] = out["answer"]
                    r["rerun_note"] = out.get("note", "")
            run["pending_rerun"] = []
            await emit(run, {"type": "status", "parts": [run["results"][p["id"]] for p in deps]})
        await check_pending(run)


def final_status(run: dict, pid: str) -> str:
    p = part_by_id(run, pid)
    if p is None or p.get("not_covering"):
        return "NOT_COVERING"
    if p.get("decided_not_covering"):
        return "NOT_COVERING"
    return run["results"].get(pid, {}).get("status", "PENDING")


async def write(run: dict) -> None:
    run["state"] = "rerunning" if run["state"] == "rerunning" else run["state"]
    await emit(run, {"type": "stage", "stage": "write"})
    findings = []
    for p in active_parts(run):
        st = final_status(run, p["id"])
        r = run["results"].get(p["id"], {})
        if st in ("STRONG", "THIN", "CONFLICTED") and r.get("answer"):
            extra = (" User's choice: " + _choice_text(run, p["id"])) if st == "CONFLICTED" else ""
            findings.append({"part": p["id"], "q": p["q"], "answer": r["answer"] + extra})
    lines: Dict[str, str] = {}
    if findings:
        try:
            out = await call(run, "write", WRITE.format(parts=json.dumps(findings, ensure_ascii=False), rules=NEUTRAL_RULES),
                             ctx={"findings": findings})
            for s in (out or {}).get("summary", []):
                if s.get("part") and s.get("text"):
                    lines[s["part"]] = s["text"]
        except Exception as e:  # the report still gets written from the checked answers
            await emit(run, {"type": "error", "message": "Summary writer failed, using checked answers instead: %s" % e})
    summary, not_covered = [], []
    for p in run["parts"] + run["removed"]:
        st = final_status(run, p["id"])
        r = run["results"].get(p["id"], {})
        if st == "NOT_COVERING":
            reason = p.get("nc_reason") or ("Marked not covering at a decision" if p.get("decided_not_covering") else "Not covering")
            not_covered.append({"part": p["id"], "why": reason})
        elif st == "MISSING":
            summary.append({"part": p["id"], "status": "MISSING",
                            "text": "Could not be confirmed from public sources: %s" % p["q"]})
            not_covered.append({"part": p["id"], "why": "No data after %d searches" % (2 + r.get("rounds", 0))})
        else:
            label = st
            if st == "CONFLICTED" and run["decisions"].get(p["id"], {}).get("choice") == "pick":
                label = "YOUR_CALL"
            summary.append({"part": p["id"], "status": label, "text": lines.get(p["id"]) or r.get("answer", "")})
    run["brief"] = {"summary": summary, "not_covered": not_covered, "at": now()}
    run["state"] = "ready_for_review"
    await emit(run, {"type": "brief", **run["brief"]})
    counts = counters(run)
    all_ok = [c for v in run["claims"].values() for c in rules.usable(v)]
    run["done"] = {**{k.lower(): v for k, v in counts.items()},
                   "pages": len({s["url"] for c in all_ok for s in c["sources"]}),
                   "origins": len({rules.norm_origin(c["origin"], c["sources"]) for c in all_ok}),
                   "calls": run["stats"]["calls"],
                   "seconds": int(dt.datetime.now(IST).timestamp() - run["stats"]["started"])}
    await emit(run, {"type": "done", "summary": run["done"]})


def counters(run: dict) -> Dict[str, int]:
    c = {"VALIDATED": 0, "PARTLY": 0, "DISPUTED": 0, "NO_DATA": 0, "NOT_COVERING": 0}
    m = {"STRONG": "VALIDATED", "THIN": "PARTLY", "CONFLICTED": "DISPUTED", "MISSING": "NO_DATA", "NOT_COVERING": "NOT_COVERING"}
    for p in run["parts"] + run["removed"]:
        st = final_status(run, p["id"])
        if st in m:
            c[m[st]] += 1
    return c


def approve(run: dict, approved: List[str], excluded: List[str]) -> None:
    if run["state"] not in ("ready_for_review", "exported"):
        raise ValueError("Approve once the research is written.")
    for pid in approved:
        if final_status(run, pid) in ("MISSING", "NOT_COVERING"):
            raise ValueError("A gap cannot be approved as a finding.")
        run["approvals"][pid] = "approve"
    for pid in excluded:
        run["approvals"][pid] = "exclude"
    save(run)


def needs_approval(run: dict) -> List[str]:
    return [p["id"] for p in run["parts"] if final_status(run, p["id"]) in ("STRONG", "THIN", "CONFLICTED")]


def export_ready(run: dict) -> bool:
    return run["state"] in ("ready_for_review", "exported") and all(pid in run["approvals"] for pid in needs_approval(run))


def stop(run: dict) -> None:
    for t in _TASKS.get(run["id"], []):
        t.cancel()
    run["state"] = "stopped"
    run["events"].append({"type": "error", "message": "Stopped by you.", "t": now()})
    save(run)


def public(run: dict) -> dict:
    """Full state for the screen, with derived fields the UI needs."""
    out = {k: v for k, v in run.items() if k != "events"}
    out["final"] = {p["id"]: final_status(run, p["id"]) for p in run["parts"] + run["removed"]}
    out["counters"] = counters(run)
    out["pending"] = pending(run) if run["state"] in ("awaiting_decisions", "rerunning") else []
    out["needs_approval"] = needs_approval(run)
    out["export_ready"] = export_ready(run)
    out["n_events"] = len(run["events"])
    return out
