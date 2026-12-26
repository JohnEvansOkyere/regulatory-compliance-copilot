# Build in public on X: content plan

As of 2026-12-15

## The full picture

The story on X is an AI assistant that helps Ghanaian financial institutions understand their documents: regulations first, then their own company data. Every answer points to its source, and a human expert makes the final call.

The build runs in two phases, and the posts follow the same order:

1. **Phase 1: Compliance (now).** An assistant that reads Bank of Ghana, FIC and related regulations, answers questions with the exact clause cited, checks internal policies for gaps, and tracks when rules change.
2. **Phase 2: Company data (later).** The same foundation pointed at an institution's own documents and data, so teams can ask questions of their internal material with the same citations and the same human sign-off.

The link between the phases is the selling point: the parts that make Phase 1 trustworthy (reading documents, finding the right passage, citing it, getting a human to approve) are the parts Phase 2 reuses.

Open question: which company data Phase 2 covers first (internal policies, reports, customer records or something else). Decide this before posting about Phase 2.

## Voice and rhythm

Post one short build-log post a day (see *Daily build log* below), plus 2–3 bigger milestone posts a week: one when a milestone starts, one or two during it, and one when it closes. On days with a milestone post, that post replaces the build log.

- **Show the mess.** Post what broke and how you fixed it. That builds more trust than launch-style hype.
- **Show evidence.** Use a screenshot, a short screen recording or a passing test run in most posts.
- **Only real numbers.** Quote a number only after you measure it, and say how small the test was.
- **Explain decisions.** Write "I chose X over Y because…" more often than "I built X".
- **Be open about AI.** Say you build with Claude Code. You design the system, set the rules and check the results.
- **Plain words, local angle.** Mention Ghana, BoG and real local problems. Skip the buzzwords.
- **Talk to people.** Reply to other builders and to fintech and compliance people. It does more than hashtags.

Format: one strong opening line, 3–6 short lines, and one picture. Make it a thread only when the story needs steps.

## Daily build log

One short post a day about what actually happened that day. It keeps you visible between milestone posts without inventing progress.

**Pace:** one post a day. If you want a second touch, reply to a comment or comment on someone else's post instead of posting again. Skipping a day with nothing real is better than posting filler.

**Format:** start with "Build log, day N:", then 2–4 short lines: what happened, what broke or surprised you, and what you learned. Add one picture when you have one (a test run, a screenshot, a diagram).

**Where the material comes from:** at the end of each session, look at:
- the newest row of the session log in `docs/PROGRESS.md`
- the *Known gaps* list (new problems found)
- review findings (bugs the independent reviewers caught)
- questions you asked Claude that day, and the answers that made something click

**Post types for days without big progress:**

| Type | Example opening |
| --- | --- |
| Something broke | "Today the reviewers found a bug I'd never have spotted…" |
| A decision | "I chose X over Y because…" |
| A lesson | "Why I don't let the AI decide which law is in force" |
| A Ghana detail | "Act 1044 only exists as a scanned PDF. Here's what that means…" |
| A question to the audience | "Compliance people: how do you track when a BoG directive changes?" |
| Behind the scenes | "How I work with Claude Code: I set the rules, it builds, two reviewers check" |

**Example (2026-12-15, true as written):**

> Build log, day N: closed milestone 2 (reading Ghana's regulations).
> Two independent AI reviewers checked the work and found a real bug: after a rule changed from "five years" to "ten years", asking for the whole section still showed "five years". Fixed, with tests. Reviews earn their cost.

The *Before every post* checks still apply to every build-log post, especially check 1: only numbers that were actually measured.

## Phase 1, post 0: pinned intro

Pin this thread to your profile. It sets up the whole journey, including Phase 2. Post 2 gives the stack, which is the hook for the tech community. Each part fits in X's 280-character limit.

```text
1/
I'm building in public: a multi-agent RAG system that helps Ghanaian banks and fintechs work through regulation. Later it will cover their own company data.

Ask about a Bank of Ghana rule and you get the exact clause in force on that date, with a citation. 🧵

2/
The stack:
- LangGraph: 6 agents plus a supervisor, with checkpoints in Postgres so runs can pause and resume
- FastAPI + Pydantic: every LLM output is checked against a schema
- Postgres: corpus, audit log, run history
- pypdf/pdfium + Tesseract OCR: parsing real BoG PDFs

3/
Next up: hybrid search (BM25 + pgvector), then a reranker and an eval suite that runs before any accuracy claim.

The model is swappable. Every LLM sits behind an interface, and CI runs offline on mock models.

4/
The design rules matter more than the stack:
- Agents can read and draft. A human approves anything that changes something.
- No citation, no answer. Every quote is checked against the source text.
- It never tells a bank "you are compliant".

5/
So far: 3 of 11 milestones done, about 480 automated tests, and 9 of 10 real regulations parsed into a clause tree.

I'll share what works, what breaks and what I measure. Follow along.
```

Picture for post 2: an architecture diagram (question → supervisor → agents → citation check → human approval). Tech people share diagrams. Before posting, check the facts in post 5: "3 of 11 milestones" assumes M2 has closed, and the test count comes from the latest `make check`.

## Phase 1, posts 1–5: catching up on M0–M2

These five posts cover the work already finished. Post them in order over the first two weeks.

**Post 1: why compliance first**

```text
Why start an AI project with banking regulation?

Compliance teams in Ghana read long Acts and BoG directives by hand, and the rules change.

A wrong answer here isn't just embarrassing. It's a risk. So if I can make AI trustworthy here, it can be trusted anywhere, including on a company's own data later.
```

**Post 2: the rules before the code (M0)**

```text
Before writing a single feature, I wrote 17 rules the system can never break.

A few of them:
- Never invent a regulation, clause or date
- Every answer cites its exact source
- Never declare a bank "compliant"
- One company's data never leaks to another

Automated tests check these rules on every change.
```

Picture: a screenshot of the rules list in AGENTS.md.

**Post 3: six agents, one human (M1)**

```text
The assistant isn't one big AI. It's six small agents, each with one job and a strict list of tools it may use.

They can read and draft. They can't approve, publish or assign anything. Those steps stop and wait for a person.

M1 done: 11 acceptance tests passing, and two independent reviews found no blockers.
```

Picture: a diagram of the six agents and the human approval step.

**Post 4: real regulations are messy (M2)**

```text
I fed real Ghanaian regulations into the system. It broke.

The contents page at the front of Act 930 confused the parser. It found 160 sections but none of the subsections underneath them.

After the fix, it maps Act 930 into 1,401 provisions. 9 of 10 documents now come out structured.

The honest part: I can't yet say how accurate that structure is. I still need hand-checked examples to measure it.
```

Picture: a before-and-after of the Act 930 structure.

**Post 5: the scanned PDF problem (M2)**

```text
One of the 10 documents isn't text at all. It's a 60-page scan.

The system doesn't guess. It stores the file, marks every page "needs review", and moves on.

Next step: OCR (text recognition) to read the scan. Then I'll show you what came out, good or bad.
```

Note: post 5 promises an OCR update. Post it only once tesseract is installed and the OCR test has run.

## Phase 1, upcoming posts (M3–M10)

Each upcoming milestone gets a post angle now. Write the actual post only once the milestone has real results.

| Milestone | Post angle | Evidence to show |
| --- | --- | --- |
| M3 Search + testing | How do you know the AI found the right clause? Building a test set before trusting it | First measured retrieval scores, with the test size |
| M4 Knowledge Assistant | First real demo: ask a question, get a cited clause, and see it say "I don't know" when it should | Screen recording, including one refusal |
| M5 Obligation register | Turning long regulations into a checklist of "must do" duties | Sample duties with their source clause |
| M6 Gap Analyzer | Comparing a (fictional) bank policy against the rules | Gap report on a synthetic policy, labelled "suggested" |
| M7 Change Analyzer | When a rule changes, what does a bank need to update? | Side-by-side of two regulation versions |
| M8 Reporting | Turning findings into a report a compliance officer can sign off | Report screenshot with the approval step |
| M9 Hardening | Security: keeping each bank's data private and stopping documents from "hijacking" the AI | A blocked prompt-injection attempt |
| M10 Demo | End-to-end walkthrough video, plus what's next (Phase 2) | 2–3 minute video |

The M10 post is the bridge to Phase 2: it closes the compliance story and announces the company data work.

## Phase 2: company data (outline)

Phase 2 posts begin after the M10 demo. These angles are placeholders until the scope is decided.

- **The announcement:** "Regulations were step one. Now the same engine reads a company's own documents."
- **What carries over:** the parts that made compliance answers trustworthy (citations, "I don't know", human approval) apply to company data unchanged.
- **Privacy first:** how one company's data stays walled off from every other company's. This is the post banks will care about most.
- **Messier data:** company files are less tidy than laws (spreadsheets, emails, scanned forms). Show what breaks.
- **Joining the two:** "Does our internal policy match the regulation?" uses both halves of the product together.

Open questions before the first Phase 2 post:

- [ ] Which company data comes first?
- [ ] Is it demoed only on synthetic (made-up) company data, as in Phase 1?
- [ ] Does the product get a broader name than RegComply GH?

## Before every post

Run through these five checks before anything goes live.

1. Every number in the post was actually measured, and the post says how big the test was.
2. The post never says "production-ready", "compliant", "certified" or "legal advice".
3. Every document shown is either public regulation or clearly labelled synthetic (made up). No real company documents.
4. Screenshots show no API keys, `.env` files, passwords or private emails.
5. The post shows something real: a screenshot, a recording or a test result.
