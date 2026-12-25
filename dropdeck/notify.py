"""Local Windows toast notifications. No account, no network, no focus stealing."""

from __future__ import annotations

import os
import subprocess
from typing import Any

_TOAST_TEMPLATE = """
[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null
$t = [Windows.UI.Notifications.ToastTemplateType]::ToastText02
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($t)
$texts = $x.GetElementsByTagName('text')
$texts.Item(0).AppendChild($x.CreateTextNode('{title}')) | Out-Null
$texts.Item(1).AppendChild($x.CreateTextNode('{body}')) | Out-Null
$n = New-Object Windows.UI.Notifications.ToastNotification($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('DropDeck').Show($n)
"""


def _ps(text: str) -> str:
    return str(text or "").replace("'", "''").replace("\r", " ").replace("\n", " ")[:180]


def send(title: str, body: str, cfg: Any = None) -> bool:
    """Fire a Windows toast; returns False when disabled or unavailable."""
    if cfg is not None and not bool((cfg.guard or {}).get("notifications", True)):
        return False
    if os.name != "nt":  # pragma: no cover - platform specific
        return False
    script = _TOAST_TEMPLATE.format(title=_ps(title), body=_ps(body))
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-Command", script],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return True
    except Exception:
        return False
