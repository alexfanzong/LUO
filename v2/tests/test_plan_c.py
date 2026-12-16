"""Plan C uses public identities, an authenticated local round and unsigned calls."""
import copy
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch

from luo_v2_bt import plan_c as pc
from luo_v2_bt import plan_c_chain as chain
from luo_v2_bt import roster


class PlanC(unittest.TestCase):
    def setUp(self):
        self.profile, self.state = pc.example(900)
        self.ledger = {"miners": [{"uid": i, "contribution_units": n}
                                  for i, n in enumerate([40, 40, 15], 1)],
                       "unearned_units": 5, "total_units": 100}

    def check(self, **changes):
        return pc.preview(self.profile, dict(self.state, **changes), self.ledger)

    def test_real_uids_are_not_benchmark_slots(self):
        result = self.check()
        self.assertEqual(result["uids"], [1, 2, 4])
        self.assertEqual(result["weights"], [65535, 24576, 65535])
        self.assertEqual(result["unearned_units"], 5)
        self.assertNotIn(0, result["uids"])
        for field in ("submitted_weights", "consensus", "incentive", "miner_payment"):
            self.assertIsNone(result[field])

    def test_round_two_zero_score_stays_out(self):
        for row, score in zip(self.ledger["miners"], [0, 15, 5]):
            row["contribution_units"] = score
        self.ledger["unearned_units"] = 80
        self.assertEqual(self.check()["uids"], [1, 2])
        self.assertEqual(self.check()["weights"], [65535, 21845])
        with self.assertRaises(ValueError):
            self.check(MinAllowedWeights=3)

    def test_unearned_and_invalid_ledgers(self):
        for score in (True, -1, 41, 0.5):
            self.ledger["miners"][0]["contribution_units"] = score
            with self.assertRaises(ValueError):
                self.check()
        self.ledger["miners"][0].update(uid=2, contribution_units=40)
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_network_old_subnet_or_wrong_profile_never_queries(self):
        with patch.object(roster, "_rpc") as rpc:
            for bad in (0, 525, True, -1, 65536, 901):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    chain.observe(bad, self.profile)
            rpc.assert_not_called()
        with patch.object(roster, "_rpc", return_value=["wrong", "0x"+"00"*32]):
            with self.assertRaisesRegex(ValueError, "network"):
                chain.observe(900, self.profile)
        with self.assertRaises(ValueError):
            chain.read_profile(Path(__file__), "0"*64)

    def test_block_lifecycle_and_legacy_plaintext_are_blocked(self):
        for name, bad in (("netuid",525), ("genesis","wrong"), ("spec",503), ("tx",4),
                          ("registered_at",1), ("SubnetState","Registered"),
                          ("SubnetEmissionEnabled",None), ("SubnetEmissionEnabled",False),
                          ("FirstEmissionBlockNumber",None), ("SubtokenEnabled",False),
                          ("CommitRevealWeightsEnabled",False), ("CommitRevealWeightsVersion",3),
                          ("RevealPeriodEpochs",0), ("MaxWeightsLimit",25000),
                          ("MechanismCountCurrent",2), ("WeightsVersionKey",1),
                          ("ValidatorPermit",[False]*5), ("ValidatorPermit",[True]),
                          ("LastUpdate",[self.state["height"]]*5), ("Tempo",0),
                          ("PendingEpochAt",1), ("LastEpochBlock",self.state["height"]+1)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.check(**{name:bad})

    def test_identity_replacement_duplicate_or_owner_mismatch_stops(self):
        other = "0x"+"ff"*32
        for field, bad in (("owner",other),("validator",other),("owned",[])):
            with self.assertRaises(ValueError):
                self.check(**{field:bad})
        for field,bad in (("uid",0),("uid",1),("reverse",2),("coldkey",other),("hotkey",other)):
            rows = copy.deepcopy(self.state["rows"])
            rows[1][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check(rows=rows)

    def test_owner_associated_or_inconsistent_miner_is_never_payment_evidence(self):
        first = self.profile["miners"][0]
        with self.assertRaises(ValueError):
            self.check(owned=self.state["owned"]+[first["hotkey"]])
        first["coldkey"] = self.profile["owner"]
        rows = copy.deepcopy(self.state["rows"])
        rows[1]["coldkey"] = first["coldkey"]
        with self.assertRaisesRegex(ValueError, "owner"):
            self.check(rows=rows, owned=self.state["owned"]+[first["hotkey"]])

    def test_burn_wait_and_block_or_interval_cap(self):
        s = dict(self.state, NetworkRegistrationAllowed=True, Burn=500000,
                 MaxRegistrationsPerBlock=1, RegistrationsThisBlock=0,
                 TargetRegistrationsPerInterval=2, RegistrationsThisInterval=0,
                 CollateralLockShare=0)
        self.assertEqual(pc.registration_check(s, 10000000), "quote_within_limit")
        for key, value in (("Burn",10000001),("RegistrationsThisBlock",1),
                           ("RegistrationsThisInterval",6),("NetworkRegistrationAllowed",False),
                           ("CollateralLockShare",1)):
            self.assertNotEqual(pc.registration_check(dict(s,**{key:value}),10000000),
                                "quote_within_limit")

    def test_signed_fixture_is_replayed_and_rejects_wrong_coordinator(self):
        path = Path(__file__).resolve().parents[1]/"examples/offline/signed-round.json"
        with self.assertRaises(ValueError):
            pc.source(path, "0"*64)
        self.assertEqual(pc.source(path, pc.EXAMPLE_COORDINATOR)["total_units"], 100)

    def test_sdk_encryption_and_metadata(self):
        with self.assertRaises(ValueError):
            chain.codec(b"tampered")
        with patch.object(roster, "_rpc", side_effect=AssertionError("unexpected network")):
            result = chain.encrypt(self.state, self.check())
        self.assertGreater(result["reveal_round"],0)
        self.assertGreater(len(result["commit"]),32)
        self.assertEqual(result["netuid"],900)
        self.assertEqual(result["commit_reveal_version"],4)
        self.assertEqual(result["mecid"],0)

    def test_sdk_uses_exact_remapped_vector_and_validator_public_key(self):
        with patch.object(chain, "get_encrypted_commit_v2",return_value=(bytes(120), 555)) as enc:
            chain.encrypt(self.state, self.check())
        args = enc.call_args.kwargs
        self.assertEqual(args["uids"],[1,2,4])
        self.assertEqual(args["weights"],[65535,24576,65535])
        self.assertEqual(args["hotkey"],bytes.fromhex(self.profile["validator"][2:]))
        self.assertEqual(args["current_block"],self.state["height"])
        self.assertEqual(args["subnet_reveal_period_epochs"],1)

    def test_drifted_metadata_or_rpc_failure_never_becomes_a_default_flag(self):
        h = "0x"+"10"*32
        with patch.object(roster, "_rpc", side_effect=[
                [roster.GENESIS,h], [{"number":hex(self.state["height"])},
                {"specVersion":502,"transactionVersion":3}],["0x00"]]):
            with self.assertRaisesRegex(ValueError, "metadata"):
                chain.observe(900,self.profile)
