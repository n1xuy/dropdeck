"""Time formatting shared by the plain dashboard and the Textual app."""

from __future__ import annotations


def format_duration(seconds: int) -> str:
    """Renderer for the live watch clock: 7 -> '0:07', 3723 -> '1:02:03'."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"
