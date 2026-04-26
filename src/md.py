from __future__ import annotations

from markdownify import markdownify as md


def html_to_markdown(html: str) -> str:
    # heading_style=ATX gives # headings, which is widely compatible.
    return md(html, heading_style="ATX")
