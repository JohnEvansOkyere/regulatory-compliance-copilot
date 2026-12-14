# Evaluation plan

Evaluation is a first-class feature, not a final polish task. Build a small gold dataset before tuning prompts.

## Evaluation layers

### 1. OCR / document parsing
- Character error rate (CER) where ground truth is available
- Word error rate (WER)
- Page detection accuracy
- Table/field extraction accuracy
- Page-level failure rate

### 2. Classification and extraction
- Document classification precision/recall/F1 by class
- Field exact match / normalised match
- Date and currency parse accuracy
- Source-page attribution accuracy
- Calibration: confidence vs observed correctness
- Human correction rate

### 3. Retrieval
- Recall@k
- Precision@k
- MRR / nDCG
- Effective-version retrieval accuracy
- Tenant/access filter leakage tests (must be zero)

### 4. Generated answer
- Citation precision and citation recall
- Claim-level faithfulness
- Answer relevance
- Abstention precision/recall
- Unsupported critical-claim count (target zero in critical test set)

### 5. Workflow
- Successful completion rate
- Retry/idempotency correctness
- Human-review routing accuracy
- Audit event completeness
- Unauthorized action count (target zero)

## Initial test set
Create at least:
- 30 policy questions with gold source sections
- 15 questions with no answer in the knowledge base (expected abstention)
- 10 version/effective-date questions
- 10 conflicting-policy questions
- 20 synthetic document packs with field ground truth
- 10 deliberately degraded scans
- 10 prompt-injection documents

Keep train/dev/test splits separate. Do not tune on the final test set.

## Reporting
Every experiment records:
- dataset version/hash
- parser/OCR version
- embedding model/version
- chunking strategy
- retriever config
- reranker config
- LLM and prompt version
- metrics and known failure cases

Never advertise target metrics as achieved metrics. Publish measured results with sample size and limitations.
