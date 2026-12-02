"""Model adapter. Real runs use Gemini with Google Search. Mock runs (MOCK=1, or no key)
replay a clearly labelled SAMPLE through the same pipeline, so rules, pauses and export
all run for real. Sample sources point at example.org and are marked as sample data."""
import asyncio
from typing import Any, Dict

from . import config, gemini

SAMPLE_TOPIC = "Quick commerce in India (sample data)"


class RealModel:
    async def search(self, prompt: str, kind: str, ctx: dict) -> Dict[str, Any]:
        return await gemini.search(prompt)

    async def ask_json(self, prompt: str, kind: str, ctx: dict) -> Any:
        return await gemini.ask_json(prompt)


def _src(n: int, org: str):
    slug = org.lower().replace(" ", "-")
    return {"title": "%s (sample page %d)" % (org, n), "domain": "%s.example.org" % slug,
            "url": "https://example.org/sample/%s/%d" % (slug, n)}


# part -> angle -> list of (claim line, [sources])
_LINES = {
    "p1": {
        "main": [
            ("CLAIM: Sample Firm A puts quick commerce order value at $6 billion in 2025. || VALUE: $6 billion || YEAR: 2025 || SCOPE: Order value (GMV), India || ORIGIN: Sample Firm A || TYPE: Research firm",
             [_src(1, "Sample Firm A"), _src(2, "Sample News Site"), _src(3, "Sample Blog")]),
            ("CLAIM: A sample company filing reports net revenue of ₹9,000 crore for FY25. || VALUE: ₹9,000 crore || YEAR: 2025 || SCOPE: Net revenue, FY25, listed players || ORIGIN: Sample company filings || TYPE: Filing",
             [_src(1, "Sample Exchange Filing")]),
        ],
        "counter": [
            ("CLAIM: Sample Firm B estimates the market at $3.3 billion in 2025, counting the top three apps. || VALUE: $3.3 billion || YEAR: 2025 || SCOPE: Order value (GMV), India, top 3 apps || ORIGIN: Sample Firm B || TYPE: Research firm",
             [_src(1, "Sample Firm B"), _src(4, "Sample News Site")]),
        ],
    },
    "p2": {
        "main": [
            ("CLAIM: Sample Firm C reports order value grew about 70% year on year. || VALUE: 70% || YEAR: 2025 || SCOPE: GMV growth, India || ORIGIN: Sample Firm C || TYPE: Research firm",
             [_src(1, "Sample Firm C")]),
        ],
        "counter": [
            ("CLAIM: A sample industry body says growth was around 65% last year. || VALUE: 65% || YEAR: 2025 || SCOPE: GMV growth, India || ORIGIN: Sample Industry Body || TYPE: Official",
             [_src(1, "Sample Industry Body")]),
        ],
    },
    "p3": {
        "main": [
            ("CLAIM: In one sample survey, most buyers said they order for speed and small top-ups. || VALUE: - || YEAR: 2025 || SCOPE: Urban online shoppers, one survey || ORIGIN: Sample Consumer Survey || TYPE: Research firm",
             [_src(1, "Sample Consumer Survey"), _src(5, "Sample News Site")]),
        ],
        "counter": [
            ("CLAIM: A blog post claims discounts are the main reason people order. || VALUE: - || YEAR: - || SCOPE: - || ORIGIN: Sample Blog || TYPE: Blog",
             []),
        ],
    },
    "p4": {"main": [], "counter": [], "retry": [], "retry2": []},
    "p5": {
        "main": [
            ("CLAIM: Sample Firm A expects leading players to turn profitable by 2027. || VALUE: - || YEAR: 2025 || SCOPE: Profitability outlook, leading players || ORIGIN: Sample Firm A || TYPE: Research firm",
             [_src(6, "Sample Firm A")]),
        ],
        "counter": [
            ("CLAIM: A sample brokerage note says losses are likely to persist beyond 2027 because of dark-store costs. || VALUE: - || YEAR: 2025 || SCOPE: Profitability outlook, leading players || ORIGIN: Sample Brokerage || TYPE: Research firm",
             [_src(1, "Sample Brokerage")]),
        ],
    },
}
_LINES["p3"]["retry"] = []
_LINES["p1"]["deeper"] = [
    ("CLAIM: Sample Firm D says definitions explain most of the gap: full order value versus top-three apps. || VALUE: $5.5 billion || YEAR: 2025 || SCOPE: Order value (GMV), India || ORIGIN: Sample Firm D || TYPE: Research firm",
     [_src(1, "Sample Firm D")]),
]

_PLAN = [
    {"id": "p1", "name": "Market size today", "q": "How big is the quick commerce market in India today?", "why": "Sets the scale for every other number.", "best": "Industry research reports, company filings", "depends_on": []},
    {"id": "p2", "name": "Growth rate", "q": "How fast did the market grow last year?", "why": "Shows momentum.", "best": "Industry research reports", "depends_on": ["p1"]},
    {"id": "p3", "name": "What drives demand", "q": "Why do people choose quick commerce?", "why": "Explains whether growth can last.", "best": "Consumer surveys", "depends_on": []},
    {"id": "p4", "name": "Profit per order", "q": "Does an average order make money after delivery costs?", "why": "Tells you if the model works.", "best": "Company filings, segment notes", "depends_on": []},
    {"id": "p5", "name": "Profitability outlook", "q": "When will the leading players become profitable?", "why": "Matters for any entry or investment call.", "best": "Analyst notes, company guidance", "depends_on": ["p1"]},
    {"id": "p6", "name": "Demand in smaller cities", "q": "Is there demand outside the largest cities?", "why": "Shows room to expand.", "best": "Company disclosures", "depends_on": []},
    {"id": "p7", "name": "Rules and regulation", "q": "What rules apply to dark stores and delivery work?", "why": "Shows policy risk.", "best": "Government notifications", "depends_on": []},
]

_WHY = {
    "p1": "Firm A counts the full order value of all apps; Firm B counts only the top three apps.",
}
_ANSWERS = {
    "p1": "Sources disagree: Sample Firm A says $6 billion and Sample Firm B says $3.3 billion in order value for 2025.",
    "p2": "Order value grew about 65-70% last year, per two independent sample sources.",
    "p5": "Sources disagree: one expects profit by 2027, another expects losses to continue past 2027.",
}


class MockModel:
    async def search(self, prompt: str, kind: str, ctx: dict) -> Dict[str, Any]:
        await asyncio.sleep(config.MOCK_DELAY)
        pid, angle = ctx.get("part"), ctx.get("angle")
        lines = _LINES.get(pid, {}).get(angle)
        if lines is None:
            lines = []
        chunks, supports, text = [], [], []
        for line, srcs in lines:
            idx = []
            for s in srcs:
                chunks.append(s)
                idx.append(len(chunks) - 1)
            text.append(line)
            if idx:
                supports.append({"text": line.split("||")[0].replace("CLAIM:", "").strip(), "chunks": idx})
        return {"text": "\n".join(text) or "NONE", "chunks": chunks, "supports": supports,
                "queries": ["%s %s (sample query)" % (pid, angle)]}

    async def ask_json(self, prompt: str, kind: str, ctx: dict) -> Any:
        await asyncio.sleep(config.MOCK_DELAY)
        if kind == "plan":
            import re
            m = re.search(r"exactly (\d+) parts", prompt)
            n = int(m.group(1)) if m else 5
            return {"parts": _PLAN[:n]}
        if kind == "analyze":
            pid = ctx["part"]
            pairs = [{"a": p["a"], "b": p["b"], "label": "REAL", "why": _WHY.get(pid, "Different estimates of the same measure.")}
                     for p in ctx.get("flagged", [])]
            opposed = []
            if pid == "p5":
                ids = [c["id"] for c in ctx["claims"]]
                if len(ids) >= 2:
                    opposed = [{"a": [ids[0]], "b": [ids[1]], "why": "One expects profit by 2027, the other expects losses to continue."}]
            if pid == "p1" and any("Firm D" in c["origin"] for c in ctx["claims"]):
                pairs = [dict(p, why="Firm D's figure sits close to Firm A's; the gap to Firm B is a definition difference.") for p in pairs]
            return {"pairs": pairs, "opposed": opposed, "answer": _ANSWERS.get(pid, ""),
                    "how_to_get": "Read the segment notes in the annual reports of listed players."}
        if kind == "rerun":
            ch = ctx.get("choice", {})
            note = "With the user's choice for market size, this part's answer is unchanged; its numbers come from its own sources."
            if ch.get("choice") == "not_covering":
                note = "Market size is not covered, so this part is read on its own."
            return {"answer": "", "note": note}
        if kind == "write":
            return {"summary": [{"part": f["part"], "text": f["answer"]} for f in ctx.get("findings", [])]}
        return {}


def get_model(run: dict):
    return MockModel() if run.get("mock") else RealModel()
