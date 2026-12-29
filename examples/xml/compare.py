"""Compare three frozen rule sets on the same unseen positive and negative XML examples."""

import argparse
import copy
import json
import sys
from html import escape
from pathlib import Path

from replay import HERE, fixed_inputs

from docspec import lint, pipeline, review, trial
from docspec.common import assert_private, dump, get_json, parse_json, read, require, save

TESTS = HERE / "validation"
NAMES = {"base": "首次提炼", "scope": "只收窄文字块", "fresh": "再次独立提炼"}


def arm(work, name, files, documents):
    pipeline.init(work)
    for path, text in files.items():
        if path.startswith(("standards/", "templates/")):
            save(work / "input" / path, text)
    pipeline.prepare(work, version=4 if name == "fresh" else 3)
    records = (
        get_json(TESTS / "answers-v4.json")
        if name == "fresh"
        else parse_json(files["answers.json"])["responses"]
    )
    for key, answer in records.items():
        require(key in {f"part-{n:04d}" for n in range(1, 7)}, "无效提炼任务编号")
        dump(work / "extract/responses" / (key + ".json"), answer)
    pipeline.collect(work)
    if name == "scope":
        # A single intervention. Keep the original proposal available for inspection.
        source = work / "proposal.json"
        proposal = copy.deepcopy(get_json(source))
        applied = []
        for rule in proposal["items"]["part-0001"]["rules"]:
            kind = rule["check"].get("probe", {}).get("kind")
            if kind in ("quantity_group", "time_colon", "unit_gap"):
                rule["check"]["xml_in"] = ["p", "entry"]
                applied.append(kind)
        require(sorted(applied) == ["quantity_group", "time_colon", "unit_gap"], "范围对照发生变化")
        source.rename(work / "original-proposal.json")
        dump(source, proposal)
    pack = pipeline.inspect(work)
    tests = trial.run(work, work / "trial", cases=TESTS / "positives.json")
    kinds = {}
    for row in tests["cases"]:
        total = kinds.setdefault(row["kind"], dict(passed=0, total=0))
        total["total"] += 1
        total["passed"] += int(row["pass"])
    negatives = []
    for row in documents:
        review._validate(row["xml"], "xml")
        rules = pipeline.select(pack, row["template"])
        hits = lint.lint(row["xml"], rules, "xml")
        require(all(x["id"] != "XML_PARSE" for x in hits), "合规稿 XML 未成功检查")
        negatives.append(dict(id=row["id"], hits=hits))
    require(len({r["id"] for r in negatives}) == len(negatives), "合规稿编号重复")
    return dict(
        total=len(pack["rules"]),
        proposal=pack["proposal_sha"],
        passed=tests["passed"],
        pairs=len(tests["cases"]),
        by_kind=kinds,
        flagged=sum(bool(n["hits"]) for n in negatives),
        alerts=sum(len(n["hits"]) for n in negatives),
        negative=negatives,
    )


def main(out):
    assert_private(out)
    files = fixed_inputs()
    data = json.loads(read(TESTS / "negatives.json"))
    require(isinstance(data, list) and data, "合规稿应为非空数组")
    out.mkdir(mode=0o700, parents=True)
    save(out / ".gitignore", "*\n")
    save(out / "negatives.json", read(TESTS / "negatives.json"))
    summaries = {}
    rows = []
    for name, label in NAMES.items():
        r = summaries[name] = arm(out / name, name, files, data)
        text = (
            f"正误例通过 {r['passed']} / {r['pairs']}，合规稿被提醒 {r['flagged']} / {len(data)} 篇，"
            f"合计 {r['alerts']} 处提醒。"
        )
        print(label, text)
        rows.append(
            f'<section><h2>{label}</h2><p>{text}</p><a href="{name}/trial/trial.html">查看正误例</a>'
        )
        details = []
        for item, doc in zip(r["negative"], data, strict=True):
            if item["hits"]:
                samples = "、".join(hit["match"] for hit in item["hits"])
                details.append(f"<li>{escape(doc['id'])}　{escape(samples)}　{escape(doc['why'])}</li>")
        if details:
            rows.append(
                "<details><summary>被提醒的合规稿</summary><ul>" + "".join(details) + "</ul></details>"
            )
        rows.append("</section>")
    dump(out / "scores.json", summaries)
    save(out / "index.html", PAGE.replace("@RESULTS@", "\n".join(rows)))
    print("仅测试规则行为。打开", out / "index.html")


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XML 检查范围对照</title><style>
body{font:16px/1.7 system-ui,sans-serif;color:#163a35;margin:4vh auto;max-width:780px;padding:0 5vw;
background:#f3f6f5}section{background:white;padding:20px;margin:16px 0;border:1px solid #c4d8d1;border-radius:12px}
h2{font-size:21px;margin:0}a,summary{color:#07645b;cursor:pointer}details{margin-top:12px}li{overflow-wrap:anywhere}
</style><main><h1>XML 检查范围对照</h1>
<p>在同一批虚构题上重放。正误例要命中错误的具体位置且合规稿不报警，数值越高越好。
另看一批本来就正确的文稿，被打扰的篇数和次数越低越好。两项应放在一起看。</p>
<p>中间组只将首次提炼的数量、单位、时刻提醒限定于 p 和 entry。末组使用不同提示重新提炼，规则也可能改变。</p>
@RESULTS@
<p>本次测试覆盖虚构 XML 题。不会写入核准包。没有测量作者退回率。</p>
<p><a href="scores.json">全部计分和提醒</a>　<a href="negatives.json">合规稿及依据</a></p></main></html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    try:
        main(parser.parse_args().destination)
    except (ValueError, OSError, KeyError) as err:
        print(f"对照停止，{err}", file=sys.stderr)
        sys.exit(2)
