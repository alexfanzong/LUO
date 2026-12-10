"""Transport-only JSON and arrival-time boundaries for the SDK receiver."""
import json
from datetime import datetime, timedelta, timezone
from time import monotonic_ns

from aiohttp import ClientResponse
from offline import unique_keys


def decode_json(data):
    return json.loads(data, object_pairs_hook=unique_keys)


class StrictJSONResponse(ClientResponse):
    async def json(self, **kwargs):
        kwargs["loads"] = decode_json
        return await super().json(**kwargs)


class RoundClock:
    """Sample UTC once, then timestamp and schedule this round by elapsed time."""

    def __init__(self):
        self._origin = datetime.now(timezone.utc)
        self._start = monotonic_ns()

    def now(self):
        return self._origin + timedelta(microseconds=(monotonic_ns() - self._start) // 1000)
