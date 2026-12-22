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


def format_span(minutes: int) -> str:
    """A reward span given in minutes, with seconds: 90 -> '1:30:00', 14996 -> '10d 09:56'."""
    total = max(0, int(minutes)) * 60
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    mins, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours:02d}:{mins:02d}"
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"
