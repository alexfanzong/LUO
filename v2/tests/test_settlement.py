"""Regression cases for offline round accounting."""

import copy
import unittest

from luo_v2_core.protocol import digest
from luo_v2_core.settlement import settle


class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "task_id": "demo", "round_id": "r1", "baseline_hash": "1"*64, "known_issues": [],
            "source_manifest": [{"source_id": "official","authority": "official"},
                                {"source_id": "official2","authority": "official"},
                                {"source_id": "summary","authority": "secondary"}],
            "policy_version": "equal-cap-1", "budget_weights": {
                "total_units": 100, "confirmation_cap_units": 5, "upgrade_reserve_units": 15,
                "group_caps": [{"condition_group_id": "g", "units": 80}]}}
        self.roster = {1: "a", 2: "b", 3: "c"}

    def row(self, uid, cid, *, fid="x", source="official", value="discovery", pool="group"):
        common = {"task_id": "demo", "round_id": self.manifest["round_id"], "contribution_id": cid}
        c = {**common, "proposition": "Known wording", "source_refs": [source], "target_claim_id": "base"}
        v = {**common, "schema_version": "luo.verification.v2", "verification_id": f"v-{uid}-{cid}",
             "source_status": "verified", "verification_tier": "semantic_reviewed",
             "outcome": "accepted", "support_relation": "supports", "value_kind": value,
             "condition_group_id": "g", "gate_reasons": [], "reasons": ["reviewed"], "missing_evidence": [],
             "attribution_share": 0}
        rule = {"finding_id": fid, "value_kind": value, "budget_pool": pool, "condition_group_id": "g"}
        return uid, c, v, rule

    def run_rows(self, rows, gates=None, prev=None, policies=None):
        return settle(self.manifest, self.roster, rows, gates or {}, prev, policies=policies)

    def scores(self, output):
        return [m["contribution_units"] for m in output["contribution_ledger"]["miners"]]

    def test_alias_and_same_round_independent_uids(self):
        rows = [self.row(1, "shared-id"), self.row(1, "synonym"), self.row(2, "shared-id")]
        outcome = self.run_rows(rows)
        self.assertEqual(self.scores(outcome), [40, 40, 0])
        self.assertEqual(len(outcome["knowledge_ledger"]["findings"]), 1)
        self.assertEqual(sorted(v["outcome"] for v in outcome["verifications"]), ["accepted", "accepted", "duplicate"])
        self.assertEqual(outcome, self.run_rows(reversed(rows)))

    def test_previous_is_pinned_and_not_mutated(self):
        before = self.run_rows([self.row(1, "first")])
        first = copy.deepcopy(before)
        previous = before["knowledge_ledger"]
        self.manifest.update(round_id="r2", baseline_hash=digest(previous))
        rows = [self.row(2, "repeat"), self.row(3, "new-source", source="official2",
                                                  value="evidence_upgrade", pool="upgrade_reserve")]
        second = self.run_rows(rows, prev=previous)
        self.assertEqual(self.scores(second), [0, 0, 15])
        self.assertEqual(before, first)
        self.assertEqual(second["knowledge_ledger"]["findings"][0]["source_refs"], ["official","official2"])
        self.manifest["baseline_hash"] = "0"*64
        with self.assertRaises(ValueError):
            self.run_rows(rows, prev=previous)

    def test_repeating_official_source_with_new_secondary_receives_zero(self):
        first = self.run_rows([self.row(1, "original")])["knowledge_ledger"]
        self.manifest.update(round_id="r2", baseline_hash=digest(first))
        row = self.row(2, "again", value="evidence_upgrade", pool="upgrade_reserve")
        row[1]["source_refs"].append("summary")
        result = self.run_rows([row], prev=first)
        self.assertEqual(self.scores(result), [0, 0, 0])
        self.assertEqual(result["verifications"][0]["outcome"], "duplicate")

    def test_known_issue_and_new_exception(self):
        self.manifest["known_issues"] = ["base"]
        old = self.row(1,"paraphrase",fid="base")
        exception = self.row(2,"new",fid="ex",pool="upgrade_reserve")
        exception[3]["branch_condition"] = "Written waiver"
        result = self.run_rows([old, exception])
        self.assertEqual(self.scores(result), [0,15,0])
        self.assertEqual(result["map_packet"]["divergence_branches"], [
            {"condition":"Written waiver","finding_ids":["ex"]}])

    def test_gate_excludes_before_allocation_and_zero_round(self):
        rows = [self.row(1,"a"),self.row(2,"b")]
        result = self.run_rows(rows, {1:["replay"]})
        self.assertEqual(self.scores(result), [0,80,0])
        self.assertEqual(result["contribution_ledger"]["miners"][0]["credits"], [])
        self.assertEqual(result["knowledge_ledger"]["findings"][0]["verification_ids"], ["v-2-b"])
        self.assertEqual(result["contribution_ledger"]["unearned_units"], 20)
        self.assertEqual([(v["outcome"], v["attribution_share"]) for v in result["verifications"]],
                         [("rejected", 0), ("accepted", 1)])
        zero = self.run_rows(rows, {1:["replay"],2:["trap"]})
        self.assertEqual(zero["contribution_ledger"]["unearned_units"], 100)

        self.assertEqual(zero["knowledge_ledger"]["findings"], [])
        self.assertEqual(zero["map_packet"]["accepted_findings"], [])

    def test_late_item_gate_excludes_unique_findings_and_reserve_group(self):
        unique = self.row(1, "a", fid="only-bad", pool="upgrade_reserve")
        unique[3].update(condition_group_id="bad-group", branch_condition="bad branch")
        unique[2]["condition_group_id"] = "bad-group"
        caught = self.row(1, "z")
        caught[2].update(outcome="rejected", value_kind=None, gate_reasons=["canary_trap"])
        honest = self.row(2, "b", fid="only-good", pool="upgrade_reserve")
        rows = [unique, honest, caught]
        result = self.run_rows(rows)
        self.assertEqual(result, self.run_rows(reversed(rows)))
        self.assertEqual(self.scores(result), [0, 15, 0])
        self.assertEqual(result["map_packet"]["accepted_findings"], ["only-good"])
        self.assertEqual(result["knowledge_ledger"]["divergence_branches"], [])

    def test_same_local_gap_id_scoped_across_uids_and_rounds(self):
        def pending(uid, missing):
            item = self.row(uid, "local-id")
            item[2].update(outcome="pending_evidence", value_kind=None,
                           verification_tier="unresolved", missing_evidence=[missing])
            return item
        first = self.run_rows([pending(1,"A"), pending(2,"B")])["knowledge_ledger"]
        original = copy.deepcopy(first)
        self.manifest.update(round_id="r2", baseline_hash=digest(first))
        result = self.run_rows([pending(1,"C")], prev=first)
        expected = [("r1",1,"local-id",["A"]), ("r1",2,"local-id",["B"]), ("r2",1,"local-id",["C"])]
        for name in ("knowledge_ledger","map_packet"):
            self.assertEqual([(g["round_id"],g["uid"],g["contribution_id"],g["missing_evidence"])
                              for g in result[name]["unresolved_gaps"]], expected)
        self.assertEqual(first, original)


    def test_rounding_and_pool_conservation(self):
        result = self.run_rows([self.row(i,"x") for i in [3,1,2]])
        self.assertEqual(self.scores(result), [27,27,26])
        self.assertEqual(result["contribution_ledger"]["unearned_units"], 20)
        self.manifest["budget_weights"]["group_caps"][0]["units"] = 81
        with self.assertRaises(ValueError):
            self.run_rows([])

    def test_policy_cannot_invent_uid_or_budget(self):
        self.manifest["policy_version"] = "custom"
        with self.assertRaises(ValueError):
            self.run_rows([self.row(1,"one")], policies={"custom":lambda units, keys:{8:units}})
        with self.assertRaises(ValueError):
            self.run_rows([self.row(1,"one")], policies={"custom":lambda units, keys:{keys[0]:units+1}})
        hold = self.run_rows([self.row(1,"one")], policies={"custom":lambda units, keys:{k:0 for k in keys}})
        self.assertEqual(self.scores(hold), [0,0,0])
