---
name: salespilot-bom
description: Assemble a structured Bill of Materials (BOM) and verified accessory checklist grounded in SalesPilot AI product manuals. Use when the customer needs host units, power modules, DIN-rail kits, or compatible spare parts.
---

# SalesPilot BOM & Accessory Checklist

When the user requests a configuration BOM or accessory list:
1. Call `salespilot_list_kbs` if you do not yet know the target knowledge base IDs.
2. Call `salespilot_ask` with `skill: "bom"` (or `salespilot_retrieve_specs` for missing module datasheets) and pass any relevant local datasheet paths via `attachmentPaths`.
3. Present the BOM grouped into:
   - Host unit & primary part numbers
   - Required power supply, storage, and thermal components
   - Optional expansion modules & mounting brackets
   - Compatibility constraints & pending customer confirmations
4. Keep every specification faithful to returned page citations; never invent part numbers.
