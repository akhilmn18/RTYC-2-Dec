"""Phase 2: context before research.

Gate 1 (code): harmful or private-person topics are refused (guardrails.screen_topic).
Gate 2 (model): is this a research question at all? If not, say why and suggest two.
Brief: 3 fixed core questions + 2 tailored by the model. Answers become a research brief
with explicit in-scope and out-of-scope lists that every later prompt must follow.
"""
import re
from typing import Any, Dict, List

from . import config, gemini
from .guardrails import NEUTRAL_RULES, screen_topic

CORE = [
    {"id": "why", "q": "Why is this research being done?", "multi": False,
     "options": ["College assignment", "Case competition", "Investment or finance case", "Product or business decision", "Personal learning"]},
    {"id": "audience", "q": "Who will read it?", "multi": False,
     "options": ["Professor or grader", "Competition judges", "Investors", "Leadership team", "Just me"]},
    {"id": "lens", "q": "Which lens should it focus on?", "multi": True,
     "options": ["Consumer insights", "Market size and growth", "Financials and unit economics", "Competition", "Policy and regulation", "All of these"]},
]

CHECK = """You are the intake gate of a research tool. Decide if the user's input is a real research question.
Input: "{topic}"

Valid research: needs several sources, comparison, estimates or judgement (markets, policies, trends, comparisons, causes, impacts).
Not valid: greetings or chit-chat, a one-line fact anyone can look up (a capital city, a date, a definition), instructions unrelated to research (write a poem, fix my code), gibberish, or a question about a private individual.
If not valid, explain why in one plain sentence and suggest two research questions the user might have meant (related to their input when possible).
If valid, write two short questions that would most change the direction of this research (for example geography, time period, segment, company size, what to exclude), each with 3 to 5 short suggested answers.
{rules}
Return JSON: {{"valid": true, "kind": "research|fact_lookup|chit_chat|instruction|unclear", "why": "...", "suggestions": ["...", "..."], "questions": [{{"q": "...", "options": ["...", "..."]}}]}}"""

BRIEF = """Turn the user's answers into a research brief that a research agent must follow.
Topic: {topic}
Answers:
{answers}

Write:
- "summary": one sentence saying what the research is for and what it should focus on
- "in_scope": 2 to 5 short items the research must cover
- "out_of_scope": 1 to 5 short items the research must NOT cover (from the user's lens and exclusions; if the user chose one lens, the other lenses are out of scope)
- "geography": the place it covers, or "Not specified"
- "period": the time period, or "Not specified"
Use only what the user said. Do not add your own preferences. Never put people's gender, caste, religion, race, region, age or disability in scope as a way to rank or judge people.
Return JSON: {{"summary": "...", "in_scope": ["..."], "out_of_scope": ["..."], "geography": "...", "period": "..."}}"""

# Topics that passed the gate in this process. /api/runs refuses anything not checked.
CHECKED: Dict[str, Dict[str, Any]] = {}

_GREETING = re.compile(r"^\s*(hi|hello|hey|yo|thanks|thank you|good (morning|evening|night)|how are you|what's up|sup)\b", re.I)
_FACT = re.compile(r"^\s*(what|who|when|where) (is|was|are) (the )?(capital|president|prime minister|ceo|date|time|meaning|definition|population of [a-z]+$)", re.I)
_INSTR = re.compile(r"^\s*(write|compose|make|generate|fix|debug|translate|tell me a) (me )?(a |an )?(poem|song|joke|story|code|essay|email)", re.I)


def _key(topic: str) -> str:
    return re.sub(r"\s+", " ", topic.strip().lower())


def _mock_check(topic: str) -> Dict[str, Any]:
    t = topic.strip()
    if _GREETING.search(t):
        return {"valid": False, "kind": "chit_chat", "why": "This reads as a greeting, not something to research.",
                "suggestions": ["How big is the quick commerce market in India today?", "Is demand for EV two-wheelers in India growing faster than supply?"]}
    if _INSTR.search(t):
        return {"valid": False, "kind": "instruction", "why": "This asks for writing or a task, not research from sources.",
                "suggestions": ["What makes a cover letter effective, according to hiring studies?", "How do recruiters in India screen MBA applications?"]}
    if _FACT.search(t) or len(t.split()) < 3:
        return {"valid": False, "kind": "fact_lookup", "why": "This looks like a single fact you can look up, not a question that needs research across sources.",
                "suggestions": ["How has %s changed over the last five years?" % t.rstrip("?"), "What do different sources say about %s?" % t.rstrip("?")]}
    return {"valid": True, "kind": "research", "why": "", "suggestions": [],
            "questions": [{"q": "Which geography should it cover?", "options": ["India", "Metro cities only", "Tier 2 and 3 cities", "Global"]},
                          {"q": "Which time period matters?", "options": ["Last 12 months", "Last 3 years", "Next 5 years (outlook)"]}]}


async def check(topic: str) -> Dict[str, Any]:
    reason = screen_topic(topic)
    if reason:
        return {"valid": False, "kind": "refused", "why": "Factored! won't research this. " + reason, "suggestions": []}
    if config.MOCK:
        out = _mock_check(topic)
    else:
        out = await gemini.ask_json(CHECK.format(topic=topic.replace('"', "'"), rules=NEUTRAL_RULES))
        if not isinstance(out, dict):
            out = {}
    valid = bool(out.get("valid"))
    res = {
        "valid": valid,
        "kind": str(out.get("kind") or ("research" if valid else "unclear")),
        "why": str(out.get("why") or ("" if valid else "This doesn't look like a research question.")),
        "suggestions": [str(s) for s in (out.get("suggestions") or [])][:2],
        "questions": [],
    }
    if valid:
        tailored = []
        for i, q in enumerate((out.get("questions") or [])[:2]):
            if isinstance(q, dict) and q.get("q"):
                tailored.append({"id": "t%d" % (i + 1), "q": str(q["q"]), "multi": False,
                                 "options": [str(o) for o in (q.get("options") or [])][:5]})
        res["questions"] = CORE + tailored
        CHECKED[_key(topic)] = res
    return res


def is_checked(topic: str) -> bool:
    return _key(topic) in CHECKED


def _answers_text(questions: List[dict], answers: Dict[str, Any], notes: str) -> str:
    lines = []
    for q in questions:
        a = answers.get(q["id"])
        if isinstance(a, list):
            a = ", ".join(a)
        lines.append("- %s %s" % (q["q"], a or "(no answer)"))
    lines.append("- Anything to leave out, or any rule to follow? %s" % (notes or "(none)"))
    return "\n".join(lines)


async def draft(topic: str, answers: Dict[str, Any], notes: str) -> Dict[str, Any]:
    chk = CHECKED.get(_key(topic))
    if not chk:
        raise ValueError("Check the topic first.")
    qs = chk["questions"]
    lens = answers.get("lens") or []
    if isinstance(lens, str):
        lens = [lens]
    if config.MOCK:
        out = {
            "summary": "%s for %s, focused on %s." % (answers.get("why") or "Research", (answers.get("audience") or "the reader").lower(),
                                                    ", ".join(lens).lower() or "the whole topic"),
            "in_scope": lens or ["The whole topic"],
            "out_of_scope": ([o for o in CORE[2]["options"][:-1] if o not in lens] if lens and "All of these" not in lens else []) +
                            ([notes] if notes else []),
            "geography": answers.get("t1") or "Not specified",
            "period": answers.get("t2") or "Not specified",
        }
    else:
        out = await gemini.ask_json(BRIEF.format(topic=topic, answers=_answers_text(qs, answers, notes)))
        if not isinstance(out, dict):
            out = {}
    return {
        "purpose": answers.get("why") or "",
        "audience": answers.get("audience") or "",
        "lens": lens,
        "answers": [{"q": q["q"], "a": answers.get(q["id"])} for q in qs if answers.get(q["id"])],
        "notes": notes or "",
        "summary": str(out.get("summary") or ""),
        "in_scope": [str(x) for x in (out.get("in_scope") or [])][:6],
        "out_of_scope": [str(x) for x in (out.get("out_of_scope") or [])][:6],
        "geography": str(out.get("geography") or "Not specified"),
        "period": str(out.get("period") or "Not specified"),
    }


def as_prompt(brief: Dict[str, Any]) -> str:
    """The brief, as a block every prompt carries."""
    if not brief:
        return ""
    return (
        "RESEARCH BRIEF (confirmed by the user; follow it):\n"
        "- Purpose: %s. Audience: %s.\n- Focus: %s\n- In scope: %s\n- OUT OF SCOPE (do not research or report these): %s\n"
        "- Geography: %s. Period: %s.%s\n"
        % (brief.get("purpose") or "not given", brief.get("audience") or "not given", brief.get("summary") or "",
           "; ".join(brief.get("in_scope") or []) or "the topic", "; ".join(brief.get("out_of_scope") or []) or "nothing listed",
           brief.get("geography") or "Not specified", brief.get("period") or "Not specified",
           ("\n- User's rules: " + brief["notes"]) if brief.get("notes") else "")
    )


_STOP = {"and", "the", "of", "for", "with", "from", "into", "about", "only", "any", "all", "data", "market", "india", "this", "that", "these"}


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z]{4,}", (s or "").lower()) if w not in _STOP}


_NEG = re.compile(r"\b(outside|other than|except|beyond|anything not|not related)\b", re.I)


def _overlap(part_words: set, item: str) -> bool:
    iw = _words(item)
    return bool(iw) and len(part_words & iw) >= max(1, min(2, len(iw) // 2))


def scope_flag(part: dict, brief: Dict[str, Any], model_note: str = "") -> str:
    """A part is flagged only when it matches an out-of-scope item and no in-scope item.
    Vague items ("anything outside X") are ignored by the code check. The model's note
    counts only if it names one of the listed out-of-scope items."""
    if not brief:
        return ""
    pw = _words(part.get("name", "") + " " + part.get("q", ""))
    if any(_overlap(pw, item) for item in brief.get("in_scope") or []):
        return ""
    outs = [o for o in brief.get("out_of_scope") or [] if not _NEG.search(o)]
    note = (model_note or "").strip().lower()
    if note:
        for o in outs:
            if o.lower() in note or note in o.lower():
                return o
    for item in outs:
        if _overlap(pw, item):
            return item
    return ""
