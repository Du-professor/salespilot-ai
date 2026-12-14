---
name: salespilot-compare
description: Compare candidate product models side-by-side with a verified specification matrix and scenario trade-offs using SalesPilot AI manuals.
---

# SalesPilot Multi-Model Spec Comparison

When comparing two or more hardware/software models or vendor options:
1. Invoke `salespilot_ask` with `skill: "compare"` against the relevant SalesPilot knowledge base(s).
2. If specific datasheet numbers need deeper cross-checking, call `salespilot_retrieve_specs` with `mode: "raw_retrieval"`.
3. Render a clean comparison table covering compute/CPU, I/O ports & protocols, operating temperature/IP rating, power/mounting, and documented limitations with page citations. Explicitly mark undocumented attributes as "Not specified in manual".
