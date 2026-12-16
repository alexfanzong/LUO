"""Cross-round audit regressions for the public, redacted OUSG inputs."""
import unittest

from luo_v2_bt.dry_run import ordinary_four
from offline import read_json
from replay_ousg import FIRST_LEDGER, FIXTURES, calculate, replay


class OusgReplayTests(unittest.TestCase):
    def setUp(self):
        self.rounds = [read_json(FIXTURES / file) for file in ("round1.json", "round2.json")]

    def test_two_rounds_and_ordinary_projection(self):
        first, second = replay(self.rounds)
        for result, expected, left in [(first, [40, 40, 15], 5), (second, [0, 0, 5, 15], 80)]:
            ledger = result["contribution_ledger"]
            self.assertEqual([m["contribution_units"] for m in ledger["miners"]], expected)
            self.assertEqual(ledger["unearned_units"], left)
        self.assertEqual(first["map_packet"]["ledger_hash"], FIRST_LEDGER)
        self.assertEqual(second["knowledge_ledger"]["baseline_hash"], FIRST_LEDGER)
        self.assertEqual(ordinary_four(second["contribution_ledger"]), ([3, 4], [21845, 65535]))
        self.assertCountEqual([r["outcome"] for r in second["verifications"]],
                              ["duplicate", "duplicate", "accepted", "accepted"])

    def test_tampered_review_fails_before_settlement(self):
        self.rounds[1]["reviews"][0]["uid"] = 4
        with self.assertRaisesRegex(ValueError, "input digest"):
            replay(self.rounds)

    def test_wrong_parent_rejected_by_settlement(self):
        first, _ = calculate(self.rounds[0])
        first["knowledge_ledger"]["findings"].clear()
        with self.assertRaisesRegex(ValueError, "previous knowledge snapshot"):
            calculate(self.rounds[1], first["knowledge_ledger"])

    def test_rounds_must_be_complete_and_ordered(self):
        for broken in (self.rounds[:1], self.rounds[::-1]):
            with self.assertRaises(ValueError):
                replay(broken)
