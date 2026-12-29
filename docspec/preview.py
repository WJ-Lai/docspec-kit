"""One offline, fully fictional session. Never approve or contact a service for real materials."""

from argparse import Namespace
from pathlib import Path

from . import catalog, cli, pipeline, review, trial
from .common import digest, dump, get_json, json_text, save

_SPACE = "说明文字中的数字与英文计量单位之间应留空隙。命令、配置原值和机器标识保持原样。"
_GROUP = "实际数量达到五位及以上时使用半角逗号分组。编号和端口号除外。"
_TABLE = "在已有参数表中新增一行时应沿用原表列数。"
_BEFORE = """# 归档设置

旧版支持 60000 条记录。相关工单 #71548。

表 1 配置参数

| 参数 | 说明 |
| --- | --- |
| 保存目录 | 对象归档后的存放位置。 |

使用命令查看已生效的配置。
"""
_FACTS = """本次只在“保存目录”下新增“批次上限”一行。每批最多写入 32000 条记录，最大 8GB。
配置字面量为 `batch.max=8GB`。示例工单号 #30182。两列结构和后文保持原样。"""
_ROW = "| 批次上限 | 每批最多写入 32000 条记录，最大 8GB。配置示例为 `batch.max=8GB`。 |"
_AFTER = _BEFORE.replace("\n\n使用命令", "\n" + _ROW + "\n\n使用命令")
_CANDIDATE = (
    _AFTER.replace("32000 条", "32,000 条")
    .replace("最大 8GB", "最大 8 GB")
    .replace("使用命令查看", "您可以使用命令查看")
)


def _rule(text, scope, exceptions, probe, bad, good):
    return dict(
        text=text,
        quote=text,
        scope=scope,
        exceptions=exceptions,
        severity="warning",
        check=dict(kind="manual", probe=probe),
        formats=["md", "xml"],
        examples=[
            dict(format="md", bad=bad, good=good),
            dict(format="xml", bad=f"<p>{bad}</p>", good=f"<p>{good}</p>"),
        ],
    )


def _case(name, kind, bad, good, target, fmt="md"):
    return dict(
        id=name, kind=kind, format=fmt, template="guide", before="", bad=bad, good=good, target=target
    )


def create(work: Path):
    pipeline.init(work)
    save(
        work / "input/standards/writing.md",
        "# 虚构示例要求\n\n" + "\n\n".join((_SPACE, _GROUP, _TABLE)) + "\n",
    )
    save(
        work / "input/templates/guide.md",
        "# 管理指南\n\n## 操作前提\n\n## 参数说明\n\n| 参数 | 示例 | 说明 |\n| --- | --- | --- |\n| 标签 | demo | 用于识别任务。 |\n",
    )
    pipeline.prepare(work)
    fixtures = {
        "standards/writing.md": dict(
            rules=[
                _rule(
                    _SPACE,
                    "正文，自动提示限 GB 和 MB",
                    "命令、配置原值和标识符",
                    dict(kind="unit_gap", units=["GB", "MB"]),
                    "容量为 3GB。",
                    "容量为 3 GB。",
                ),
                _rule(
                    _GROUP,
                    "十进制数量",
                    "编号、端口",
                    dict(kind="quantity_group", min_digits=5),
                    "本页含 51000 条。",
                    "本页含 51,000 条。",
                ),
                dict(
                    quote=_TABLE,
                    text=_TABLE,
                    scope="已有参数表",
                    exceptions="新建表格另行决定",
                    severity="error",
                    check=dict(kind="manual", when="table"),
                ),
            ],
            notes="本例只验证有限位置。单位提醒只列 GB 和 MB。请用其他单位复验漏报。",
        ),
        "templates/guide.md": dict(
            quote="参数说明",
            purpose="用参数表解释配置",
            sections=["操作前提", "参数说明"],
            advice=["新表可考虑参数、示例、说明三列，已有表按原结构处理。"],
        ),
    }
    for job in get_json(work / "extract/manifest.json")["jobs"]:
        dump(work / "extract/responses" / (job["id"] + ".json"), fixtures[job["file"]])
    pipeline.collect(work)
    pack = pipeline.inspect(work)
    catalog.render(pack, work / "proposal.html")
    orig = work / "original.md"
    save(orig, _BEFORE)
    facts = work / "facts.md"
    save(facts, _FACTS)
    save(work / "proposed.md", _AFTER)
    cases = [
        _case(
            "实际数量和工单同句",
            "quantity_group",
            "累计处理 74920 条，见 #74921。",
            "累计处理 74,920 条，见 #74921。",
            "74920",
        ),
        _case(
            "命令旁的容量",
            "unit_gap",
            "文件为 40MB，运行 `upload 40MB`。",
            "文件为 40 MB，运行 `upload 40MB`。",
            "文件为 40MB",
        ),
        _case(
            "XML 中的代码原文",
            "unit_gap",
            "<p>上限 7GB，<codeph>7GB</codeph>。</p>",
            "<p>上限 7 GB，<codeph>7GB</codeph>。</p>",
            "上限 7GB",
            "xml",
        ),
        _case("单位清单未收录 TB", "unit_gap", "空间为 2TB。", "空间为 2 TB。", "2TB"),
    ]
    controls = [
        dict(
            id="配置值原样保留",
            kind="unit_gap",
            format="md",
            template="guide",
            before="",
            good="配置示例为 `backup.limit=4GB`。",
            why="代码中的配置值不能多加空格。",
        ),
        dict(
            id="保留工单编号",
            kind="quantity_group",
            format="xml",
            template="guide",
            before="",
            good="<p>记录参见工单 #29581。</p>",
            why="工单号不表示数量。",
        ),
    ]
    dump(work / "tests.json", dict(cases=cases, controls=controls))
    result = trial.run(
        work,
        work / "trial",
        candidate=work / "proposed.md",
        original=orig,
        template="guide",
        cases=work / "tests.json",
    )
    # Only the fixed synthetic fixture gets a pack. The human decisions stay pending.
    pipeline.build(work, pack["proposal_sha"][:16])
    prompt = work / "task.txt"
    line = next(i for i, s in enumerate(_BEFORE.splitlines(), 1) if s.startswith("| 保存目录"))
    cli.make_task(
        Namespace(
            work=work,
            format="md",
            template="guide",
            original=orig,
            facts=facts,
            out=prompt,
            task="在参数表追加一行，保留原表结构及范围外所有文字。",
            allow_lines=None,
            insert_after=None,
            table_row_after=line,
            edits_only=False,
            keep_xml_structure=False,
            keep_row_indent=False,
            max_chars=None,
        )
    )
    answer = work / "answer.json"
    dump(
        answer,
        dict(
            design="示例依据见 facts.md。建议沿用原表两列，新增“批次上限”一行。范文若照搬会多出“示例”列，本次将示例放入说明列。\n末句多出的“您可以”是故意保留的越界改动，请拒绝。旧版数量问题不在本次范围。",
            candidate=_CANDIDATE,
            pending=[],
            risks=[],
        ),
    )
    draft = work / "draft"
    cli.unpack(Namespace(answer=answer, out=draft, format="md", prompt=prompt))
    review.review(
        _BEFORE,
        _CANDIDATE,
        pipeline.select(pack, "guide"),
        "md",
        work / "review",
        candidate_path=draft / "candidate.md",
        template="guide",
        pack_sha=digest(json_text(pack)),
    )
    save(work / "index.html", _INDEX.replace("SCORE", f"{result['passed']} / {len(cases)}"))
    print(
        f"本地演示完成，所有例子均为虚构。未调用模型，未替你填写审批单。请打开 {work / 'index.html'}。"
    )


_INDEX = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>给参数表加一行 · DocSpec</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f5;color:#193a42;font:17px/1.75 system-ui,sans-serif}
main{max-width:1010px;margin:32px auto;padding:0 24px;overflow-wrap:anywhere}
header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #c9d6d6;padding-bottom:16px;font-weight:700}
small{color:#416266;font-size:14px;font-weight:500}h1{font-size:clamp(31px,4vw,48px);letter-spacing:-.03em;line-height:1.35;margin:15px 0}
h2{margin:0;font-size:21px}p{margin:.35em 0 .8em}a{color:#016860;text-underline-offset:.25em}
.intro{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;padding:46px 0 40px}
table{width:100%;font-size:16px;background:white;border-collapse:collapse}td,th{padding:12px 14px;border:1px solid #b9cecb;text-align:left}th{background:#dee7e5}
td:first-child{width:7em;white-space:nowrap}tr:last-child{background:#d7f6e6;color:#005344}
article{display:grid;align-items:center;grid-template-columns:44px 1fr auto;gap:18px;border-top:1px solid #ccdad8;padding:21px 0}
article p{margin-bottom:0;font-size:16px;color:#354f56}article a{display:inline-block;padding:8px 16px;font-weight:600;border:1px solid #3a7c75;border-radius:6px;text-decoration:none;background:#fff}
article:last-of-type a{background:#036258;color:white}a:focus-visible{outline:3px solid #b25003;outline-offset:4px}a:hover{text-decoration:underline}
i{font:20px ui-monospace,monospace;color:#35736c}
details{border-top:1px solid #ccdad8;padding-top:20px;font-size:15px}summary{cursor:pointer;font-weight:600}code{overflow-wrap:anywhere;background:#e0ebea;padding:2px}
@media(max-width:740px){main{margin:18px auto;padding:0 17px}.intro{grid-template-columns:1fr;gap:14px;padding:22px 0}article{grid-template-columns:28px 1fr;gap:10px}article a{grid-column:2;justify-self:start}td,th{padding:9px 10px;font-size:14px}header small{font-size:12px}}
</style><main><header>DocSpec <small>本地体验　/　虚构示例　/　未调用模型</small></header>
<div class="intro"><div><small>管理指南　·　存量修改</small><h1>给参数表加一行</h1>
<p>原表有两列，范文有三列。本次沿用原表，把配置示例写进说明。表格以外的文字保持原样。</p>
<small><a href="original.md">查看原稿</a>　<a href="facts.md">查看产品依据</a></small></div>
<table aria-label="预期保留的两列表格"><tr><th>参数</th><th>说明</th></tr><tr><td>保存目录</td><td>对象归档后的存放位置。</td></tr><tr><td>＋ 批次上限</td><td>每批最多写入 32,000 条记录，最大 8 GB。配置示例为 <code>batch.max=8GB</code>。</td></tr></table></div>
<article><i>01</i><div><h2>回看提炼依据</h2><p>对照原文短引，看看哪些规范只覆盖了部分情况。</p></div><a href="proposal.html">查看提案</a></article>
<article><i>02</i><div><h2>用另外四组例子试跑　SCORE</h2><p>特意漏掉了 TB。看看工具如何指出漏报，并区分新问题和历史问题。</p></div><a href="trial/trial.html">查看试跑</a></article>
<article><i>03</i><div><h2>逐处决定是否采用</h2><p>新增行已按规范修订。末句还有一处越界润色，试着只批准新行、拒绝末句。</p></div><a href="review/review.html">开始评审</a></article>
<details><summary>如何导出批准后的副本</summary><p>本例不会替你批准任何改动。确认后将审批单下载到本演示目录，保留文件名 decisions.approved.json。在软件目录运行下面的命令，将 DEMO 替换为演示目录路径。</p>
<code>python3 docspec.py apply "DEMO" "DEMO/original.md" "DEMO/review" "DEMO/approved.md" --template guide --decisions "DEMO/decisions.approved.json"</code></details></main></html>"""
