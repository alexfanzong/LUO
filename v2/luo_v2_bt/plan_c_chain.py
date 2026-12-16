"""Read public testnet state and round-trip unsigned SCALE calls for Plan C."""
from hashlib import sha256
import json
import re
from types import SimpleNamespace
import time

from async_substrate_interface.sync_substrate import SubstrateInterface
from bittensor_drand import get_encrypted_commit_v2
from scalecodec.base import ScaleBytes

from offline import unique_keys
from . import roster

GENESIS = roster.GENESIS
METADATA_SHA = "9fb6ba0db49949c4751ad6e3539d1fe328184143f178f5754c2b41d0e490ac66"
MIN_HEIGHT = 8649576


def require(ok, message):
    if not ok:
        raise ValueError(message)


def uint(x, maximum=2**64-1):
    return type(x) is int and 0 <= x <= maximum


def check_id(netuid):
    require(uint(netuid, 65535) and netuid not in (0, 525), "Plan C excludes Root and legacy 525")


def check_profile(netuid, p):
    check_id(netuid)
    require(set(p) == {"netuid","registered_at","validator","owner","miners"} and
            uint(p["netuid"]) and p["netuid"] == netuid and uint(p["registered_at"])
            and p["registered_at"] > MIN_HEIGHT, "wrong or historical subnet profile")
    require(type(p["miners"]) is list and len(p["miners"]) == 3, "three miner bindings required")
    hot, cold = [p["validator"]], [p["owner"]]
    for i, m in enumerate(p["miners"], 1):
        require(set(m) == {"slot","hotkey","coldkey"} and uint(m["slot"]) and m["slot"] == i,
                "wrong slot")
        hot.append(m["hotkey"])
        cold.append(m["coldkey"])
    require(all(isinstance(x,str) and re.fullmatch("0x[0-9a-f]{64}",x)
                and int(x,16) != 0 for x in hot+cold), "expect raw public AccountId32")
    require(len(set(hot)) == 4 and not set(hot).intersection(cold), "ambiguous public identity")
    require(p["owner"] not in cold[1:], "owner miner is ineligible for payment rehearsal")


def read_profile(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, "public profile fingerprint mismatch")
    return json.loads(raw, object_pairs_hook=unique_keys)


def codec(blob, head="offline"):
    require(sha256(blob).hexdigest() == METADATA_SHA, "runtime 502 metadata mismatch")
    return roster._PinnedStorage(head, blob)


def observe(netuid, profile):
    """One finalized hash. Only known public hotkeys, no round contents on the wire."""
    check_profile(netuid, profile)
    genesis, head = roster._rpc([("chain_getBlockHash", [0]), ("chain_getFinalizedHead", [])])
    require(genesis == GENESIS and re.fullmatch("0x[0-9a-f]{64}", head), "wrong network or head")
    header, version = roster._rpc([("chain_getHeader",[head]), ("state_getRuntimeVersion",[head])])
    require((version["specVersion"],version["transactionVersion"]) == (502,3), "runtime drift")
    wire, = roster._rpc([("state_getMetadata",[head])])
    reader = codec(bytes.fromhex(wire[2:]), head)
    sub = roster._sub
    names = """NetworksAdded NetworkRegisteredAt SubnetOwner SubnetOwnerHotkey SubnetState
        SubnetEmissionEnabled SubtokenEnabled FirstEmissionBlockNumber ValidatorPermit SubnetworkN
        MinAllowedWeights MaxWeightsLimit WeightsVersionKey WeightsSetRateLimit LastUpdate
        CommitRevealWeightsEnabled RevealPeriodEpochs MechanismCountCurrent Tempo
        LastEpochBlock PendingEpochAt SubnetEpochIndex BlocksSinceLastStep ActivityCutoffFactorMilli
        Burn MaxRegistrationsPerBlock RegistrationsThisBlock TargetRegistrationsPerInterval
        RegistrationsThisInterval NetworkRegistrationAllowed CollateralLockShare""".split()
    s = reader.fetch([sub(name,name,netuid) for name in names] +
                     [sub("CommitRevealWeightsVersion","CommitRevealWeightsVersion"),
                      ("stamp","Timestamp","Now",[])])
    s.update(netuid=netuid, height=int(header["number"],16), hash=head, spec=502, tx=3,
             genesis=genesis, registered_at=s.pop("NetworkRegisteredAt"),
             owner=s.pop("SubnetOwner"), validator=s.pop("SubnetOwnerHotkey"))
    require(s["NetworksAdded"] is True and s["owner"] == profile["owner"] and
            s["registered_at"] == profile["registered_at"] and s["validator"] == profile["validator"]
            and s["height"] >= s["registered_at"], "wrong subnet owner, instance or validator")
    require(reader.evidence["SubnetEmissionEnabled"]["raw"] == "0x01", "pool flag is not explicit true")
    require(uint(s["SubnetworkN"],256) and len(s["ValidatorPermit"]) == s["SubnetworkN"] > 0,
            "invalid validator roster")
    keys = [s["validator"]] + [m["hotkey"] for m in profile["miners"]]
    public = [roster._hotkey(k) for k in keys]
    ids = reader.fetch([sub("owned","OwnedHotkeys",roster._hotkey(s["owner"]))] +
                       [sub(f"uid{i}","Uids",netuid,key) for i,key in enumerate(public)])
    rows = []
    for i,key in enumerate(public):
        uid = ids[f"uid{i}"]
        if uid is None:
            require(i != 0, "missing validator")
            rows.append(None)
            continue
        require(uint(uid,s["SubnetworkN"]-1), "invalid UID")
        info = reader.fetch([sub(f"key{i}","Keys",netuid,uid),sub(f"owner{i}","Owner",key)])
        require(info[f"key{i}"] == keys[i], "forward/reverse UID disagreement")
        rows.append(dict(uid=uid, reverse=ids[f"uid{i}"], hotkey=info[f"key{i}"],
                         coldkey=info[f"owner{i}"]))
    require(0 <= time.time()-s["stamp"]/1000 < 150, "stale finalized block")
    s.update(owned=ids["owned"], rows=rows)
    return s, reader


def encrypt(state, projection):
    check_id(state["netuid"])
    require(state["netuid"] == projection["netuid"] and state["CommitRevealWeightsEnabled"] is True
            and state["CommitRevealWeightsVersion"] == 4, "unexpected timelock target")
    commit, reveal = get_encrypted_commit_v2(
        uids=projection["uids"], weights=projection["weights"], version_key=state["WeightsVersionKey"],
        last_epoch_block=state["LastEpochBlock"], pending_epoch_at=state["PendingEpochAt"],
        subnet_epoch_index=state["SubnetEpochIndex"], tempo=state["Tempo"],
        blocks_since_last_step=state["BlocksSinceLastStep"], current_block=state["height"],
        subnet_reveal_period_epochs=state["RevealPeriodEpochs"], block_time=12,
        hotkey=bytes.fromhex(state["validator"][2:]))
    require(isinstance(commit,bytes) and 32 < len(commit) <= 5000 and uint(reveal) and reveal,
            "invalid encryption output")
    return dict(netuid=state["netuid"], mecid=0, commit=commit, reveal_round=reveal,
                commit_reveal_version=4)


class _Encoder:
    compose_call = SubstrateInterface.compose_call

    def __init__(self, reader):
        self.runtime_config = reader.cfg
        self.runtime = SimpleNamespace(metadata=reader.meta)

    def init_runtime(self, **kwargs):
        return self.runtime


def check_call(reader, name, params):
    """No signer, nonce, signed payload or network. Return only an unsigned call fingerprint."""
    prefixes = {"register_network_with_identity":"074f", "register_limit":"0786",
                "start_call":"075c", "commit_timelocked_mechanism_weights":"0776"}
    require(name in prefixes, "unexpected operation")
    if name != "register_network_with_identity":
        check_id(params["netuid"])
    call = _Encoder(reader).compose_call("SubtensorModule", name, params)
    raw = bytes(call.data.data)
    require(raw[:2].hex() == prefixes[name], "unexpected call index")
    body = reader.cfg.create_scale_object("Call", data=ScaleBytes(raw), metadata=reader.meta).decode()
    args = {item["name"]:item["value"] for item in body["call_args"]}
    if "commit" in args and isinstance(args["commit"],str):
        value = args["commit"]
        args["commit"] = bytes.fromhex(value[2:]) if value.startswith("0x") else value.encode()
    require(body["call_module"] == "SubtensorModule" and body["call_function"] == name
            and args == params, "unsigned SCALE round trip mismatch")
    return {"method":name, "bytes":len(raw), "sha256":sha256(raw).hexdigest()}


def setup_checks(reader, p, limit):
    """Synthetic interfaces only. No real registration quote or on-chain result is implied."""
    check_profile(p["netuid"], p)
    identity = dict(subnet_name="LUO", github_repo="", subnet_contact="", subnet_url="",
                    discord="", description="", logo_url="", additional="")
    return [check_call(reader, "register_network_with_identity",
                       dict(hotkey=p["validator"], identity=identity)),
            *[check_call(reader, "register_limit",
                         dict(netuid=p["netuid"], hotkey=m["hotkey"], limit_price=limit))
              for m in p["miners"]],
            check_call(reader, "start_call", {"netuid":p["netuid"]})]
