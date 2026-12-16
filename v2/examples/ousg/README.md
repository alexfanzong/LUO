# OUSG · two public settlement inputs

From `v2/`, run `python -B replay_ousg.py` after following the
[environment instructions](../../README.md). Add `--json` for the recomputed
verifications, contribution ledgers, knowledge ledgers and map packets.

The data starts at the review-to-settlement boundary. Each input contains
a limited manifest, logical UIDs, source identifiers and hashes, item-level
review results before allocation, and the funding classification for
accepted items. There are no precomputed scores, transport envelopes or
hidden controls. The slot labels have no network identity. For the disclosed
reveal index the replay uses only the UID and contribution ID to normalize
verification references. This index is reconstructed from the reviewed items.

- Round 1 uses the recorded knowledge snapshot's round identifier. It
  preserves verification references needed to derive exactly the same parent
  hash. The two US items share one cap, the HK exception uses the upgrade
  reserve, and the unsupported EEA item leaves an open gap.
- Round 2 uses the four-miner evidence-upgrade exercise. It takes the actual
  recomputed parent as input. Two US claims become duplicates during
  settlement. UID 3 confirms a commissioned item and UID 4 adds a new source.
- The runner pins each canonical projection, validates output schemas, checks
  the parent digest and compares normalized business digests, which omit
  transport-dependent round identifiers. A digest mismatch stops replay.
  The second fixture retains its exercise ID. Its ledger digest is specific
  to this example.

These historical experiment labels illustrate the scoring mechanism. They
do not determine present eligibility to hold or trade a product. This
replay does not re-read source documents or authenticate the live miners.
See the [signed synthetic example and public block observations](../../README.md)
for the separate checks.
