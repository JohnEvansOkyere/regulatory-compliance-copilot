# Document ingestion and OCR

## Pipeline stages
1. Upload validation
2. Malware scanning integration seam (required before real-world deployment)
3. Immutable original storage
4. File fingerprinting and duplicate detection
5. PDF/image page rendering where needed
6. OCR/layout parsing
7. Page quality assessment
8. Document classification
9. Schema-based field extraction
10. Deterministic validation
11. Human verification queue
12. Optional policy indexing

## Parsing strategy
Use a layout-aware parser such as Docling as the first candidate. Keep an adapter interface so OCR/parser vendors can be swapped. For image-only or low-quality pages, evaluate an OCR fallback such as Tesseract or PaddleOCR. Do not assume OCR is accurate; store page-level quality and extraction provenance.

## Field extraction contract
Each field should resemble:
```json
{
  "field_name": "requested_amount",
  "value": {"amount": 12000, "currency": "GHS"},
  "status": "extracted",
  "confidence": 0.91,
  "source": {
    "document_id": "synthetic-document-id",
    "page_number": 2,
    "region": null
  },
  "validation_errors": []
}
```

Allowed statuses: extracted, not_found, unreadable, ambiguous, needs_review.

Confidence must be calibrated against evaluation data before it is used to automate routing. Initially, use conservative thresholds and human review.

## Synthetic scan set
Create:
- clean digital PDF
- low-resolution scan
- skewed/rotated page
- faint text
- multi-page pack
- handwritten annotation (mark as unsupported if OCR cannot reliably handle it)
- duplicate page
- missing page
- mixed document types

Do not use real Ghanaian customer documents. Synthetic names, addresses, employers, account numbers, signatures, and ID numbers must be obviously fictional and non-valid.
