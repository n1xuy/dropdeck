"""Liveness checks. Unknown is a valid answer: never penalise a channel you could not verify."""

from __future__ import annotations

from .clients import KickClient, KickError, TwitchClient, TwitchError, parse_channel
from .models import Platform


class LiveChecker:
    def __init__(self, store=None) -> None:
        self.store = store
        self._twitch: TwitchClient | None = None
        self._kick: KickClient | None = None
        self._twitch_failed = False
        self._kick_failed = False

    def _twitch_client(self) -> TwitchClient | None:
        if self._twitch_failed:
            return None
        if self._twitch is None:
            try:
                self._twitch = TwitchClient(store=self.store)
            except TwitchError:
                self._twitch_failed = True
                return None
        return self._twitch

    def _kick_client(self) -> KickClient | None:
        if self._kick_failed:
            return None
        if self._kick is None:
            try:
                self._kick = KickClient(store=self.store)
            except KickError:
                self._kick_failed = True
                return None
        return self._kick

    def is_live(self, platform: Platform, login: str) -> bool | None:
        if platform is Platform.KICK:
            client = self._kick_client()
            if client is None:
                return None
            try:
                info = parse_channel(client.channel(login), login)
            except (KickError, Exception):
                return None
            return bool(info["live"])

        client = self._twitch_client()
        if client is None:
            return None
        try:
            user = client.stream_info(login)
        except (TwitchError, Exception):
            return None
        if not isinstance(user, dict):
            return None
        stream = user.get("stream")
        if isinstance(stream, dict):
            return True
        if "stream" in user and user.get("stream") is None:
            return False
        return None

    def check_many(self, platform: Platform, logins: list[str]) -> dict[str, bool | None]:
        return {login: self.is_live(platform, login) for login in logins}
