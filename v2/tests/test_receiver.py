import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from aiohttp import ClientResponse
from luo_v2_bt.receiver import RoundClock, StrictJSONResponse, decode_json


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_response_forces_strict_decoder(self):
        async def decode_body(**kwargs):
            return kwargs["loads"]('{"reply":"first","reply":"last"}')
        with patch.object(ClientResponse, "json", AsyncMock(side_effect=decode_body)):
            response = object.__new__(StrictJSONResponse)
            with self.assertRaisesRegex(ValueError, "Duplicate JSON property"):
                await response.json()

    def test_nested_message_rejects_repeated_key(self):
        with self.assertRaisesRegex(ValueError, "Duplicate JSON property"):
            decode_json('{"message":{"uid":1,"uid":2}}')

    def test_receipts_advance_despite_wall_clock_rollback(self):
        utc = datetime(2026, 12, 10, tzinfo=timezone.utc)
        with patch("luo_v2_bt.receiver.datetime") as wall, patch(
                "luo_v2_bt.receiver.monotonic_ns", side_effect=[0, 1000000000, 2000000000]):
            wall.now.side_effect = [utc, utc - timedelta(hours=1)]
            clock = RoundClock()
            self.assertEqual(clock.now(), utc + timedelta(seconds=1))
            self.assertEqual(clock.now(), utc + timedelta(seconds=2))
            self.assertEqual(wall.now.call_count, 1)
