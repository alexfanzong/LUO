# LUO v2 offline benchmark

Run the following checks from `v2/` using the existing Python 3.12.13 environment.

```sh
python -B -S -c 'from luo_v2_core import ContributionKind; print([item.value for item in ContributionKind])'
READ_ONLY=1 python -B -m luo_v2_bt
```

The standard-library core replays signed commitments and reveals, checks exact frozen source spans, matches a bounded reviewed rubric, and settles knowledge and contribution ledgers. The transport adapter targets SDK 10.5.0. Its no-argument check loads the SDK interfaces. The loopback command exercises the SDK locally with isolated SR25519 identities.

## Replay a public offline round

From this directory use the existing Python 3.12 environment with jsonschema 4.26.0 and PyCryptodome 3.23.0.

```sh
python -B -m unittest discover -s tests -v
python -B offline.py examples/offline/signed-round.json --coordinator 306615ae499a0afae23a552d1fe7dc7d08c823cf0e59647b5e5f7978ecb60b55
```

The bundled public fixture has three ephemeral miner identities. Two independently submit the monthly condition and split 80 units equally. A third supplies the exception for 15 units. The false quote and evidence gap earn zero. Five units remain unearned. The test suite also replays a later round using the preceding knowledge snapshot as its frozen baseline.

The offline CLI requires the trusted coordinator public key as an explicit argument. Ed25519 test identities are raw public keys in lowercase hex. No fixture private keys are stored. NetUID 525 is reserved for the later Bittensor integration; these scores are application units.

## Trust and replay

The coordinator signs the manifest, identity roster, rubric and baseline digests in a freeze receipt, then the ordered receiver log digest and closure time in a separate receipt. The coordinator supplies authenticated sender UID and arrival times in this offline model. Miner signatures cover their phase, identity, task, round, manifest digest and commitment or reveal. Commit deadline is inclusive, and a reveal must arrive strictly after it and on or before its deadline. The commitment uses SHA-256 over RFC 8785 JSON with a fresh 32-byte salt. The implementation accepts safe-range JSON integers and finite binary64 values. The local replay entry point rejects duplicate JSON member names.

Frozen source hashes cover exact UTF-8 bytes. A citation uses a 1-based LF line locator or the whole document. A positive semantic result requires a pre-reviewed claim, action and evidence tuple. Unmapped claims remain unresolved. The fixture contains only invented benchmark text. Validator-only controls and held-out material stay outside this repository.

The default policy equal-cap-1 allocates integer units within capped groups and pools, deduplicates aliases per UID, assigns remainder units by sorted key and excludes disqualified UIDs before any group or pool is split. Their submissions remain in the verification audit with zero share. Their contributions add no accepted findings or provenance. Unresolved gaps retain the originating round, UID and miner-local contribution ID. Trusted integrations may pass version-keyed allocation functions to run_round. Previous snapshots are pinned by their digest; the coordinator is responsible for choosing the authoritative predecessor and preventing forks. This replay runner has no durable live receiver, Bittensor signing or weight submission. [Contract definitions and boundaries](schemas/README.md)

## Local Bittensor transport

From v2, use the existing SDK 10.5.0 environment. Choose a new file outside the public checkout for each run.

```sh
python -B -m luo_v2_bt loopback --output /tmp/luo-local-round.json
python -B -m luo_v2_bt replay /tmp/luo-local-round.json --coordinator PUBLIC_SS58_FROM_THE_RUN
```

The validator and three spawned miners exchange signed commit and reveal messages over localhost using Dendrite and Axon. Each miner generates its key in memory. The validator records arrival times and checks miner identity and phase, then passes the closed journal to the same gated application settlement used offline. For independent replay, pin the coordinator public key separately from the report. The replay command outputs only recomputed application data. PID and HTTP diagnostics describe the original capture.

The loopback roster is local. Against NetUID 525, real membership must be read at a pinned block, real hotkeys must authenticate, and any submitted weight, consensus weight and actual incentive must be observed separately. The two local commands do not perform these operations.
