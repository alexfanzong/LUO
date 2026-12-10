# LUO v2 benchmark contracts

The four public documents from proposal §3.1 and the two ledger snapshots use JSON Schema Draft 2020-12. All six carry a fixed schema_version, task_id and round_id. Documents are transport-independent and reject unknown fields. NetUID 525 is the selected testnet deployment target. It is not part of the content identity of a finding.

| Document | Producer and meaning |
| --- | --- |
| task_manifest | Coordinator freezes the question, source digests and authority, known issues, deadlines, rubric, policy and budget before opening. Times carry a UTC offset. |
| contribution | Miner states an action (establish, confirm, challenge, correct or update), proposition and evidence. Empty evidence lists are representable so an insufficient submission can receive a reasoned decision. |
| verification | Validator records source status, support, outcome, group, attributed value and reasons. Wire values discovery, evidence_upgrade and confirmation correspond to the core enum member names in lowercase. New substantiated exceptions can qualify as discovery. An official source that strengthens an existing finding can qualify as evidence_upgrade. |
| knowledge_ledger | Round snapshot of substantiated findings with verification references, conditional branches and unresolved gaps. target_claim_id identifies the original proposition. |
| contribution_ledger | Per-UID attribution and settlement. credits are allocated only after round eligibility is determined. A disqualified UID has empty credits and zero contribution_units. unearned_units stays in application accounting. |
| map_packet | Downstream projection. Resolve accepted_findings and branch references against the accompanying knowledge snapshot. ledger_hash is the SHA-256 of RFC 8785 canonical knowledge_ledger JSON, lowercase hex. |

**Units and scope.** Each round uses integer budget units. The manifest fixes group caps, upgrade reserve and commissioned-confirmation cap within its total. Groups share a ceiling. An exception can use the upgrade reserve even if its attributed knowledge value is discovery. Fractions describe attribution only. A duplicate of a settled finding carries zero incremental share. A pending or disputed item withholds its own unsettled share. An ordinary false citation rejects that item. A confirmed serious protocol violation gives the miner a round gate of zero. Gate reasons are machine codes; reasons explain the decision without exposing private evaluation material. A zero score is not a chain observation.

**Runtime acceptance criteria.** Check frozen input identity, source digests, referenced IDs, exact evidence spans and deadlines. Validate action/signature binding, commit/reveal hash and replay protection. Enforce unique IDs and UIDs, commissioned confirmations, round scopes, per-group and reserve caps, and conservation of credits including rounding. Apply the gate before settlement, leave past rounds intact and record submitted weight, consensus weight and observed incentive independently of these snapshots. Structural success alone proves none of these cross-record or chain facts.

| Public failure scenario for the runtime | Expected observation |
| --- | --- |
| Repeat a previously settled condition next round | Link the earlier finding, zero new credit; earlier settlement stays intact. |
| Two independent same-round discoveries for an 80-unit group | Under equal-split baseline two eligible UIDs get 40 each. Two 80-unit awards fail the cap. |
| Third miner proves a new exception or upgrades weak evidence | Link the baseline and new source. Use the applicable reserve or new round budget; exceeding the available amount fails. |
| Frozen official text contradicts one claimed quote | Reject that item, zero its share. Other valid items remain eligible unless a separate round gate fired. |
| Only secondary evidence is available | Record missing official text/locator and zero new credit. Treating this as proven false fails. |
| All submissions earn zero | Final scores zero, unearned equals the entire budget. Chain incentive remains unobserved until settlement. |
| Reveal changes a committed payload or replays it | Record the protocol reason and apply the configured serious-violation round gate. A late reveal is rejected with its deadline reason. |

**Compatibility.** The initial contracts passed independent review. This offline runtime revision adds required verification_tier and the unsupported relation before freeze. The historical pre-freeze verification example was updated explicitly. Once frozen, use a new schema identifier for breaking field, enum or required-property changes. With closed objects even a new emitted optional field requires coordinated reader support. Historical snapshots remain immutable. Pre-fix gaps lacking round/UID cannot establish their provenance; rebuild from the original signed journals before using them as a new baseline. Each current gap carries its originating round_id, uid and contribution_id, scoped to the ledger task. Pending/disputed items may remain audit gaps even when the UID is ineligible. Only eligible submissions may add findings, references and branches or receive attribution.

**Offline verification.** From v2 run `python -B -m unittest discover -s tests -p test_contracts.py -v` in the existing test environment. The synthetic round in `examples/contracts/round.json` illustrates document shapes. Variants in `cases.json` give field edits and expected schema error paths/keywords. Unit tests do not import the Bittensor SDK.

The verification tier is mechanical for integrity rejections, semantic_reviewed for reviewed relations (including verified text with an unsupported inference), and unresolved for unsettled evidence or interpretation. The offline round validates generated verification, ledger and packet shapes as well as the six benchmark flows. Live multi-UID Testnet observations remain pending.

### Optional bounded reading of paraphrases

A structured contribution includes its original proposition and claim_facts (subject and action IDs, permitted/required/prohibited modality, and a conjunctive set of condition IDs). The producer signs all the submitted fields and exact source spans via the existing commitment and reveal. Only a trusted frozen rule can assign finding_id and value_kind. Exact quotation lookup and source authority checks run before semantic admission. Novel or unreviewed evidence combinations remain unresolved.

A structured round includes semantic_reviewer (public_key and policy_version=bounded-reading-v1) at freeze, and semantic_receipts at close. Each receipt signs reading_message(bundle, uid, contribution, verdict, facts) under that independently frozen key. A reader interprets the complete free proposition in light of the cited evidence; a mapped reading supplies its extracted facts, unsupported and unresolved readings use null. Replays verify this signed decision and never call a model. The reader is trusted to issue an honest decision; a valid signature authenticates its origin and does not establish semantic accuracy. Missing readings earn zero. Agreement between miner fields, independent reading and frozen evidence-bound facts is required for credit. The new audit row binds the reading digest to the verification and selected finding. Legacy rounds omit these inputs and retain their original freeze/close encodings.
