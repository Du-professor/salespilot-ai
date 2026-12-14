---
name: salespilot-objection
description: Draft grounded pre-sales responses to customer technical objections (lead time, temperature limits, expansion slots, alternatives) backed by SalesPilot AI manuals.
---

# SalesPilot Technical Objection Handling

When addressing a customer concern or competitive challenge:
1. Call `salespilot_ask` with `skill: "objection"` (or query troubleshooting docs via `salespilot_retrieve_specs`).
2. Identify the operational root concern first, then craft a clear explanation strictly grounded in documented specifications and boundary conditions.
3. If the initial product hits a documented limit, surface verified alternative models from the SalesPilot response and 1-2 clarifying questions.
