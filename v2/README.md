# LUO v2 · Checkpoint 2 working prototype

LUO scores individual, evidence-backed contributions to a legal research task.
The first OUSG round rewards a shared finding and an exception. In the next
round the same finding earns zero, while a commissioned confirmation and
new primary evidence earn credit. The demo uses fixed examples with bounded
review decisions. It provides no legal advice or regulatory approval.

The hackathon work lives in `v2/`. The earlier whole-report prototype and the
July testnet infrastructure predate the hackathon. The baseline is
`v1.0-pre-hackathon-baseline` at `48678f9`. **Finney Testnet 525 is reused.**
All commands below start in `v2/` and work without account credentials.
Only the installation step needs a package index. The checks do not send transactions.

## First minute · six checks with Python alone

Use CPython 3.12.13 for the recorded run. The first command runs both the
positive cases and the deliberately wrong expectation, with site packages disabled.

```sh
python3 -I -B -S examples/six_cases/test_demo.py
```

Expect five passing self-tests, six passing scenarios and a negative control
that detects case 5 alone. Two people share an 80-point cap. The false
expectation gives all 80 to one person. Both runs actually award 40/40.
[Open the illustrated report](examples/six_cases/index.html) locally or see
[case details and negative exit status](examples/six_cases/README.md).

## Reproduce the pinned environment

Run in a fresh virtual environment. The version list covers the SDK and the
dependency closure used on macOS with CPython 3.12.13. Other platforms may
require different wheels. The example uses a POSIX shell. Use the same Python interpreter for installation and tests.

```sh
env_dir="$(mktemp -d)"
python3.12 -m venv "$env_dir"
. "$env_dir/bin/activate"
python -m pip install -r requirements-bt.txt
python -m pip check
python -B -m unittest discover -s tests -v
```

The suite covers schemas, replay protection, source checks, settlement,
three- and four-miner projections, synthetic ownership failures and the
unsigned [candidate subnet simulation](PLAN_C.md). It uses the bundled
[public runtime 502 metadata](examples/metadata/runtime-502.scale) offline.
A missing or altered snapshot fails the suite. Run the standalone six checks
separately to preserve their isolated, standard-library-only interpreter.

## Replay two redacted OUSG settlements

```sh
python -B replay_ousg.py
python -B replay_ousg.py --json
```

The first command runs both rounds. The second emits the complete recomputed
ledgers, item decisions and map packets. For these two commands alone a smaller
environment with `python -m pip install jsonschema==4.26.0 pycryptodome==3.23.0`
is sufficient.

| Round | Application units in miner UID order | Unearned out of 100 | Recomputed outcome |
|---|---|---:|---|
| 1 | 40, 40, 15 | 5 | Two submissions share the US gate. A conditional HK branch earns 15. A false quotation and a secondary-only gap earn zero. |
| 2 | 0, 0, 5, 15 | 80 | Two repeats, one commissioned confirmation, one evidence upgrade. |

The [two public input projections](examples/ousg/README.md) begin after
evidence review. They contain no live envelopes. The runner calls the same
settlement code on both, passes the **recomputed** first knowledge ledger to
round 2 and checks both historical business digests. A mismatched input or
parent fails. Unearned units stay in the application ledger. The ordinary
adapter scales only positive scores to a maximum of 65535.

For a separate end-to-end signature check, this synthetic fixture contains
disposable Ed25519 public identities, signatures and invented text.

```sh
python -B offline.py examples/offline/signed-round.json --coordinator 306615ae499a0afae23a552d1fe7dc7d08c823cf0e59647b5e5f7978ecb60b55
```

## Architecture and trust boundaries

1. [Schemas](schemas/README.md) define the manifest, contributions, verifications,
   knowledge and contribution ledgers and map packet. [offline.py](offline.py)
   rejects duplicate JSON keys and supplies schema and signature checks.
2. [Protocol](luo_v2_core/protocol.py) and [round replay](luo_v2_core/round.py)
   verify the frozen inputs and ordered receiver journal, salted commitments,
   reveals, identities and deadlines. The coordinator attests arrival times.
3. [Source integrity](luo_v2_core/review.py) binds exact UTF-8 source hashes
   and quote locations. [Semantic review](luo_v2_core/semantic.py) verifies
   signed readings against a bounded rubric. Unsupported or unresolved
   claims earn no positive credit.
4. [Settlement](luo_v2_core/settlement.py) applies disqualifications before
   splitting group caps and reserves. It carries findings and open gaps forward
   separately from contribution credits.
5. [SDK adapter](luo_v2_bt/) uses Axon/Dendrite and SR25519 over loopback,
   supports the original three miners and the [four-miner path](FOUR_525.md),
   checks reciprocal roster ownership and projects ordinary UID weights.
   The public rehearsal CLI uses ephemeral local identities. Its optional
   three-miner roster preview and candidate inspection query public RPC.
   Neither is needed for the offline commands above.

## Public audit trail · Finney Testnet, NetUID 525

Genesis `0x8f9cf856bf558a14440e75569c9e58594757048d7b3a84b5d25f6bd978263105`.
SDK 10.5.0. Historical blocks use runtime 502, transaction version 3.
Activation and the second round use runtime 505, transaction version 3.
Use a testnet archive node. Resolve each height with `chain_getBlockHash`,
select that block's metadata, then inspect the indexed extrinsic, corresponding
`System.Events` and exact-block storage. Indices are zero-based. No signing
or submission is required. The offline examples do not query this table.

| Finalized block | Check | Public result |
|---:|---|---|
| 8642304 | Round 1, extrinsic 9 | `WeightsSet(525,0)`, weights [[1,65535],[2,65535],[3,24576]]. This predates activation. |
| 8651637 | Registration, extrinsic 6 | `NeuronRegistered` for UID 4. Verify reciprocal identities and a separate owner at observation. |
| 8664997 | Activation, extrinsic 8 | `start_call(525)`, Started, first emission block 8664998. Pool flag 0x00. |
| 8665051 | Round 2, extrinsic 6 | `WeightsSet(525,0)`, `LastUpdate[0]=8665051`. Consensus and incentive still zero at inclusion. |
| 8665325 | Mechanism and Yuma step | `IncentiveAlphaEmittedToMiners` for 525, vector [0,0,0,33620187616,100860562848]. No matching `AutoStakeAdded` for UID 4 at that step. |
| 8665340 | Post-step storage | Both last-step heights 8665325. Epoch index 3195. Read the table below in raw integer units. |

| UID | Role | Round 2 score | Submitted u16 | Consensus | Incentive |
|---:|---|---:|---:|---:|---:|
| 0 | Validator | — | omitted | 0 | 0 |
| 1 | Repeat | 0 | omitted | 0 | 0 |
| 2 | Repeat | 0 | omitted | 0 | 0 |
| 3 | Confirmation | 5 | 21845 | 16383 | 16383 |
| 4 | Upgrade | 15 | 65535 | 49151 | 49151 |

The submitted ratio was exactly 1 to 3. The observed ratio was approximately
1 to 3 after integer rounding. At 8665340 the separate `Emission` vector was
[134480750404,0,0,33620187601,100860562803]. Use the step event above for
the allocation comparison. From 8665051 to 8665340, UID 3 was associated
with the subnet owner and its `TotalHotkeyAlpha` stayed zero. UID 4 used a
separate owner and its `TotalHotkeyAlpha` rose from 0 to 100860562848 raw
units (100.860562848 staked testnet Alpha), matching the event. Both share
epochs went from 0 to 1, so raw shares cannot be subtracted across snapshots.
Pool-side TAO and Alpha injection remained disabled. No liquid TAO receipt,
cash value or independent operator earnings are claimed.

One operator controlled all five identities on one machine. The second round
used fixed answers and two-process verification of eight signed messages at
runtime. Only a redacted summary was retained. The eight original signatures
cannot be verified again from that summary. Public verification covers the
chain transactions and state. Open-network miners, autonomous model research
and an on-chain all-zero allocation remain untested.

### Transaction hashes

| Block | Extrinsic hash |
|---:|---|
| 8642304 | `0x2ecee09cd4d1c6b1e700b6db3deaed0b89cdc75f1169b137423b9c50231474d0` |
| 8651637 | `0x3f0fc090dda2118271d9cfd521d64b871461b9e8ac650cce1dd06bfb9be42260` |
| 8664997 | `0xa2f3f309fbb4e1222d921d4cc1de9c32dc6a3de5bbddeaad4d7297dfe9d5d5be` |
| 8665051 | `0x7a5d06fd3e18a9182f1cd5e38f9e3546793aeced59666b53c3423602576f7dc1` |
