"""Thin Gemini REST client. Search calls return text plus grounding (pages and the
text segments each page supports). JSON calls return parsed JSON."""
import asyncio
import json
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from . import config

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class ModelError(Exception):
    pass


def _message(r: httpx.Response) -> str:
    try:
        return r.json().get("error", {}).get("message", "") or r.text[:300]
    except ValueError:
        return r.text[:300]


async def _post(body: dict, timeout: float = 90.0) -> dict:
    """Tries the configured model, then the fallbacks when a model is retired or overloaded.
    Billing and quota problems are reported in plain words, never retried silently."""
    models = [config.MODEL] + [m for m in config.MODEL_FALLBACKS if m != config.MODEL]
    last = None
    for model in models:
        url = URL.format(model=model)
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    r = await client.post(url, params={"key": config.GEMINI_API_KEY}, json=body)
            except httpx.HTTPError as e:
                last = ModelError("Network error: %s" % e)
                await asyncio.sleep(1 + attempt * 2)
                continue
            msg = _message(r) if r.status_code >= 400 else ""
            if r.status_code == 402 or "prepayment credits" in msg:
                raise ModelError("Gemini billing: the prepaid credits on this API key are used up. Add credits in Google AI Studio, then try again.")
            if r.status_code == 429 and "quota" in msg.lower():
                raise ModelError("Gemini quota exceeded for this API key (Google Search needs a plan with search quota). Check billing in Google AI Studio.")
            if r.status_code == 404:
                last = ModelError("Model %s is not available to this key." % model)
                break  # try the next model
            if r.status_code in (429, 500, 503):
                last = ModelError("Gemini is busy (%s). Try again in a minute." % r.status_code)
                await asyncio.sleep(2 + attempt * 3)
                continue
            if r.status_code >= 400:
                raise ModelError("Gemini error %s: %s" % (r.status_code, msg[:300]))
            return r.json()
    raise last or ModelError("Model call failed")


def _text(data: dict) -> str:
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError):
        return ""
    return "".join(p.get("text", "") for p in parts)


async def search(prompt: str) -> Dict[str, Any]:
    """Grounded call. Returns {text, chunks:[{title,domain,url}], supports:[{text,chunks:[i]}], queries}."""
    data = await _post({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    })
    cand = (data.get("candidates") or [{}])[0]
    gm = cand.get("groundingMetadata") or {}
    chunks = []
    for ch in gm.get("groundingChunks") or []:
        web = ch.get("web") or {}
        title = web.get("title") or ""
        uri = web.get("uri") or ""
        domain = title if "." in title and " " not in title else (urlparse(uri).netloc or title)
        chunks.append({"title": title, "domain": domain, "url": uri})
    supports = []
    for s in gm.get("groundingSupports") or []:
        seg = s.get("segment") or {}
        supports.append({"text": seg.get("text", ""), "chunks": s.get("groundingChunkIndices") or []})
    return {"text": _text(data), "chunks": chunks, "supports": supports, "queries": gm.get("webSearchQueries") or []}


def _parse_json(t: str) -> Any:
    t = t.strip()
    t = re.sub(r"^```(json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", t, re.S)
        if m:
            return json.loads(m.group(0))
        raise ModelError("Model did not return JSON")


async def ask_json(prompt: str) -> Any:
    data = await _post({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    })
    return _parse_json(_text(data))


async def plain(prompt: str) -> Dict[str, Any]:
    """The 'plain AI answer' for the contrast card: same model, same search, no harness."""
    return await search(prompt)
