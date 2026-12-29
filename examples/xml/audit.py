"""Replay locked, fictional review answers and run seven opt-in XML checks."""

import argparse
import json
import re
import sys
from html import escape
from pathlib import Path

from replay import HERE, fixed_inputs

from docspec import catalog, lint, pipeline
from docspec.common import (
    assert_private,
    digest,
    dump,
    get_json,
    json_text,
    parse_json,
    require,
    save,
)

HASH = "4a1b20647ce0f7ff4bdd6b601487c4569455030ad84e5dd627655ecdde0cac85"
LABELS = {
    "Y": "四份规范和两篇范文",
    "S": "四份规范和对应范文",
    "H": "对应范文组再看初始程序提醒",
    "before": "初始提案的程序提醒",
    "after": "再配置七项 XML 提醒",
}
TITLES = {
    "mixed": "18 份混合审阅稿",
    "revision": "24 份结构回归稿",
    "fresh": "16 份结构新题",
}


def points(marks):
    return {(item["line"], item["rule"]) for item in marks}


def score(rows, arm):
    require(len({x["id"] for x in rows}) == len(rows), "题号重复")
    out = dict(correct=0, exact=0, miss=[], false=[], hits=0, lost=0, extra=0)
    for row in rows:
        gold, answer = points(row["gold"]), points(row[arm])
        out["hits"] += len(gold & answer)
        out["lost"] += len(gold - answer)
        out["extra"] += len(answer - gold)
        out["exact"] += int(gold == answer)
        if bool(gold) == bool(answer):
            out["correct"] += 1
        else:
            out["miss" if gold else "false"].append(row["id"])
    if arm in ("before", "after"):
        for key in ("historical", "manual"):
            out[key] = sum(r["counts"][arm][key] for r in rows)
    return out


def prepare(out, files, changes):
    pipeline.init(out)
    for key, value in files.items():
        if key.startswith(("standards/", "templates/")):
            save(out / "input" / key, value)
    pipeline.prepare(out, version=4)
    frozen = get_json(HERE / "validation/answers-v4.json")
    require(set(frozen) == {f"part-{i:04}" for i in range(1, 7)}, "提炼记录不全")
    for name, value in frozen.items():
        dump(out / "extract/responses" / (name + ".json"), value)
    pipeline.collect(out)
    pack = pipeline.inspect(out)
    source = out / "proposal.json"
    proposal = get_json(source)
    for item in changes:
        rule = proposal["items"][item["key"]]["rules"][item["index"]]
        require(
            rule["formats"] == ["xml"]
            and rule["check"]["kind"] == "manual"
            and "probe" not in rule["check"],
            "原有条款已变化",
        )
        if "sequence" in item:
            probe = dict(
                kind="xml_children",
                tag=item["tag"],
                sequence=item["sequence"],
                allow_more=item["allow_more"],
            )
        else:
            probe = dict(kind="xml_required", tag=item["tag"], one_of=item["one_of"])
        rule["check"]["probe"] = probe
        rule["examples"] = [dict(format="xml", bad=item["bad"], good=item["good"])]
    source.rename(out / "original.json")
    dump(source, proposal)
    revised = pipeline.inspect(out)
    catalog.render(revised, out / "proposal.html")
    return {"before": pack, "after": revised}


def inspect_paper(pack, row, files):
    rules = pipeline.select(pack, row["template"])
    sources = {r["id"]: r["source"] for r in rules}
    findings = lint.compare(row["original"], row["candidate"], rules, "xml")
    output = []
    for n in findings["new"]:
        source = sources[n["id"]]
        filename = source["file"]
        evidence = files[filename].splitlines()[source["line"] - 1]
        clause = re.match(r"^([1-4])\.\s", evidence)
        require(clause, "缺少条款号")
        key = Path(filename).name[:2] + "." + clause[1]
        output.append(
            dict(
                line=n["line"],
                rule=key,
                column=n["column"],
                match=n["match"],
                message=n["message"],
                severity=n["severity"],
            )
        )
    return output, dict(historical=len(findings["historical"]), manual=len(findings["manual"]))


def numbered(text):
    return "\n".join(f"{i:02} | {s}" for i, s in enumerate(text.splitlines(), 1))


def packet(arm, batch, instruction, files):
    prompt = [instruction]
    for path in sorted(files):
        category, _, name = path.partition("/")
        if category == "standards":
            prompt.append(name + "\n" + files[path])
        elif category == "templates" and (arm == "Y" or Path(name).stem == batch[0]["template"]):
            prompt.append("参考范文 " + name + "\n" + files[path])
    for c in batch:
        prompt.extend(
            [
                f"题号 {c['id']} 手册 {c['template']}\n任务 {c['task']}\n事实 {c['facts']}",
                "原稿\n" + (c["original"] or "（整篇新建）"),
                "候选稿\n" + numbered(c["candidate"]),
            ]
        )
        if arm == "H":
            prompt.append(
                "待核实的本地新增提醒，可能误报或漏报\n" + json.dumps(c["before"], ensure_ascii=False)
            )
    return "\n".join(prompt) + "\n"


def recover(rows, records, files, out):
    index = {c["id"]: c for c in rows}
    totals = {arm: dict(chars=0, reply_chars=0) for arm in ("Y", "S", "H")}
    for code, batch in records["groups"].items():
        arm = batch["group"]
        require(re.fullmatch("[0-9]{8}", code) and arm in totals, "数据组名不符")
        portion = [index[k] for k in batch["ids"]]
        request = packet(arm, portion, records["instruction"], files)
        require(
            digest(request) == batch["digest"] and len(request) == batch["chars"],
            "实发提示和重建结果不符",
        )
        answer = batch["raw"]
        require(
            digest(answer) == batch["answer"] and len(answer) == batch["output_chars"], "原始答复已变化"
        )
        response = parse_json(answer)
        require(set(response) == set(batch["ids"]) and len(portion) == 3, "答题不完整")
        for c in portion:
            require(arm not in c, "同一条件重复作答")
            c[arm] = response[c["id"]]
        save(out / "batches" / (code + ".txt"), request)
        save(out / "batches" / (code + ".json"), answer)
        totals[arm]["chars"] += len(request)
        totals[arm]["reply_chars"] += len(answer)
    return totals


def run(out):
    assert_private(out)
    files = fixed_inputs()
    data = get_json(HERE / "audit.json")
    v4 = get_json(HERE / "validation/answers-v4.json")
    require(digest(json_text([data, v4])) == HASH, "审阅实验材料与存档不符")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    save(out / ".gitignore", "*\n")
    packs = prepare(out / "work", files, data["changes"])
    report = {}
    for name in TITLES:
        rows = data["sets"][name]
        entry = report[name] = {"rows": rows}
        for c in rows:
            c["counts"] = {}
            for arm, pack in packs.items():
                c[arm], c["counts"][arm] = inspect_paper(pack, c, files)
        if name == "mixed":
            entry["costs"] = recover(rows, data, files, out)
        for arm in LABELS:
            if name == "mixed" or arm in packs:
                entry[arm] = score(rows, arm)
    dump(out / "scores.json", report)
    save(out / "index.html", page(report))
    print("已按原提示核对三组首答并重新运行检查，未批准任何内容。请打开", out / "index.html")


def marks(rows):
    if not rows:
        return "未列出具体问题"
    return (
        "<ul>"
        + "".join(
            f"<li>第 {h['line']} 行　{escape(h['rule'])}　{escape(h.get('why') or h.get('message', ''))}</li>"
            for h in rows
        )
        + "</ul>"
    )


def detail(row):
    n = len(points(row["gold"]))
    lines = [
        f"<details><summary>{escape(row['id'])}　预标 {n} 处　·　{escape(row['task'])}</summary>",
        f"<p>{escape(row.get('facts', ''))}</p>",
        "<h4>原稿</h4><pre>" + escape(row["original"] or "整篇新建") + "</pre>",
        "<h4>拟稿</h4><pre>" + escape(numbered(row["candidate"])) + "</pre>",
        "<h4>独立预标</h4>" + (marks(row["gold"]) if n else "没有应退修的问题"),
    ]
    for arm, label in LABELS.items():
        if arm in row:
            lines.append(f"<h4>{label}</h4>" + marks(row[arm]))
            if arm in row["counts"]:
                counts = row["counts"][arm]
                lines.append(f"<p>历史 {counts['historical']} 处　人工核对 {counts['manual']} 项</p>")
    return "".join(lines) + "</details>"


def page(report):
    parts = []
    notes = {
        "mixed": "12 份存量增补，6 份整篇新建。三组同系列模型各六次独立会话，每次审三篇。逐份重建所发提示并核对留存首答。三组都找齐预标问题。看初始程序提醒未增加命中。这组只比较复核，未测起草和真实退回率。",
        "revision": "首次盲测只加五项提醒，12 份违规稿找出 9 份，12 份合规稿均未收到错误提醒。8 处行号和条款准确，另 1 处定位到父元素。之后据此修订定位并补两项，以下属于回归。原规范未明示允许列表是否排他，S05 仍交人判断。",
        "fresh": "锁定七项提醒后另出 16 份结构题，含原本无需返修的稿件。两套配置用同一组题，未调用模型。这些题专门挑选结构问题，不代表各种错误的真实占比。",
    }
    for key, title in TITLES.items():
        result = report[key]
        rows = result["rows"]
        total = sum(bool(r["gold"]) for r in rows)
        n = sum(len(points(r["gold"])) for r in rows)
        parts.append(
            f'<section id="{key}"><h2>{title}</h2><p>{notes[key]}</p>'
            f"<p><b>需退修 {total} 份　合规 {len(rows) - total} 份　预标 {n} 处</b></p>"
        )
        for arm, label in LABELS.items():
            if arm not in result:
                continue
            s = result[arm]
            parts.append(
                f"<article><h3>{label}</h3><div>退修判断正确 <b>{s['correct']} / {len(rows)}</b>　"
                f"漏放 {len(s['miss'])} 份　误退 {len(s['false'])} 份<br>"
                f"行号和条款匹配 <b>{s['hits']} / {n}</b>　漏 {s['lost']} 处　多报 {s['extra']} 处"
            )
            if arm in result.get("costs", {}):
                parts.append(f"<br>输入 {result['costs'][arm]['chars']:,} 字符")
            else:
                parts.append(f"<br>人工核对 {s['manual']} 项　历史 {s['historical']} 处")
            parts.append("</div></article>")
        parts.append("<h3>展开看依据</h3>")
        parts.extend(detail(r) for r in rows)
        parts.append("</section>")
    return PAGE.replace("@CONTENT@", "".join(parts))


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>58 份虚构审阅稿 · DocSpec</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f6f0;color:#19383a;font:16px/1.75 system-ui,sans-serif}
main{padding:28px 4%;margin:auto;max-width:1020px;overflow-wrap:anywhere}h1{font-size:clamp(25px,4vw,38px);margin:.3em 0}
small,a,b{color:#0c6254}a{display:inline-block;font-weight:600;margin:2px 14px 4px 0;text-underline-offset:4px}
section{padding:clamp(15px,3vw,30px);margin:24px 0;background:white;border:1px solid #cfdad6;border-radius:16px}
h2{margin-top:0;font-size:22px}h3,h4{margin:.8em 0 .2em}article{display:grid;grid-template-columns:2fr 3fr;gap:16px;border-top:1px solid #d6e0dc;padding:12px 0}
article h3{font-size:16px;margin:0}details{border-top:1px solid #d6e0dc;padding:10px 0}summary{cursor:pointer}
pre{background:#edf3f0;white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.65 ui-monospace,monospace;padding:12px}
ul{padding-left:22px;margin:4px 0}a:focus-visible,summary:focus-visible{outline:3px solid #dc9034;outline-offset:2px}
@media(max-width:700px){article{display:block}article h3{margin-bottom:.4em}}
</style><main><small>DocSpec　/　离线复核　/　虚构资料</small>
<h1>程序和 AI 分别漏掉了什么</h1>
<p>先看该不该退，再看具体位置。同一行同一条款记一处。只要提出一处问题，就按要求退修计。即使漏掉其他问题，仍可能判对该稿。行号和条款都对，也不保证理由和处置建议正确。</p>
<nav><a href="#mixed">18 份混合稿</a><a href="#revision">24 份回归稿</a><a href="#fresh">16 份新题</a></nav>
<p>程序组在同一份初始提案中为七条已有的人工要求增加局部提醒，保留其余规则和人工核对。只算新增位置。程序无法验证产品事实、语义或企业平台要求。所有内容均未批准。</p>
<a href="work/proposal.html">查看改进后的提案</a><a href="scores.json">查看完整计数</a>
@CONTENT@</main></html>"""


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("destination", type=Path)
    try:
        run(p.parse_args().destination)
    except (OSError, ValueError, KeyError) as err:
        print(f"复核停止，{err}", file=sys.stderr)
        sys.exit(2)
