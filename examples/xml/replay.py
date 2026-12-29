"""Replay one frozen XML experiment from model outputs. Never approve document text."""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[1]))

from docspec import catalog, cli, pipeline, trial  # noqa: E402
from docspec.common import digest, dump, json_text, parse_json, read, require, save  # noqa: E402

FIXTURE = "3d121d263955b8d437fbca4d6b2cb8571ea4dc775386128491d76e4ff8381f71"
CASES = {"row": "给两列表格新增一行", "new": "从空稿新写最佳实践"}
ARMS = {"quick": "原文", "pack": "提炼包"}


def fixed_inputs():
    names = ["tasks.json", "answers.json", "rubric.json", "test.json"]
    for sub in ("standards", "templates"):
        names.extend(p.relative_to(HERE).as_posix() for p in (HERE / sub).iterdir())
    files = {name: read(HERE / name).replace("\r\n", "\n") for name in names}
    require(digest(json_text(files)) == FIXTURE, "演练材料与留档不一致。真实材料请使用 init。")
    return files


def command(*args):
    require(cli.main(list(map(str, args))) == 0, f"{args[0]} 重放未完成")


def run_copy(work, case, spec, arm, record):
    src = work / "quick" if arm == "quick" else work / "pack/docspec-writing"
    base = f"runs/{case}/{arm}"
    dest = work / base
    original, facts, prompt = dest / "original.xml", dest / "facts.md", dest / "task.txt"
    save(original, spec["original"])
    save(facts, spec["facts"])
    opts = ["--table-row-after", spec["after"]] if "after" in spec else []
    key = spec["template"]
    command(
        "design",
        src,
        "--original",
        original,
        "--facts",
        facts,
        "--template",
        key,
        "--task",
        spec["task"],
        "--out",
        prompt,
        *opts,
    )
    text = read(prompt)
    require(digest(text) == record["prompt"], "生成的写作任务与存档不同，无法复现。")
    dump(dest / "answer.json", record["answer"])
    draft = dest / "draft"
    command("unpack", dest / "answer.json", draft, "--prompt", prompt, "--format", "xml")
    links = f'<a href="{base}/task.txt">任务 · {len(text):,} 字符</a>'
    if (draft / "incomplete.txt").is_file():
        return f'<p>{links}　<a href="{base}/draft/design.md">查看待决项</a></p>'
    command("review", src, original, draft / "candidate.xml", dest / "review", "--template", key)
    return (
        f'<p><a class="go" href="{base}/review/review.html">{ARMS[arm]} · 审阅拟稿</a>'
        + links
        + f'<a href="{base}/draft/candidate.xml">XML 副本</a></p>'
    )


def replay(work):
    files = fixed_inputs()
    records = parse_json(files["answers.json"])
    tasks = parse_json(files["tasks.json"])
    pipeline.init(work)
    for name, text in files.items():
        if name.startswith(("standards/", "templates/")):
            save(work / "input" / name, text)
        elif name != "answers.json":
            save(work / name, text)
    pipeline.prepare(work, version=3)
    for ident, answer in records["responses"].items():
        dump(work / "extract/responses" / f"{ident}.json", answer)
    pipeline.collect(work)
    pack = pipeline.inspect(work)
    catalog.render(pack, work / "proposal.html")
    results = trial.run(work, work / "trial", cases=work / "test.json")
    # This approval is pinned to this specific fictional proposal, never to arbitrary input.
    pipeline.build(work, "1f054882b2689a95")
    rows = []
    for key, label in CASES.items():
        description = (
            "范文有三列，原表有两列。看第 13 行之后的差异，再找旧文里保留的 2GB。"
            if key == "row"
            else "核对适用条件、上限、两种预检结果和成功判据。策略标识符中的数字应原样保留。"
        )
        rows.append(f"<section><h2>{label}</h2><p>{description}</p>")
        for arm in ARMS:
            rows.append(run_copy(work, key, tasks[key], arm, records["runs"][key][arm]))
        rows.append("</section>")
    score = f"{results['passed']} / {len(results['cases'])}"
    save(work / "index.html", PAGE.replace("@SCORE@", score).replace("@ROWS@", "\n".join(rows)))
    print("虚构 XML 重放完成，未调用模型。未批准正文。打开", work / "index.html")


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XML 资料设计 · 两种写法</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:920px;padding:3vw 5vw;background:#f3f6f5;
font:16px/1.7 system-ui,sans-serif;color:#19322f}small{font-weight:700;color:#04665c}
h1,h2{line-height:1.35}h1{font-size:clamp(28px,5vw,39px);margin:12px 0}h2{font-size:21px;margin:0}
section{border:1px solid #c4d8d1;background:#fff;border-radius:12px;padding:clamp(16px,4vw,26px);
margin:16px 0}a{color:#075e56;text-underline-offset:.22em;display:inline-block;margin:4px 18px 4px 0}
.go{background:#08655b;color:white;border-radius:6px;text-decoration:none;padding:8px 13px;min-width:172px}
section p:last-child{margin-bottom:0}a:focus-visible{outline:3px solid #ba5e20;outline-offset:3px}
</style><main><small>DocSpec　/　虚构练习　/　全程离线</small>
<h1>同一份 XML 任务，两种写法</h1>
<p>使用已保存的模型答复重放。每种写法都用同一份原稿、任务和产品依据。原文组读四份规范和一篇范文。
提炼包组读核准后的规则和范文建议。两组均由你逐处决定。</p>
<section><h2>先看规则能检查到什么</h2>
<p>独立正误例通过 <strong>@SCORE@</strong>。漏掉的数量和仅供人工判断的禁词保留在报告中。
此处只为演练核准固定的虚构提案，所有正文都还在待审状态。</p>
<a href="trial/trial.html">检查每一题</a><a href="proposal.html">核对提案</a>
<a href="tasks.json">原稿与产品依据</a><a href="rubric.json">逐项核对清单</a></section>
@ROWS@
<p>两道练习不足以比较写作质量。下载的审批单只适用于对应的评审版本。未连接真实平台。</p>
</main></html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    try:
        replay(parser.parse_args().destination)
    except (ValueError, OSError) as err:
        print(f"重放停止，{err}", file=sys.stderr)
        sys.exit(2)
