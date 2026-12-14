# Implementation roadmap

Executable specs: **[`docs/milestones/`](milestones/README.md)** · Current state: **[`docs/PROGRESS.md`](PROGRESS.md)**

```mermaid
flowchart LR
  M0[M0 Platform] --> M1[M1 Full agent runtime<br/>6 agents wired]
  M1 --> M2[M2 Corpus ingestion]
  M2 --> M3[M3 Hybrid retrieval + evals]
  M3 --> M4[M4 Module A · Research Agent]
  M3 --> M5[M5 Obligation register]
  M4 --> M6[M6 Module B · Gap Analyzer]
  M5 --> M6
  M6 --> M7[M7 Module C · Change Analyzer]
  M7 --> M8[M8 Reporting Agent]
  M8 --> M9[M9 Hardening]
  M9 --> M10[M10 UI · MCP · demo · benchmark]
```

## Sequencing logic
1. **Architecture first, at full shape (M0–M1).** The supervisor, six agents, tools, budgets, HITL, checkpoints, and traces run end to end on stubs. Everything after this fills in a fixed frame.
2. **Data and retrieval before generation (M2–M3).** You can't fix answers built on wrong provisions. Retrieval gets its own eval baseline.
3. **One module at a time, each made real behind evals (M4–M8).** Each agent replaces its stub only when it beats the eval gates.
4. **Hardening as a milestone (M9).** The adversarial, isolation, and failure tests are what make the claims credible to a bank.
5. **Product surface last (M10).** The UI and demo show capability that already exists and is measured.

## Rough effort (one engineer + coding agents, part-time)
M0–M1 ≈ 1.5 weeks · M2–M3 ≈ 2 weeks · M4–M5 ≈ 2 weeks · M6–M7 ≈ 2–3 weeks · M8–M10 ≈ 2–3 weeks.
Show work publicly at M1 (architecture), M3 (retrieval report), M6 (gap analyzer demo), and M10.

## Stretch (after M10)
- **Additional jurisdictions** as corpus packs (CBN Nigeria, CBK Kenya), proving the core is jurisdiction-agnostic.
- **Embedding/reranker fine-tuning** on in-domain query–provision pairs, with a measured lift.
- **GraphRAG over the cross-reference and definition graph**, for multi-hop questions.
- **Calibrated finding confidence** from reviewer accept/reject data (ECE reported).
- **Feedback loop:** reviewer edits feed regression datasets automatically.
- **Controls mapping:** link obligations to internal controls and evidence artefacts (a GRC-lite feature).
