# Six offline decisions

Run from `v2/` with the Python standard library only.

```sh
python3 -I -B -S examples/six_cases/test_demo.py
python3 -I -B -S examples/six_cases/demo.py
python3 -I -B -S examples/six_cases/demo.py --format json
```

The self-check prints an English scorecard. The detailed report and
[static HTML](index.html) are in Chinese. Each case starts with a separate
100-unit budget. Cases 1 and 2 share a frozen prior finding about monthly
reporting. [Recorded decisions](results.json) include the verifier results
and both ledgers for every case. These inputs are invented.

| Case | What the test establishes | Scores for UIDs 1, 2, 3 | Unearned |
|---|---|---|---:|
| 1 | Rephrasing a prior finding earns nothing | 0 / 0 / 0 | 100 |
| 2 | An evidenced quarterly exception uses the upgrade reserve | 0 / 0 / 15 | 85 |
| 3 | A false citation is rejected individually | 0 / 0 / 0 | 100 |
| 4 | A secondary claim stays open for better evidence | 0 / 0 / 0 | 100 |
| 5 | Two UIDs share one cap despite an extra duplicate | 40 / 40 / 0 | 20 |
| 6 | A round with no valid work allocates nothing | 0 / 0 / 0 | 100 |

### Expected failure

```sh
python3 -I -B -S examples/six_cases/demo.py --negative
```

This command intentionally exits **1** with **5/6**. Only the fifth
expectation changes, to 80 / 0 / 0. All six actual ledgers stay identical.
The self-check treats that precise failure as success. Run either version
with `--format html` or `--format json` for a machine-readable comparison.
The demo uses the public test factories and calls the same review and
settlement functions. It does not sign, use network services or award tokens.
