"""A valid evidence span and a guessed fact label alone cannot earn attribution."""
import copy
import unittest

from Crypto.PublicKey import ECC

from luo_v2_core.protocol import canonical, digest
from luo_v2_core.round import freeze_receipt
from luo_v2_core.semantic import reading_message
from test_offline_round import Bench, BASE, EXCEPTION, claim, public, scores, sign, span


FACTS = {"subject": "reporting_entity", "action": "report_quarterly",
         "modality": "permitted", "conditions": ["waiver_granted", "written"]}


class StructuredReadingTests(unittest.TestCase):
    def setUp(self):
        self.bench = Bench()
        self.reader = ECC.generate(curve="Ed25519")

    def freeze(self, b):
        b["freeze_signature"] = sign(self.bench.owner, freeze_receipt(b))
        self.bench.close(b)

    def make_round(self, text="With a waiver in writing, an entity may report each quarter.",
                   miner_facts=None, evidence=None):
        c = claim("mine", EXCEPTION, evidence if evidence is not None else [span(2, EXCEPTION)])
        c["proposition"] = text
        c["claim_facts"] = copy.deepcopy(FACTS if miner_facts is None else miner_facts)
        b = self.bench.bundle([(1, c)])
        rule = b["rubric"]["rules"][-1]
        rule["canonical_proposition"] = rule.pop("proposition")
        rule["claim_facts"] = copy.deepcopy(FACTS)
        b["semantic_reviewer"] = {"policy_version":"bounded-reading-v1","public_key":public(self.reader)}
        self.freeze(b)
        return b

    def read(self, b, verdict, facts, key=None):
        revealed = b["events"][-1]["message"]["contribution"]
        message = reading_message(b, 1, revealed, verdict, facts)
        b["semantic_receipts"] = [{"message":message, "signature":sign(key or self.reader, message)}]
        self.bench.close(b)

    def test_unseen_paraphrase_with_equivalent_conjuncts_gets_credit(self):
        b = self.make_round()
        self.read(b, "mapped", dict(FACTS,conditions=["written","waiver_granted"]))
        r = self.bench.run(b)
        self.assertEqual(scores(r)[1],15)
        self.assertEqual(r["knowledge_ledger"]["findings"][0]["proposition"],EXCEPTION)
        self.assertEqual(r["audit"][-1]["reading_hash"],digest(b["semantic_receipts"][0]))
        self.assertEqual(canonical(r),canonical(self.bench.run(b)))

    def test_correct_fields_overclaim_and_modal_reversal(self):
        for text, parsed in (
            ("A waiver, even orally given, allows quarterly reporting.", dict(FACTS,conditions=["waiver_granted"])),
            ("With a written waiver, reporting quarterly is mandatory.", dict(FACTS,modality="required")),
        ):
            with self.subTest(text=text):
                b = self.make_round(text=text)
                self.read(b,"mapped",parsed)
                result = self.bench.run(b)
                self.assertEqual(result["verifications"][0]["outcome"],"rejected")
                self.assertEqual(scores(result)[1],0)

    def test_missing_fact_and_unreviewed_evidence_do_not_match(self):
        incomplete = dict(FACTS,conditions=["waiver_granted"])
        b = self.make_round(text="Waivers permit quarterly reports.",miner_facts=incomplete)
        self.read(b,"mapped",incomplete)
        self.assertEqual(self.bench.run(b)["verifications"][0]["outcome"],"disputed")
        for evidence in ([span(1, BASE)],[span(2,"This is not in the original.")],[]):
            with self.subTest(evidence=evidence):
                b = self.make_round(evidence=evidence)
                self.read(b,"mapped",FACTS)
                self.assertEqual(scores(self.bench.run(b))[1],0)

    def test_missing_unsupported_and_unresolved_readings(self):
        b = self.make_round()
        self.assertEqual(scores(self.bench.run(b))[1],0)
        self.read(b,"unsupported",None)
        v = self.bench.run(b)["verifications"][0]
        self.assertEqual((v["source_status"],v["support_relation"],v["outcome"]),
                         ("verified","unsupported","rejected"))
        self.read(b,"unresolved",None)
        self.assertEqual(self.bench.run(b)["verifications"][0]["outcome"],"disputed")

    def test_forged_reused_duplicate_and_unbound_receipts(self):
        for case in ("miner-signs","wrong-round","different-prose","duplicate","absent-config","changed-close"):
            with self.subTest(case=case):
                b = self.make_round()
                self.read(b,"mapped",FACTS, self.bench.keys[1] if case=="miner-signs" else self.reader)
                receipt = b["semantic_receipts"][0]
                if case in ("wrong-round","different-prose"):
                    message = receipt["message"]
                    message["round_id" if case=="wrong-round" else "contribution_hash"] = "other"
                    receipt["signature"] = sign(self.reader,message)
                if case=="duplicate":
                    b["semantic_receipts"].append(copy.deepcopy(receipt))
                if case=="absent-config":
                    del b["semantic_reviewer"]
                    self.freeze(b)
                if case=="changed-close":
                    b["semantic_receipts"].clear()
                else:
                    self.bench.close(b)
                with self.assertRaises(ValueError):
                    self.bench.run(b)

    def test_reviewer_role_separation(self):
        for signer in (self.bench.owner,self.bench.keys[1]):
            with self.subTest(signer=public(signer)):
                b = self.make_round()
                b["semantic_reviewer"]["public_key"] = public(signer)
                self.freeze(b)
                self.read(b,"mapped",FACTS,signer)
                with self.assertRaises(ValueError):
                    self.bench.run(b)

    def test_negative_signed_reading_outside_rule_span_never_becomes_gap(self):
        for verdict, facts in (("unsupported", None), ("mapped", dict(FACTS, modality="required"))):
            with self.subTest(verdict=verdict):
                b = self.make_round(evidence=[span(1, BASE)])
                self.read(b, verdict, facts)
                result = self.bench.run(b)
                v = result["verifications"][0]
                self.assertEqual((v["outcome"], v["source_status"], v["attribution_share"]),
                                 ("rejected", "verified", 0))
                self.assertFalse(result["knowledge_ledger"]["unresolved_gaps"])
                self.assertFalse(result["map_packet"]["unresolved_gaps"])
