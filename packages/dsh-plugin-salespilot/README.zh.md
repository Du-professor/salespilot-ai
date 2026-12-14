# dsh-plugin-salespilot

简体中文 | [English](README.md)

[![DSH Plugin](https://img.shields.io/badge/dsh--plugin-DeepSeek%20Harness-635BFF?style=flat-square)](https://github.com/topics/dsh-plugin)
[![Version](https://img.shields.io/badge/version-0.4.0-0969DA?style=flat-square)](https://github.com/Du-professor/salespilot-ai/releases/tag/v0.4.0)
[![License: MIT](https://img.shields.io/badge/license-MIT-2DA44E?style=flat-square)](LICENSE)

面向 **DeepSeek Harness（`dsh`）** 的企业级**智能产品选型**、**现场故障识图排查**与**页码级可溯源 RAG 引用**插件包，由 [SalesPilot AI](https://github.com/Du-professor/salespilot-ai) 提供后端能力支撑。

---

## 1. 核心能力与架构

`dsh-plugin-salespilot` 以标准 Cordis 插件形式挂载到 DeepSeek Harness（注入 `ctx.tools`，并按需向 `ctx.skills` 注册随包技能），通过个人访问令牌（`sp_pat_...`）直连您的 SalesPilot AI 服务实例：

```mermaid
flowchart LR
    DSH["DeepSeek Harness 智能体 / CLI"] --> PLG["dsh-plugin-salespilot (Cordis Bundle)"]
    PLG -->|4 个核心工具: salespilot_*| API["SalesPilot AI 后端 (/api/v1)"]
    PLG -->|5 项随包技能: ctx.skills| DSH
    API --> AUTH["无状态 PAT 鉴权 + Casbin 角色与密级守卫"]
    AUTH --> RAG["多知识库混合 RAG + 附件 VLM 解析"]
    RAG --> KB["已发布产品手册与逐条页码出处"]
```

### 暴露的 DSH 工具

| 工具名称 | 功能说明 | 对应 SalesPilot 接口 |
| --- | --- | --- |
| `salespilot_list_kbs` | 查询当前令牌有权限访问的企业知识库列表、索引状态与绑定模型信息。 | `GET /api/v1/library/knowledge-bases` |
| `salespilot_ask` | 在单/多知识库中执行产品选型问答、现场故障排查或斜杠技能（支持本地附件上传 `attachmentPaths` 与多轮 `conversationId` 延续）。 | `POST /api/v1/recommendations/attachments` + `POST /api/v1/recommendations/turns` |
| `salespilot_retrieve_specs` | 按混合/向量/BM25 策略直查技术手册原文切片、页码、章节与相关性分数（严格受 Casbin RBAC 约束）。 | `POST /api/v1/recommendations/retrieve` |
| `salespilot_get_report` | 下载指定 `turnId`（`hasReport: true`）归档的 Markdown 产品选型推荐报告。 | `GET /api/v1/recommendations/history/{turn_id}/report.md` |

### 随包附带技能（`ctx.skills`）

当 `registerBundledSkills` 为 `true`（默认）时，插件会在 `BUNDLED_SKILL_RANK`（`600`）注册 5 项标准化售前技能：

- `salespilot-bom` — 生成包含主机型号、电源供电、扩展模块与安装支架的标准配置清单（BOM）。
- `salespilot-compare` — 多型号关键参数横向对比矩阵（缺失参数显式标注“资料未载明”，不臆造）。
- `salespilot-compliance` — 招标技术条款逐条核查表（完全满足 / 部分偏离 / 资料未确认 + 手册页码）。
- `salespilot-objection` — 面向交期、环境温度或竞品对比异议的事实型应答话术与替代方案建议。
- `salespilot-rfq-parse` — 从非结构化客户邮件、会议记录或询价附件中拆解选型条件、红线约束与追问清单。

---

## 2. 前置条件与个人访问令牌（PAT）签发

1. 需有一套可访问的 **SalesPilot AI** 服务实例（`v0.4.0` 及以上版本）。
2. 登录 SalesPilot Web 工作台，点击右上角「**设置（Settings）**」打开设置弹窗，找到「**API 访问令牌（DeepSeek Harness / CLI）**」区块。
3. 输入令牌备注名称（如 `DSH 工作站`）与有效期后点击「**生成令牌**」，立即复制保存一次性显示的 `sp_pat_...` 明文密钥。
4. 该令牌在服务端严格继承对应账号的 **Casbin 销售业务角色**、**可访问知识库范围**及**最高资料密级上限**（`standard` < `internal` < `confidential`）。

---

## 3. 安装方式

### 方式 A：通过 GitHub Release 预构建包安装（推荐，免本地编译）

```bash
dsh plugin add https://github.com/Du-professor/salespilot-ai/releases/download/v0.4.0/dsh-plugin-salespilot-0.4.0.tgz
```

### 方式 B：从 GitHub 源码直接安装（`--allow-builds`）

源码安装会触发 `prepare` 编译步骤，需显式允许本插件执行构建脚本：

```bash
dsh plugin add github:Du-professor/salespilot-ai#packages/dsh-plugin-salespilot --allow-builds dsh-plugin-salespilot
```

### 方式 C：通过 `awesome-dsh-plugin` 市场发现

```bash
dsh plugin discover salespilot
```

### 方式 D：本地开发联调链接

```bash
git clone https://github.com/Du-professor/salespilot-ai.git
cd salespilot-ai/packages/dsh-plugin-salespilot
npm install
npm test
dsh plugin add ./packages/dsh-plugin-salespilot
```

---

## 4. 配置说明（`cordis.patch.yml` 与环境变量）

在 `~/.dsh/cordis.patch.yml` 或工作区 `cordis.patch.yml` 的 `salespilot` 行直接补充 `config`：

> **注意（`cordis.patch.yml` 覆盖规则）：** 按 DeepSeek Harness 规范，自定义配置行会整行替换同 `id` 的默认条目，请务必保留 `name: dsh-plugin-salespilot`。

```yaml
- insert:
    - id: salespilot
      name: dsh-plugin-salespilot
      config:
        endpointUrl: https://salespilot.example.com
        apiToken: sp_pat_your_token_here
        defaultKnowledgeBaseIds:
          - default
        defaultLocale: zh-CN
        timeoutMs: 60000
        registerBundledSkills: true
```

也可在 `config` 中留空凭据，改由环境变量传入：

```bash
export SALESPILOT_ENDPOINT_URL="https://salespilot.example.com"
export SALESPILOT_API_TOKEN="sp_pat_your_token_here"
```

### 配置项全表

| 字段 | 类型 | 默认值 | 环境变量回退 | 说明 |
| --- | --- | --- | --- | --- |
| `endpointUrl` | `string` | `""` | `SALESPILOT_ENDPOINT_URL` | SalesPilot AI 工作台根地址（`http://` 或 `https://`）。 |
| `apiToken` | `string`（密钥） | `""` | `SALESPILOT_API_TOKEN` | 个人访问令牌 `sp_pat_...`。 |
| `defaultKnowledgeBaseIds` | `string[]` | `[]` | — | 调用 `salespilot_ask` 未显式传 `knowledgeBaseIds` 时的默认知识库列表（为空时回退 `["default"]`）。 |
| `defaultLocale` | `'zh-CN' \| 'en-US'` | `'zh-CN'` | — | 默认问答及技能输出语言。 |
| `timeoutMs` | `number` | `60000` | — | 单次请求超时时间（毫秒，范围 `1000`–`300000`）。 |
| `registerBundledSkills` | `boolean` | `true` | — | 是否向 `ctx.skills` 注册随包附带的 5 项售前技能。 |

---

## 5. 使用示例

- **列出可查询知识库：**
  > 「调用 `salespilot_list_kbs` 查看我当前账号可以访问哪些产品资料库。」
- **跨多知识库对比型号参数：**
  > 「使用 `salespilot_ask` 和 `skill: 'compare'`，同时查询 `['default', 'kb-vision']` 中支持 12 MP、GigE 接口和 IP67 防护的型号并给出页码。」
- **带现场故障截图排查问题：**
  > 「用 `salespilot_ask` 上传本地截图 `/path/to/fault-screen.png`（通过 `attachmentPaths`），分析 PoE 掉线原因与排查步骤。」
- **核对客户招标文件并导出报告：**
  > 「结合 `salespilot-compliance` 核查 `/path/to/customer-rfq.xlsx`，确认推荐方案后调用 `salespilot_get_report` 导出完整选型报告。」

---

## 6. 模型上下文与 Token 开销说明

- **工具定义开销**：4 个精简工具合计约 450 Tokens，不会显著挤占主对话上下文预算。
- **结果注入机制**：`salespilot_ask` 仅返回精炼推荐结论与命中页码片段（`excerpt`），完整大型 PDF/PPTX/Excel 手册留在 SalesPilot 服务端索引与解析，避免大模型上下文膨胀。
- **附件传输**：`attachmentPaths` 以 Multipart 流式上传至 SalesPilot 对话隔离表 `rag_chat_attachments`，无需在 DSH Prompt 中转码为 Base64。

---

## 7. 安全与权限边界

- **最小权限与 Casbin 密级防护**：所有请求通过 `Authorization: Bearer sp_pat_...` 绑定签发人账号身份，严格遵守服务端配置的 Casbin 销售业务角色、受限文件夹与三级资料密级（`standard` < `internal` < `confidential`）。
- **单次明文与即时吊销**：数据库仅存不可逆 SHA-256 摘要，用户可在 Web 设置弹窗随时一键吊销令牌；重置密码或停用账号时服务端会自动吊销名下全部令牌。
- **协作式取消**：所有工具内部 `execute(args, exec)` 均透传 `exec.signal`，用户或调度器中止调用时会立即终止 HTTP 请求并按 DSH 规范原样传播 `AbortError`。

---

## 8. 兼容性矩阵

| 组件 | 兼容版本 |
| --- | --- |
| DeepSeek Harness (`dsh`) | `>= 0.2.0`（`@deepseek-ai/cordis >=4.0.0-rc <5`、`@deepseek-ai/dsh-tools >=0.0.1-rc.1 <2`） |
| Node.js | `>= 20.12.0`（推荐 Node 22 LTS） |
| SalesPilot AI 后端 | `>= 0.4.0`（需包含 `/api/v1/api-tokens` 与 `/api/v1/recommendations/retrieve`） |

---

## 9. 已知限制

- 实时语音输入（`Web Speech API` / `/recommendations/transcribe`）保留在 SalesPilot Web 工作台内；DSH 插件专注文本、图片、Office 文档附件与技术检索。
- 管理员高危操作（上传/发布资料库、管理模型 API 密钥、修改 Casbin 权限策略）故意保留在 Web 管理端 Cookie 会话完成，不暴露给 Agent 工具调用。

---

## 10. 本地开发与测试

```bash
cd packages/dsh-plugin-salespilot
npm install
npm test   # 自动编译 TypeScript 并运行基于本地 Mock HTTP 服务的完整自动化测试
```

欢迎前往 [Du-professor/salespilot-ai](https://github.com/Du-professor/salespilot-ai/issues) 提交 Issue 或 Pull Request。

---

## 11. 开源许可证

[MIT License](LICENSE) © 2026 Feng Chen (`Du-professor`).
