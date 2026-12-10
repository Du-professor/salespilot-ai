from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.api.errors import ApiProblem
from app.contracts.skills import SkillOutputFormat

CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
BUILTIN_SLUGS = ("compare", "bom", "compliance", "objection", "rfq-parse")
_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
_VALID_FORMATS = {"markdown", "table", "checklist"}


@dataclass(frozen=True, slots=True)
class ParsedSkillMarkdown:
    slug: str
    name_zh: str
    name_en: str
    summary_zh: str
    summary_en: str
    prompt_template_zh: str
    prompt_template_en: str
    output_format: SkillOutputFormat
    raw_skill_md: str


def _unquote_yaml_scalar(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) >= 2 and ((cleaned[0] == cleaned[-1] == '"') or (cleaned[0] == cleaned[-1] == "'")):
        return cleaned[1:-1].strip()
    return cleaned


def render_skill_markdown(
    *,
    slug: str,
    name_zh: str,
    name_en: str,
    summary_zh: str,
    summary_en: str,
    prompt_template_zh: str,
    prompt_template_en: str,
    output_format: SkillOutputFormat,
) -> str:
    """将技能结构化定义渲染为标准 SKILL.md 文本。"""
    lines = [
        "---",
        f"slug: {slug}",
        f"name_zh: {name_zh}",
        f"name_en: {name_en}",
        f"summary_zh: {summary_zh}",
        f"summary_en: {summary_en}",
        f"output_format: {output_format}",
        "---",
        "",
        "## Prompt (zh-CN)",
        prompt_template_zh.strip(),
        "",
        "## Prompt (en-US)",
        prompt_template_en.strip(),
        "",
    ]
    return "\n".join(lines)


def parse_skill_markdown(raw_md: str) -> ParsedSkillMarkdown:
    """使用纯标准库解析 SKILL.md 的 frontmatter 与中英文 Prompt 章节。"""
    normalized = raw_md.replace("\r\n", "\n").replace("\r", "\n").strip()
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", normalized, flags=re.DOTALL)
    if not match:
        raise ApiProblem(
            422,
            "invalid_skill_markdown",
            "SKILL.md 格式无效：顶部须包含以 --- 包裹的元数据声明（至少包含 slug 与名称）。",
        )
    header_block, body = match.group(1), match.group(2).strip()
    meta: dict[str, str] = {}
    for line in header_block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        meta[key.strip().lower()] = _unquote_yaml_scalar(val)

    slug = (meta.get("slug") or meta.get("name") or "").strip().lower()
    if not _SLUG_RE.fullmatch(slug):
        raise ApiProblem(
            422,
            "invalid_skill_markdown",
            "SKILL.md 中的 slug 无效：须以小写字母开头，仅含小写字母、数字和短横线（2–40 位）。",
        )

    fmt_raw = (meta.get("output_format") or "markdown").strip().lower()
    output_format: SkillOutputFormat = fmt_raw if fmt_raw in _VALID_FORMATS else "markdown"  # type: ignore[assignment]

    name_zh = (meta.get("name_zh") or meta.get("title_zh") or meta.get("title") or meta.get("name") or slug)[:80]
    name_en = (meta.get("name_en") or meta.get("title_en") or meta.get("title") or meta.get("name") or name_zh)[:80]
    summary_zh = (meta.get("summary_zh") or meta.get("description_zh") or meta.get("description") or "")[:240]
    summary_en = (meta.get("summary_en") or meta.get("description_en") or meta.get("description") or summary_zh)[:240]

    zh_section = ""
    en_section = ""
    headings = list(re.finditer(r"(?im)^##\s+Prompt\s*\((zh-CN|en-US)\)\s*$", body))
    if headings:
        for idx, heading in enumerate(headings):
            start = heading.end()
            end = headings[idx + 1].start() if idx + 1 < len(headings) else len(body)
            segment = body[start:end].strip()
            lang = heading.group(1).lower()
            if lang == "zh-cn" and not zh_section:
                zh_section = segment
            elif lang == "en-us" and not en_section:
                en_section = segment
    else:
        zh_section = body
        en_section = body

    prompt_zh = (zh_section or en_section).strip()
    prompt_en = (en_section or zh_section).strip()
    if not prompt_zh:
        raise ApiProblem(422, "invalid_skill_markdown", "SKILL.md 正文不能为空，请填写执行指令内容。")

    return ParsedSkillMarkdown(
        slug=slug,
        name_zh=name_zh,
        name_en=name_en,
        summary_zh=summary_zh,
        summary_en=summary_en,
        prompt_template_zh=prompt_zh[:12000],
        prompt_template_en=prompt_en[:12000],
        output_format=output_format,
        raw_skill_md=normalized,
    )


def load_builtin_catalog() -> tuple[ParsedSkillMarkdown, ...]:
    """读取随代码库分发的 5 个内置 SKILL.md 模板。"""
    items: list[ParsedSkillMarkdown] = []
    for slug in BUILTIN_SLUGS:
        skill_path = CATALOG_DIR / slug / "SKILL.md"
        if skill_path.is_file():
            items.append(parse_skill_markdown(skill_path.read_text(encoding="utf-8")))
    return tuple(items)


def ensure_org_builtin_skills(
    connection: sqlite3.Connection,
    org_id: str,
    *,
    created_by: str = "system",
) -> int:
    """幂等补齐当前组织缺失的内置 Skill（绝不覆盖已有配置或历史版本）。"""
    existing_rows = connection.execute(
        "SELECT slug FROM agent_skills WHERE org_id = ?",
        (org_id,),
    ).fetchall()
    existing_slugs = {row["slug"] for row in existing_rows}
    catalog = load_builtin_catalog()
    inserted = 0
    now_iso = datetime.now(UTC).isoformat()
    for entry in catalog:
        if entry.slug in existing_slugs:
            continue
        skill_id = f"skill-{entry.slug}-{uuid4().hex[:8]}"
        connection.execute(
            """INSERT INTO agent_skills
            (org_id, skill_id, slug, source_type, status, active_version, latest_version,
             allowed_roles_json, created_by, created_at, updated_at)
            VALUES (?, ?, ?, 'builtin', 'published', 1, 1, '[]', ?, ?, ?)""",
            (org_id, skill_id, entry.slug, created_by, now_iso, now_iso),
        )
        connection.execute(
            """INSERT INTO agent_skill_versions
            (org_id, skill_id, version, name_zh, name_en, summary_zh, summary_en,
             prompt_template_zh, prompt_template_en, output_format, bound_mcp_tools_json,
             parameters_schema_json, raw_skill_md, changelog, created_by, created_at)
            VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, '[]', '{}', ?, ?, ?, ?)""",
            (
                org_id,
                skill_id,
                entry.name_zh,
                entry.name_en,
                entry.summary_zh,
                entry.summary_en,
                entry.prompt_template_zh,
                entry.prompt_template_en,
                entry.output_format,
                entry.raw_skill_md,
                "内置 SKILL.md 初始版本",
                created_by,
                now_iso,
            ),
        )
        inserted += 1
    return inserted
