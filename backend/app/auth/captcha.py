import base64
import hashlib
import secrets
import time
from dataclasses import dataclass

from app.auth.login_guard import normalize_portal
from app.infrastructure.sqlite import Database

CAPTCHA_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CAPTCHA_LENGTH = 4
_PALETTE = ("#1f2328", "#1d4ed8", "#9f1239", "#0f766e", "#6d28d9")
_LINE_COLORS = ("#cbd5e1", "#94a3b8", "#d6d3d1")


@dataclass(frozen=True)
class CaptchaChallenge:
    captcha_id: str
    image_data_uri: str
    expires_in: int


def _answer_hash(captcha_id: str, answer: str) -> str:
    normalized = answer.strip().upper()
    return hashlib.sha256(f"{captcha_id}:{normalized}".encode("utf-8")).hexdigest()


def _rand_int(low: int, high: int) -> int:
    return low + secrets.randbelow(high - low + 1)


def _render_svg(code: str) -> str:
    width = 136
    height = 44
    lines = []
    for _ in range(3):
        x1, y1 = _rand_int(2, 30), _rand_int(6, height - 6)
        cx, cy = _rand_int(42, 94), _rand_int(4, height - 4)
        x2, y2 = _rand_int(104, width - 2), _rand_int(6, height - 6)
        stroke = secrets.choice(_LINE_COLORS)
        lines.append(
            f'<path d="M {x1} {y1} Q {cx} {cy} {x2} {y2}" '
            f'fill="none" stroke="{stroke}" stroke-width="1.4" opacity="0.85"/>'
        )

    dots = []
    for _ in range(16):
        dx, dy = _rand_int(4, width - 4), _rand_int(4, height - 4)
        radius = 1 if secrets.randbelow(2) == 0 else 1.5
        fill = secrets.choice(_LINE_COLORS)
        dots.append(f'<circle cx="{dx}" cy="{dy}" r="{radius}" fill="{fill}" opacity="0.8"/>')

    chars = []
    for idx, ch in enumerate(code):
        x = 20 + idx * 27 + _rand_int(-2, 2)
        y = _rand_int(27, 34)
        rotate = _rand_int(-18, 18)
        font_size = _rand_int(22, 26)
        fill = secrets.choice(_PALETTE)
        chars.append(
            f'<text x="{x}" y="{y}" font-family="monospace, sans-serif" font-size="{font_size}" '
            f'font-weight="700" fill="{fill}" transform="rotate({rotate} {x} {y - 6})">{ch}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img">'
        f'<rect width="{width}" height="{height}" rx="6" fill="#f7f6f3"/>'
        f'{"".join(lines)}{"".join(dots)}{"".join(chars)}'
        f"</svg>"
    )


def issue_captcha(
    database: Database,
    *,
    client_ip: str,
    portal: str | None,
    ttl_seconds: int = 180,
    now: int | None = None,
    _fixed_code: str | None = None,
) -> CaptchaChallenge:
    """签发一次性动态 SVG 验证码并将答案哈希持久化。"""
    current = int(time.time()) if now is None else int(now)
    code = _fixed_code if _fixed_code is not None else "".join(
        secrets.choice(CAPTCHA_ALPHABET) for _ in range(CAPTCHA_LENGTH)
    )
    captcha_id = secrets.token_urlsafe(18)
    norm_portal = normalize_portal(portal)
    expires_at = current + max(30, int(ttl_seconds))
    digest = _answer_hash(captcha_id, code)

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "DELETE FROM login_captchas WHERE expires_at <= ? OR used = 1",
            (current,),
        )
        connection.execute(
            """
            INSERT INTO login_captchas (captcha_id, answer_hash, client_ip, portal, expires_at, used)
            VALUES (?, ?, ?, ?, ?, 0)
            """,
            (captcha_id, digest, client_ip, norm_portal, expires_at),
        )

    svg_bytes = _render_svg(code).encode("utf-8")
    encoded = base64.b64encode(svg_bytes).decode("ascii")
    return CaptchaChallenge(
        captcha_id=captcha_id,
        image_data_uri=f"data:image/svg+xml;base64,{encoded}",
        expires_in=max(30, int(ttl_seconds)),
    )


def verify_and_consume_captcha(
    database: Database,
    *,
    captcha_id: str,
    answer: str,
    client_ip: str,
    portal: str | None,
    now: int | None = None,
) -> bool:
    """原子消费并校验一次性验证码；无论对错立即作废。"""
    current = int(time.time()) if now is None else int(now)
    clean_id = captcha_id.strip()
    clean_answer = answer.strip()
    if not clean_id or not clean_answer or "\x00" in clean_id or "\x00" in clean_answer:
        return False
    norm_portal = normalize_portal(portal)

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT answer_hash, client_ip, portal, expires_at, used
            FROM login_captchas
            WHERE captcha_id = ?
            """,
            (clean_id,),
        ).fetchone()
        if row is None or int(row["used"]) != 0:
            return False

        # 无论后续比对是否通过，立即原子标记为已消费，彻底防止重放与爆破
        updated = connection.execute(
            "UPDATE login_captchas SET used = 1 WHERE captcha_id = ? AND used = 0",
            (clean_id,),
        ).rowcount
        if not updated:
            return False

        if int(row["expires_at"]) <= current:
            return False
        if row["client_ip"] != client_ip or row["portal"] != norm_portal:
            return False
        return secrets.compare_digest(row["answer_hash"], _answer_hash(clean_id, clean_answer))
