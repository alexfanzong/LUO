<div align="center">

<img src="public/luo-github-logo.png" alt="LUO logo" width="116">

# LUO · Legal Uncertainty Oracle

**Which legal findings are new, and what evidence earns them credit?**

[**Explore v2**](https://github.com/alexfanzong/LUO/tree/v2/develop/v2) · [Six offline cases](https://github.com/alexfanzong/LUO/tree/0d98872af68bf9a403685d06743b78735d2869ce/v2/examples/six_cases) · [Two OUSG rounds](https://github.com/alexfanzong/LUO/tree/0d98872af68bf9a403685d06743b78735d2869ce/v2/examples/ousg) · [Testnet evidence](https://github.com/alexfanzong/LUO/blob/0d98872af68bf9a403685d06743b78735d2869ce/v2/README.md?plain=1#L105-L157)

</div>

## Checkpoint 2 · Working prototype

LUO tracks what each miner adds to a shared legal research record. A miner can identify a condition, document an exception or strengthen a finding with new evidence. The knowledge ledger carries findings and open questions forward. The contribution ledger records who earned credit and how much of the budget went unearned.

**Start with [the reviewed v2 snapshot](https://github.com/alexfanzong/LUO/tree/0d98872af68bf9a403685d06743b78735d2869ce/v2).** The prototype lives on `v2/develop`. The default branch keeps the earlier v1 viewer and examples.

### Try it with Python alone

Clone the branch and run the six offline cases using Python 3.12. No package installation, network access or credentials are needed after cloning.

```sh
git clone --branch v2/develop --single-branch https://github.com/alexfanzong/LUO.git LUO-v2
cd LUO-v2/v2
python3 -I -B -S examples/six_cases/test_demo.py
```

Expect six passing scenarios. The self-check also changes one expected result on purpose. It catches case 5 because two miners share an 80-point cap equally. Both runs produce the same ledgers.

### Follow a finding across two rounds

The OUSG exercise asks who can acquire and transfer a tokenized fund interest. In round 1, two miners identified the same US eligibility condition and shared its 80 points. In round 2, restating that condition earned zero.

| Round | Application points in miner UID order | Unearned out of 100 | What earned credit |
|---|---|---:|---|
| 1 | 40 · 40 · 15 | 5 | A shared finding and a Hong Kong exception |
| 2 | 0 · 0 · 5 · 15 | 80 | A commissioned check and new primary evidence |

[Replay both settlements](https://github.com/alexfanzong/LUO/blob/0d98872af68bf9a403685d06743b78735d2869ce/v2/README.md#replay-two-redacted-ousg-settlements) from redacted review results. The replay recomputes the first ledger and uses it as the second round's input. The original round 2 signed messages were verified during execution. Only a summary was retained.

### Check the Bittensor testnet result

The experiment reused **Finney Testnet subnet 525**. At block `8665051`, the validator submitted weights `21845` and `65535` for UIDs 3 and 4. After the Yuma step at `8665325`, the observed incentive split at `8665340` was about **25% and 75%**. The 80 unearned application points did not reserve 80% of the on-chain emissions.

One operator ran all five identities on a single machine with fixed answers. UID 4 used a separate coldkey. Pool-side injection stayed disabled. The observed increase in staked testnet Alpha provides no evidence of liquid TAO income or external miner earnings.

## Earlier work · v1

The July prototype scored whole reports. Its [original README](https://github.com/alexfanzong/LUO/blob/48678f929ca7a51f5bac81266fd7def509f98235/README.md) preserves the architecture, scoring rules and setup instructions.

[Open the v1 viewer](https://alexfanzong.github.io/LUO/) · [v1 miner quickstart](docs/MINER_QUICKSTART.md) · [v1 sample challenge](public/ousg_challenge.json) · [v1 packet schema](public/map_packet.schema.json)

LUO is a research prototype. Its examples do not provide legal advice or determine eligibility to invest.
