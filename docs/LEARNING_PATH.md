# Learning path

The coding agent writes the code. **You learn by following along and asking questions.**

At the end you should be able to explain every part of this system in an interview or to a bank, in plain words.
This doc tells you what to ask at each stage, and how to know you've understood it.

## How each milestone works for you

1. **Start:** type `/next-milestone`. The agent explains its plan.
2. **Ask before approving:** use the *Questions to ask* below. Don't approve until the answers make sense.
3. **Watch it build:** the agent writes the code and tests.
4. **Ask for the demos:** each milestone lists 1–2 things to ask the agent to *show* you working, or breaking on purpose.
5. **Check yourself:** can you explain the *You've got it when…* points out loud, without notes? If not, ask the agent to explain again, more simply.
6. **Finish:** type `/close-milestone`, then add one line to the learning log at the bottom.

**Prefer to see it yourself?** Run `make notebooks`: each finished phase has a [notebook](../notebooks/README.md) with these demos.

**Useful phrases any time:**
- "Explain that like I'm new to this."
- "Why did you do it this way and not another way?"
- "What would go wrong if we didn't have this?"
- "Show me where this happens in the code, and walk me through it."
- "Give me a real-life example from a bank."

---

## M0: The foundation
**What gets built:** the basic app. It starts up, has a "health check" page, writes logs, and hides secrets in those logs.

**Questions to ask:**
- "What is this app made of, and what does each folder do?"
- "Why do we hide passwords and keys in logs?"
- "What is a correlation ID, and how would it help me find a problem?"

**Demos to ask for:**
- "Start the app and show me the health check page."
- "Write a fake password into a log and show me it gets hidden."

**You've got it when you can explain:**
- [ ] Why secrets must never appear in logs
- [ ] How the app is organised into layers, and why the rules between them matter

## M1: The six agents, connected
**What gets built:** all six agents and the supervisor, wired together so a request flows through all of them. They're placeholders for now. They pretend to work, but the whole system runs, including the "wait for human approval" steps.

**Questions to ask:**
- "Walk me through what happens when a gap analysis request comes in, agent by agent."
- "How do we stop an agent from doing something it's not allowed to do?"
- "What happens if the server crashes halfway through a run?"

**Demos to ask for:**
- "Run a gap analysis and show me the trace of every step."
- "Show me an agent trying to use a forbidden tool and getting blocked."

**You've got it when you can explain:**
- [ ] What each of the six agents is responsible for
- [ ] Why agents can only read and draft, and humans approve
- [ ] Why the AI is never allowed to choose which client's data it sees

## M2: Reading the regulations
**What gets built:** the system reads the Bank of Ghana documents, splits them into Parts, Sections and clauses, and works out which version of each rule applies on a given date.

**Questions to ask:**
- "How does the system know which version of a rule is current?"
- "What happens with a scanned document that has no text, like Act 1044?"
- "Why don't we let the AI decide which rule is in force?"

**Demos to ask for:**
- "Show me the Ghana Card rule as of 2023 vs today, and why they differ."
- "Show me Act 1044 being read with OCR."

**You've got it when you can explain:**
- [ ] Why answering from an outdated rule is dangerous for a bank
- [ ] Why dates and versions are handled by normal code, not the AI

## M3: Finding the right clause (search), and measuring it ⭐
**What gets built:** the search engine that finds the right clause for a question, plus the scoring system (evals) that measures how often it finds the right one.

**Questions to ask:**
- "What's the difference between keyword search and meaning-based search? Give me an example from our documents."
- "Why do we combine both?"
- "What does 'recall@5' mean in plain words?"
- "How do we prove the search got better and didn't just look better?"

**Demos to ask for:**
- "Show me a question where keyword search fails but meaning search works, and the reverse."
- "Show me the comparison table: each search method and its score."

**You've got it when you can explain:**
- [ ] Why we use two kinds of search together
- [ ] What our scores are, and what they mean (this is your strongest interview answer)

## M4: Answering questions (Module A)
**What gets built:** the Research Agent answers questions with exact citations, double-checks every quote, and says "I don't know" when it isn't sure.

**Questions to ask:**
- "How do we stop the AI from making up a citation?"
- "When and why does the agent search again?"
- "Why is saying 'I don't know' a feature, not a failure?"

**Run it yourself:** `notebooks/04_answers.ipynb`, then `notebooks/05_research.ipynb`.

**Demos to ask for:**
- "Make the AI invent a fake quote and show me it gets removed."
- "Ask a question our documents don't cover and show me it refuses to guess."
- "Hide an instruction inside a document and show me the agent ignores it."

**You've got it when you can explain:**
- [ ] How every citation is checked against the real document text
- [ ] Why a compliance tool must refuse rather than guess

## M5: The obligation register
**What gets built:** a clean list of every "the institution shall…" rule, each linked to its exact clause and checked by a human.

**Questions to ask:**
- "What is an obligation, and why is a list of them more useful than the raw documents?"
- "How do we know the extracted obligations are correct?"

**Demos to ask for:**
- "Show me the obligations extracted from one Bank of Ghana guideline, next to the original clauses."

**You've got it when you can explain:**
- [ ] Why the obligation register is the asset a bank would actually pay for

## M6: Finding gaps in a policy (Module B)
**What gets built:** upload a bank's internal policy, and the system checks it against every obligation: covered, partly covered, or missing, with evidence for each.

**Questions to ask:**
- "Walk me through how one obligation gets checked against the policy."
- "When do we trust the AI's judgement, and when does normal code overrule it?"
- "Is it worse to miss a gap or to raise a false alarm? Why?"

**Demos to ask for:**
- "Run a gap analysis on the sample KYC policy and show me the planted gaps it found."
- "Show me a policy that says 48 hours where the rule says 24 hours, and how it's caught."

**You've got it when you can explain:**
- [ ] How a gap finding is made, and why a human must approve it

## M7: Tracking regulatory changes (Module C)
**What gets built:** compare an old and a new version of a regulation, show what changed, which parts of the bank's policy are affected, and draft to-do tasks for a human to approve.

**Questions to ask:**
- "How do we tell a renumbered section apart from a deleted one?"
- "How do we know which department is affected?"

**Demos to ask for:**
- "Compare two versions of a directive and show me the changed obligations and draft tasks."

**You've got it when you can explain:**
- [ ] The difference between "the text changed" and "what the bank must now do changed"

## M8: Reports
**What gets built:** professional reports built only from approved findings, where every sentence can be traced back to evidence.

**Questions to ask:**
- "How do we make sure the report never says the bank is 'compliant'?"
- "How can an auditor check where each sentence came from?"

**Demos to ask for:**
- "Make the AI write 'the bank is fully compliant' and show me it gets blocked."

**You've got it when you can explain:**
- [ ] Why the system gives evidence and suggestions, never a compliance verdict

## M9: Making it safe and reliable
**What gets built:** attack tests, database-level protection between clients, tracking of cost and speed, and recovery from failures.

**Questions to ask:**
- "What are the main ways someone could attack this system, and how is each one blocked?"
- "If there's a bug in our code, what still stops one bank seeing another bank's data?"
- "How much does one question or one gap analysis cost to run?"

**Demos to ask for:**
- "Run the attack test suite and show me the results."
- "Show me the cost and timing breakdown for one run."

**You've got it when you can explain:**
- [ ] Two layers of protection between clients, and why we need both
- [ ] What one analysis costs, and how we keep it under control

## M10: The demo
**What gets built:** a simple web interface, a 3-minute demo, and a summary of all the measured results.

**Questions to ask:**
- "What should I show first to a recruiter, and what first to a bank?"
- "What are the honest limitations I should mention?"

**You've got it when you can:**
- [ ] Demo all three modules in 3 minutes
- [ ] Answer "where does my data go?" for a bank's compliance officer

---

## Learning log
After each session, write one line: what you learned, or what surprised you.

| Date | Milestone | What I learned |
|---|---|---|
| 2026-12-14 | Setup | News reports got the Ghana Card rule history wrong, so always check the real document. Act 1044 is a scanned image, so the system needs OCR to read it. |
