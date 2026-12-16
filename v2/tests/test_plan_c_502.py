"""End-to-end public storage simulation with bundled historical Finney runtime metadata."""
from pathlib import Path
from time import time
import unittest
from unittest.mock import patch

from async_substrate_interface.utils.storage import StorageKey

from luo_v2_bt import plan_c as pc, plan_c_chain as chain, roster

ARCHIVE = Path(__file__).resolve().parents[1] / "examples" / "metadata" / "runtime-502.scale"
HEAD = "0x"+"55"*32


class PublicStorage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = ARCHIVE.read_bytes()
        cls.reader = chain.codec(cls.blob)
        cls.ledger = pc.source(pc.EXAMPLE_ROUND, pc.EXAMPLE_COORDINATOR)

    def setUp(self):
        self.profile, s = pc.example(900)
        self.height = s["height"]
        self.data = {}
        for name in ("SubnetState SubnetEmissionEnabled SubtokenEnabled FirstEmissionBlockNumber "
                     "ValidatorPermit SubnetworkN MinAllowedWeights MaxWeightsLimit WeightsVersionKey "
                     "WeightsSetRateLimit LastUpdate CommitRevealWeightsEnabled RevealPeriodEpochs "
                     "MechanismCountCurrent Tempo LastEpochBlock PendingEpochAt SubnetEpochIndex "
                     "BlocksSinceLastStep ActivityCutoffFactorMilli Burn MaxRegistrationsPerBlock "
                     "RegistrationsThisBlock TargetRegistrationsPerInterval RegistrationsThisInterval "
                     "NetworkRegistrationAllowed CollateralLockShare").split():
            self.store(name, [900], s[name])
        self.store("CommitRevealWeightsVersion", [], 4)
        self.store("NetworksAdded", [900], True)
        self.store("NetworkRegisteredAt", [900], s["registered_at"])
        self.store("SubnetOwner", [900], s["owner"])
        self.store("SubnetOwnerHotkey", [900], s["validator"])
        self.store("Now", [], int(time()*1000), "Timestamp")
        self.store("OwnedHotkeys", [roster._hotkey(s["owner"])], s["owned"])
        for row in s["rows"]:
            key = roster._hotkey(row["hotkey"])
            self.store("Uids", [900, key], row["uid"])
            self.store("Keys", [900, row["uid"]], row["hotkey"])
            self.store("Owner", [key], row["coldkey"])

    def store(self, name, args, value, pallet="SubtensorModule"):
        reader = self.reader
        key = StorageKey.create_from_storage_function(
            pallet, name, args, runtime_config=reader.cfg, metadata=reader.meta).to_hex()
        item = reader.meta.get_metadata_pallet(pallet).get_storage_function(name)
        obj = reader.cfg.create_scale_object(item.get_value_type_string())
        self.data[key] = None if value is None else obj.encode(value).to_hex()

    def public_rpc(self, calls):
        result = []
        for name, args in calls:
            if name == "state_getStorage":
                self.assertEqual(args[1:], [HEAD])
                result.append(self.data[args[0]])
            else:
                result.append({("chain_getBlockHash",0): roster.GENESIS,
                               ("chain_getFinalizedHead",): HEAD,
                               ("chain_getHeader",HEAD): {"number":hex(self.height)},
                               ("state_getRuntimeVersion",HEAD): {"specVersion":502,"transactionVersion":3},
                               ("state_getMetadata",HEAD): "0x"+self.blob.hex()}[(name,*args)])
        return result

    def inspect(self):
        with patch.object(roster, "_rpc", side_effect=self.public_rpc):
            state, reader = chain.observe(900,self.profile)
            return pc.report(self.profile,state,self.ledger,reader,simulated=False)

    def test_single_hash_public_projection_and_unsigned_call_round_trip(self):
        report = self.inspect()
        self.assertEqual(report["projection"]["uids"],[1,2,4])
        self.assertEqual(report["block_hash"],HEAD)
        self.assertFalse(report["submitted"])
        self.assertFalse(report["signing_allowed"])
        self.assertNotIn("unsigned_examples",report)
        self.assertNotIn("commit",report["encrypted_call"])
        self.assertEqual(report["encrypted_call"]["method"],"commit_timelocked_mechanism_weights")

    def test_missing_explicit_pool_flag_is_not_the_runtime_default_true(self):
        self.store("SubnetEmissionEnabled",[900],None)
        with self.assertRaisesRegex(ValueError,"pool"):
            self.inspect()

    def test_wrong_reverse_index_stops(self):
        self.store("Uids",[900,roster._hotkey(self.profile["miners"][0]["hotkey"])],2)
        with self.assertRaisesRegex(ValueError,"UID"):
            self.inspect()

    def test_stale_timestamp_stops(self):
        self.store("Now",[],int(time()*1000)-300000,"Timestamp")
        with self.assertRaisesRegex(ValueError,"stale"):
            self.inspect()

    def test_missing_miner_and_waiting_permit_stop_before_encryption(self):
        with patch.object(chain,"encrypt",side_effect=AssertionError("not ready")):
            self.store("ValidatorPermit",[900],[False]*5)
            self.assertEqual(self.inspect()["stage"],"waiting_for_permit")
            self.store("SubnetState",[900],"Registered")
            self.store("FirstEmissionBlockNumber",[900],None)
            self.store("SubtokenEnabled",[900],False)
            self.assertEqual(self.inspect()["stage"],"not_started")
            self.store("Uids",[900,roster._hotkey(self.profile["miners"][0]["hotkey"])],None)
            self.assertEqual(self.inspect()["missing"],[1])
