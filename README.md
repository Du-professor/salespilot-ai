<div align="center">

<img src="public/logo.png" alt="SalesPilot AI Logo" width="128" />

# SalesPilot AI

**面向企业销售与售前团队的多模态智能产品选型、Skill/MCP 插件编排与 AI 销售培训工作台**
<br />
*Enterprise Multimodal Product Selection, Slash Skills & MCP Plugins, Casbin RBAC & AI Sales Training Workspace*

<p>
  <a href="https://github.com/Du-professor/salespilot-ai/releases/tag/v0.4.0"><img src="https://img.shields.io/badge/release-v0.4.0-0969DA?style=flat-square" alt="Release v0.4.0" /></a>
  <a href="https://github.com/Du-professor/salespilot-ai/actions/workflows/ci.yml"><img src="https://github.com/Du-professor/salespilot-ai/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/topics/dsh-plugin"><img src="https://img.shields.io/badge/dsh--plugin-DeepSeek%20Harness-635BFF?style=flat-square" alt="dsh-plugin" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2DA44E?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/FastAPI-0.126-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vue-3.5-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white" alt="Vue 3.5" />
  <img src="https://img.shields.io/badge/LangGraph-RAG-1C3C3C?style=flat-square" alt="LangGraph RAG" />
  <img src="https://img.shields.io/badge/MCP_%26_Slash_Skills-635BFF?style=flat-square" alt="MCP and Slash Skills" />
  <img src="https://img.shields.io/badge/Qdrant_%2F_pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="Qdrant and pgvector" />
  <img src="https://img.shields.io/badge/Casbin-RBAC-7A73FF?style=flat-square" alt="Casbin RBAC" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Compose" />
  <a href="#english-documentation"><img src="https://img.shields.io/badge/i18n-%E4%B8%AD%E6%96%87_%7C_English-EB5757?style=flat-square" alt="Bilingual i18n" /></a>
</p>

**[简体中文](#中文文档) · [English](#english-documentation)**

</div>

---

## 中文文档

> [Switch to English ↗](#english-documentation)

SalesPilot AI 是面向企业销售与售前团队的多模态智能产品选型、现场技术支持、Skill/MCP 插件治理与 AI 销售培训工作台。团队上传多格式产品规格书、技术手册或培训课件后，销售工程师可在选型工作台通过**文字、语音口述、客户需求文档或现场故障截图**发起对话，一键勾选**跨多知识库联合检索**或键入 `/` 调用**标准化销售技能（`/bom`、`/compare`、`/compliance`、`/objection`、`/rfq-parse`）**，获取经手册逐条核验的型号推荐、排查步骤、原件手册与 Markdown 选型报告；并配备基于 Casbin 的销售业务角色权限与三级密级控制、新员工闯关陪练以及中英双语偏好配置。

### 核心功能

| 模块 | 能力说明 |
| --- | --- |
| **多模态选型、跨库联合检索与 `/` 技能** | 支持文字提问、浏览器原生语音识别（`Web Speech API`）及可选无状态服务端转写兜底（`/api/v1/recommendations/transcribe`）；支持点击、拖拽与剪贴板粘贴上传客户规格文档与故障图片（VLM 视觉理解 + 大图灯箱预览）；支持同轮多知识库联动检索与键入 `/` 触发内置或自定义销售技能（`/bom` 清单、`/compare` 对比、`/compliance` 偏离核查、`/objection` 异议应答、`/rfq-parse` 需求拆解）。 |
| **技能生命周期治理与 MCP 插件网关** | 提供管理员「技能与 MCP 管理」工作台，支持可视化新建技能、导入 `SKILL.md` 规范文件、上下架控制、多版本快照与一键回滚及按销售角色授权可见；支持接入外部 Streamable HTTP / SSE MCP 服务（Fernet 加密保存鉴权凭据，兼容本地内置适配器与 IBM `mcp-context-forge` 网关）。 |
| **多向量引擎与多格式知识库治理** | 兼容 `SQLite` 轻量本地索引、`PostgreSQL (pgvector + pg_trgm)` 与 `Qdrant` 向量检索后端；支持多级目录、按知识库独立绑定文本与 VLM 视觉模型、批量解析 PDF/DOCX/PPTX/Excel/CSV/Markdown/TXT/HTML/JSON/图片手册、发布/撤回/删除、切片核查、检索策略诊断测试及后台索引重建与回滚。 |
| **Casbin 细粒度 RBAC 与文档密级防护** | 支持定义销售业务角色（如工控行业销售、商用终端销售、渠道合作伙伴、售前支持等），基于 Casbin 策略引擎按动作（选型、历史、导出报告、下载规格书、培训）与可访问知识库范围执行授权，并支持公开（`standard`）、内部（`internal`）、机密（`confidential`）三级资料密级上限控制。 |
| **新销售培训与 AI 销售陪练** | 基于已发布资料自动生成结构化学习指南（核心定位、参数红线、常见误区与原文依据）、随堂闯关测验与自动批改、AI 客户多轮异议攻防陪练与多维度评分报告，并提供团队通关率与高频选型缺口洞察看板。 |
| **推荐历史自动归档与失效保护** | 附带手册或选型报告的回复自动归档并随对话持久化；当作为依据的资料版本被撤回或删除时，自动复核并失效对应引用、附件下载与报告访问权限，防止过期依据继续外发。 |
| **统一模型 API 配置与本地轻量引导** | 管理员可分类配置、Fernet 加密落盘并一键连通探测 `chat`（文本）、`embedding`（向量）、`rerank`（重排）与 `parser`（VLM/OCR 解析）模型端点，内置 DeepSeek、Kimi、智谱 GLM、OpenAI、MiniMax、Ollama 及任意 OpenAI 兼容端点预设，并支持本地/边缘模型轻量启动引导。 |
| **全栈双语国际化与双入口安全认证** | 前端与工作台完整支持「简体中文 / English」实时切换及个人偏好设置（语言、默认知识库、快捷键提示开关，跨会话持久化）；分离销售工作台与后台管理端双登录入口，内置账号与 IP 滑动窗口防爆破、图形验证码门槛、建号与密码重置会话吊销。 |

### 界面预览

#### 1. 多模态对话、斜杠技能、跨库联合检索与 VLM 故障排查

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/01-multimodal-slash-skills.png" alt="多模态选型与斜杠技能浮层" width="100%" /><br />
      <sub><b>多模态对话与 `/` 斜杠技能</b>：支持快捷唤出 `/bom`、`/compare`、`/compliance`、`/objection`、`/rfq-parse` 与附件/语音/多库选择</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-multi-kb-recommendation.png" alt="跨多知识库联合检索推荐" width="100%" /><br />
      <sub><b>跨多知识库联合检索</b>：同时勾选「商用电脑」与「企业网络设备」手册，联合输出精准型号搭配、资料依据与规格下载</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-vlm-fault-support.png" alt="故障截图 VLM 识图排查" width="100%" /><br />
      <sub><b>故障截图 VLM 识图排查</b>：上传现场异常截图自动识别故障现象，并按「先链路、再供电、后硬件」输出分步排查指导</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-attachment-lightbox.png" alt="附件大图灯箱预览" width="100%" /><br />
      <sub><b>图片附件灯箱预览</b>：点击消息气泡内的图片缩略图即可弹出高清原图预览弹窗与原图下载</sub>
    </td>
  </tr>
</table>

#### 2. 技能与 MCP 插件、知识库治理与 Casbin 角色权限

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-skills-and-mcp-gateway.png" alt="技能仓库与 MCP 插件服务管理" width="100%" /><br />
      <sub><b>技能与 MCP 管理中心</b>：支持可视化新建技能、导入 `SKILL.md`、上下架、版本回滚及外接 MCP 工具服务</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/06-knowledge-bases-acl.png" alt="多格式知识库资料管理" width="100%" /><br />
      <sub><b>多格式知识库资料治理</b>：支持 200MB 流式上传、多级目录、版本发布/撤回、切片查看与检索测试</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/07-rbac-roles-and-accounts.png" alt="Casbin 销售业务角色与数据权限" width="100%" /><br />
      <sub><b>Casbin 销售角色与权限控制</b>：可视化配置销售角色、最高资料密级上限、功能操作开关与可访问知识库范围</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/08-ai-sales-sparring.png" alt="AI 销售陪练室与多维评分" width="100%" /><br />
      <sub><b>AI 销售陪练与实战评分</b>：模拟技术采购发起异议攻防演练，结束后自动生成多维度能力评分报告</sub>
    </td>
  </tr>
</table>

#### 3. 全栈中英双语设置与移动端响应式适配

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/09-bilingual-i18n-settings.png" alt="英文国际化界面与个人偏好弹窗" width="100%" /><br />
      <sub><b>双语国际化与个人偏好设置</b>：一键切换简体中文 / English 界面，配置默认知识库与查看当前账号授权范围</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/10-mobile-responsive.png" alt="390px 移动端响应式选型界面" width="100%" /><br />
      <sub><b>移动端窄屏自适应</b>：390px 视口下技能列表与多模态工具栏自动折行且零横向溢出</sub>
    </td>
  </tr>
</table>

### 系统架构

```mermaid
flowchart LR
    U["销售 / 管理员浏览器 (中文 / English i18n)"] --> WEB["Nginx + Vue 3 前端 (dist/client)"]
    WEB -->|"/api/v1 反向代理 (210MB 流式上传 & 同源麦克风权限)"| API["FastAPI 后端服务"]
    API --> AUTH["双入口 Cookie 会话 / OIDC / Casbin 角色与密级守卫"]
    API --> RAG["LangGraph 多模态与跨知识库联合检索编排"]
    API --> SKILL["Slash Skills + MCP 插件网关 (内置 / ContextForge)"]
    API --> TRAIN["课程生成 / 闯关测验 / AI 销售陪练"]
    API --> CFG["Fernet 加密模型配置中心与偏好持久化"]
    RAG --> DB["SQLite / PostgreSQL (pgvector) / Qdrant"]
    RAG --> ATT["对话附件隔离表 rag_chat_attachments + 引用计数 GC"]
    API --> OBJ["本地 CAS / MinIO (S3 对象存储)"]
    API --> REDIS["Redis 分布式锁与发布队列"]
    RAG -.-> LLM["OpenAI 兼容文本 / 向量 / 重排 / VLM 视觉模型"]
    API -.-> STT["可选无状态 STT 语音转写 (/transcribe)"]
```

### Docker 部署指南

仓库提供开箱即用的容器化编排文件与环境变量模板，无需手工搭建本地 Python / Node 运行时：

- `docker-compose.yml`：轻量单机版编排（`web` + `backend` + 命名持久卷 `salespilot_data`，默认绑定 `127.0.0.1:4173`，并内置可选 `mcp` profile 的 IBM `mcp-context-forge` 网关服务）
- `docker-compose.enterprise.yml`：企业全栈编排（`web` + `backend` + PostgreSQL 16/pgvector + Redis + MinIO + Keycloak + MCP ContextForge 网关）
- `Dockerfile.web`：前端多阶段构建与 Nginx 托管镜像（支持可选构建参数 `NPM_REGISTRY`）
- `backend/Dockerfile` & `backend/entrypoint.sh`：FastAPI + RAG 后端镜像与启动入口（支持可选构建参数 `PIP_INDEX_URL`）
- `deploy/nginx.conf`：Nginx 安全响应头（含 `Permissions-Policy: camera=(), microphone=(self), geolocation=()`）、登录接口限流及 210 MB 无缓冲流式上传代理
- `.env.example`：环境变量安全模板

#### 快速部署步骤

1. 复制环境变量模板，生成随机 32 字节 Fernet 主密钥填入 `SALESPILOT_MODEL_CONFIG_KEY`，并修改初始管理员/销售/数据库密码及 `SALESPILOT_WEB_ORIGINS`：

   ```bash
   cp .env.example .env
   python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```

   > 如需在境内网络加速容器构建，可在 `.env` 中取消注释 `NPM_REGISTRY=https://registry.npmmirror.com` 与 `PIP_INDEX_URL=https://repo.huaweicloud.com/repository/pypi/simple`；若前端通过前置反向代理跨主机访问，可按需设置 `WEB_BIND_HOST=0.0.0.0` 与 `SALESPILOT_SECURE_COOKIE=true`。

2. 按部署规模启动容器：

   - **轻量单机版**（`web` + `backend`）：

     ```bash
     docker compose -f docker-compose.yml up -d --build
     ```

   - **轻量单机版 + 外部 ContextForge MCP 网关**（启用 `mcp` profile）：

     ```bash
     docker compose -f docker-compose.yml --profile mcp up -d --build
     ```

   - **企业全栈版**（`web` + `backend` + PostgreSQL/pgvector + Redis + MinIO + Keycloak + MCP 网关）：

     ```bash
     docker compose -f docker-compose.enterprise.yml up -d --build
     ```

3. 启动后确认所有容器处于健康状态：

   ```bash
   docker compose ps
   ```

   访问销售端 `http://127.0.0.1:4173/` 或管理端 `http://127.0.0.1:4173/#admin-login`，登录后即可在「模型 API 配置」「技能与 MCP 管理」「账户管理」完成模型接入、技能插件与销售角色权限配置。

[接入 Streamable HTTP MCP 服务并在选型对话中调用库存工具](docs/mcp-quickstart.md)

#### 关键环境变量说明

| 变量 | 说明 |
| --- | --- |
| `WEB_BIND_HOST` / `WEB_PORT` | Web 容器监听地址与端口，默认 `127.0.0.1` / `4173` |
| `SALESPILOT_WEB_ORIGINS` | 允许访问后端的前端来源列表（逗号分隔，生产环境请填真实 `https://` 域名） |
| `SALESPILOT_SECURE_COOKIE` / `SALESPILOT_TRUST_PROXY_HEADERS` | 通过 HTTPS 反向代理对外暴露时建议同时开启 `true` |
| `SALESPILOT_MODEL_CONFIG_KEY` | **必填**，32 字节 urlsafe base64 Fernet 主密钥，用于服务端加密模型 API 密钥与 MCP 鉴权凭据 |
| `SALESPILOT_MODEL_ALLOWED_BASE_URLS` | 允许管理员填写的私有/自定义模型网关地址白名单（逗号分隔） |
| `SALESPILOT_RAG_MODE` / `SALESPILOT_RAG_STORE_BACKEND` | 检索模式（`demo` / `local`）与向量存储后端（可选 `sqlite` / `postgres` / `qdrant`） |
| `SALESPILOT_QDRANT_URL` / `_API_KEY` / `_PATH` / `_COLLECTION_PREFIX` | 当 `SALESPILOT_RAG_STORE_BACKEND=qdrant` 时的 Qdrant 服务或本地路径及集合前缀配置 |
| `SALESPILOT_MCP_GATEWAY_MODE` / `_URL` / `_TOKEN` / `SALESPILOT_MCP_ALLOWED_HOSTS` | MCP 插件网关驱动模式（默认 `auto`，支持内置适配器或外部 `mcp-context-forge`）与受信任内网主机白名单 |
| `SALESPILOT_LIGHTWEIGHT_DOC_PARSER` | 是否启用轻量多格式文档解析器（默认 `true`，适配 1.5GB 内存云主机） |
| `SALESPILOT_STT_BASE_URL` / `_API_KEY` / `_MODEL` | 可选服务端 OpenAI 兼容语音转写兜底；留空时默认使用浏览器原生 `Web Speech API` |
| `BACKEND_CPU_LIMIT` / `BACKEND_MEMORY_LIMIT` | 轻量单机版后端容器资源上限，默认 `1.5` 核 / `1536M` |
| `NPM_REGISTRY` / `PIP_INDEX_URL` | 可选 Docker 构建期 Node/Python 包镜像源地址 |
| `SALESPILOT_DEMO_PASSWORD_A` / `_B` | 轻量演示模式初始化账号密码（12–256 位，上线前务必替换） |
| `POSTGRES_*` / `MINIO_ROOT_*` / `KC_ADMIN_*` / `SALESPILOT_OIDC_*` | 企业全栈版 PostgreSQL、MinIO 与 Keycloak OIDC 配置 |

### 安全与隐私机制

- **零真实密钥与客户数据入库**：`.gitignore` 严格忽略 `.env`、`.env.*`、`*.key`、`*.dpapi`、`*.sqlite3*`、`.salespilot/`、`.codeartsdoer/`、`.security/` 与 `dist/`；`fixtures/` 仅保留自动化测试使用的合成规格数据。
- **服务端主密钥加密（LLM + MCP）**：模型 API 密钥与外部 MCP 服务鉴权凭据（Bearer / Header Secret）统一在服务端使用 `SALESPILOT_MODEL_CONFIG_KEY` 加密落盘，绝不向前端回传明文；外部 MCP 服务严格受 SSRF 防护与 `SALESPILOT_MCP_ALLOWED_HOSTS` 白名单约束。
- **Casbin RBAC 与密级隔离**：销售业务角色支持知识库白名单、功能按钮权限开关与资料最高密级（`standard` < `internal` < `confidential`）校检，未授权或超密级资料在检索阶段与下载接口层均被严格拦截。
- **多模态附件物理隔离与引用计数 GC**：对话中上传的临时需求文档与故障图片仅进入 `rag_chat_attachments` 隔离表，永不污染 `library_document_versions` 与永久向量索引；删除草稿或会话时通过内容寻址引用计数确认无其他关联后才清理对象存储文件。
- **无状态语音转写与双入口防爆破**：`/api/v1/recommendations/transcribe` 仅在内存中转发语音流并立即清除临时缓冲；销售端与管理端登录均内置账号/IP 限流与图形验证码门槛，生产环境建议前置 HTTPS TLS 反向代理并关闭默认演示密码。

### Git 版本存档与回档指南

仓库已配置 `.gitattributes`、自动清理失效远端分支（`fetch.prune=true`）与快进合并策略（`pull.ff=only`）：

- **常规同步（提交前务必执行脱敏检查）**：
  ```bash
  git status -sb
  git add <修改文件>
  git commit -m "feat: 描述本次改动"
  git push origin main
  ```
- **创建里程碑标签存档**：
  ```bash
  git tag -a v0.3.0 -m "Archive: MCP skills, multi-KB Qdrant retrieval, Casbin RBAC and i18n"
  git push origin v0.3.0
  ```
- **安全回档**：
  ```bash
  git checkout -b rollback-v0.1.0 v0.1.0
  # 或在 main 上生成反向提交保留完整审计历史：
  git revert <commit-hash>
  git push origin main
  ```

### DeepSeek Harness 插件接入（`dsh-plugin`）

仓库内置标准 DeepSeek Harness 插件子包 [`packages/dsh-plugin-salespilot`](packages/dsh-plugin-salespilot/README.zh.md)，可将 SalesPilot AI 的跨知识库智能选型、附件识图排障与原文片段检索直接挂载到您的 DeepSeek Harness 智能体或 CLI：

- **4 个 DSH 工具**：`salespilot_list_kbs`、`salespilot_ask`、`salespilot_retrieve_specs`、`salespilot_get_report`
- **5 项随包技能**：`salespilot-bom`、`salespilot-compare`、`salespilot-compliance`、`salespilot-objection`、`salespilot-rfq-parse`
- **无状态个人访问令牌（`sp_pat_...`）**：在工作台右上角「设置 → API 访问令牌」签发，严格继承当前账号的 Casbin 销售角色与资料密级上限

快速安装预构建包：

```bash
dsh plugin add https://github.com/Du-professor/salespilot-ai/releases/download/v0.4.0/dsh-plugin-salespilot-0.4.0.tgz
```

完整配置说明、多方案安装与示例请阅读 [插件中文文档](packages/dsh-plugin-salespilot/README.zh.md)。

### 开发约定

AI 助手或开发者修改代码、验证构建与 Sites 产物时，请遵循 [agent.md](agent.md)。

---

## English Documentation

> [切换至简体中文 ↗](#中文文档)

SalesPilot AI is an enterprise multimodal product selection, field technical support, Skill/MCP plugin orchestration, and AI sales enablement workspace built for sales and pre-sales engineering teams. After uploading multi-format product datasheets, technical manuals, or onboarding materials, sales engineers can converse via **text, voice dictation, customer requirement files, or site fault screenshots**, select **multiple knowledge bases for joint retrieval**, or type `/` to invoke **standardized sales skills (`/bom`, `/compare`, `/compliance`, `/objection`, `/rfq-parse`)**—receiving verified model recommendations, troubleshooting steps, line-by-line manual citations, original manual downloads, and Markdown selection reports alongside Casbin RBAC clearance controls, AI buyer sparring, and bilingual Chinese/English localization.

### Key Features

| Module | Capabilities |
| --- | --- |
| **Multimodal Selection, Multi-KB & `/` Skills** | Combines typed text, browser-native speech recognition (`Web Speech API`) with optional stateless `/api/v1/recommendations/transcribe` fallback, and drag/paste/picker uploads for customer files and fault images (VLM parsing + lightbox preview). Supports cross-KB joint retrieval and `/` slash commands (`/bom`, `/compare`, `/compliance`, `/objection`, `/rfq-parse`). |
| **Skill Lifecycle & MCP Plugin Gateway** | Admin console to author skills, import `SKILL.md` manifests, publish/unpublish, snapshot & roll back versions, scope skills to sales roles, and connect Streamable HTTP / SSE MCP servers (with Fernet-encrypted credentials via built-in adapter or IBM `mcp-context-forge`). |
| **Multi-Backend Vector Stores & Document Governance** | Supports `SQLite`, `PostgreSQL (pgvector + pg_trgm)`, and `Qdrant` vector stores; per-KB text and VLM parser bindings, multi-format parsing (PDF/DOCX/PPTX/Excel/CSV/TXT/MD/HTML/JSON/images), version publishing/withdrawal/deletion, retrieval diagnostics, and zero-downtime index rebuilds. |
| **Casbin Fine-Grained RBAC & Clearance Levels** | Defines custom sales roles with action-level permissions (selection, history, report export, manual download, training), allowed KB scopes, and three-tier document security clearance (`standard` / `internal` / `confidential`). |
| **Sales Onboarding & AI Buyer Sparring** | Generates structured study guides from published manuals, auto-graded quizzes, multi-turn AI customer objection sparring with rubric scoring, and an enablement & selection-gap analytics dashboard. |
| **Auto-Archived History & Citation Integrity** | Persists grounded turns and reports across reloads; automatically invalidates citations and attachment downloads whenever backing manual versions are withdrawn or deleted. |
| **Unified Model API Center & Local Bootstrap** | Admin workspace to configure, Fernet-encrypt at rest, probe-test, and switch `chat`, `embedding`, `rerank`, and `parser` (VLM/OCR) providers (DeepSeek, Kimi, Zhipu GLM, OpenAI, MiniMax, Ollama, and OpenAI-compatible gateways), plus lightweight local/edge model bootstrap. |
| **Full-Stack i18n & Dual-Portal Auth** | Real-time `简体中文 / English` UI switching and persistent per-user preferences (locale, default KB, shortcut hints); separate Sales and Admin portals with rate-limit + CAPTCHA lockout, user provisioning, role assignment, and session revocation on password reset. |

### Screenshots

#### 1. Multimodal Chat, Slash Skills, Multi-KB Retrieval & VLM Fault Diagnosis

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/01-multimodal-slash-skills.png" alt="Multimodal Composer and Slash Skills" width="100%" /><br />
      <sub><b>Multimodal Chat & `/` Slash Skills</b>: Invoke `/bom`, `/compare`, `/compliance`, `/objection`, or `/rfq-parse` alongside attachments, voice, and multi-KB selection</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-multi-kb-recommendation.png" alt="Cross-KB Joint Retrieval Recommendation" width="100%" /><br />
      <sub><b>Cross-KB Joint Retrieval</b>: Query multiple selected product libraries in one turn to produce grounded recommendations, citations, and datasheet downloads</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-vlm-fault-support.png" alt="VLM Fault Screenshot Diagnosis" width="100%" /><br />
      <sub><b>VLM Fault Screenshot Diagnosis</b>: Extracts hardware symptoms from uploaded field images and outputs structured troubleshooting checklists</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-attachment-lightbox.png" alt="Image Attachment Lightbox Preview" width="100%" /><br />
      <sub><b>Image Attachment Lightbox</b>: Click any thumbnail in a user message bubble for full-resolution preview and original image download</sub>
    </td>
  </tr>
</table>

#### 2. Skills & MCP Plugins, Knowledge Base Governance & Casbin RBAC

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-skills-and-mcp-gateway.png" alt="Skill Catalog and MCP Gateway Management" width="100%" /><br />
      <sub><b>Skills & MCP Management</b>: Author skills, import `SKILL.md` specs, roll back versions, and connect external MCP tool servers</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/06-knowledge-bases-acl.png" alt="Multi-Format Knowledge Base Governance" width="100%" /><br />
      <sub><b>Knowledge Base Governance</b>: 200 MB streaming uploads, folder hierarchy, publish/withdraw lifecycle, chunk inspection, and retrieval diagnostics</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/07-rbac-roles-and-accounts.png" alt="Casbin Sales Roles and Permissions" width="100%" /><br />
      <sub><b>Casbin Sales Roles & Clearance</b>: Configure role permissions, max document security clearance, and accessible knowledge base scopes</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/08-ai-sales-sparring.png" alt="AI Sales Sparring and Evaluation" width="100%" /><br />
      <sub><b>AI Sales Sparring Room</b>: Practice handling buyer technical objections with automated multi-dimensional scoring reports</sub>
    </td>
  </tr>
</table>

#### 3. Bilingual Settings & Mobile Responsive View

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/09-bilingual-i18n-settings.png" alt="English UI and Workspace Settings Dialog" width="100%" /><br />
      <sub><b>Bilingual i18n & Workspace Settings</b>: Switch between Simplified Chinese and English, set default knowledge base, and inspect account access scope</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/10-mobile-responsive.png" alt="Mobile Responsive 390px Layout" width="100%" /><br />
      <sub><b>Mobile Responsive Layout</b>: Clean wrapping skill pills and multimodal composer toolbar on 390px viewports with zero horizontal overflow</sub>
    </td>
  </tr>
</table>

### Docker Deployment

Complete container manifests are provided with zero local Python or Node toolchain prerequisites:

- `docker-compose.yml`: Lite standalone stack (`web` + `backend` + named volume `salespilot_data`, bound to `127.0.0.1:4173` by default, with optional `mcp` profile for IBM `mcp-context-forge`)
- `docker-compose.enterprise.yml`: Enterprise stack (`web` + `backend` + PostgreSQL 16/pgvector + Redis + MinIO + Keycloak + MCP ContextForge gateway)
- `Dockerfile.web`: Multi-stage frontend build served by Nginx (supports optional `NPM_REGISTRY` build arg)
- `backend/Dockerfile` & `backend/entrypoint.sh`: FastAPI + RAG backend image and entrypoint (supports optional `PIP_INDEX_URL` build arg)
- `deploy/nginx.conf`: Nginx reverse proxy with security headers (`Permissions-Policy: camera=(), microphone=(self), geolocation=()`), login rate limiting, and 210 MB unbuffered streaming uploads
- `.env.example`: Safe environment variable template

#### Deployment Steps

1. Copy `.env.example` to `.env`, generate a random 32-byte URL-safe base64 Fernet key for `SALESPILOT_MODEL_CONFIG_KEY`, and replace all default passwords and `SALESPILOT_WEB_ORIGINS`:

   ```bash
   cp .env.example .env
   python3 -c "import os, base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```

2. Start the stack matching your environment:

   - **Lite Standalone** (`web` + `backend`):

     ```bash
     docker compose -f docker-compose.yml up -d --build
     ```

   - **Lite Standalone + ContextForge MCP Gateway** (`mcp` profile):

     ```bash
     docker compose -f docker-compose.yml --profile mcp up -d --build
     ```

   - **Enterprise Full-Stack** (`web` + `backend` + PostgreSQL/pgvector + Redis + MinIO + Keycloak + MCP gateway):

     ```bash
     docker compose -f docker-compose.enterprise.yml up -d --build
     ```

3. Verify `docker compose ps` shows all containers as `healthy`, then visit `http://127.0.0.1:4173/` (or `/#admin-login` for workspace admins) to configure model APIs, skills/MCP plugins, and sales roles.

[Connect a Streamable HTTP MCP server and call an inventory tool in Product Selection](docs/mcp-quickstart.md)

#### Key Environment Variables

| Variable | Description |
| --- | --- |
| `WEB_BIND_HOST` / `WEB_PORT` | Host bind address and port for `web` (`127.0.0.1` / `4173` by default) |
| `SALESPILOT_WEB_ORIGINS` | Comma-separated allowed frontend origins for CORS/CSRF validation |
| `SALESPILOT_SECURE_COOKIE` / `SALESPILOT_TRUST_PROXY_HEADERS` | Enable both (`true`) behind HTTPS TLS termination |
| `SALESPILOT_MODEL_CONFIG_KEY` | **Required** 32-byte URL-safe base64 Fernet key for encrypting model API keys & MCP secrets |
| `SALESPILOT_MODEL_ALLOWED_BASE_URLS` | Comma-separated allowlist of custom/private model gateway URLs |
| `SALESPILOT_RAG_MODE` / `SALESPILOT_RAG_STORE_BACKEND` | Retrieval mode (`demo` / `local`) and vector backend (`sqlite` / `postgres` / `qdrant`) |
| `SALESPILOT_QDRANT_URL` / `_API_KEY` / `_PATH` / `_COLLECTION_PREFIX` | Qdrant endpoint or local path and collection prefix when using `qdrant` store |
| `SALESPILOT_MCP_GATEWAY_MODE` / `_URL` / `_TOKEN` / `SALESPILOT_MCP_ALLOWED_HOSTS` | MCP gateway mode (`auto`, built-in adapter or `mcp-context-forge`) and trusted host allowlist |
| `SALESPILOT_LIGHTWEIGHT_DOC_PARSER` | Lightweight multi-format document parser toggle (defaults to `true`) |
| `SALESPILOT_STT_BASE_URL` / `_API_KEY` / `_MODEL` | Optional OpenAI-compatible STT fallback (`Web Speech API` is preferred automatically) |
| `BACKEND_CPU_LIMIT` / `BACKEND_MEMORY_LIMIT` | Resource limits for lite backend container (defaults to `1.5` CPU / `1536M`) |
| `NPM_REGISTRY` / `PIP_INDEX_URL` | Optional Docker build mirror arguments for npm / PyPI |
| `SALESPILOT_DEMO_PASSWORD_A` / `_B` | Demo account passwords (12–256 chars; override before exposing beyond localhost) |
| `POSTGRES_*` / `MINIO_ROOT_*` / `KC_ADMIN_*` / `SALESPILOT_OIDC_*` | Enterprise PostgreSQL, MinIO/S3, and Keycloak OIDC configuration |

### Security & Privacy

- **Zero Secrets or Customer Data in Git**: `.gitignore` excludes `.env`, `.env.*`, `*.key`, `*.dpapi`, `*.sqlite3*`, `.salespilot/`, `.codeartsdoer/`, `.security/`, and `dist/`; `fixtures/` contains synthetic test specifications only.
- **Server-Side Encryption & SSRF Controls**: Model API keys and external MCP credentials are encrypted at rest with `SALESPILOT_MODEL_CONFIG_KEY` and never sent to browsers; MCP connections enforce SSRF checks and `SALESPILOT_MCP_ALLOWED_HOSTS`.
- **Casbin RBAC & Clearance Isolation**: Sales roles restrict accessible KBs, allowed actions, and maximum document security clearance across retrieval, preview, and downloads.
- **Chat Attachment Isolation & Reference-Counted GC**: Chat attachments reside solely in `rag_chat_attachments`, never mixed into `library_document_versions` or vector indexes; object GC deletes blobs only when zero references remain.
- **Ephemeral Speech Transcription & Auth Hardening**: `/api/v1/recommendations/transcribe` processes audio strictly in memory; separate Sales/Admin login portals enforce sliding-window rate limits and CAPTCHA lockouts.

### DeepSeek Harness Plugin (`dsh-plugin`)

This repository ships an official DeepSeek Harness bundle at [`packages/dsh-plugin-salespilot`](packages/dsh-plugin-salespilot/README.md) so any DSH agent or CLI can tap directly into your SalesPilot AI enterprise knowledge bases:

- **4 DSH Tools**: `salespilot_list_kbs`, `salespilot_ask`, `salespilot_retrieve_specs`, `salespilot_get_report`
- **5 Bundled Pre-Sales Skills**: `salespilot-bom`, `salespilot-compare`, `salespilot-compliance`, `salespilot-objection`, `salespilot-rfq-parse`
- **Stateless Personal Access Tokens (`sp_pat_...`)**: Self-service issuance inside **Settings → API Access Tokens** with full Casbin RBAC & document security clearance enforcement

Quick install via Release tarball:

```bash
dsh plugin add https://github.com/Du-professor/salespilot-ai/releases/download/v0.4.0/dsh-plugin-salespilot-0.4.0.tgz
```

See [packages/dsh-plugin-salespilot/README.md](packages/dsh-plugin-salespilot/README.md) for `cordis.patch.yml` configuration, source builds, and usage examples.

### Development Rules

For coding boundaries, Sites packaging constraints, and verification commands, refer to [agent.md](agent.md).

### License

[MIT License](LICENSE) © 2026 Feng Chen (`Du-professor`).
