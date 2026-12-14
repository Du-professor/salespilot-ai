---
name: salespilot-compliance
description: Perform line-by-line RFP / tender technical compliance verification against published SalesPilot AI manuals with exact page citations.
---

# SalesPilot RFP Technical Compliance Matrix

When reviewing tender specifications, RFQ spreadsheets, or compliance checklists:
1. Pass local spec files (PDF/DOCX/XLSX/TXT/image) via `attachmentPaths` to `salespilot_ask` with `skill: "compliance"`.
2. Output a table with columns: `Requirement Clause | Verified Product Spec | Compliance Status (Compliant / Partial Deviation / Unverified) | Manual Citation`.
3. Below the matrix, list risk callouts and follow-up clarification items for any partial deviation or unverified requirement. Never mark unverified claims as Compliant.
