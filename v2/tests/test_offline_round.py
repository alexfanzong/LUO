"""All keys and claims in this module are ephemeral public-test fixtures."""

import copy
import json
import unittest
from pathlib import Path

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from offline import validate, verify_ed25519
from luo_v2_core.protocol import canonical, commitment, digest, new_salt
from luo_v2_core.round import close_receipt, freeze_receipt, run_round

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "examples/contracts/round.json").read_text())
BASE = "Monthly reports are required."
EXCEPTION = "Written waivers allow quarterly reporting."
TEXT = BASE + "\n" + EXCEPTION


def public(key):
    return key.public_key().export_key(format="raw").hex()


def sign(key, obj):
    return eddsa.new(key, "rfc8032").sign(canonical(obj)).hex()


def span(line, quote, source="rule"):
    return {"source_id": source, "locator": f"line:{line}", "quote": quote}


def claim(cid, proposition=BASE, evidence=None):
    c = copy.deepcopy(REFERENCE["contribution"])
    c.update(contribution_id=cid, proposition=proposition,
             kind="update" if proposition == EXCEPTION else "establish",
             evidence_spans=[span(1, BASE)] if evidence is None else evidence)
    c["source_refs"] = sorted({s["source_id"] for s in c["evidence_spans"]})
    return c


class Bench:
    def __init__(self):
        self.keys = {uid: ECC.generate(curve="Ed25519") for uid in (1, 2, 3)}
        self.owner = ECC.generate(curve="Ed25519")

    def bundle(self, entries, previous=None):
        import hashlib
        m = copy.deepcopy(REFERENCE["task_manifest"])
        m["known_issues"] = []
        m["round_id"] = "second" if previous else "first"
        baseline = previous if previous is not None else {"genesis": True}
        m["baseline_hash"] = digest(baseline)
        docs = {"rule": TEXT, "secondary": "A reporter repeats the monthly rule."}
        m["source_manifest"] = [
            {"source_id": k, "locator": f"fixture:{k}", "authority": "official" if k=="rule" else "secondary",
             "sha256": hashlib.sha256(v.encode()).hexdigest()} for k, v in docs.items()
        ]
        rules = []
        for phrase, finding, action, evidence, pool in (
            (BASE, "monthly", "establish", span(1, BASE), "group"),
            ("File a report every month.", "monthly", "establish", span(1, BASE), "group"),
            (EXCEPTION, "waiver", "update", span(2, EXCEPTION), "upgrade_reserve"),
        ):
            rules.append(dict(target_claim_id="monthly-rule", proposition=phrase, kind=action,
                              evidence_spans=[evidence], condition_group_id="reporting", finding_id=finding,
                              support_relation="conditional" if action=="update" else "supports",
                              value_kind="discovery", budget_pool=pool))
        bundle = {"manifest":m, "baseline":baseline, "sources":docs,
                  "rubric":{"version":m["rubric_version"],"rules":rules},
                  "roster":[{"uid":uid,"hotkey":public(key)} for uid,key in self.keys.items()],
                  "closed_at":m["reveal_deadline"]}
        commits, reveals = [], []
        for uid, payload in entries:
            c = dict(payload, round_id=m["round_id"])
            key = self.keys[uid]
            salt = new_salt()
            fields = {"task_id":m["task_id"],"round_id":m["round_id"],"baseline_hash":m["baseline_hash"],
                      "manifest_hash":digest(m),"miner_hotkey":public(key),"uid":uid,
                      "contribution_id":c["contribution_id"]}
            commit = dict(fields,phase="commit",commitment=commitment(m,public(key),salt,c))
            reveal = dict(fields,phase="reveal",salt=salt,contribution=c)
            for at, msg, destination in (("12:30:00",commit,commits),("13:30:00",reveal,reveals)):
                destination.append({"received_uid":uid,"received_at":f"2026-12-07T{at}Z",
                                    "message":msg,"signature":sign(key,msg)})
        bundle["events"] = commits + reveals
        bundle["freeze_signature"] = sign(self.owner,freeze_receipt(bundle))
        self.close(bundle)
        return bundle

    def close(self,bundle):
        bundle["close_signature"] = sign(self.owner,close_receipt(bundle))

    def run(self,bundle):
        return run_round(bundle, public(self.owner), verify_ed25519, validate)


def scores(result):
    return {m["uid"]:m["contribution_units"] for m in result["contribution_ledger"]["miners"]}


class OfflineRoundTests(unittest.TestCase):
    def setUp(self):
        self.b = Bench()

    def test_same_round_collision_and_identical_replay(self):
        b = self.b.bundle([(1,claim("c1")), (2,claim("c2","File a report every month."))])
        r = self.b.run(b)
        self.assertEqual(scores(r), {1:40,2:40,3:0})
        self.assertEqual(len(r["knowledge_ledger"]["findings"]),1)
        self.assertEqual(canonical(r),canonical(self.b.run(copy.deepcopy(b))))

    def test_cross_round_repeat_and_new_exception(self):
        r1 = self.b.run(self.b.bundle([(1,claim("initial"))]))
        before = canonical(r1)
        b = self.b.bundle([(2,claim("repeat","File a report every month.")),
                           (3,claim("exception",EXCEPTION,[span(2,EXCEPTION)]))],
                          previous=r1["knowledge_ledger"])
        r2 = self.b.run(b)
        self.assertEqual(scores(r2),{1:0,2:0,3:15})
        self.assertEqual({v["outcome"] for v in r2["verifications"]},{"duplicate","accepted"})
        self.assertEqual(len(r2["knowledge_ledger"]["findings"]),2)
        self.assertEqual(before,canonical(r1))

    def test_false_citation_and_gap_zero_round(self):
        b = self.b.bundle([(1,claim("fabrication",evidence=[span(1,"Never published.")])),
                           (2,claim("weak",evidence=[span(1,"A reporter repeats the monthly rule.","secondary")]))])
        r = self.b.run(b)
        self.assertEqual(scores(r),{1:0,2:0,3:0})
        self.assertEqual(r["contribution_ledger"]["unearned_units"],100)
        self.assertFalse(r["knowledge_ledger"]["findings"])
        by_id = {v["contribution_id"]:v for v in r["verifications"]}
        self.assertEqual(by_id["fabrication"]["source_status"],"false_citation")
        self.assertEqual(by_id["weak"]["outcome"],"pending_evidence")
        self.assertEqual(len(r["map_packet"]["unresolved_gaps"]),1)

    def test_bad_item_does_not_zero_a_valid_sibling(self):
        b = self.b.bundle([(1,claim("valid")), (1,claim("invalid",evidence=[span(1,"Invented.")]))])
        self.assertEqual(scores(self.b.run(b))[1],80)

    def test_signed_malformed_contribution_is_item_local(self):
        b = self.b.bundle([(1,claim("good")), (1,dict(claim("bad"), value_kind="discovery"))])
        result = self.b.run(b)
        self.assertEqual(scores(result)[1],80)
        self.assertIn("invalid_schema",[a["reason"] for a in result["audit"]])

    def test_replay_gate_survives_settlement(self):
        b = self.b.bundle([(1,claim("first"))])
        b["events"].append(copy.deepcopy(b["events"][-1]))
        self.b.close(b)
        result = self.b.run(b)
        self.assertEqual(scores(result)[1],0)
        self.assertEqual(result["contribution_ledger"]["unearned_units"],100)

    def test_attested_input_boundaries(self):
        for field in ("clock","roster","rubric","sources","baseline","signature"):
            with self.subTest(field=field):
                b = self.b.bundle([(1,claim("first"))])
                if field=="clock":
                    b["events"][0]["received_at"]=b["closed_at"]
                elif field=="roster":
                    b["roster"][0]["uid"]=500
                elif field=="rubric":
                    b["rubric"]["rules"]=[]
                elif field=="sources":
                    b["sources"]["rule"]+="!"
                elif field=="baseline":
                    b["baseline"]["genesis"]=False
                else:
                    b["freeze_signature"]="00"*64
                with self.assertRaises(ValueError):
                    self.b.run(b)

    def test_signed_receipts_cannot_supply_an_invalid_miner_signature(self):
        bundle = self.b.bundle([(1,claim("signed"))])
        bundle["events"][0]["signature"] = "00"*64
        self.b.close(bundle)
        result = self.b.run(bundle)
        self.assertIn("invalid_signature", [item["reason"] for item in result["audit"]])
        self.assertEqual(scores(result)[1], 0)

    def test_submicrosecond_close_cannot_precede_reveal_deadline(self):
        bundle = self.b.bundle([])
        bundle["manifest"]["reveal_deadline"] = "2026-12-07T14:00:00.000000001Z"
        bundle["freeze_signature"] = sign(self.b.owner,freeze_receipt(bundle))
        self.b.close(bundle)
        with self.assertRaisesRegex(ValueError, "closed before"):
            self.b.run(bundle)
