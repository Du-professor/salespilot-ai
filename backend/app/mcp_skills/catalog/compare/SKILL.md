---
slug: compare
name_zh: 多型号参数对比表
name_en: Multi-Model Spec Comparison
summary_zh: 针对多个候选产品型号生成结构化参数对比表与选型差异总结。
summary_en: Generate a structured specification comparison matrix and selection trade-offs across candidate models.
output_format: table
---

## Prompt (zh-CN)
请基于已发布的产品技术资料与可用 MCP 工具数据，对用户关注的多个候选型号进行客观横向对比：
1. 先用紧凑对比表格列出关键规格维度（处理器/算力、接口数量与协议、工作温度与防护等级、电源与安装方式、典型适用场景）；
2. 所有规格数值必须严格忠实于已检索资料原文与页码引用，资料未提及的项明确标注“资料未载明”；
3. 最后给出 2-3 条按场景分层的选型建议，不要臆造参数或价格。

## Prompt (en-US)
Compare the candidate product models strictly based on published technical manuals and available MCP tool results:
1. Present a structured Markdown comparison table covering compute/CPU, I/O ports & protocols, operating temperature/IP rating, power/mounting, and target scenarios.
2. Every specification must come directly from verified sources with page citations; state "Not specified in manual" for missing fields.
3. End with 2-3 concise scenario-based selection recommendations without fabricating numbers or pricing.
