# Learning notebooks

One notebook per finished phase. You run small steps of the project's **real code** and see what each one does.

## Start
```
make notebooks
```
Your browser opens. Double-click a notebook, then press **Shift + Enter** to run one cell at a time, from the top.

| Notebook | Phase | What you'll see |
|---|---|---|
| `00_foundation` | M0 | Logins, roles, and secrets being hidden in logs |
| `01_agents` | M1 | Agents passing work along, a blocked agent, a human approving |
| `02_reading_regulations` | M2 | A PDF becoming clauses, and which version applies on a date |
| `03_search` | M3 | Search by words and by meaning, and how we score it |
| `04_answers` | M4, part 1 | Made-up quotes being caught and removed |
| `05_research` | M4, parts 2 to 4 | The research agent: searching again, follow-up questions, a hijacked AI, scores |

M5 to M10 aren't built yet. Each gets its notebook when it's finished.

## Good to know
- **Safe:** fictional documents, in memory, no API key, no cost. You can't break the project's data.
- **Stuck?** Menu *Kernel → Restart Kernel and Run All Cells*.
- **The AI is scripted, or a rule-based stand-in** (`05_research`). A real model can be connected, but it costs money per question, so no notebook uses one. Search, checks and approvals are real.
- **Meaning search** in `03_search` needs `make setup-embeddings` once (about 130 MB for the model, plus its software).
- 🧪 marks something to change and try. ✅ means the code just proved the point; if it stops being true, the notebook stops with an error.

## For contributors
`lab.py` holds the shared set-up. Run `make notebooks-check` after changing the code. Never save real regulation text
or tenant data in a notebook's output (INV-02): print counts instead.
