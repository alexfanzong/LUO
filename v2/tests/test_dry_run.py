import copy
from pathlib import Path
import unittest

from offline import read_json, verify_ed25519, validate
from luo_v2_bt.dry_run import business_result, project
from luo_v2_core.protocol import canonical
from luo_v2_core.round import run_round

PUBLIC_KEY = "306615ae499a0afae23a552d1fe7dc7d08c823cf0e59647b5e5f7978ecb60b55"


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = read_json(Path(__file__).resolve().parents[1]/"examples/offline/signed-round.json")
        cls.result = run_round(cls.bundle, PUBLIC_KEY, verify_ed25519, validate)

    def test_compare_binds_credit_to_miner(self):
        changed = copy.deepcopy(self.result)
        changed["contribution_ledger"]["miners"][0]["uid"] = 99
        with self.assertRaises(ValueError):
            business_result(changed)

    def test_preview_refuses_rotated_roster_or_permit_loss(self):
        rows = [{"uid":i, "public_hotkey":f"fixture-{i}", "belongs_to_subnet_owner":True,
                 "validator_permit":i==0} for i in (0,1,2,3)]
        snap = {"netuid":525, "owner_uids":[0], "roster_matches_reference":True,"roster":rows,
                "subnet":{"MaxWeightsLimit":65535,"MinAllowedWeights":1},"height":1,"finalized_hash":"fixture"}
        ledger = self.result["contribution_ledger"]
        preview = project(ledger, snap, self.bundle["roster"])
        self.assertEqual(preview["earned_only"]["uids"], [1,2,3])
        self.assertEqual(preview["earned_only"]["encoded_u16"], [65535,65535,24576])
        self.assertEqual(preview["owner_allocation_experiment_only"]["encoded_u16"],[8192,65535,65535,24576])
        self.assertIsNone(preview["submitted_weights"])
        self.assertEqual(set(preview["earned_only"]["ideal_percent"]), {"1", "2", "3"})
        self.assertEqual(set(preview["owner_allocation_experiment_only"]["ideal_percent"]), {"0", "1", "2", "3"})
        self.assertIsInstance(canonical(preview), bytes)
        for about in ("reference","permit","belongs"):
            with self.subTest(about=about):
                broken=copy.deepcopy(snap)
                if about=="reference":
                    broken["roster_matches_reference"]=False
                elif about=="permit":
                    broken["roster"][0]["validator_permit"]=False
                else:
                    broken["roster"][1]["belongs_to_subnet_owner"]=False
                with self.assertRaises(ValueError):
                    project(ledger,broken,self.bundle["roster"])

    def test_cross_round_comparison_pins_historical_verifications(self):
        from luo_v2_core.protocol import digest
        from test_offline_round import Bench, claim
        bench = Bench()
        first = bench.run(bench.bundle([(1, claim("us"))]))["knowledge_ledger"]
        second = bench.run(bench.bundle([(2, claim("again"))], first))
        stable = business_result(second, first)
        self.assertEqual(stable["findings"][0]["prior_verification_ids"],
                         first["findings"][0]["verification_ids"])
        self.assertEqual(stable["findings"][0]["contributions"], [])
        changed = copy.deepcopy(first)
        changed["findings"][0]["proposition"] = "changed"
        with self.assertRaisesRegex(ValueError, "Wrong prior"):
            business_result(second, changed)
        ledger = second["knowledge_ledger"]
        ledger["findings"][0]["verification_ids"] = ["unknown"]
        second["map_packet"]["ledger_hash"] = digest(ledger)
        with self.assertRaisesRegex(ValueError, "unbound or missing"):
            business_result(second, first)
