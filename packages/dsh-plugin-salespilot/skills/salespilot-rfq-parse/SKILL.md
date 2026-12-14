---
name: salespilot-rfq-parse
description: Extract structured selection criteria, hard constraints, and missing questions from messy RFQ emails, transcripts, or attachments via SalesPilot AI.
---

# SalesPilot RFQ Requirement Extraction

When given an unstructured customer email, meeting note, or attached RFQ file:
1. Call `salespilot_ask` with `skill: "rfq-parse"` and attach local RFQ documents or photos via `attachmentPaths`.
2. Summarize confirmed selection constraints: industry/scenario, operating temperature & IP rating, compute & I/O ports, power & mechanical limits, quantity & timeline clues.
3. Prioritize up to 3 high-impact clarifying questions and present any preliminary candidate models with manual citations.
