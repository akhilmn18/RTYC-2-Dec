"""FastAPI server: API, server-sent events and the static front end."""
import asyncio
import json
import re
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import brief as briefs
from . import config, exporter, gemini, pipeline
from .guardrails import screen_topic

app = FastAPI(title="Factored!")
STATIC = config.ROOT / "static"


class NewRun(BaseModel):
    topic: str
    purpose: Optional[str] = ""
    depth: Optional[str] = "standard"
    context: Optional[dict] = None


class Check(BaseModel):
    topic: str


class BriefIn(BaseModel):
    topic: str
    answers: dict = {}
    notes: Optional[str] = ""


class PlanEdit(BaseModel):
    add: List[str] = []
    remove: List[str] = []
    not_covering: List[str] = []
    restore: List[str] = []


class Decision(BaseModel):
    part_id: str
    choice: str
    position_id: Optional[str] = None


class Approval(BaseModel):
    approved: List[str] = []
    excluded: List[str] = []


def _run(run_id: str) -> dict:
    run = pipeline.get_run(run_id)
    if not run:
        raise HTTPException(404, "No such run.")
    return run


@app.get("/api/info")
async def info():
    return {"mock": config.MOCK, "model": "mock (sample data)" if config.MOCK else config.MODEL}


@app.post("/api/runs")
async def create(body: NewRun):
    topic = (body.topic or "").strip()
    if len(topic) < 3:
        raise HTTPException(400, "Type a topic first.")
    reason = screen_topic(topic + " " + (body.purpose or ""))
    if reason:
        raise HTTPException(400, "Factored! won't research this. %s" % reason)
    if not briefs.is_checked(topic):
        raise HTTPException(409, "Answer the brief questions first, so research goes in the direction you want.")
    ctx = body.context or {}
    if not ctx.get("confirmed"):
        raise HTTPException(409, "Confirm the research brief before research starts.")
    ctx["confirmed_at"] = pipeline.now()
    purpose = body.purpose or " · ".join(x for x in [ctx.get("purpose"), ctx.get("audience")] if x)
    run = pipeline.new_run(topic[:300], purpose[:200], body.depth or "standard", ctx)
    return {"run_id": run["id"]}


@app.post("/api/check")
async def check(body: Check):
    topic = (body.topic or "").strip()
    if len(topic) < 3:
        raise HTTPException(400, "Type a topic first.")
    try:
        return await briefs.check(topic[:300])
    except gemini.ModelError as e:
        raise HTTPException(502, "The model could not check this topic: %s" % e)


@app.post("/api/brief")
async def draft_brief(body: BriefIn):
    try:
        return await briefs.draft(body.topic.strip()[:300], body.answers or {}, (body.notes or "")[:400])
    except ValueError as e:
        raise HTTPException(409, str(e))
    except gemini.ModelError as e:
        raise HTTPException(502, "The model could not draft the brief: %s" % e)


@app.get("/api/runs/{run_id}")
async def get(run_id: str):
    return pipeline.public(_run(run_id))


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, start: int = 0):
    run = _run(run_id)

    async def gen():
        i = start
        c = pipeline.cond(run_id)
        while True:
            while i < len(run["events"]):
                yield "data: %s\n\n" % json.dumps(run["events"][i], ensure_ascii=False)
                i += 1
            try:
                async with c:
                    await asyncio.wait_for(c.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield ": ping\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _guard(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.patch("/api/runs/{run_id}/plan")
async def plan(run_id: str, body: PlanEdit):
    run = _run(run_id)
    _guard(pipeline.edit_plan, run, body.add, body.remove, body.not_covering, body.restore)
    return pipeline.public(run)


@app.post("/api/runs/{run_id}/start")
async def start(run_id: str):
    run = _run(run_id)
    _guard(pipeline.start, run)
    return pipeline.public(run)


@app.post("/api/runs/{run_id}/decisions")
async def decide(run_id: str, body: Decision):
    run = _run(run_id)
    try:
        dec = await pipeline.decide(run, body.part_id, body.choice, body.position_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"decision": dec, "run": pipeline.public(run)}


@app.post("/api/runs/{run_id}/approve")
async def approve(run_id: str, body: Approval):
    run = _run(run_id)
    _guard(pipeline.approve, run, body.approved, body.excluded)
    return pipeline.public(run)


@app.post("/api/runs/{run_id}/stop")
async def stop(run_id: str):
    run = _run(run_id)
    pipeline.stop(run)
    return pipeline.public(run)


@app.get("/api/runs/{run_id}/preview")
async def preview(run_id: str):
    run = _run(run_id)
    return {"html": exporter.md_to_html(exporter.to_markdown(run))}


@app.get("/api/runs/{run_id}/export")
async def export(run_id: str, format: str = Query("md")):
    run = _run(run_id)
    if not pipeline.export_ready(run):
        raise HTTPException(409, "Approve or exclude every part before exporting.")
    run["state"] = "exported"
    pipeline.save(run)
    name = re.sub(r"[^a-z0-9]+", "-", run["topic"].lower()).strip("-")[:50] or "research"
    if format == "md":
        return PlainTextResponse(exporter.to_markdown(run), media_type="text/markdown",
                                 headers={"Content-Disposition": 'attachment; filename="%s.md"' % name})
    if format == "docx":
        return Response(exporter.to_docx(run),
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="%s.docx"' % name})
    if format == "pdf":
        return HTMLResponse(exporter.to_print_html(run))
    if format == "txt":
        return PlainTextResponse(exporter.to_markdown(run))
    raise HTTPException(400, "format must be md, docx or pdf")


_BASELINE = {}


@app.get("/api/baseline")
async def baseline(q: str):
    q = q.strip()[:300]
    if q in _BASELINE:
        return _BASELINE[q]
    if config.MOCK:
        out = {"mock": True, "text": (
            "The quick commerce market in India is booming, valued at around $6 billion in 2025 and growing about 70% a year. "
            "Consumers love the convenience of 10-minute delivery, and the major players are expected to become profitable by 2027 "
            "as order volumes rise. The sector's outlook is very strong."), "sources": 3}
    else:
        try:
            res = await gemini.plain(pipeline.BASELINE.format(q=q))
            out = {"mock": False, "text": res["text"], "sources": len(res["chunks"])}
        except Exception as e:
            out = {"mock": False, "text": "", "error": str(e), "sources": 0}
    _BASELINE[q] = out
    return out


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
@app.get("/brief")
@app.get("/run/{rest:path}")
def index(rest: str = ""):
    return FileResponse(STATIC / "index.html")
