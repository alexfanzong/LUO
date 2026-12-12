"""Local fixture conversion retains evidence and binds every replayed semantic reading."""
import copy
from pathlib import Path
import unittest

from Crypto.PublicKey import ECC

from offline import read_json, verify_ed25519
from luo_v2_bt.rehearsal import fixture_readings, local_ports, miner_inputs
from luo_v2_core.protocol import canonical, digest
from luo_v2_core.semantic import reading_message
from test_offline_round import Bench, claim, public, sign


class RehearsalFixtureTests(unittest.TestCase):
    def test_ports_and_os_assigned_default(self):
        self.assertEqual(local_ports([18091,18092,18093]), (18091,18092,18093))
        self.assertEqual(local_ports(None), (0,0,0))
        for ports in ((18091,18092,18091), (1024,18092,18093), (0,0,0), (65535,18092,18093), (18091,)):
            with self.subTest(ports=ports), self.assertRaises(ValueError):
                local_ports(ports)

    def test_all_openings_including_same_uid_multiple_items(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "offline" / "signed-round.json"
        fixture = read_json(path)
        self.assertEqual([len(v) for v in miner_inputs(fixture, all_items=True).values()], [1,2,2])
        self.assertEqual([len(v) for v in miner_inputs(fixture, all_items=False).values()], [1,1,1])
        fixture["events"][-1]["signature"] = "00"*64
        with self.assertRaisesRegex(ValueError, "complete valid"):
            miner_inputs(fixture, all_items=True)

    def test_rehearsal_receipt_binds_original_and_new_scope(self):
        bench = Bench()
        facts = {"subject":"report", "action":"publish", "modality":"required", "conditions":[]}
        entries = [(1,dict(claim("same-id"), claim_facts=facts)), (2,claim("same-id")), (3,claim("same-id"))]
        source = bench.bundle(entries)
        original_reader = ECC.generate(curve="Ed25519")
        new_reader = ECC.generate(curve="Ed25519")
        source["semantic_reviewer"] = {"public_key": public(original_reader), "policy_version": "bounded-reading-v1"}
        examples = miner_inputs(source, all_items=True)
        # Only the first UID has a source semantic decision for this test.
        c = examples[1]["same-id"]
        old = reading_message(source,1,c,"mapped",facts)
        source["semantic_receipts"] = [{"message":old,"signature":sign(original_reader,old)}]
        live = copy.deepcopy(source)
        live["semantic_reviewer"]["public_key"] = public(new_reader)
        live["manifest"]["round_id"] = "fresh"
        live["events"] = [{"received_uid":1,"message":{"uid":1, "phase":"reveal", "contribution_id":"same-id",
                           "contribution":dict(c, round_id="fresh")}}]
        receipts, refs = fixture_readings(source,live,examples,new_reader,sign)
        self.assertEqual(refs[0]["source_receipt_digest"], digest(source["semantic_receipts"][0]))
        self.assertEqual(refs[0]["rehearsal_receipt_digest"], digest(receipts[0]))
        self.assertEqual(receipts[0]["message"]["round_id"],"fresh")
        self.assertNotEqual(receipts[0]["signature"],source["semantic_receipts"][0]["signature"])
        self.assertTrue(verify_ed25519(public(new_reader),canonical(receipts[0]["message"]),receipts[0]["signature"]))
        altered = copy.deepcopy(live)
        altered["events"][0]["message"]["contribution"]["proposition"] = "A different claim."
        with self.assertRaisesRegex(ValueError,"differs from authenticated"):
            fixture_readings(source,altered,examples,new_reader,sign)
        altered = copy.deepcopy(live)
        altered["manifest"]["cutoff_time"] = "2000-01-01T00:00:00Z"
        with self.assertRaisesRegex(ValueError,"manifest context"):
            fixture_readings(source,altered,examples,new_reader,sign)
        source["semantic_receipts"][0]["message"]["verdict"] = "unresolved"
        source["semantic_receipts"][0]["message"]["facts"] = None
        with self.assertRaisesRegex(ValueError,"signature or original scope"):
            fixture_readings(source,live,examples,new_reader,sign)
