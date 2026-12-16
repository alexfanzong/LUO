"""Six isolated reporting examples. Reuses v2 fixture factories and the original judge."""
import sys
import os
from pathlib import Path
import json
import argparse
from copy import deepcopy

V2 = Path(__file__).resolve().parents[2]
STDLIB = Path(argparse.__file__).resolve().parent


def offline(event, args):
    if event == "open":
        path, mode, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("文件写入已禁用")
        if isinstance(path, (bytes, str)):
            source = Path(os.fsdecode(path)).resolve()
            roots = (STDLIB, V2 / "luo_v2_core", V2 / "tests", Path(__file__).resolve().parent)
            if not any(source.is_relative_to(root) for root in roots):
                raise PermissionError("拒绝访问非演示材料")
    if event.startswith(("socket.", "subprocess.", "os.spawn", "os.exec")) or event in (
            "os.system", "os.remove", "os.mkdir", "os.rename", "os.rmdir", "os.chmod",
            "os.symlink", "os.link", "os.truncate", "os.utime", "os.fork"):
        raise PermissionError("仅允许内存计算和只读校验")
    if event == "import" and args[0].split(".")[0] in (
            "bittensor", "bittensor_wallet", "luo_v2_bt"):
        raise ImportError("本演示只加载离线核验和结算模块")


sys.dont_write_bytecode = True
sys.addaudithook(offline)
sys.path[:0] = [str(V2), str(V2 / "tests")]
from test_review import ReviewTests
from test_settlement import SettlementTests
from luo_v2_core.protocol import digest
from luo_v2_core.review import evaluate, freeze_sources
from luo_v2_core.settlement import settle


# Trusted input and examples only. Scoring, source checks and de-duplication live in v2.
def scenario(round_id, entries, parent=None):
    review = ReviewTests()
    review.setUp()
    accounts = SettlementTests()
    accounts.setUp()
    manifest = deepcopy(accounts.manifest)
    manifest.update(deepcopy(review.manifest))
    manifest.update(round_id=round_id, baseline_hash=digest(parent or {"genesis": True}))
    manifest["budget_weights"]["group_caps"][0]["condition_group_id"] = review.rule["condition_group_id"]
    index = freeze_sources(manifest, review.sources)
    exception = dict(review.rule, branch_condition="Waiver")
    monthly = dict(review.rule, kind="establish", proposition="Monthly reporting.",
                   evidence_spans=[{"source_id":"rule","locator":"line:1","quote":"Monthly reporting."}],
                   finding_id="monthly", support_relation="supports", budget_pool="group")
    restated = dict(monthly, proposition="File a report every month.")
    rubric = dict(review.rubric, rules=[monthly, restated, exception])
    variants = {"monthly": monthly, "restated": restated, "exception": exception,
                "false": dict(monthly, evidence_spans=[
                    {"source_id":"rule","locator":"line:1","quote":"Never published."}]),
                "weak": dict(monthly, evidence_spans=[
                    {"source_id":"blog","locator":"line:1","quote":"Rumor."}])}
    rows = []
    for i, (uid, name) in enumerate(entries, 1):
        example = variants[name]
        claim = dict(review.payload, contribution_id=f"{name}-{i}", round_id=round_id,
                     kind=example["kind"], proposition=example["proposition"],
                     source_refs=[example["evidence_spans"][0]["source_id"]],
                     evidence_spans=deepcopy(example["evidence_spans"]))
        verdict, rule = evaluate(manifest, uid, claim, index, rubric)
        rows.append((uid, claim, verdict, rule))
    return settle(manifest, accounts.roster, rows, {}, previous=parent)


SPECS = [
    ("跨轮重复", "上一轮已记入月报义务，本轮换句话再交。", [(2,"restated")],
     [0,0,0], 100, ["duplicate"], ["monthly"], [], [],
     "test_settlement.py:47", "test_previous_is_pinned_and_not_mutated"),
    ("补充例外", "在已知月报义务上补充豁免允许季报的原文。", [(3,"exception")],
     [0,0,15], 85, ["accepted"], ["monthly","waiver"], [], ["waiver"],
     "test_settlement.py:71", "test_known_issue_and_new_exception"),
    ("伪造引文", "引用第一行中不存在的句子。", [(1,"false")],
     [0,0,0], 100, ["rejected"], [], [], [],
     "test_review.py:59", "test_mismatched_quote_or_known_line_is_false"),
    ("证据不足", "仅有二手转述，缺少可核验的原始材料。", [(2,"weak")],
     [0,0,0], 100, ["pending_evidence"], [], [2], [],
     "test_review.py:68", "test_missing_material_and_secondary_only_stay_pending"),
    ("同轮重复共享封顶", "甲报两次，乙报一次，三条指向同一月报义务。", [(1,"monthly"),(1,"restated"),(2,"monthly")],
     [40,40,0], 20, ["accepted","accepted","duplicate"], ["monthly"], [], [],
     "test_settlement.py:39", "test_alias_and_same_round_independent_uids"),
    ("全轮零有效贡献", "甲和丙引文失实，乙只提交二手材料。", [(1,"false"),(2,"weak"),(3,"false")],
     [0,0,0], 100, ["pending_evidence","rejected","rejected"], [], [2], [],
     "test_settlement.py:81", "test_gate_excludes_before_allocation_and_zero_round"),
]


def observed(r):
    k, c, p = r["knowledge_ledger"], r["contribution_ledger"], r["map_packet"]
    v = r["verifications"]
    return dict(scores=[m["contribution_units"] for m in c["miners"]],
                unearned=c["unearned_units"], outcomes=sorted(x["outcome"] for x in v),
                facts=sorted(x["finding_id"] for x in k["findings"]),
                missing=sorted(x["uid"] for x in k["unresolved_gaps"]),
                exceptions=sorted(i for x in p["divergence_branches"] for i in x["finding_ids"]))


def invariants(i, result, previous, frozen):
    k, c, p = result["knowledge_ledger"], result["contribution_ledger"], result["map_packet"]
    verdicts = result["verifications"]
    miners = c["miners"]
    checks = {
        "预算守恒": c["total_units"] == 100 == sum(m["contribution_units"] for m in miners)+c["unearned_units"],
        "分数有凭证": all(m["contribution_units"] == sum(t["units"] for t in m["credits"]) for m in miners),
        "名单及资格": [m["uid"] for m in miners] == [1,2,3] and all(m["round_gate"] == 1 for m in miners),
        "地图与账本一致": p["ledger_hash"] == digest(k) and p["unresolved_gaps"] == k["unresolved_gaps"]
                    and p["divergence_branches"] == k["divergence_branches"]
                    and p["accepted_findings"] == sorted(x["finding_id"] for x in k["findings"]),
        "非有效项无分": all(v["outcome"] == "accepted" or (v["attribution_share"] == 0 and
                      all(t["verification_id"] != v["verification_id"] for m in miners for t in m["credits"])) for v in verdicts)
    }
    if i in (1,2):
        checks["旧账未改且锚定"] = (previous == frozen and k["baseline_hash"] == digest(frozen)
                                and frozen["findings"] == [x for x in k["findings"] if x["finding_id"] == "monthly"])
    if i == 2:
        checks["例外与来源"] = (k["divergence_branches"] == [{"condition":"Waiver","finding_ids":["waiver"]}]
                            and verdicts[0]["source_status"] == "verified"
                            and verdicts[0]["support_relation"] == "conditional"
                            and [x["budget_pool"] for m in miners for x in m["credits"]] == ["upgrade_reserve"])
    if i in (3,6):
        rejected = [v for v in verdicts if v["outcome"] == "rejected"]
        checks["失实只拒单项"] = all(v["source_status"] == "false_citation" and not v["gate_reasons"]
                                  and v["reasons"] for v in rejected)
    if i == 3:
        sibling = scenario("sibling", [(1, "false"), (1, "monthly")])
        checks["同人另一条有效提交仍获分"] = (observed(sibling)["scores"] == [80,0,0]
            and observed(sibling)["facts"] == ["monthly"] and
            observed(sibling)["outcomes"] == ["accepted","rejected"])
    if i in (4,6):
        pending = [v for v in verdicts if v["outcome"] == "pending_evidence"]
        checks["待补项可追溯"] = (len(pending) == 1 and pending[0]["source_status"] == "insufficient"
                           and pending[0]["verification_tier"] == "unresolved"
                           and len(k["unresolved_gaps"]) == 1 and bool(pending[0]["missing_evidence"])
                           and k["unresolved_gaps"][0] == dict(round_id=k["round_id"], uid=2,
                           contribution_id=pending[0]["contribution_id"], missing_evidence=pending[0]["missing_evidence"]))
    if i == 5:
        checks["两人各一次"] = ([len(m["credits"]) for m in miners] == [1,1,0]
                           and len(k["findings"]) == 1 and len(k["findings"][0]["verification_ids"]) == 2)
    return checks


def collect(negative=False):
    first = scenario("prior", [(1,"monthly")])["knowledge_ledger"]
    rows = []
    for i, (title, scene, entries, scores, left, outcomes, facts, gaps, branches, path, method) in enumerate(SPECS,1):
        parent = deepcopy(first) if i <= 2 else None
        result = scenario("case-"+str(i),entries,parent)
        expected = dict(scores=scores, unearned=left, outcomes=outcomes, facts=facts, missing=gaps, exceptions=branches)
        if negative and i == 5:
            expected = dict(expected, scores=[80,0,0])
        actual = observed(result)
        checks = invariants(i,result,parent,first)
        checks.update({"预期与实际一致":expected == actual})
        rows.append(dict(id=i,title=title,scene=scene,expected=expected,actual=actual,
                         passed=all(checks.values()),checks=checks,fixture=entries,source=path,
                         test=method,ledger_hash=digest(result["knowledge_ledger"]),evidence=result))
    if len(rows) != 6 or [row["id"] for row in rows] != list(range(1,7)):
        raise ValueError("验收场景数量有误")
    return rows

NAMES = {"accepted":"采纳","rejected":"拒收","pending_evidence":"待补证",
         "duplicate":"重复","monthly":"月报","waiver":"豁免","Waiver":"豁免"}


def describe(r):
    decisions = "、".join(NAMES.get(k,k) for k in r["outcomes"])
    facts = "、".join(NAMES.get(k,k) for k in r["facts"]) or "无"
    state = f"账本保留{facts}" if r["facts"] else "无有效条件入账"
    scores = " / ".join(map(str,r["scores"]))
    return (f'{scores} 分，未赚 {r["unearned"]}。{decisions}。'
            f'{state}，待补 {len(r["missing"])} 项，例外 {len(r["exceptions"])} 条。')


def markdown(rows,title):
    yield f"# {title}"
    yield ""
    yield "虚构月报案例，甲、乙、丙分别为 UID 1、2、3。每个场景单独结算 100 个应用分。前两项使用同一份已确认月报义务的上轮快照。"
    yield ""
    yield "| 情形 | 场景 | 预期 | 实际 | 结论 | 证据 |"
    yield "|---|---|---|---|---|---|"
    for row in rows:
        file,line = row["source"].split(":")
        label = "通过" if row["passed"] else "失败"
        yield (f'| {row["id"]} · {row["title"]} | {row["scene"]} | {describe(row["expected"])} | '
               f'{describe(row["actual"])} | **{label}** | [{row["source"]}](../../tests/{file}#L{line}) |')
    yield ""
    for row in rows:
        if not row["passed"]:
            reasons = [
                "预期与实际不一致" if name == "预期与实际一致" else f"“{name}”检查失败"
                for name, ok in row["checks"].items() if not ok
            ]
            yield f'第 {row["id"]} 项未通过（{"、".join(reasons)}）'
    yield "只调用离线核验和结算函数，不生成签名，不验证网络或实际收益。各行对应本轮输出 JSON 的 cases 数组中同编号记录。"


def page(rows,title):
    from html import escape
    print("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>LUO v2 · 六类离线验收</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f5ef;color:#162d31;font:16px/1.6 system-ui,"PingFang SC",sans-serif}
main{max-width:1100px;margin:auto;padding:36px 24px}header{border-top:5px solid #123838;padding:19px 0}
b,small{font-variant-numeric:tabular-nums}small{letter-spacing:.06em;color:#375d59}h1{font-size:clamp(24px,4vw,40px);line-height:1.3;margin:12px 0}
p{margin:.4em 0}header p,footer{color:#405658}article{background:#fffefa;border:1px solid #d9dfd7;border-radius:8px;padding:17px 21px;margin-bottom:12px;break-inside:avoid}
h2{margin:0 0 3px;font-size:19px}h2 span{color:#09614e;float:right;font-size:15px}h2 em{font:normal 15px ui-monospace,monospace;color:#737e75;margin-right:12px}
section{display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:10px 0}section div{padding:9px 13px;background:#f2f2ec;border-radius:6px}section div+div{background:#e8f4ed}
.bad span,.bad summary{color:#ac301b}.bad section div+div{background:#fff0e8}
summary{cursor:pointer;color:#355759;overflow-wrap:anywhere;font-size:14px}code{overflow-wrap:anywhere}a{color:#105c58}
details p{font-size:14px}footer{font-size:14px;margin-top:24px}
@media(max-width:650px){section{grid-template-columns:1fr;gap:6px}main{padding:20px 12px}article{padding:15px}}
@media print{body{background:white;font-size:12px}main{padding:0}h2{font-size:15px}article{padding:8px 12px}section{padding:5px}}
</style><main><header><small>LUO v2　 /　离线核验与结算　 /　2026-12-14</small>""")
    print("<h1>"+escape(title)+"</h1>")
    print("""<p>甲、乙、丙依次对应 UID 1、2、3。每个场景单独结算 100 个应用分，条件组上限 80，补充预留 15，确认预留 5。</p>
<p>虚构材料共两行，第一行要求按月报告，第二行说明豁免时可按季报告。前两项沿用同一份上轮月报账本。其余各项独立起算。</p></header>""")
    for row in rows:
        i=row["id"]
        verdict,cls = ("通过","ok") if row["passed"] else ("失败","bad")
        print(f'<article class="{cls}"><h2><span>{verdict}</span><em>0{i}</em>{escape(row["title"])}</h2>')
        print(f'<p>{escape(row["scene"])}</p><section>')
        for key,caption in (("expected","预期"),("actual","实际")):
            print(f'<div><small>{caption}　甲 / 乙 / 丙</small><p>{escape(describe(row[key]))}</p></div>')
        print(f'</section><details><summary>检查明细　·　{escape(row["source"])}　·　results.json 第 {i} 项</summary>')
        print("<p>"+escape("　".join(("✓ " if flag else "× ")+k for k,flag in row["checks"].items()))+"</p>")
        print(f'<p>复用样例　<code>{escape(row["test"])}</code></p><p>知识账本 SHA-256　<code>{row["ledger_hash"]}</code></p></details></article>')
    print("""<footer>按项目 v2 的来源核验与结算逻辑计算。未使用钱包或签名，不涉及链上登记、共识或实际收益。多 UID 共享额度不证明参与者相互独立。<br>
<a href="results.json">逐项判定与账本</a> · <a href="README.md">验收说明与复跑方法</a></footer></main></html>""")


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--negative",action="store_true",help="只改第 5 项预期，故意触发失败")
    cli.add_argument("--format",choices=("md","html","json"),default="md")
    args=cli.parse_args()
    rows=collect(args.negative)
    passed=sum(row["passed"] for row in rows)
    label="故意错误对照" if args.negative else "六类离线验收"
    title=f"{label} · {passed}/6 通过"
    if args.format=="json":
        print(json.dumps(dict(negative=args.negative,passed=passed,total=6,cases=rows),
                         ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
    elif args.format=="html":
        page(rows,title)
    else:
        print("\n".join(markdown(rows,title)))
    return 0 if passed==6 else 1


if __name__=="__main__":
    raise SystemExit(main())
