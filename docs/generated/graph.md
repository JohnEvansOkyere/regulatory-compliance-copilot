# Compiled agent graph

Generated from `agents/graph.py` by `make graph`. Do not edit by hand.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	research(research)
	citation_verifier(citation_verifier)
	policy_analysis(policy_analysis)
	gap_analysis(gap_analysis)
	monitoring(monitoring)
	reporting(reporting)
	review_findings(review_findings)
	approve_tasks(approve_tasks)
	approve_publication(approve_publication)
	__end__([<p>__end__</p>]):::last
	__start__ --> supervisor;
	approve_publication -.-> supervisor;
	approve_tasks -.-> supervisor;
	citation_verifier --> supervisor;
	gap_analysis --> review_findings;
	monitoring -.-> approve_tasks;
	monitoring -.-> supervisor;
	policy_analysis -.-> gap_analysis;
	policy_analysis -.-> review_findings;
	policy_analysis -.-> supervisor;
	reporting -.-> approve_publication;
	reporting -.-> supervisor;
	research --> citation_verifier;
	review_findings -.-> supervisor;
	supervisor -.-> __end__;
	supervisor -.-> monitoring;
	supervisor -.-> policy_analysis;
	supervisor -.-> reporting;
	supervisor -.-> research;
	approve_publication -.-> approve_publication;
	approve_tasks -.-> approve_tasks;
	review_findings -.-> review_findings;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
