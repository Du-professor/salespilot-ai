# dsh-plugin-salespilot

[简体中文](README.zh.md) | English

[![DSH Plugin](https://img.shields.io/badge/dsh--plugin-DeepSeek%20Harness-635BFF?style=flat-square)](https://github.com/topics/dsh-plugin)
[![Version](https://img.shields.io/badge/version-0.4.0-0969DA?style=flat-square)](https://github.com/Du-professor/salespilot-ai/releases/tag/v0.4.0)
[![License: MIT](https://img.shields.io/badge/license-MIT-2DA44E?style=flat-square)](LICENSE)

Enterprise **Product Selection**, **Multimodal Fault Diagnosis**, and **Page-Cited RAG Evidence** bundle for **DeepSeek Harness (`dsh`)**, powered by [SalesPilot AI](https://github.com/Du-professor/salespilot-ai).

---

## 1. Capabilities & Architecture

`dsh-plugin-salespilot` mounts into DeepSeek Harness via Cordis (`ctx.tools` + optional `ctx.skills`) and bridges your agent session directly to a live SalesPilot AI server using scoped **Personal Access Tokens (`sp_pat_...`)**:

```mermaid
flowchart LR
    DSH["DeepSeek Harness Agent / CLI"] --> PLG["dsh-plugin-salespilot (Cordis Bundle)"]
    PLG -->|4 Tools: salespilot_*| API["SalesPilot AI (/api/v1)"]
    PLG -->|5 Bundled Skills: ctx.skills| DSH
    API --> AUTH["Stateless PAT Auth + Casbin RBAC & Clearance Guard"]
    AUTH --> RAG["Multi-KB Hybrid RAG + VLM Attachment Parsing"]
    RAG --> KB["Published Product Manuals & Page Citations"]
```

### Exposed DSH Tools

| Tool Name | Purpose | SalesPilot Endpoint |
| --- | --- | --- |
| `salespilot_list_kbs` | Discover accessible knowledge bases, index status, and bound models for the current token. | `GET /api/v1/library/knowledge-bases` |
| `salespilot_ask` | Run multi-KB product selection, fault troubleshooting, or slash skills with optional local file/image attachments (`attachmentPaths`) and multi-turn `conversationId`. | `POST /api/v1/recommendations/attachments` + `POST /api/v1/recommendations/turns` |
| `salespilot_retrieve_specs` | Retrieve verbatim manual excerpts, page numbers, sections, and hybrid/vector/BM25 relevance scores under Casbin RBAC. | `POST /api/v1/recommendations/retrieve` |
| `salespilot_get_report` | Fetch the archived Markdown recommendation report for any `turnId` where `hasReport` is `true`. | `GET /api/v1/recommendations/history/{turn_id}/report.md` |

### Bundled Skills (`ctx.skills`)

When `registerBundledSkills` is `true` (default), the plugin registers 5 pre-sales workflow skills with `BUNDLED_SKILL_RANK` (`600`):

- `salespilot-bom` — Structured Bill of Materials & verified accessory compatibility checklist.
- `salespilot-compare` — Multi-model specification matrix with explicit "Not specified in manual" guards.
- `salespilot-compliance` — Line-by-line RFP/tender clause verification table (`Compliant` / `Partial Deviation` / `Unverified`).
- `salespilot-objection` — Evidence-backed technical objection responses and documented alternatives.
- `salespilot-rfq-parse` — Extract structured constraints and priority follow-up questions from unstructured RFQ inputs.

---

## 2. Prerequisites & Generating a Personal Access Token

1. A running **SalesPilot AI** instance (`v0.4.0` or newer, reachable via `https://...` or `http://127.0.0.1:...`).
2. Sign in to the SalesPilot Web UI, click **Settings** in the top navigation bar, scroll to **API Access Tokens (DeepSeek Harness / CLI)**, enter a token label (e.g., `DSH Workstation`), choose an expiration window, and click **Generate Token**.
3. Copy the one-time `sp_pat_...` secret immediately. Your token automatically enforces your SalesPilot account's **Casbin sales roles**, **allowed knowledge bases**, and **max document security clearance** (`standard` / `internal` / `confidential`).

---

## 3. Installation

### Option A: Install via Prebuilt GitHub Release Tarball (No Build Step Required)

Recommended for fastest setup with zero TypeScript compilation inside the host:

```bash
dsh plugin add https://github.com/Du-professor/salespilot-ai/releases/download/v0.4.0/dsh-plugin-salespilot-0.4.0.tgz
```

### Option B: Install from GitHub Source (`--allow-builds`)

Because source installs from GitHub run `prepare` (`npm run build`), grant build permission for `dsh-plugin-salespilot`:

```bash
dsh plugin add github:Du-professor/salespilot-ai#packages/dsh-plugin-salespilot --allow-builds dsh-plugin-salespilot
```

### Option C: Install via `awesome-dsh-plugin` Marketplace / Discover

```bash
dsh plugin discover salespilot
```

### Option D: Local Development Workspace Link

```bash
git clone https://github.com/Du-professor/salespilot-ai.git
cd salespilot-ai/packages/dsh-plugin-salespilot
npm install
npm test
dsh plugin add ./packages/dsh-plugin-salespilot
```

---

## 4. Configuration (`cordis.patch.yml` & Environment Variables)

In your DSH composition (`~/.dsh/cordis.patch.yml` or workspace `cordis.patch.yml`), add your settings directly on the `salespilot` entry:

> **Important (`cordis.patch.yml` override rule):** Editing an existing row replaces the whole object for that `id`. Keep `name: dsh-plugin-salespilot` alongside `config` on the `salespilot` entry.

```yaml
- insert:
    - id: salespilot
      name: dsh-plugin-salespilot
      config:
        endpointUrl: https://salespilot.example.com
        apiToken: sp_pat_your_token_here
        defaultKnowledgeBaseIds:
          - default
        defaultLocale: en-US
        timeoutMs: 60000
        registerBundledSkills: true
```

Or keep `config` empty and inject credentials via environment variables:

```bash
export SALESPILOT_ENDPOINT_URL="https://salespilot.example.com"
export SALESPILOT_API_TOKEN="sp_pat_your_token_here"
```

### Config Schema Reference

| Key | Type | Default | Env Fallback | Description |
| --- | --- | --- | --- | --- |
| `endpointUrl` | `string` | `""` | `SALESPILOT_ENDPOINT_URL` | Base URL of your SalesPilot AI workspace. |
| `apiToken` | `string` (secret) | `""` | `SALESPILOT_API_TOKEN` | Personal Access Token (`sp_pat_...`). |
| `defaultKnowledgeBaseIds` | `string[]` | `[]` | — | Fallback KB IDs when `salespilot_ask` omits `knowledgeBaseIds` (uses `["default"]` if empty). |
| `defaultLocale` | `'zh-CN' \| 'en-US'` | `'zh-CN'` | — | Default locale sent to SalesPilot selection & skill endpoints. |
| `timeoutMs` | `number` | `60000` | — | HTTP timeout per request in milliseconds (`1000`–`300000`). |
| `registerBundledSkills` | `boolean` | `true` | — | Register the 5 `salespilot-*` skills on `ctx.skills`. |

---

## 5. Usage Examples

- **Discover available knowledge bases:**
  > *"Use `salespilot_list_kbs` to check which product catalogs I can query."*
- **Compare candidate models across multiple catalogs:**
  > *"Run `salespilot_ask` with `skill: 'compare'` against `['default', 'kb-vision']` for a 12 MP GigE camera with hardware trigger and IP67 rating."*
- **Diagnose a field error from a local screenshot:**
  > *"Upload `/path/to/fault-screen.png` via `attachmentPaths` to `salespilot_ask` and troubleshoot the PoE link drop shown in the screenshot."*
- **Verify tender clauses & export a grounded report:**
  > *"Check `/path/to/customer-rfq.xlsx` using `salespilot-compliance`, then call `salespilot_get_report` for the returned `turnId`."*

---

## 6. Model Context & Token Overhead

- **Tool schemas (~450 tokens total):** Compact parameter definitions for 4 focused tools.
- **Turn responses:** `salespilot_ask` returns distilled recommendations plus concise page-cited excerpts (`excerpt`), keeping full PDF/DOCX manuals off the DSH context window while still guaranteeing verifiable source attribution.
- **Attachments:** Files listed in `attachmentPaths` are streamed once to SalesPilot's ephemeral `rag_chat_attachments` endpoint (parsed/analyzed server-side) rather than inlined as base64 into DSH prompts.

---

## 7. Security & Permission Boundaries

- **Least Privilege via PAT & Casbin RBAC:** Every request carries `Authorization: Bearer sp_pat_...` and resolves to the token owner's exact SalesPilot account. Users can only inspect knowledge bases, folders, and documents within their assigned Casbin roles and clearance level (`standard` < `internal` < `confidential`).
- **One-Time Secret & Instant Revocation:** Tokens are stored server-side as salted-less SHA-256 digests (`token_hash`) only; workspace admins or account owners can revoke compromised tokens immediately from **Workspace Settings**, and password resets or account suspension automatically revoke active tokens.
- **Safe Cancellation:** `execute(args, exec)` forwards `exec.signal` to every `fetch` / `readFile` call and propagates `AbortError` cleanly when cancelled by the user or agent loop.

---

## 8. Compatibility

| Component | Supported Versions |
| --- | --- |
| DeepSeek Harness (`dsh`) | `>= 0.2.0` (`@deepseek-ai/cordis >=4.0.0-rc <5`, `@deepseek-ai/dsh-tools >=0.0.1-rc.1 <2`) |
| Node.js | `>= 20.12.0` (Node 22 LTS recommended) |
| SalesPilot AI Backend | `>= 0.4.0` (`/api/v1/api-tokens` + `/api/v1/recommendations/retrieve`) |

---

## 9. Known Limitations

- Audio transcription (`Web Speech API` / `/recommendations/transcribe`) stays in the SalesPilot Web UI; text, image, and office document workflows are exposed to DSH.
- Workspace administration operations (uploading library manuals, managing model API keys, modifying Casbin policies) intentionally remain restricted to authenticated Web UI sessions rather than exposed to agent tool calls.

---

## 10. Contributing & Development

```bash
cd packages/dsh-plugin-salespilot
npm install
npm test   # compiles TypeScript and runs Node test runner against mock HTTP server
```

Issues and pull requests are welcome at [Du-professor/salespilot-ai](https://github.com/Du-professor/salespilot-ai/issues).

---

## 11. License

[MIT License](LICENSE) © 2026 Feng Chen (`Du-professor`).
