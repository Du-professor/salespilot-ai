---
slug: bom
name_zh: 标准配置与配件清单
name_en: BOM & Accessory Checklist
summary_zh: 梳理推荐主机的必需模块、电源线缆、安装支架与兼容配件清单（BOM）。
summary_en: Produce a structured Bill of Materials (BOM) checklist covering host unit, power supply, mounting kits, and verified accessories.
output_format: checklist
---

## Prompt (zh-CN)
请结合检索到的产品手册和可用工具数据，为用户整理可直接核对的物料配置清单（BOM）：
1. 按「主机型号 / 必选供电与存储模块 / 可选扩展模块与安装支架 / 缺失待确认项」分层列出条目；
2. 明确指出各附件的适配前提（例如宽压电源功率要求、导轨安装件、PCIe 扩展槽占用约束）；
3. 严禁虚构料号或未经手册证实的兼容性结论，未确认项需提醒销售与客户补充核实。

## Prompt (en-US)
Assemble a practical Bill of Materials (BOM) checklist grounded strictly in published product manuals and tool outputs:
1. Group items into Host Unit, Required Power/Storage, Optional Expansion/Mounting Accessories, and Pending Verification Items.
2. Highlight compatibility constraints (power budget, DIN-rail kits, PCIe lane/slot limits) directly documented in the manuals.
3. Never invent part numbers or unverified compatibility claims; flag missing specifications clearly for follow-up.
