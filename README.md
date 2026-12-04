<div align="center">

<img src="public/logo.png" alt="SalesPilot AI Logo" width="128" />

# SalesPilot AI

**面向企业销售与售前团队的多模态智能产品选型、技术支持与 AI 销售培训工作台**
<br />
*Enterprise Multimodal Product Selection, Technical Support & AI Sales Training Workspace*

<p>
  <a href="https://github.com/Du-professor/salespilot-ai/releases/tag/v0.1.0"><img src="https://img.shields.io/badge/release-v0.1.0-0969DA?style=flat-square" alt="Release v0.1.0" /></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/FastAPI-0.126-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vue-3.5-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white" alt="Vue 3.5" />
  <img src="https://img.shields.io/badge/LangGraph-RAG-1C3C3C?style=flat-square" alt="LangGraph RAG" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Compose" />
  <img src="https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL pgvector" />
  <a href="#english-documentation"><img src="https://img.shields.io/badge/Docs-中文_%7C_English-EB5757?style=flat-square" alt="Bilingual Docs" /></a>
</p>

**[简体中文](#中文文档) · [English](#english-documentation)**

</div>

---

## 中文文档

> [Switch to English ↗](#english-documentation)

SalesPilot AI 是面向企业销售与售前团队的多模态智能产品选型、现场技术支持与 AI 销售培训工作台。团队上传产品规格书、技术手册或培训课件后，销售工程师可通过文字、语音口述、客户参数文档或现场故障截图发起对话，获取基于手册硬性指标核验的型号推荐、排查指导、逐条原文引用以及可下载的原件手册与推荐报告；同时内置面向新人的课程生成、闯关测验与 AI 客户异议陪练闭环。

### 核心功能

| 模块 | 能力说明 |
| --- | --- |
| **多模态智能选型与技术支持** | 支持文字提问、浏览器原生语音识别（`Web Speech API`）及可选后端语音转写兜底（`/api/v1/recommendations/transcribe`），支持点击、拖拽或剪贴板粘贴上传客户参数表（PDF/DOCX/PPTX/Excel/CSV/TXT/MD/HTML/JSON）与故障/铭牌图片（VLM 视觉理解），内置大图灯箱预览与原件下载；严格以已发布手册作为依据核验型号并区分「选型推荐」与「故障技术支持」。 |
| **多知识库与多格式资料治理** | 支持创建多知识库与多级文件夹、按知识库独立绑定文本与视觉理解模型、批量解析多种办公/表格/图片手册、版本发布/撤回/删除、原件与切分片段核查、检索策略诊断对比及后台索引重建与无损版本切换/回滚。 |
| **新销售培训与 AI 销售陪练** | 基于已发布资料自动生成结构化产品培训指南（核心定位、参数红线、常见误区与原文依据）、随堂闯关测验与自动阅卷、AI 客户多轮异议攻防陪练与多维能力评分，并提供团队通关率与选型高频缺口看板。 |
| **推荐历史自动归档与失效保护** | 含手册或选型报告的回复自动归档并随对话持久化；当支撑结论的资料版本被撤回或删除时，自动复核并失效对应引用、附件下载与报告访问权限，杜绝过期依据外流。 |
| **统一模型 API 配置中心** | 管理员可分类配置、Fernet 加密落盘并连接探测 `chat`（文本理解）、`embedding`（向量索引）、`rerank`（重排）与 `parser`（视觉/OCR 解析）端点，内置 DeepSeek、Kimi、智谱 GLM、OpenAI、MiniMax、Ollama 及任意 OpenAI 兼容接口预设。 |
| **双入口认证与账户安全治理** | 分离销售工作台登录与后台管理员登录入口，支持基于账号与 IP 的防爆破限流、图形验证码锁防与管理员快速建号、角色分配（管理员/销售/资料查阅员）及密码重置与会话吊销。 |
| **轻量体验与高颜值工程界面** | 采用 Stripe 风格浅灰画布、40px 工程网格底纹、双层悬浮卡片与无衬线/等宽字体体系，全面适配桌面宽屏与移动端窄屏操作；支持轻量 SQLite 单机与 PostgreSQL + pgvector + Redis + MinIO + Keycloak 企业全栈部署。 |

### 界面预览

#### 1. 多模态智能产品选型与技术支持

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/01-multimodal-selection.png" alt="多模态选型输入工作台" width="100%" /><br />
      <sub><b>多模态对话工作台</b>：支持附件上传（拖拽/粘贴/选文件）、语音输入、知识库切换与历史管理</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-vlm-fault-support.png" alt="故障截图 VLM 识图技术排查" width="100%" /><br />
      <sub><b>故障截图 VLM 识图排查</b>：上传现场故障图片后自动提取现象并给出分步硬件排查建议</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-attachment-lightbox.png" alt="图片附件灯箱大图预览" width="100%" /><br />
      <sub><b>附件大图灯箱预览</b>：点击消息气泡内缩略图即可弹出高清原图预览与原件下载</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-grounded-recommendation.png" alt="可溯源产品选型推荐" width="100%" /><br />
      <sub><b>可溯源型号推荐</b>：基于已发布手册硬性参数核验输出结论、可折叠依据、原件与 Markdown 报告</sub>
    </td>
  </tr>
</table>

#### 2. 知识库治理、AI 销售陪练、模型配置与移动端适配

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-knowledge-bases.png" alt="多知识库与模型绑定" width="100%" /><br />
      <sub><b>多知识库管理</b>：按业务线组织多知识库，支持独立绑定文本理解与图片理解模型</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/06-ai-sales-sparring.png" alt="AI 销售陪练室与多维评分" width="100%" /><br />
      <sub><b>AI 销售陪练室</b>：模拟敏感型技术客户发起参数异议攻防，结束后生成多维实战评分报告</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/07-model-config.png" alt="统一模型 API 配置中心" width="100%" /><br />
      <sub><b>统一模型 API 配置</b>：分能力管理向量、对话与视觉模型，支持一键连通性与结构化输出测试</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/08-mobile-responsive.png" alt="移动端响应式适配" width="100%" /><br />
      <sub><b>移动端窄屏适配</b>：390px 手机端工具栏自动换行防遮挡，保持完整多模态输入与选型体验</sub>
    </td>
  </tr>
</table>

### 系统架构

```mermaid
flowchart LR
    U["销售 / 管理员浏览器"] --> WEB["Nginx + Vue 3 前端 (dist/client)"]
    WEB -->|"/api/v1 反向代理 (210MB 流式上传 & 同源麦克风权限)"| API["FastAPI 后端服务"]
    API --> AUTH["双入口 Cookie 会话 / 验证码防爆破 / OIDC"]
    API --> RAG["LangGraph 多模态选型与排查编排"]
    API --> TRAIN["课程生成 / 闯关测验 / AI 销售陪练"]
    API --> CFG["Fernet 加密模型配置中心"]
    RAG --> DB["SQLite / PostgreSQL (pgvector + pg_trgm)"]
    RAG --> ATT["对话附件隔离表 rag_chat_attachments + 引用计数 GC"]
    API --> OBJ["本地 CAS / MinIO (S3 对象存储)"]
    API --> REDIS["Redis 分布式锁与异步任务队列"]
    RAG -.-> LLM["OpenAI 兼容文本 / 向量 / 重排 / VLM 视觉模型"]
    API -.-> STT["可选无状态 STT 语音转写 (/transcribe)"]
```

### Docker 部署指南

仓库提供完整的容器化部署编排与模板文件，支持一键启动，无需手工搭建本地 Python / Node 运行时：

- `docker-compose.yml`：轻量单机版编排（`web` + `backend` + 命名持久卷 `salespilot_data`，默认绑定 `127.0.0.1:4173`，内置 CPU/内存限制）
- `docker-compose.enterprise.yml`：企业全栈编排（`web` + `backend` + PostgreSQL 16/pgvector + Redis + MinIO + Keycloak）
- `Dockerfile.web`：前端多阶段构建与 Nginx 托管镜像（支持可选构建参数 `NPM_REGISTRY`）
- `backend/Dockerfile` & `backend/entrypoint.sh`：FastAPI + RAG 后端镜像与启动入口（支持可选构建参数 `PIP_INDEX_URL`）
- `deploy/nginx.conf`：Nginx 安全响应头（含 `Permissions-Policy: camera=(), microphone=(self), geolocation=()`）、登录接口限流及 210 MB 无缓冲流式上传代理
- `.env.example`：环境变量模板

#### 快速部署步骤

1. 复制环境变量模板，生成随机 32 字节 Fernet 主密钥填入 `SALESPILOT_MODEL_CONFIG_KEY`，并修改初始管理员/销售/数据库密码及 `SALESPILOT_WEB_ORIGINS`：

   ```bash
   cp .env.example .env
   python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```

   > 若部署在国内网络环境，可在 `.env` 中取消注释 `NPM_REGISTRY=https://registry.npmmirror.com` 与 `PIP_INDEX_URL=https://repo.huaweicloud.com/repository/pypi/simple` 以加速镜像构建；若容器需直接通过反向代理或局域网访问，可将 `WEB_BIND_HOST` 设为 `0.0.0.0` 并根据 HTTPS 启用情况配置 `SALESPILOT_SECURE_COOKIE=true`。

2. 按部署规模启动容器：

   - **轻量单机版**（`web` + `backend`）：

     ```bash
     docker compose -f docker-compose.yml up -d --build
     ```

   - **企业全栈版**（`web` + `backend` + PostgreSQL/pgvector + Redis + MinIO + Keycloak）：

     ```bash
     docker compose -f docker-compose.enterprise.yml up -d --build
     ```

3. 启动后检查服务健康状态：

   ```bash
   docker compose ps
   ```

   访问工作台入口（例如 `http://127.0.0.1:4173/`，管理端入口 `/#admin-login`），登录后即可在「模型 API 配置」页面添加并测试外部对话、向量、视觉或重排模型端点。

#### 关键环境变量说明

| 变量 | 说明 |
| --- | --- |
| `WEB_BIND_HOST` / `WEB_PORT` | Web 容器监听地址与端口，默认 `127.0.0.1` / `4173`（仅本机及反代访问更安全） |
| `SALESPILOT_WEB_ORIGINS` | 允许访问后端的前端来源列表（逗号分隔，生产环境请填真实 `https://` 域名） |
| `SALESPILOT_SECURE_COOKIE` / `SALESPILOT_TRUST_PROXY_HEADERS` | 通过 HTTPS 反向代理对外暴露时建议开启 `SALESPILOT_SECURE_COOKIE=true` 与 `SALESPILOT_TRUST_PROXY_HEADERS=true` |
| `SALESPILOT_MODEL_CONFIG_KEY` | **必填**，32 字节 urlsafe base64 Fernet 主密钥，用于服务端加密存储模型 API 密钥 |
| `SALESPILOT_MODEL_ALLOWED_BASE_URLS` | 允许管理员填写的私有/自定义模型网关地址白名单（逗号分隔） |
| `SALESPILOT_LIGHTWEIGHT_DOC_PARSER` | 是否启用轻量多格式文档解析器（适合 1.5GB 内存云主机，默认 `true`） |
| `SALESPILOT_STT_BASE_URL` / `_API_KEY` / `_MODEL` | 可选服务端 OpenAI 兼容语音转写配置；留空时默认使用浏览器原生 `Web Speech API` |
| `BACKEND_CPU_LIMIT` / `BACKEND_MEMORY_LIMIT` | 轻量单机版后端容器资源上限，默认 `1.5` 核 / `1536M` |
| `NPM_REGISTRY` / `PIP_INDEX_URL` | 可选 Docker 构建期 Node/Python 包镜像源地址 |
| `SALESPILOT_RAG_MODE` | 后端检索运行模式（默认 `demo` 离线模式，配置外部模型后自动结合外部推理） |
| `SALESPILOT_DEMO_PASSWORD_A` / `_B` | 轻量演示模式初始化账号密码（12–256 位，上线前务必修改） |
| `POSTGRES_*` / `MINIO_ROOT_*` / `KC_ADMIN_*` / `SALESPILOT_OIDC_*` | 企业全栈版 PostgreSQL、MinIO 与 Keycloak OIDC 配置 |

支持预设包括 **DeepSeek**、**Kimi**、**智谱 GLM**、**OpenAI**、**MiniMax**、**Ollama** 以及任意 **OpenAI 兼容接口**。

### 安全与隐私机制

- **零真实密钥与客户数据入库**：`.gitignore` 严格忽略 `.env`、`.env.*`、`*.key`、`*.dpapi`、`*.sqlite3*`、`.salespilot/`、`.codeartsdoer/`、`.security/` 与构建产物 `dist/`；`fixtures/` 仅保留自动化测试用合成规格。
- **服务端密钥加密**：所有模型 API 密钥与可选项均在服务端经 `SALESPILOT_MODEL_CONFIG_KEY` Fernet 加密存储，接口绝不向浏览器回传明文密钥。
- **多模态附件物理隔离与引用计数 GC**：对话临时上传的客户需求文档与故障图片仅存入 `rag_chat_attachments` 隔离表，绝对不进入正式知识库 `library_document_versions` 与向量索引；删除草稿或会话时仅当对象不再被任何知识库版本或其他附件引用时才回收物理存储。
- **无状态语音转写**：服务端 `/api/v1/recommendations/transcribe` 仅在内存中转发识别，处理完毕立即清除临时缓冲，不持久化音频与数据库记录。
- **权限与防爆破防护**：销售端与管理端独立限流（含图形验证码门槛与锁定窗口）；上线公网时请务必通过 HTTPS 反向代理暴露并替换 `.env` 内全部默认凭据。

### Git 版本存档与回档指南

仓库已配置 `.gitattributes`、自动清理远端失效分支（`fetch.prune=true`）与快进合并策略（`pull.ff=only`），便于安全迭代与回滚：

- **常规同步（推送前请确认不含密钥/本机路径）**：
  ```bash
  git status -sb
  git add <修改文件>
  git commit -m "feat: 描述本次改动"
  git push origin main
  ```
- **创建里程碑标签存档**：
  ```bash
  git tag -a v0.2.0 -m "Archive: multimodal chat and training workspace"
  git push origin v0.2.0
  ```
- **安全回档（推荐）**：
  ```bash
  git checkout -b rollback-v0.1.0 v0.1.0
  # 或在 main 上安全生成反向提交：
  git revert <commit-hash>
  git push origin main
  ```

### 开发约定

AI 助手或开发者修改代码、验证构建与 Sites 产物时，请遵循 [agent.md](agent.md)。

---

## English Documentation

> [切换至简体中文 ↗](#中文文档)

SalesPilot AI is an enterprise multimodal product selection, field technical support, and AI sales training workspace designed for sales and pre-sales engineering teams. Once product datasheets, technical manuals, or onboarding slide decks are uploaded, sales engineers can start conversations via text, voice dictation, customer requirement files, or site fault screenshots to receive grounded model recommendations, step-by-step troubleshooting guidance, line-by-line citations, original manuals, and downloadable Markdown reports—alongside automated training modules, quizzes, and an AI customer objection sparring room.

### Key Features

| Module | Capabilities |
| --- | --- |
| **Multimodal Selection & Tech Support** | Combines typed text, browser-native speech recognition (`Web Speech API`) with optional backend `/api/v1/recommendations/transcribe` fallback, and drag/paste/picker uploads for customer files (PDF/DOCX/PPTX/Excel/CSV/TXT/MD/HTML/JSON) and fault images (parsed via VLM). Includes an interactive image lightbox and strictly separates customer context from published manual citations. |
| **Multi-KB & Multi-Format Governance** | Multi-knowledge-base and nested folder organization, per-KB binding of chat and VLM parser models, multi-format parsing, version publishing/withdrawal/deletion, chunk and source inspection, retrieval strategy diagnostics, and background index rebuilds with zero-downtime switching/rollback. |
| **Sales Onboarding & AI Sparring** | Generates structured product study guides, grounded quizzes with auto-grading, multi-turn AI buyer objection sparring with rubric scoring, and an enablement & selection-gap analytics dashboard. |
| **Auto-Archived History & Integrity** | Persists grounded turns and reports across reloads; automatically invalidates citations and file downloads when backing manual versions are withdrawn or deleted. |
| **Unified Model API Center** | Admin console to configure, Fernet-encrypt at rest, probe-test, and hot-switch `chat`, `embedding`, `rerank`, and `parser` (VLM/OCR) endpoints across DeepSeek, Kimi, Zhipu GLM, OpenAI, MiniMax, Ollama, and custom OpenAI-compatible gateways. |
| **Dual-Portal Auth & Account Governance** | Separate Sales and Admin login portals with IP/account rate limiting, CAPTCHA lockout protection, admin user provisioning, role assignment, password reset, and active session revocation. |
| **Stripe-Inspired UI & Flexible Stack** | Light haze canvas (`#f6f9fc`), 40px engineering grid backdrop, layered card elevation, mobile-responsive layout (`390px`+), Lite SQLite standalone mode, and Enterprise PostgreSQL (`pgvector` + `pg_trgm`) + Redis + MinIO + Keycloak stack. |

### Screenshots

#### 1. Multimodal Product Selection & VLM Technical Support

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/01-multimodal-selection.png" alt="Multimodal Selection Chat" width="100%" /><br />
      <sub><b>Multimodal Chat Composer</b>: File attachments (drag/paste/picker), voice input, KB selector, and history drawer</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-vlm-fault-support.png" alt="VLM Fault Screenshot Support" width="100%" /><br />
      <sub><b>VLM Fault Diagnosis</b>: Extracts fault details from site screenshots and outputs step-by-step troubleshooting</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-attachment-lightbox.png" alt="Attachment Image Lightbox" width="100%" /><br />
      <sub><b>Image Attachment Lightbox</b>: Click any thumbnail in a message bubble for full-resolution preview and download</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-grounded-recommendation.png" alt="Grounded Model Recommendation" width="100%" /><br />
      <sub><b>Grounded Recommendations</b>: Verified model picks with collapsible manual citations and downloadable Markdown reports</sub>
    </td>
  </tr>
</table>

#### 2. Knowledge Bases, AI Sales Sparring, Model Config & Mobile View

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-knowledge-bases.png" alt="Multi-KB Management" width="100%" /><br />
      <sub><b>Knowledge Base Governance</b>: Organize product lines with dedicated text and vision model bindings</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/06-ai-sales-sparring.png" alt="AI Sales Sparring & Evaluation" width="100%" /><br />
      <sub><b>AI Sales Sparring Room</b>: Role-plays technical objection handling and generates multi-dimension scoring reports</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/07-model-config.png" alt="Model API Configuration" width="100%" /><br />
      <sub><b>Model API Center</b>: Manage embedding, chat, and vision configurations with live connectivity & schema verification</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/08-mobile-responsive.png" alt="Mobile Responsive Composer" width="100%" /><br />
      <sub><b>Mobile Responsive Layout</b>: Clean wrapping toolbar on 390px viewports with zero horizontal overflow</sub>
    </td>
  </tr>
</table>

### Docker Deployment

Complete container manifests are included so no manual local Python or Node setup is required:

- `docker-compose.yml`: Lite standalone stack (`web` + `backend` + named volume `salespilot_data`, bound to `127.0.0.1:4173` by default with CPU/memory limits)
- `docker-compose.enterprise.yml`: Enterprise stack (`web` + `backend` + PostgreSQL 16/pgvector + Redis + MinIO + Keycloak)
- `Dockerfile.web`: Multi-stage frontend build served by Nginx (supports optional `NPM_REGISTRY` build arg)
- `backend/Dockerfile` & `backend/entrypoint.sh`: FastAPI + RAG backend image and entrypoint (supports optional `PIP_INDEX_URL` build arg)
- `deploy/nginx.conf`: Nginx reverse proxy with security headers (`Permissions-Policy: camera=(), microphone=(self), geolocation=()`), login rate limiting, and 210 MB unbuffered streaming uploads
- `.env.example`: Environment variable template

#### Deployment Steps

1. Copy `.env.example` to `.env`, generate a random 32-byte URL-safe base64 Fernet key for `SALESPILOT_MODEL_CONFIG_KEY`, and replace all default passwords and `SALESPILOT_WEB_ORIGINS`:

   ```bash
   cp .env.example .env
   python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```

2. Start the target stack:

   - **Lite Standalone** (`web` + `backend`):

     ```bash
     docker compose -f docker-compose.yml up -d --build
     ```

   - **Enterprise Full-Stack** (`web` + `backend` + PostgreSQL/pgvector + Redis + MinIO + Keycloak):

     ```bash
     docker compose -f docker-compose.enterprise.yml up -d --build
     ```

3. Verify `docker compose ps` reports both services as `healthy`, then open `http://127.0.0.1:4173/` (or `/#admin-login` for admin management) to configure external model APIs.

#### Key Environment Variables

| Variable | Description |
| --- | --- |
| `WEB_BIND_HOST` / `WEB_PORT` | Host bind address and port for `web` (`127.0.0.1` / `4173` by default) |
| `SALESPILOT_WEB_ORIGINS` | Comma-separated allowed frontend origins for CORS/CSRF checks |
| `SALESPILOT_SECURE_COOKIE` / `SALESPILOT_TRUST_PROXY_HEADERS` | Enable both (`true`) when serving behind an HTTPS reverse proxy |
| `SALESPILOT_MODEL_CONFIG_KEY` | **Required** 32-byte URL-safe base64 Fernet key for encrypting stored model API keys |
| `SALESPILOT_MODEL_ALLOWED_BASE_URLS` | Comma-separated allowlist of custom/private model gateway URLs |
| `SALESPILOT_LIGHTWEIGHT_DOC_PARSER` | Lightweight multi-format document parser toggle (defaults to `true`) |
| `SALESPILOT_STT_BASE_URL` / `_API_KEY` / `_MODEL` | Optional OpenAI-compatible STT fallback endpoint (browser `Web Speech API` is preferred automatically) |
| `BACKEND_CPU_LIMIT` / `BACKEND_MEMORY_LIMIT` | Resource limits for lite backend container (defaults to `1.5` CPU / `1536M`) |
| `NPM_REGISTRY` / `PIP_INDEX_URL` | Optional Docker build mirror arguments for npm / PyPI |
| `SALESPILOT_RAG_MODE` | Retrieval execution mode (`demo` by default, paired with external providers via Model API Center) |
| `SALESPILOT_DEMO_PASSWORD_A` / `_B` | Demo account passwords (12–256 chars; always override before production use) |
| `POSTGRES_*` / `MINIO_ROOT_*` / `KC_ADMIN_*` / `SALESPILOT_OIDC_*` | Enterprise PostgreSQL, MinIO/S3, and Keycloak OIDC configuration |

### Security & Privacy

- **Zero Secrets or Customer Data in Git**: `.gitignore` excludes `.env`, `.env.*`, `*.key`, `*.dpapi`, `*.sqlite3*`, `.salespilot/`, `.codeartsdoer/`, `.security/`, and `dist/`; `fixtures/` contains synthetic test specifications only.
- **Server-Side Secret Encryption**: External model API keys are encrypted at rest with `SALESPILOT_MODEL_CONFIG_KEY` and never returned to clients.
- **Chat Attachment Isolation & Reference-Counted GC**: Chat attachments are stored solely in `rag_chat_attachments`, never mixed into `library_document_versions` or permanent vector indexes; object cleanup verifies zero remaining references before deleting physical blobs.
- **Ephemeral Speech Transcription**: `/api/v1/recommendations/transcribe` streams audio in memory and discards temporary buffers in a `finally` block without persisting recordings.
- **Hardened Authentication**: Separate Sales and Admin login paths with sliding-window rate limits and CAPTCHA triggers; always place production instances behind HTTPS TLS termination.

### Development Rules

For coding boundaries, Sites packaging constraints, and verification commands, refer to [agent.md](agent.md).
