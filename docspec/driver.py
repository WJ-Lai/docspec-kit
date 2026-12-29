"""Explicitly opt into the local dsh profile. No model SDK or secret handling."""

import csv
import io
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .common import (
    clean_dir,
    digest,
    dump,
    get_json,
    parse_json,
    plain,
    read,
    require,
    save,
)


def run(prompt, confirm=False, timeout=600, *, no_title=False):
    require(confirm, "先核对 dsh 的模型路由、插件、标题请求和会话留存，再启用 --confirm-route")
    executable = shutil.which("dsh")
    require(executable, "未找到 dsh。可改用本地助手手动处理提示文件。")
    require(timeout > 0, "timeout 必须大于零")
    require(plain(prompt), "提示文件为空")
    with tempfile.TemporaryDirectory(prefix="docspec-run-") as tmp:
        working = Path(tmp)
        options = []
        if no_title:
            overlay = working.absolute() / "title.patch.yml"
            save(overlay, "- id: session-title-llm\n  disabled: true\n")
            options = ["--patch", str(overlay)]
            working = working / "task"
            working.mkdir()
        args = [
            str(Path(executable).absolute()),
            "headless",
            *options,
            "--permission-mode",
            "read-only",
            "--approval-policy",
            "never",
            "-",
        ]
        try:
            result = subprocess.run(
                args,
                cwd=working,
                input=prompt.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("dsh 超时，未采纳该次输出") from exc
        require(
            result.returncode == 0,
            f"dsh 退出码 {result.returncode}。请单独检查 dsh headless 配置。诊断内容可能含材料，未转录。",
        )
        answer = result.stdout.decode("utf-8")
        require(plain(answer), "dsh 返回空答复")
        return answer


def extract(work, confirm, timeout, *, no_title=False):
    from .pipeline import verify

    manifest, chunks = verify(work)
    for job in manifest["jobs"]:
        key = job["id"]
        output = work / "extract/responses" / (key + ".json")
        if output.exists():
            get_json(output, model=True)
            print("保留已存在的答复", key)
            continue
        print("处理", key, flush=True)
        answer = run(chunks[key][0], confirm, timeout, no_title=no_title)
        dump(output, parse_json(answer, model=True))


def batch(lab, model, settings, confirm, timeout=600, *, no_title=False):
    """Checkpoint each completed run. Never silently repeat or discard a failed arm."""
    from . import bench

    require(plain(model) and plain(settings), "请记录实际使用的模型版本和配置")
    if no_title:
        settings += " [--no-title]"
    clean_dir(lab)
    for folder in ("prompts", "answers"):
        clean_dir(lab / folder)
    plan = bench._open_seal(lab / "plan.json")
    require(bench._sources([lab / p for p in plan["roots"]]) == plan["sources"], "实验输入已变化")
    results = lab / "runs.csv"
    require(results.stat().st_nlink == 1, "runs.csv 不能是硬链接")
    table = list(csv.reader(io.StringIO(read(results).lstrip("\ufeff"))))
    require(
        table and table[0] == list(bench.COLUMNS) and all(len(row) == 4 for row in table[1:]),
        "实验记录结构异常",
    )
    require([r[0] for r in table[1:]] == sorted(plan["runs"]), "实验编号或顺序有变")
    pending = []
    for row in table[1:]:
        key = row[0]
        require(key.isascii() and key.isdigit(), "非法实验编号")
        q = read(lab / "prompts" / (key + ".txt"))
        require(digest(q) == plan["runs"][key]["digest"], "提示文件已变化")
        dest = lab / "answers" / (key + ".txt")
        if dest.exists():
            require(
                row[1:3] == [model, settings] and row[3] and plain(read(dest)),
                "已有结果与本轮模型或参数不符",
            )
        else:
            require(row[1:] == ["", "", ""] and not dest.is_symlink(), "已有记录缺答卷")
            pending.append((row, q, dest))
    for row, q, dest in pending:
        print("运行", row[0], flush=True)
        start = time.monotonic()
        answer = run(q, confirm, timeout, no_title=no_title)
        seconds = time.monotonic() - start
        save(dest, answer)
        row[1:] = [model, settings, f"{max(seconds, 0.000001):.6f}"]
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=lab, delete=False
        ) as tmp:
            csv.writer(tmp).writerows(table)
        os.replace(tmp.name, results)


def register(subs, portable=False):
    for cmd, help_text in (
        ("dsh-run", "用现有 dsh 配置处理一个任务"),
        ("dsh-extract", "让 dsh 分批提炼缺失的规范和范文答复"),
        ("dsh-bench", "独立会话执行 A/B 任务并记录计时"),
    ):
        if portable and cmd != "dsh-run":
            continue
        parser = subs.add_parser(cmd, help=help_text)
        parser.add_argument(
            "--confirm-route",
            action="store_true",
            required=True,
            help="确认 dsh 的模型路由、工具、自动标题请求和会话留存均可用于这些材料",
        )
        parser.add_argument("--timeout", type=int, default=600)
        parser.add_argument(
            "--no-title",
            action="store_true",
            help="使用临时 --patch 禁用兼容 dsh 的 session-title-llm，仍可能留存会话或有其他请求",
        )
        if cmd == "dsh-run":
            parser.add_argument("prompt", type=Path)
            parser.add_argument("output", type=Path)
            parser.set_defaults(func=run_file)
        elif cmd == "dsh-extract":
            parser.add_argument("work", type=Path)
            parser.set_defaults(
                func=lambda a: extract(a.work, a.confirm_route, a.timeout, no_title=a.no_title)
            )
        else:
            parser.add_argument("lab", type=Path)
            parser.add_argument("--model", required=True, help="如实记录当前配置，不切换模型")
            parser.add_argument("--settings", required=True, help="用于复现的参数记录，不含密钥")
            parser.set_defaults(
                func=lambda a: batch(
                    a.lab, a.model, a.settings, a.confirm_route, a.timeout, no_title=a.no_title
                )
            )


def run_file(args):
    require(not args.output.exists() and not args.output.is_symlink(), "请选择新答复文件")
    save(args.output, run(read(args.prompt), args.confirm_route, args.timeout, no_title=args.no_title))
