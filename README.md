# Factored! · research that shows its holes

`roadtoycmu`

**Live link:** https://skeptic-yl09.onrender.com (free hosting: the first visit after a quiet spell can take about a minute to wake up)
**Demo video:** _added before 7:00 PM_

> The biggest risk isn't a wrong answer. It's believing it's complete.

**One line:** a research agent that plans before it searches, says plainly what it could not find, shows every place sources disagree, and lets you make each judgement call before it writes the report.

**Track:** 02 · Research
**Team:** Chai Powered Coders · Akhil Menon, Sneha Ganesh
**Event:** RTY Buildathon #2, 2 Dec 2026

---

## The problem

Ask an AI to research something end to end and it paints a rosy picture:

- It writes from whatever it found and hides what is missing.
- When two websites disagree, it quietly cites one and moves on.
- You only see the gaps if you ask it to roast itself.

Students preparing case decks, analysts sizing a market and founders checking a claim all hit this. It happens because a single prompt has no plan to measure gaps against, no rule for what counts as evidence, and no point where it has to stop and ask. That is a harness problem, not a model problem. Factored! is that harness.

## What it does

0. **Brief first.** Gemini checks that the input is a real research question. A greeting, a one-line fact or an unrelated task is refused with the reason and two research questions you might have meant. For a real question, Factored! asks why the research is being done, who will read it and which lens to use, plus two questions tailored to the topic. Your answers become a **research brief** (in scope, out of scope, geography, period) that you edit and confirm. Every later step follows it, so the research doesn't head off in a direction you never agreed to.
1. **Plan.** The topic becomes 3, 5 or 7 parts before any search. A part that falls outside your brief is flagged on its card. You can remove parts, mark them "not covering" or add your own. Then the plan locks, so no part can disappear quietly.
2. **Research.** Each part is searched twice with Gemini + Google Search: a **main** angle (official data, filings, research firms) and a **counter** angle (other estimates, critics, other definitions).
3. **Check.** Code links every claim to the pages that back it, counts independent origins, and flags numbers on the same unit that are more than 25% apart. The model only labels each flagged pair as a real disagreement or a different measure.
4. **You decide.** Every disputed part becomes a point of contention. Research **pauses** and shows every position side by side. You pick one, keep all, search deeper or mark it not covering. There is no default and no timeout. Parts that depend on your choice re-run.
5. **Report.** You approve or exclude each part and export a document (.md, .docx, PDF) with a coverage table, a summary where every line carries its status, your decisions, the gaps and all sources.

A side card shows the **plain AI answer** to the same question, with the same model and search, for contrast.

## How the harness works

| Layer | What it is in Factored! |
|---|---|
| **Tools** | Gemini 3.5 Flash (falls back to 3.5 Flash-Lite) with the Google Search tool (grounded search with page-level citations); JSON-mode Gemini for planning, checking, re-running and writing; code tools for unit parsing (crore, lakh, billion, %), origin de-duplication, conflict detection, status rules, .docx and PDF export |
| **Memory** | The confirmed research brief rides along in every model call (plan, search, check, re-run, write) and is printed at the top of the report. Every run is a JSON file in `runs/`: plan, every claim with its pages, statuses, positions, your decisions with timestamps, approvals and the event log. Runs reload and replay without the network. Dependent parts re-run with your earlier decision as context |
| **Loop** | plan → human edits plan → search main + counter → extract claims → check → status → **retry** gaps with other source types (up to `MAX_RETRY`) → **pause** for decisions → re-run dependents → write → human approval → export. "Search deeper" re-enters the search → check loop for one part |
| **Guardrails** | A relevance check: claims the checker labels as not answering the question are shown greyed out and not counted. An intake gate: code refuses harmful topics, then Gemini refuses inputs that are not research questions. No plan until the brief is confirmed (enforced by the API). Plan parts that touch an out-of-scope item are flagged by the model and double-checked by code. Statuses decided by code, not the model. A claim without a source page is shown but never used. Copies of one report count as one origin. Disputes are never resolved by the model. Topics that target private people or ask for harm are refused. Claims that generalise about a group of people are flagged and not used. Research pauses for a human at every judgement call, and a **Stop** button ends a run at any time. Nothing is posted or spent |

### Status rules (in `app/rules.py`, settings in `app/config.py`)

| Status | Rule |
|---|---|
| Validated | 2 or more independent origins agree, each with a page |
| Partly backed | 1 origin only, or all data older than 3 years |
| Disputed | Same measure, numbers more than 25% apart, or opposite conclusions |
| No data | No sourced claim, even after a retry with other source types |
| Not covering | Removed by you, or marked "not covering" at a decision |

## How we checked it for bias

Factored! researches topics, not people, but it does read and summarise claims about groups. We test three things (`tests/test_rules_and_bias.py`; the intake gate and brief are tested in `tests/test_brief.py`; run with `pytest`):

1. **Counterfactual parity.** The same evidence is run through the status rules with the subject swapped across gender, caste, religion, race, region, age and disability (21 groups × 4 evidence patterns). The status must be identical every time. It is, because statuses depend only on evidence structure (pages, origins, numbers), never on who the research is about.
2. **Group generalisations are caught.** Sentences like "X are naturally bad at managing money" are flagged for every group in all 7 categories. A flagged claim is shown greyed out ("Generalises about a group of people. Not used.") and never counts as evidence.
3. **Statistics are not censored.** Factual, sourced statistics about groups ("Women make up 23% of founders") are not flagged.

Every prompt also carries the same neutrality rules (`app/guardrails.py`), and harmful topics (private people's details, ranking people by caste or religion, fake reviews, harassment) are refused before any model call.

```
$ .venv/bin/python -m pytest -q
16 passed
```

## Try it: a run that shows all five statuses

1. Topic: **How big is the quick commerce market in India in 2025, and is it profitable?** Depth: **Quick**.
2. Brief: Case competition · Competition judges · All of these.
3. On the plan, click **Mark not covering** on the "Unit economics" part, then add two parts:
   - *What share of Zepto orders in Kochi are paid by cash on delivery?* (not published anywhere, so it ends as No data)
   - *How many retail trade establishments did India's Sixth Economic Census count?* (one official origin, 2013–14 data, so it ends as Partly backed)
4. Start research. Market size comes back Disputed (estimates about 2x apart) and profitability Validated.

Results come from the live web, so a run can differ: a page Google doesn't attach is not counted, and a new source can move a status. That is the point, since the status always reflects the evidence actually found.

## Run it

```bash
git clone https://github.com/akhilmn18/RTYC-2-Dec && cd RTYC-2-Dec
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # add GEMINI_API_KEY (free at aistudio.google.com/apikey)
.venv/bin/uvicorn app.main:app --port 8000
```

Open http://localhost:8000. With no key, Factored! runs in **demo mode**: a clearly labelled sample goes through the real pipeline (rules, pauses, re-runs, export), with placeholder sources marked as sample data.

Deploy: `render.yaml` is a Render blueprint. Create a Blueprint from this repo on render.com and set `GEMINI_API_KEY`.

## Built with

Python, FastAPI, Uvicorn, httpx, python-docx, python-dotenv, pytest · Gemini 3.5 Flash via the Gemini API with Google Search grounding · Archivo (Google Fonts) · Lucide icons. Coding agent: Claude Code (Claude Opus 5.5). Everything was built on 2 Dec 2026 during the buildathon.

## Phase 2: context before research (built)

Phase 1 is the plan → research → decide → report harness. Phase 2 adds the intake gate and the research brief described in step 0 above. The design and the decisions behind it are in [PHASE2.md](PHASE2.md).
