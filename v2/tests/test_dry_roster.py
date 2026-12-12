"""Offline boundaries of the fixed, public-state NetUID 525 reader."""
import json
import unittest
from unittest.mock import Mock, patch

from luo_v2_bt import roster


class RosterTests(unittest.TestCase):
    def test_mutations_are_rejected_before_transport(self):
        with patch.object(roster.subprocess, "run") as transport:
            with self.assertRaises(ValueError):
                roster._rpc([("author_submitExtrinsic", ["0x00"])])
            transport.assert_not_called()

    def test_rpc_only_uses_the_fixed_https_endpoint_and_matches_ids(self):
        replies = [{"jsonrpc":"2.0","id":2,"result":"head"}, {"jsonrpc":"2.0","id":1,"result":"genesis"}]
        with patch.object(roster.subprocess, "run", return_value=Mock(stdout=json.dumps(replies).encode())) as transport:
            values = roster._rpc([("chain_getBlockHash", [0]), ("chain_getFinalizedHead", [])])
        self.assertEqual(values, ["genesis","head"])
        self.assertEqual(transport.call_args.args[0][-1], "https://test.finney.opentensor.ai")
        self.assertNotIn("--location", transport.call_args.args[0])

    def test_wrong_chain_fails_before_metadata_or_storage(self):
        with patch.object(roster, "_rpc", return_value=["wrong-genesis","head"]) as rpc:
            with self.assertRaisesRegex(ValueError, "genesis"):
                roster.fetch_roster_525()
        self.assertEqual(rpc.call_count, 1)

    def test_wrong_metadata_cache_fails_closed(self):
        with patch.object(roster.Path, "read_bytes", return_value=b"bogus"):
            with patch.object(roster, "_rpc") as rpc:
                with self.assertRaisesRegex(ValueError, "integrity"):
                    roster._metadata("head",499,"cache")
                rpc.assert_not_called()
