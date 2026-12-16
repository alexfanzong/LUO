"""Read-only consistency checks for the standalone six-case demonstration."""
from pathlib import Path
import sys
import unittest
from copy import deepcopy

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parent))
import demo


class DemoChecks(unittest.TestCase):
    def test_all_cases_reproducible(self):
        result = demo.collect()
        self.assertEqual(result, demo.collect())
        self.assertEqual(len(result), 6)
        self.assertTrue(all(row["passed"] for row in result))

    def test_negative_is_same_execution_different_oracle(self):
        good, bad = demo.collect(), demo.collect(True)
        self.assertEqual([row["id"] for row in bad if not row["passed"]], [5])
        self.assertEqual([r["evidence"] for r in good], [r["evidence"] for r in bad])
        self.assertEqual(bad[4]["expected"]["scores"], [80,0,0])
        self.assertEqual(bad[4]["actual"]["scores"], [40,40,0])

    def test_reject_and_pending_are_distinct_even_if_all_scores_are_zero(self):
        bad, weak = demo.collect()[2:4]
        self.assertEqual(bad["actual"]["scores"], weak["actual"]["scores"])
        self.assertEqual(bad["evidence"]["verifications"][0]["source_status"],"false_citation")
        self.assertEqual(weak["evidence"]["verifications"][0]["source_status"],"insufficient")
        self.assertFalse(bad["evidence"]["map_packet"]["unresolved_gaps"])
        self.assertEqual(len(weak["evidence"]["map_packet"]["unresolved_gaps"]),1)

    def test_mismatched_map_fails_even_when_scores_are_right(self):
        row = demo.collect()[5]
        result = deepcopy(row["evidence"])
        result["map_packet"]["unresolved_gaps"] = []
        self.assertEqual(demo.observed(result),row["expected"])
        self.assertFalse(demo.invariants(6,result,None,None)["地图与账本一致"])

    def test_no_real_entry_or_wallet_sdk_loaded(self):
        demo.collect()
        self.assertFalse(set(sys.modules).intersection({
            "bittensor", "bittensor_wallet", "luo_v2_bt"}))


if __name__=="__main__":
    suite = unittest.main(verbosity=1, exit=False)
    if not suite.result.wasSuccessful():
        raise SystemExit(1)
    names = ("Cross-round repeat", "New exception", "False citation",
             "Insufficient evidence", "Shared cap", "No valid work")
    print("Case                    | expected  | observed  | unearned | result")
    for name, row in zip(names, demo.collect(), strict=True):
        expected = "/".join(map(str, row["expected"]["scores"]))
        actual = "/".join(map(str, row["actual"]["scores"]))
        status = "PASS" if row["passed"] else "FAIL"
        print(f"{name:23} | {expected:9} | {actual:9} | {row['actual']['unearned']:8} | {status}")
    failed = [row["id"] for row in demo.collect(True) if not row["passed"]]
    print("Negative control | failed cases", failed, "| expected [5] | ledgers unchanged")
    if failed != [5] or not all(row["passed"] for row in demo.collect()):
        raise SystemExit(1)
