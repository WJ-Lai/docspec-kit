"""Compare response lengths using fixed, synthetic original documents and real answer records."""

import argparse
import sys
from pathlib import Path

from replay import HERE, command, fixed_inputs

from docspec import pipeline
from docspec.common import digest, dump, get_json, json_text, parse_json, read, require, save

FINGERPRINT = "b2f9f9e29a193ed009c053ef56344980e9d57e4f0d67c3a075784990d11f321d"
CASES = {"J1": "两列表格增行", "J2": "两处独立替换", "J3": "新增两段", "J4": "符合要求，保留原稿"}


def initialize(out):
    folder = HERE / "lines"
    records = {
        path.relative_to(folder).as_posix(): read(path).replace("\r\n", "\n")
        for path in folder.rglob("*.json")
    }
    require(digest(json_text(records)) == FINGERPRINT, "存量任务与留档不一致")
    files = fixed_inputs()
    pipeline.init(out)
    for path, text in files.items():
        if path.startswith(("standards/", "templates/")):
            save(out / "input" / path, text)
    pipeline.prepare(out, version=4)
    answers = get_json(HERE / "validation/answers-v4.json")
    for n in range(1, 7):
        key = f"part-{n:04d}"
        dump(out / "extract/responses" / (key + ".json"), answers[key])
    pipeline.collect(out)
    pipeline.build(out, "922fb554ceed3b43")
    return records


def generate(out, run, task, record, response, reference):
    dest = out / "runs" / run
    prompt = dest / "task.txt"
    original = dest / "original.xml"
    facts = dest / "facts.md"
    save(original, task["original"])
    save(facts, task["facts"])
    save(dest / "answer.json", response)
    flags = ["--edits-only"] if record["only"] else []
    for key, value in task["guard"].items():
        flags.append("--" + key.replace("_", "-"))
        if value is not True:
            flags.append(value)
    template = task["template"]
    command(
        "design",
        out,
        "--template",
        template,
        "--task",
        task["task"],
        "--read-originals",
        "--original",
        original,
        "--facts",
        facts,
        "--out",
        prompt,
        *flags,
    )
    size = len(read(prompt))
    require(
        size == record["input_chars"] and digest(read(prompt)) == record["prompt"], "任务与存档不同"
    )
    draft = dest / "draft"
    command("unpack", dest / "answer.json", draft, "--format", "xml", "--prompt", prompt)
    candidate = draft / "candidate.xml"
    command("review", out, original, candidate, dest / "review", "--template", template)
    return {
        **record,
        "output_chars": len(response),
        "exact": read(candidate) == reference,
        "review": f"runs/{run}/review/review.html",
    }


def replay(out):
    records = initialize(out)
    tasks = parse_json(records["tasks.json"])
    gold = parse_json(records["gold.json"])
    report = {}
    for run, info in parse_json(records["prompts.json"]).items():
        key = info["case"]
        report[run] = generate(
            out, run, tasks[key], info, records[f"answers/{run}.json"], gold[key]["candidate"]
        )
    dump(out / "report.json", report)
    content = []
    totals = []
    for short, label in ((False, "全文回传"), (True, "只回传变动行")):
        rows = {v["case"]: v for v in report.values() if v["only"] == short}
        totals.append(
            (
                sum(v["input_chars"] for v in rows.values()),
                sum(v["output_chars"] for v in rows.values()),
            )
        )
        a, b = totals[-1]
        exact = sum(v["exact"] for v in rows.values())
        content.append(
            f"<section><h2>{label}</h2><p>输入 {a:,} 字符，答复 {b:,} 字符。与参照稿逐字一致 {exact} / {len(rows)}。</p>"
        )
        for key, title in CASES.items():
            item = rows[key]
            content.append(
                f'<a href="{item["review"]}"><span>{title}</span>答复 {item["output_chars"]:,} 字符</a>'
            )
        content.append("</section>")
    total = (1 - sum(totals[1]) / sum(totals[0])) * 100
    output = (1 - totals[1][1] / totals[0][1]) * 100
    save(
        out / "index.html",
        PAGE.replace("@RESULTS@", "".join(content))
        .replace("@TOTAL@", f"{total:.1f}%")
        .replace("@OUTPUT@", f"{output:.1f}%"),
    )
    print("所有变更待审。打开", out / "index.html")


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>存量 XML 改稿对照</title><style>
*{box-sizing:border-box}body{font:16px/1.7 system-ui,sans-serif;background:#f3f6f5;color:#173631;
margin:4vh auto;max-width:1000px;padding:0 4vw}strong,a{color:#056258}h1{font-size:clamp(27px,4vw,38px);line-height:1.35}
h2{margin:0;font-size:22px}a{display:block;text-underline-offset:.25em;padding:10px 0}
section{background:white;border:1px solid #c7d9d5;border-radius:12px;padding:20px}section a{border-top:1px solid #dedede;
display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px}div{display:grid;grid-template-columns:1fr 1fr;gap:15px}
@media(max-width:730px){div{display:block}section{margin:12px 0}}
</style><main><small>DocSpec　/　虚构练习　/　独立答复重放</small>
<h1>存量 XML 改稿要抄整篇吗？</h1>
<p>两组都读完整原文，使用同一份核准包检查。第二组只让模型回传变化的行，程序从原稿重建全文。
四次答复合计减少 <strong>@OUTPUT@</strong>。操作指令更长，输入和答复合计减少 <strong>@TOTAL@</strong>。</p>
<div>@RESULTS@</div>
<p>点开各题核对拟稿。第三题的两段共用同一插入点。第四题原文已符合需求，应当没有变更。所有审批保持待定。</p>
<p>按原始 JSON 字符数计算，含设计说明。不同会话的说明长度也有变化。仅四篇短稿，未测词元、费用或真实退回率。</p>
<a href="report.json">查看计量记录</a></main></html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    try:
        replay(parser.parse_args().destination)
    except (OSError, ValueError, KeyError) as err:
        print(f"重放停止，{err}", file=sys.stderr)
        sys.exit(2)
