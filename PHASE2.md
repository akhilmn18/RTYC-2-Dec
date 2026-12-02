# Factored! · Phase 2: context before research

Phase 1 stays as it is. Phase 2 adds a check before any research starts, so the research
goes in the direction the user wants and does not need to be redone.

## The problem

Research often heads off in a direction the user never confirmed. The user only notices
late, then has to stop the agent, explain the real context (a college assignment, a
finance case, "consumer insights only") and start again.

## Decisions (confirmed by the team, 2 Dec 2026)

| Question | Decision |
|---|---|
| Where the context questions appear | A new **Brief** step. Steps become: 1 Enter · 2 Brief · 3 Research · 4 Approve & export |
| How questions are chosen | **Hybrid**: 3 fixed core questions plus 2 that Gemini tailors to the topic, each with tap-to-pick suggested answers |
| Input that is not a research question | **Block with guidance**: say why, and offer 2 rephrased research questions to tap. No override |
| Timing | Ship Phase 1 first, then build Phase 2 on top |

## Flow

```
Enter (topic)
  │
  ▼
Gate 1 · code guardrail (harm, private people)          -> refuse with reason
Gate 2 · Gemini validity check                           -> "This doesn't look like a research question"
  │  valid                                                  + 2 suggested research questions
  ▼
Brief screen
  ├─ Core 1: Why is this research being done?   (Assignment · Case competition · Investment / finance · Product or business decision · Personal learning · Other)
  ├─ Core 2: Who will read it?                  (Professor · Judges · Investors · Leadership · Just me · Other)
  ├─ Core 3: Which lens should it focus on?     (Consumer insights · Market size and growth · Financials · Competition · Policy · All of these)
  ├─ Tailored 4 and 5: written by Gemini for this topic (for example geography, time period, segment, exclusions)
  └─ Free text: "Anything to leave out, or any rule to follow?"
  │
  ▼
Research brief (shown to the user, editable, must be confirmed)
  - Purpose, audience, focus lens
  - In scope / Out of scope (explicit lists)
  - Geography, time period, preferred source types
  │  Confirm brief
  ▼
Phase 1 flow, with the brief enforced:
  - PLAN receives the brief. Code and model check every part against "Out of scope";
    an out-of-scope part is flagged on its card before Start research
  - SEARCH, ANALYZE, WRITE receive the brief as context
  - The brief is pinned on the Research screen and printed at the top of the final document
```

## Validity check (Gemini, JSON)

Input: the topic. Output:
`{"valid": true|false, "kind": "research|fact_lookup|chit_chat|instruction|unclear", "why": "...", "suggestions": ["...", "..."]}`

- Valid: a question that needs several sources, comparison or judgement.
- Not valid: greetings, one-line facts ("capital of France"), commands unrelated to research, gibberish.
- Code guardrails run first and cannot be overridden by the model.

## API additions

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/check` | `{topic}` -> validity result. Runs before a run is created |
| POST | `/api/runs` | now takes `{topic, depth, brief}`; refuses if the topic fails the check |
| GET | `/api/brief/questions?topic=` | 3 core + 2 tailored questions with suggested answers |

Run state gains `brief: {purpose, audience, lens, answers[], in_scope[], out_of_scope[], geography, period, confirmed_at}`.

## Acceptance (built 2 Dec 2026)

- [ ] A greeting or a one-line fact is refused with a reason and 2 suggestions.
- [ ] No plan is made until the brief is confirmed.
- [ ] The brief appears in every model prompt and at the top of the final document.
- [ ] A plan part that falls in "Out of scope" is flagged before research starts.
- [ ] Bias tests still pass; the brief cannot ask Factored! to rank or judge people by a protected trait.
