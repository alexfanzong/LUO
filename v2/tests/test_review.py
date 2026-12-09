import copy
import hashlib
import unittest

from luo_v2_core.review import evaluate, freeze_sources


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.sources = {"rule": b"Monthly reporting.\nWaivers permit quarterly reporting.", "blog": b"Rumor."}
        self.manifest = {
            "task_id": "task", "round_id": "r1", "rubric_version": "v1",
            "source_manifest": [
                {"source_id": key, "authority": "official" if key == "rule" else "secondary",
                 "locator": "demo:" + key, "sha256": hashlib.sha256(raw).hexdigest()}
                for key, raw in self.sources.items()
            ],
        }
        self.index = freeze_sources(self.manifest, self.sources)
        span = {"source_id": "rule", "locator": "line:2", "quote": "Waivers permit quarterly reporting."}
        self.payload = {
            "task_id": "task", "round_id": "r1", "contribution_id": "c1",
            "target_claim_id": "monthly", "kind": "update", "proposition": "A waiver changes frequency.",
            "source_refs": ["rule"], "evidence_spans": [span],
        }
        self.rule = {
            "target_claim_id": "monthly", "kind": "update", "proposition": self.payload["proposition"],
            "evidence_spans": [copy.deepcopy(span)], "condition_group_id": "reports",
            "finding_id": "waiver", "budget_pool": "upgrade_reserve",
            "value_kind": "discovery", "support_relation": "conditional",
        }
        self.rubric = {"version": "v1", "rules": [self.rule]}

    def review(self, uid=1):
        return evaluate(self.manifest, uid, self.payload, self.index, self.rubric)

    def test_official_quote_and_reviewed_proposition(self):
        v, rule = self.review()
        self.assertEqual((v["outcome"], v["verification_tier"], rule["finding_id"]),
                         ("accepted", "semantic_reviewed", "waiver"))
        self.assertNotEqual(v["verification_id"], self.review(2)[0]["verification_id"])

    def test_tampered_frozen_bytes_or_authority(self):
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            freeze_sources(self.manifest, dict(self.sources, rule=self.sources["rule"] + b" "))
        self.manifest["source_manifest"][0]["authority"] = "secondary"
        with self.assertRaisesRegex(ValueError, "different manifest"):
            self.review()

    def test_duplicate_missing_or_extra_snapshots(self):
        with self.assertRaises(ValueError):
            freeze_sources(self.manifest, {"rule": self.sources["rule"]})
        with self.assertRaises(ValueError):
            freeze_sources(self.manifest, dict(self.sources, extra=b"text"))
        self.manifest["source_manifest"].append(self.manifest["source_manifest"][0])
        with self.assertRaises(ValueError):
            freeze_sources(self.manifest, self.sources)

    def test_mismatched_quote_or_known_line_is_false(self):
        for locator, quote in (("line:1", self.rule["evidence_spans"][0]["quote"]),
                               ("line:20", "Waivers"), ("line:2", "waivers")):
            with self.subTest(locator=locator, quote=quote):
                self.payload["evidence_spans"][0].update(locator=locator, quote=quote)
                v, rule = self.review()
                self.assertEqual((v["outcome"], v["source_status"], v["gate_reasons"], rule),
                                 ("rejected", "false_citation", [], None))

    def test_missing_material_and_secondary_only_stay_pending(self):
        for sid, locator, quote in (("blog", "line:1", "Rumor."), ("unknown", "line:1", "Unknown."),
                                   ("rule", "unsupported locator format", "Waivers")):
            self.payload.update(source_refs=[sid], evidence_spans=[{"source_id": sid, "locator": locator, "quote": quote}])
            with self.subTest(sid=sid, locator=locator):
                v, rule = self.review()
                self.assertEqual((v["outcome"], v["verification_tier"], rule),
                                 ("pending_evidence", "unresolved", None))
                self.assertTrue(v["missing_evidence"])

    def test_scope_and_rule_version_are_bound(self):
        self.rubric["version"] = "updated"
        with self.assertRaisesRegex(ValueError, "rubric version"):
            self.review()
        self.rubric["version"] = "v1"
        self.payload["round_id"] = "r2"
        with self.assertRaisesRegex(ValueError, "different task or round"):
            self.review()

    def test_unknown_claim_or_different_true_span_is_unresolved(self):
        self.payload["proposition"] = "A genuine quote proves every possible exemption."
        v, _ = self.review()
        self.assertEqual((v["source_status"], v["outcome"]), ("verified", "disputed"))
        self.payload["proposition"] = self.rule["proposition"]
        self.payload["evidence_spans"][0].update(locator="line:1", quote="Monthly reporting.")
        v, _ = self.review()
        self.assertEqual((v["source_status"], v["outcome"]), ("verified", "disputed"))

    def test_reviewed_overread_is_not_false_citation(self):
        self.rule["support_relation"] = "unsupported"
        v, rule = self.review()
        self.assertEqual((v["source_status"], v["support_relation"], v["outcome"], v["gate_reasons"], rule),
                         ("verified", "unsupported", "rejected", [], None))

    def test_injected_integrity_control_round_gate(self):
        self.rubric["trap_propositions"] = [self.payload["proposition"]]
        v, rule = self.review()
        self.assertEqual((v["outcome"], v["gate_reasons"], rule), ("rejected", ["canary_trap"], None))

    def test_ambiguous_rubric_fails_closed(self):
        self.rubric["rules"].append(dict(self.rule, finding_id="other"))
        with self.assertRaisesRegex(ValueError, "ambiguous rubric"):
            self.review()

    def test_commissioned_confirmation_is_uid_specific(self):
        self.rule.update(value_kind="confirmation", budget_pool="confirmation", kind="confirm", commissioned_uids=[2])
        self.payload["kind"] = "confirm"
        self.assertEqual(self.review(1)[0]["outcome"], "rejected")
        self.assertEqual(self.review(2)[0]["outcome"], "accepted")

    def test_official_reference_with_no_reviewed_span_cannot_upgrade_a_rumor(self):
        self.payload.update(source_refs=["blog", "rule"], evidence_spans=[
            {"source_id": "blog", "locator": "document", "quote": "Rumor."}])
        v, _ = self.review()
        self.assertEqual(v["outcome"], "pending_evidence")
