# LUO v2 testnet rehearsal for a new subnet

This entry point projects an authenticated application round onto a candidate roster. It has no wallet, signature creation, transaction submission or persistent service. The legacy 525 reader, entry points, public links and archived evidence remain untouched. NetUID 900 below is a fictitious example in the simulation. No new NetUID is assigned by this tool.

## Offline run

Use the existing v2 environment with Bittensor 10.5.0 and its drand dependency (tested with 2.0.0). From v2, use the bundled public SCALE metadata for historical runtime 502. The reader checks its SHA-256 before decoding. Its digest is 9fb6ba0db49949c4751ad6e3539d1fe328184143f178f5754c2b41d0e490ac66.

```sh
python -B -m luo_v2_bt.plan_c --simulate --netuid 900 --metadata examples/metadata/runtime-502.scale
python -B -m unittest discover -s tests -v
```

For a different signed Ed25519 exercise, supply both `--round FILE` and an independently trusted `--coordinator PUBLIC_HEX`. By default the bundled signed exercise is verified and replayed. The integration tests in test_plan_c_502.py require the bundled snapshot. Ordinary tests and the synthetic mode do not make RPC calls.

The simulation deliberately assigns logical slots 1/2/3 to chain UIDs 4/1/2. UID 3 belongs to someone else. Slot scores 40/40/15 therefore produce weights 65535/24576/65535 at UIDs 1/2/4. Five units remain unearned. The encrypted commit is randomized. Compare the mapping and decoded operation, not a ciphertext hash across runs. Registration with the candidate name LUO, three individually capped miner registrations, activation and the v4 timelock call are encoded and decoded only. The ordering of those examples is not a transaction schedule. There is no plaintext fallback.

## Public inspection after a separate registration

After the actual finalized registration, independently check its event, assigned NetUID and registration block, owner, validator, and approved miner identities. Prepare a separate local public profile with exactly these fields. Each identity is a lowercase 0x-prefixed 32-byte AccountId in hex. Placeholders below are intentionally invalid. Keep secret material out of the file and out of this repository.

```json
{
  "netuid": "<assigned integer>",
  "registered_at": "<finalized registration height as an integer>",
  "owner": "<owner public ID>",
  "validator": "<owner hotkey public ID>",
  "miners": [
    {"slot": 1, "hotkey": "<miner 1 public ID>", "coldkey": "<miner 1 owner public ID>"},
    {"slot": 2, "hotkey": "<miner 2 public ID>", "coldkey": "<miner 2 owner public ID>"},
    {"slot": 3, "hotkey": "<miner 3 public ID>", "coldkey": "<miner 3 owner public ID>"}
  ]
}
```

Use `--inspect --netuid N --profile FILE --profile-sha256 DIGEST` instead of the simulation flags. Verify the digest independently before use. Inspection sends only public chain queries, including storage keys derived from public IDs, to the fixed Finney testnet endpoint. The exercise stays local. This mode checks one finalized snapshot, the pinned genesis, spec 502/transaction version 3, metadata, registration instance after block 8649576, explicit pool enablement, reciprocal UID ownership, and Owner validator UID 0. An unregistered profile key can be reported missing even if the subnet has unrelated miners. Missing registration, activation or permit produces a waiting report. Unsupported data or an inconsistent binding fails closed. A successful projection requires mechanism 0 only, commit-reveal v4, one reveal epoch, version key 0, no pending schedule override and an eligible weight vector.

The original exercise's signature authenticates logical slots only. It does not prove that the observed miner identities submitted those answers. The projection cannot be used as a payment record, an approval, or input to a live sender. A new authenticated round bound to the actual subnet and actual participants is required for that evidence. One non-owner coldkey may control more than one test miner. Distinct hotkeys do not prove independent operators.

## Boundaries for a later review

- The 10,000,000 rao per-miner ceiling is a suggested dry-run limit only. Price and capacity checks are advisory. Recheck ownership, current fee, registration settings, capacity and limits before each individual registration. Never assume the next UID or repeat an uncertain operation.
- Network registration cost is dynamic. The registration call has no max-cost argument. A fresh quote, an explicit user decision on that exposure and a separate execution review are required. No staking is planned by this tool.
- Check the real activation delay and final events separately. A permit, an enabled pool, inclusion of a commit, timelock reveal, consensus, incentive and miner payment are separate observations. This tool certifies none of the future outcomes. Wait for the actual reveal before interpreting weights.
- Recovery before any real execution is to stop using this entry point. Nothing here changes a subnet or rewrites the historical 525 package.
