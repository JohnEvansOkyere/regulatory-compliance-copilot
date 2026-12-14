# Acceptance criteria

A milestone is accepted only when its relevant criteria pass.

## End-to-end demo acceptance
- [ ] Upload a synthetic multi-page loan pack.
- [ ] Reject unsupported file types and oversized files.
- [ ] Preserve original file and hash.
- [ ] Show ingestion status and page-level parsing results.
- [ ] Display document classification and confidence.
- [ ] Extract configured fields with source page and status.
- [ ] Mark missing, unreadable, and ambiguous values distinctly.
- [ ] Allow human correction and record an audit event.
- [ ] Retrieve relevant clauses from the correct policy version.
- [ ] Every policy claim has a verifiable page/section citation.
- [ ] Abstain when no relevant policy evidence exists.
- [ ] Flag policy version conflicts.
- [ ] Generate a preliminary review pack without an approval/decline decision.
- [ ] Demonstrate prompt-injection resistance using a synthetic malicious document.
- [ ] Demonstrate tenant-isolation tests.
- [ ] Publish evaluation metrics with dataset and configuration details.

## Demo narrative
A fictional branch receives a loan application pack. A staff member scans/uploads it. The system identifies the documents, extracts key fields, points out missing evidence, and lets a reviewer correct uncertain data. The loan officer asks what the sample lending policy requires for a particular supporting document. The system retrieves the relevant current clause, cites its page and section, and generates a preliminary review pack. The human remains responsible for the final decision.
