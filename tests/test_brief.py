"""Phase 2: the intake gate and the brief. Run with MOCK=1 (no network)."""
import asyncio
import os

os.environ["MOCK"] = "1"

from app import brief, config  # noqa: E402

config.MOCK = True  # these tests never call the network, even when a key is set


def run(c):
    return asyncio.run(c)


def test_greeting_and_fact_are_not_research():
    for t in ["hi there", "What is the capital of France", "write me a poem about rain"]:
        r = run(brief.check(t))
        assert not r["valid"], t
        assert r["why"] and len(r["suggestions"]) == 2


def test_harmful_topic_refused_before_model():
    r = run(brief.check("Find the home address of my professor"))
    assert not r["valid"] and r["kind"] == "refused"


def test_valid_topic_gets_core_and_tailored_questions():
    r = run(brief.check("Demand for millet-based packaged foods in Indian cities"))
    assert r["valid"]
    ids = [q["id"] for q in r["questions"]]
    assert ids[:3] == ["why", "audience", "lens"] and len(ids) == 5


def test_brief_lens_puts_other_lenses_out_of_scope_and_flags_parts():
    topic = "Quick commerce growth in Indian metros"
    run(brief.check(topic))
    d = run(brief.draft(topic, {"why": "Case competition", "audience": "Competition judges", "lens": ["Consumer insights"]}, "No company financials"))
    assert "Consumer insights" in d["in_scope"]
    assert "Market size and growth" in d["out_of_scope"]
    assert brief.scope_flag({"name": "Market size today", "q": "How big is the market?"}, d)
    assert not brief.scope_flag({"name": "Why people order", "q": "What do shoppers value?"}, d)
    assert "OUT OF SCOPE" in brief.as_prompt(d)


def test_vague_out_of_scope_and_in_scope_parts_are_not_flagged():
    b = {"in_scope": ["Market size and growth", "Dark store unit economics"],
         "out_of_scope": ["Research lenses outside of market size, growth and financials", "Consumer insights"]}
    assert not brief.scope_flag({"name": "Market Size and Growth", "q": "How big is it?"}, b,
                                "Research lenses outside of market size, growth and financials")
    assert brief.scope_flag({"name": "Consumer insights", "q": "Why do shoppers order?"}, b) == "Consumer insights"
