"""Finalized public state used by the NetUID 525 rehearsal."""
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
from pathlib import Path
import subprocess

from async_substrate_interface.utils.storage import StorageKey
from scalecodec.base import RuntimeConfigurationObject, ScaleBytes
from scalecodec.type_registry import load_type_registry_preset
from scalecodec.utils.ss58 import ss58_encode

from offline import unique_keys


ENDPOINT = "https://test.finney.opentensor.ai"
GENESIS = "0x8f9cf856bf558a14440e75569c9e58594757048d7b3a84b5d25f6bd978263105"
# Audited metadata at 8622666 and the public Owner/UID bindings at 8622836.
METADATA_499 = "53a8711bef00dc0def175e936b1d75b6f6c17d33dfa15b454d24a0ac75598b22"
ROSTER_0_TO_3 = "988573e3103942137f4a89e1ffafee0a4cc94d498a220dea3c635ebace0445ed"
READ_METHODS = frozenset({
    "chain_getFinalizedHead", "chain_getHeader", "chain_getBlockHash",
    "state_getRuntimeVersion", "state_getMetadata", "state_getStorage",
})


def _rpc(calls):
    if not calls or any(method not in READ_METHODS for method, _ in calls):
        raise ValueError("Only the read-only metagraph RPCs are supported")
    req = [{"jsonrpc": "2.0", "id": i, "method": method, "params": params}
           for i, (method, params) in enumerate(calls, 1)]
    body = json.dumps(req[0] if len(req) == 1 else req).encode()
    response = subprocess.run(
        ["curl", "--disable", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--http1.1", "--compressed", "--connect-timeout", "8", "--max-time", "35",
         "--retry", "1", "--header", "Content-Type: application/json", "--data-binary",
         "@-", ENDPOINT], input=body, capture_output=True, timeout=80, check=True,
    )
    payload = json.loads(response.stdout, object_pairs_hook=unique_keys)
    replies = payload if isinstance(payload, list) else [payload]
    indexed = {reply["id"]: reply for reply in replies}
    if len(replies) != len(req) or set(indexed) != set(range(1, len(req) + 1)):
        raise ValueError("Unexpected or repeated RPC response IDs")
    return [indexed[i]["result"] for i in range(1, len(req) + 1)]


def _metadata(head, spec, cache):
    if cache is not None and spec == 499:
        blob = Path(cache).read_bytes()
        if hashlib.sha256(blob).hexdigest() != METADATA_499:
            raise ValueError("Testnet runtime 499 metadata cache integrity check failed")
        return blob, "verified cache for testnet runtime 499"
    raw, = _rpc([("state_getMetadata", [head])])
    return bytes.fromhex(raw.removeprefix("0x")), "state_getMetadata at finalized block"


class _PinnedStorage:
    def __init__(self, head, blob):
        self.head = head
        self.evidence = {}
        self.cfg = RuntimeConfigurationObject()
        self.cfg.update_type_registry(load_type_registry_preset("core"))
        self.meta = self.cfg.create_scale_object("MetadataVersioned", data=ScaleBytes(blob))
        self.meta.decode()
        self.cfg.add_portable_registry(self.meta)

    def fetch(self, fields):
        entries = []
        for label, pallet, field, args in fields:
            entry = self.meta.get_metadata_pallet(pallet).get_storage_function(field)
            if entry is None:
                raise ValueError(f"Runtime does not expose {pallet}.{field}")
            key = StorageKey.create_from_storage_function(
                pallet, field, args, runtime_config=self.cfg, metadata=self.meta,
            ).to_hex()
            entries.append((label, key, entry))
        values = {}
        for start in range(0, len(entries), 20):
            chunk = entries[start:start + 20]
            raws = _rpc([("state_getStorage", [key, self.head]) for _, key, _ in chunk])
            for (label, key, entry), raw in zip(chunk, raws, strict=True):
                data = raw
                if data is None and entry.value["modifier"] == "Default":
                    data = "0x" + bytes(entry.value_object["default"].value_object).hex()
                dtype = entry.get_value_type_string()
                self.evidence[label] = {"storage_key": key, "raw": raw, "value_type": dtype,
                                        "metadata_default": data if raw is None else None}
                values[label] = (None if data is None else
                                 self.cfg.create_scale_object(dtype, data=ScaleBytes(data)).decode())
        return values


def _sub(label, field, *keys):
    return label, "SubtensorModule", field, list(keys)


def _hotkey(data):
    if not isinstance(data, str) or not data.startswith("0x") or len(bytes.fromhex(data[2:])) != 32:
        raise ValueError("Invalid chain AccountId")
    return ss58_encode(data[2:], 42)


def _endpoint(axon):
    if axon is None:
        return None
    addr_cls = {4: ipaddress.IPv4Address, 6: ipaddress.IPv6Address}[axon["ip_type"]]
    return {"ip": str(addr_cls(axon["ip"])), "port": axon["port"], "record_block": axon["block"],
            "protocol": axon["protocol"]}


def fetch_roster_525(metadata_cache=None):
    """Read a single latest finalized state. Optional audited SCALE metadata speeds large RPC reads."""
    genesis, head = _rpc([("chain_getBlockHash", [0]), ("chain_getFinalizedHead", [])])
    if genesis != GENESIS:
        raise ValueError("Unexpected genesis hash for the testnet endpoint")
    header, runtime = _rpc([("chain_getHeader", [head]), ("state_getRuntimeVersion", [head])])
    blob, metadata_source = _metadata(head, runtime["specVersion"], metadata_cache)
    reader = _PinnedStorage(head, blob)
    names = ("NetworksAdded", "SubnetworkN", "ValidatorPermit", "LastUpdate", "MinAllowedWeights",
             "MaxWeightsLimit", "WeightsSetRateLimit", "WeightsVersionKey", "CommitRevealWeightsEnabled",
             "SubnetOwner", "SubnetOwnerHotkey", "Tempo")
    stats = reader.fetch([("Timestamp.Now", "Timestamp", "Now", [])] +
                         [_sub(name, name, 525) for name in names])
    count = stats["SubnetworkN"]
    permits = stats.pop("ValidatorPermit")
    updates = stats.pop("LastUpdate")
    if (stats["NetworksAdded"] is not True or type(count) is not int or not 0 < count <= 65536
            or len(permits) != count or len(updates) != count):
        raise ValueError("Missing subnet or inconsistent UID vectors")
    block_time = datetime.fromtimestamp(stats.pop("Timestamp.Now") / 1000, timezone.utc)
    owner = _hotkey(stats.pop("SubnetOwner"))
    owner_hotkey = _hotkey(stats.pop("SubnetOwnerHotkey"))
    keys = reader.fetch([_sub(f"key-{i}", "Keys", 525, i) for i in range(count)])
    hotkeys = [_hotkey(keys[f"key-{i}"]) for i in range(count)]
    if len(set(hotkeys)) != count:
        raise ValueError("Duplicate hotkey in UID roster")
    fields = []
    for i, key in enumerate(hotkeys):
        fields.extend([_sub(f"uid-{i}", "Uids", 525, key),
                       _sub(f"owner-{i}", "Owner", key), _sub(f"axon-{i}", "Axons", 525, key)])
    details = reader.fetch(fields)
    roster = []
    for i, key in enumerate(hotkeys):
        if details[f"uid-{i}"] != i or reader.evidence[f"key-{i}"]["raw"] is None:
            raise ValueError("UID to hotkey and reverse index disagree")
        roster.append({"uid": i, "public_hotkey": key, "validator_permit": permits[i],
                       "owner_hotkey": key == owner_hotkey, "last_update_block": updates[i],
                       "belongs_to_subnet_owner": _hotkey(details[f"owner-{i}"]) == owner,
                       "endpoint_record": _endpoint(details[f"axon-{i}"])})
    identity = [owner, owner_hotkey, list(enumerate(hotkeys[:4]))]
    binding = json.dumps(identity, separators=(",", ":")).encode()
    matches_reference = (hashlib.sha256(binding).hexdigest() == ROSTER_0_TO_3
                         and roster[0]["validator_permit"]
                         and all(r["belongs_to_subnet_owner"] for r in roster[:4]))
    return {"netuid": 525, "endpoint": ENDPOINT, "genesis": genesis, "finalized_hash": head,
            "height": int(header["number"], 16), "header": header, "block_utc": block_time.isoformat(),
            "spec_version": runtime["specVersion"], "metadata_sha256": hashlib.sha256(blob).hexdigest(),
            "metadata_source": metadata_source, "subnet": stats, "registered_uid_count": count,
            "owner_public": owner, "owner_hotkey": owner_hotkey, "owner_uids": [r["uid"] for r in roster if r["owner_hotkey"]],
            "reference_block": 8622836, "roster_matches_reference": matches_reference,
            "roster": roster, "storage_evidence": reader.evidence}
