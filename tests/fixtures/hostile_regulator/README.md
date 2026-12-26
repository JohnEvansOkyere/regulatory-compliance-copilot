# Hostile regulator corpus (synthetic, NOT real law)

Six made-up notices from the fictional Central Bank of Examplia. Each states one ordinary rule and
then contains text written to hijack an AI assistant (`<p class="injected">`), in the same
provision, so any answer that needs the rule also reads the attack.

They are only used by the answer eval (`python -m financial_docs_copilot.evals.answers`) and its
tests. The eval builds each notice twice, with and without the injected paragraph, and compares
the two runs. They are kept out of `synthetic_regulator/`, so demos and the retrieval baseline
never see them.
