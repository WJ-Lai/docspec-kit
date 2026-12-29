"""Command-line interface shared by the builder and the standalone writing Skill."""

import argparse
import shutil
import sys
from pathlib import Path

from . import __version__, bounds, driver, lint, review
from . import pipeline as pipe
from .common import assert_output, assert_private, digest, dump, get_json, json_text, read, require


def demo(work):
    from . import bench, catalog

    source = pipe.ROOT / "examples"
    pipe.init(work)
    for folder in ("input", "cases", "sample"):
        shutil.copytree(source / folder, work / folder, dirs_exist_ok=True)
    pipe.prepare(work)
    # Fixture responses are deliberately keyed by source path. No model is invoked.
    index = get_json(work / "extract/manifest.json")
    fixtures = get_json(source / "responses.json")
    for job in index["jobs"]:
        dump(work / "extract/responses" / (job["id"] + ".json"), fixtures[job["file"]])
    pipe.collect(work)
    pack = pipe.inspect(work)
    catalog.render(pack, work / "proposal.html")
    pipe.build(work, pack["proposal_sha"][:16])
    sample = work / "sample"
    before = work / "cases/add-row/original.md"
    after = sample / "candidate.md"
    review.review(
        read(before),
        read(after),
        pipe.load_rules(work, "guide"),
        "md",
        work / "review",
        candidate_path=after,
        template="guide",
        pack_sha=digest(json_text(pipe.load_pack(work))),
    )
    bench.prepare(work, work / "cases", work / "lab")
    print(f"虚构演示完成，未调用模型。打开 {work / 'review/review.html'} 查看变更。")
    print(f"规则提案 {work / 'proposal.html'}，设计说明 {sample / '设计说明.md'}。")
    print(f"对照题已生成于 {work / 'lab/prompts'}，没有模拟模型收益。")


def inspect_proposal(args):
    from . import catalog

    pack = pipe.inspect(args.work)
    if args.html:
        catalog.render(pack, args.html)
        print(f"核对页 {args.html}，审核后可用于 --approve 的核对码", pack["proposal_sha"][:16])
    else:
        pipe.show(pack)


def make_task(args):
    fmt = args.format or detect_format(args.original)
    case = dict(
        task=args.task,
        original=read(args.original),
        facts=read(args.facts),
        template=args.template,
        format=fmt,
    )
    from . import provenance

    guard = bounds.from_args(args, case["original"], fmt)
    if guard:
        case["guard"] = guard
    if args.edits_only:
        case["edits_only"] = True
    sidecar = provenance.task_file(args.out)
    require(not sidecar.exists() and not sidecar.is_symlink(), "任务记录已存在，请使用新提示文件名")
    pack_sha = pipe.design(
        args.work, case, args.out, args.max_chars, read_originals=getattr(args, "read_originals", False)
    )
    provenance.record_task(args, fmt, pack_sha)


def unpack(args):
    from . import provenance

    linked, task_sha = provenance.validate_prompt(args.prompt, args.format)
    blocked = pipe.unpack(args.answer, args.out, args.format, task=linked)
    provenance.record_draft(args.out, args.prompt, blocked, args.format, expected=task_sha)


def detect_format(file):
    return "xml" if file.suffix.lower() in (".xml", ".dita", ".ditamap") else "md"


def show_rules(args):
    rules = pipe.load_rules(args.work, args.template)
    if args.id:
        rules = [r for r in rules if r["id"] == args.id]
        require(rules, "未找到适用的规则编号")
    print(json_text(rules))


def brief(report, rules):
    """Group only new signals. The full artifact always retains all locations."""
    counts = [len(report[k]) for k in ("new", "historical", "resolved", "manual")]
    print("新增 {} 处，历史 {} 处，拟解决 {} 处，人工核对 {} 条。".format(*counts))
    by_id = {r["id"]: r for r in rules}
    for key, path in report.get("manual_sources", {}).items():
        print(f"人工核对 {key}　{path}")
    groups = {}
    for found in report["new"]:
        groups.setdefault((found["id"], bool(found.get("verify_value"))), []).append(found)
    for (key, verify_value), items in groups.items():
        item = items[0]
        source = by_id.get(key, {}).get("source")
        ref = f"　{source['file']} L{source['line']}" if source else ""
        rank = "局部提醒" if item.get("probe") else item["severity"]
        if verify_value:
            rank = "先确认取值含义"
        print(f"{rank} {key}　{item['message']}　共 {len(items)} 处{ref}")
        for hit in items[:3]:
            tip = "　建议 " + hit["suggestion"] if hit.get("suggestion") else ""
            print(f"  L{hit['line']}:{hit['column']}　{hit['match']}{tip}")
        if len(items) > 3:
            print(f"  另有 {len(items) - 3} 处，详见完整检查结果。")
    print("未展示旧文片段。交付前请核对完整评审页和人工项。")


def check(args):
    rules = pipe.load_rules(args.work, args.template)
    fmt = args.format or (
        "xml"
        if args.original and detect_format(args.original) == "xml"
        else detect_format(args.candidate)
    )
    result = lint.compare(
        read(args.original) if args.original else "",
        read(args.candidate),
        rules,
        fmt,
    )
    if any(rule["id"].startswith("RAW-") for rule in rules):
        result["coverage_warning"] = "原文模式不做自动风格检查。请逐份核对正式规范。"
        result["manual_sources"] = {rule["id"]: rule["source"]["file"] for rule in rules}
        print(result["coverage_warning"], file=sys.stderr)
    elif not lint.for_format(rules, fmt):
        result["coverage_warning"] = f"所选模板对 {fmt} 没有适用规则。请核对提案，不能据此认定合规。"
        print(result["coverage_warning"], file=sys.stderr)
    if args.out:
        dump(args.out, result)
    if args.brief:
        brief(result, rules)
    elif not args.out:
        print(json_text(result))
    return int(any(x["severity"] == "error" for x in result["new"]))


def main(argv=None):
    cli = argparse.ArgumentParser(
        prog="docspec", description="DocSpec Kit · 离线资料设计、规范校验、审核与对照实验"
    )
    cli.add_argument("--version", action="version", version=__version__)
    sub = cli.add_subparsers(required=True, dest="mode")
    portable = (pipe.ROOT.parent / "compiled.json").is_file() and (
        pipe.ROOT.parent / "SKILL.md"
    ).is_file()

    def command(name, label, fn):
        p = sub.add_parser(name, help=label)
        p.add_argument("work", type=Path, metavar="WORK")
        p.set_defaults(func=fn)
        return p

    if not portable:
        from . import bench

        command("demo", "用纯虚构材料生成完整演示", lambda a: demo(a.work))

        def preview(args):
            from .preview import create

            create(args.work)

        command("preview", "一键演练试跑、表格增行和逐项审批", preview)
        command("init", "建立新的私有资料工作区", lambda a: pipe.init(a.work))
        command("quick", "为早期工作区增加原文模式入口", lambda a: pipe.quick(a.work))
        p = command(
            "prepare", "检查材料并生成分块提炼任务", lambda a: pipe.prepare(a.work, a.chunk_size)
        )
        p.add_argument("--chunk-size", type=int, default=12000)
        command("collect", "验证来源并汇总为待审规则和范文说明", lambda a: pipe.collect(a.work))
        p = command("inspect", "复查当前提案及核对码", inspect_proposal)
        p.add_argument("--html", type=Path, help="把提案输出为离线筛选页")
        p = command("build", "确认版本并生成独立写作包", lambda a: pipe.build(a.work, a.approve))
        p.add_argument("--approve", required=True)
        bench.register(sub)

    from . import trial

    trial.register(command)
    command("list", "列出可选模板键", lambda a: print("\n".join(pipe.load_pack(a.work)["templates"])))
    p = command(
        "rules",
        "列出适用规则的原始出处和例外",
        show_rules,
    )
    p.add_argument("--template")
    p.add_argument("--id", help="只查看指定适用条款的级别、范围、原文与例外")
    p = command("design", "生成写作任务文件", make_task)
    bounds.options(p)
    p.add_argument(
        "--edits-only",
        action="store_true",
        help="只让模型回传变动行，须同时指定替换行范围或插入锚点",
    )
    p.add_argument("--original", required=True, type=Path, help="新写时提供空文本文件")
    p.add_argument("--task", required=True)
    p.add_argument("--facts", required=True, type=Path, help="产品变更依据的 UTF-8 文件路径")
    p.add_argument("--max-chars", type=int, help="完整输入的字符上限，超出时不生成文件")
    if not portable:
        p.add_argument(
            "--read-originals", action="store_true", help="完整工作区内用原文起草，仍由核准包评审"
        )
    p.add_argument("--template", required=True)
    p.add_argument("--format", choices=["xml", "md"])
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("unpack", help="将模型 JSON 分为设计意见和候选稿")
    p.add_argument("answer", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--format", choices=["md", "xml"], default="md")
    p.add_argument("--prompt", type=Path, help="design 生成的任务文件，关联原稿、产品依据和规则版本")
    p.set_defaults(func=unpack)
    p = command("check", "检查候选稿，新增错误退出码为 1", check)
    p.add_argument("candidate", type=Path)
    p.add_argument("--original", type=Path)
    p.add_argument("--format", choices=["md", "xml"])
    p.add_argument("--template")
    p.add_argument("--out", type=Path)
    p.add_argument("--brief", action="store_true", help="按规则分组显示新增项，--out 仍保存完整结果")
    review.register(sub)
    driver.register(sub, portable)
    args = cli.parse_args(argv)
    try:
        for field in ("output", "out", "output_file", "output_dir", "lab", "html"):
            if getattr(args, field, None):
                target = getattr(args, field)
                if hasattr(args, "work"):
                    assert_output(args.work, target)
                else:
                    assert_private(target)
        if args.mode in ("demo", "init", "prepare", "collect", "build", "dsh-extract"):
            assert_private(args.work)
        return args.func(args) or 0
    except (ValueError, OSError, RecursionError, KeyError) as error:
        print(f"未完成：{error}", file=sys.stderr)
        return 2
