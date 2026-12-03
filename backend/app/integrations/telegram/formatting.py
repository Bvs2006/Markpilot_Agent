"""Structured Telegram message formatting helpers (Markdown -> safe Telegram HTML)."""

from __future__ import annotations

import html
import re


def format_for_telegram_html(text: str) -> str:
    """Convert common Markdown/LLM output into clean, valid Telegram HTML."""
    if not text:
        return ""

    escaped = html.escape(text.strip(), quote=False)

    # Fenced code blocks -> <pre>...</pre>
    escaped = re.sub(
        r"```(?:[a-zA-Z0-9_+-]+)?\n?(.*?)```",
        lambda m: f"<pre>{m.group(1).strip()}</pre>",
        escaped,
        flags=re.DOTALL,
    )

    # Inline code -> <code>...</code>
    escaped = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escaped)

    lines: list[str] = []
    for raw_line in escaped.splitlines():
        line = raw_line

        # Markdown headings (#, ##, ###) -> bold section header
        heading_match = re.match(r"^\s*#{1,6}\s+(.+)$", line)
        if heading_match:
            title = heading_match.group(1).strip().strip("*")
            lines.append(f"<b>{title}</b>")
            continue

        # Bullet items (- item or * item) -> • item
        bullet_match = re.match(r"^(\s*)[-*]\s+(.+)$", line)
        if bullet_match:
            indent = "  " if len(bullet_match.group(1)) >= 2 else ""
            line = f"{indent}• {bullet_match.group(2)}"

        # **bold** -> <b>bold</b>
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)

        # *bold* (single-asterisk Telegram style) -> <b>bold</b>, avoiding standalone *
        line = re.sub(r"(?<!\w)\*([^\s*][^*]*?[^\s*]|[^\s*])\*(?!\w)", r"<b>\1</b>", line)

        # _italic_ -> <i>italic</i> (only when wrapped cleanly, avoiding snake_case identifiers)
        line = re.sub(r"(?<!\w)_([^\s_][^_]*?[^\s_]|[^\s_])_(?!\w)", r"<i>\1</i>", line)

        lines.append(line)

    formatted = "\n".join(lines)
    formatted = re.sub(r"\n{3,}", "\n\n", formatted)
    return formatted.strip()
