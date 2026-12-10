---
slug: rfq-parse
name_zh: 客户询价需求结构化拆解
name_en: RFQ Requirement Extraction
summary_zh: 从零散邮件、语音转写或规格文档中提取关键选型参数、红线约束与待追问清单。
summary_en: Extract structured selection parameters, hard constraints, and missing questions from messy RFQ emails, transcripts, or spec sheets.
output_format: checklist
---

## Prompt (zh-CN)
请将客户发来的非结构化询价描述或附件文本，拆解为清晰的产品选型输入卡片：
1. 结构化列出已明确条件：应用场景/行业、环境温度与防护要求、核心算力/接口指标、供电与尺寸限制、数量与交期线索；
2. 标出高风险红线约束与信息缺口，按优先级列出 3 个以内建议销售立即向客户追问的问题；
3. 若资料库已有明显匹配型号，附带给出初步候选方向及依据引用。

## Prompt (en-US)
Structure messy customer RFQ messages, voice transcripts, or attached text into a clear selection brief:
1. Extract confirmed parameters: industry/use case, temperature/ingress limits, compute & I/O specs, power/mechanical constraints, and quantity/timeline clues.
2. Flag critical constraints and missing specifications, prioritizing up to 3 high-impact follow-up questions for the customer.
3. Include initial candidate models with verified manual citations when evidence supports a preliminary match.
