"""Offline protocol regression tests using synthetic per-miner Ed25519 keys."""

import copy
import hashlib
import unittest

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from luo_v2_core.protocol import canonical, commitment, digest, new_salt, replay_protocol


class CanonicalTests(unittest.TestCase):
    def test_rfc_number_and_escape_vector(self):
        values = [333333333.33333329, 1e30, 4.50, 2e-3, 1e-27, -0.0, 1e-6, 1e-7, 1e20, 1e21, 5e-324]
        self.assertEqual(canonical(values), b"[333333333.3333333,1e+30,4.5,0.002,1e-27,0,0.000001,1e-7,100000000000000000000,1e+21,5e-324]")
        self.assertEqual(canonical("\b\t\n\f\r\0\"\\/"), b'"\\b\\t\\n\\f\\r\\u0000\\"\\\\/"')

    def test_object_order_uses_utf16_and_array_order_is_preserved(self):
        self.assertEqual(canonical({"\ue000": [2, 1], "\U00010000": 0}),
                         '{"\U00010000":0,"\ue000":[2,1]}'.encode())

    def test_invalid_ijson_values(self):
        for value in [float("nan"), float("inf"), -(2**53), "\udfff", {"\ud800": 5}, {1: 2}]:
            with self.subTest(value=repr(value)), self.assertRaises(ValueError):
                canonical(value)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.manifest = dict(task_id="demo", round_id="r1", baseline_hash="a"*64,
                             commit_deadline="2026-12-09T10:00:00Z",
                             reveal_deadline="2026-12-09T11:00:00Z")
        self.keys = {uid: ECC.generate(curve="Ed25519") for uid in [11, 22]}
        self.roster = {uid: key.public_key().export_key(format="raw").hex()
                       for uid, key in self.keys.items()}
        self.payload = dict(task_id="demo", round_id="r1", contribution_id="c1",
                            proposition="An independently sourced exception.")
        self.salt = "11"*32

    def event(self, phase, *, uid=11, at=None, changes=None):
        hotkey = self.roster[uid]
        msg = dict(task_id="demo", round_id="r1", baseline_hash="a"*64,
                   manifest_hash=digest(self.manifest), phase=phase, uid=uid,
                   miner_hotkey=hotkey, contribution_id="c1")
        if phase == "commit":
            msg["commitment"] = commitment(self.manifest, hotkey, self.salt, self.payload)
        else:
            msg.update(salt=self.salt, contribution=copy.deepcopy(self.payload))
        msg.update(changes or {})
        signature = eddsa.new(self.keys[uid], "rfc8032").sign(canonical(msg))
        return dict(message=msg, received_uid=uid, signature=signature.hex(),
                    received_at=at or self.manifest[phase+"_deadline"])

    @staticmethod
    def verify(hotkey, data, signature):
        key = eddsa.import_public_key(bytes.fromhex(hotkey))
        try:
            eddsa.new(key, "rfc8032").verify(data, bytes.fromhex(signature))
        except ValueError:
            return False
        return True

    def run_log(self, events, **options):
        return replay_protocol(self.manifest, self.roster, events, self.verify, **options)

    def test_ed25519_roundtrip_at_deadlines(self):
        events = [self.event("commit"), self.event("reveal")]
        first = self.run_log(events)
        self.assertEqual(first, self.run_log(events))
        accepted, gates, audit = first
        self.assertEqual(accepted, [(11, self.payload)])
        self.assertEqual(gates[11], [])
        self.assertEqual(audit[-1]["uid"], 11)
        self.assertEqual(audit[-1]["miner_hotkey"], self.roster[11])
        self.assertEqual(audit[0]["commitment"], audit[1]["commitment"])

    def test_envelope_hash_and_fresh_salt(self):
        envelope = dict(version="luo.commitment.v2", task_id="demo", round_id="r1",
                        baseline_hash="a"*64, miner_hotkey="hotkey", salt=self.salt,
                        contribution=self.payload)
        self.assertEqual(commitment(self.manifest, "hotkey", self.salt, self.payload),
                         hashlib.sha256(canonical(envelope)).hexdigest())
        self.assertNotEqual(new_salt(), new_salt())
        self.assertNotEqual(commitment(self.manifest, "hotkey", self.salt, self.payload),
                            commitment(self.manifest, "hotkey", new_salt(), self.payload))

    def test_reject_early_late_and_missing_commitment(self):
        for at, reason in [("2026-12-09T10:00:00Z", "early_reveal"),
                           ("2026-12-09T11:00:00.000000001Z", "late_reveal")]:
            with self.subTest(reason=reason):
                accepted, gates, audit = self.run_log([self.event("commit"), self.event("reveal", at=at)])
                self.assertEqual((accepted, gates[11], audit[-1]["reason"]), ([], [], reason))
        self.assertEqual(self.run_log([self.event("reveal")])[2][-1]["reason"], "no_commitment")
        late = self.event("commit", at="2026-12-09T10:00:01Z")
        self.assertEqual(self.run_log([late])[2][0]["reason"], "late_commit")

    def test_signed_tamper_and_double_reveal(self):
        events = [self.event("commit"), self.event("reveal", changes={"salt": "22"*32})]
        accepted, gates, audit = self.run_log(events)
        self.assertEqual((accepted, gates[11], audit[-1]["reason"]), ([], ["commitment_mismatch"], "commitment_mismatch"))
        reveal = self.event("reveal")
        accepted, gates, audit = self.run_log([events[0], reveal, reveal])
        self.assertEqual(len(accepted), 1)
        self.assertEqual(gates[11], ["replay"])

    def test_duplicate_commitment_and_conflict(self):
        first = self.event("commit")
        self.assertEqual(self.run_log([first, first])[1][11], ["replay"])
        other = self.event("commit", changes={"commitment": "f"*64})
        self.assertEqual(self.run_log([first, other])[1][11], ["conflicting_commit"])

    def test_identity_scope_and_tampered_signature_never_gate_victim(self):
        commit = self.event("commit")
        stolen = {**commit, "received_uid": 22}
        forged = self.event("commit")
        forged["signature"] = "00"*64
        wrong_scope = self.event("commit", changes={"round_id": "r0"})
        accepted, gates, audit = self.run_log([commit, stolen, forged, wrong_scope, self.event("reveal")])
        self.assertEqual(accepted, [(11, self.payload)])
        self.assertEqual(gates, {11: [], 22: []})
        self.assertEqual([row["reason"] for row in audit[1:4]], ["identity_mismatch", "invalid_signature", "wrong_round_context"])

    def test_equal_local_ids_across_miners(self):
        events = [self.event(phase, uid=uid) for phase in ("commit", "reveal") for uid in self.roster]
        accepted, gates, audit = self.run_log(events)
        self.assertEqual([uid for uid, _ in accepted], [11, 22])
        self.assertEqual(gates, {11: [], 22: []})

    def test_order_roster_and_resource_limits(self):
        with self.assertRaisesRegex(ValueError, "unordered_trusted_receipts"):
            self.run_log([self.event("reveal"), self.event("commit")])
        with self.assertRaisesRegex(ValueError, "ambiguous_roster"):
            replay_protocol(self.manifest, {11: "a", 22: "a"}, [], self.verify)
        first = self.event("commit")
        other = self.event("commit", changes={"contribution_id":"c2"})
        self.assertEqual(self.run_log([first, other], max_submissions=1)[2][-1]["reason"], "submission_limit")
        self.assertEqual(self.run_log([first], max_message_bytes=5)[2][0]["reason"], "message_too_large")
