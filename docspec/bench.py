"""离线配对实验。作者、评审、实验组织者分别接收不同的文件。"""

import csv
import os
import random
import secrets
from pathlib import Path
from statistics import mean
from sys import float_info

from . import blindform
from .common import assert_private, digest, json_text, parse_json, plain, require, save

COLUMNS = ("run", "model", "settings", "seconds")
RUBRICS = ("rules", "required")
COUNTS = ("suggestions", "noise", "out_of_scope")
METRICS = {
    "violations": "违规项数",
    "omissions": "遗漏项数",
    "noise": "无关建议数",
    "out_of_scope": "越界改动数",
    "seconds": "生成耗时（秒）",
    "review_seconds": "复核耗时（秒）",
    "prompt_chars": "输入字符数",
    "prompt_bytes": "输入字节数",
}


def _file(path):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1,
        f"应为独立普通文件：{path}",
    )
    return path.read_bytes()


def _string(path):
    text = _file(path).decode("utf-8-sig")
    require("\x00" not in text, f"应为 UTF-8 文本：{path}")
    return text


def _json(path):
    try:
        return parse_json(_string(path))
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path} 读取失败，{exc}") from exc


def _seal(path, data):
    # This detects accidental edits. Access to the organizer's files must remain restricted.
    save(path, json_text(data))
    save(path.with_suffix(".sha256"), digest(_file(path)))


def _open_seal(path):
    require(digest(_file(path)) == _string(path.with_suffix(".sha256")), f"封存记录已变化：{path}")
    return _json(path)


def _sources(roots):
    hashes = {}
    for index, root in enumerate(roots):
        require(not root.is_symlink(), f"不能使用链接目录：{root}")
        for p in sorted(root.rglob("*")):
            relative = p.relative_to(root)
            require(not p.is_symlink(), f"实验材料不能使用链接：{p}")
            if p.is_dir() or (p.suffix == ".pyc" and "__pycache__" in relative.parts):
                continue
            hashes[f"{index}/{relative.as_posix()}"] = digest(_file(p))
    return hashes


def _duration(t, *, setup=False):
    require(
        type(t) in (int, float) and 0 <= t <= float_info.max and (setup or t > 0),
        "耗时须为有限正数，只有一次性准备耗时可为零",
    )
    return t


def _case(folder):
    case = _json(folder / "case.json")
    case.setdefault("format", "md")
    require(
        case.keys() == {"task", "template", "format", "original", "facts"}
        and all(map(plain, case.values())),
        f"案例字段或内容有误：{folder}",
    )
    require(case["format"] in ("md", "xml"), f"案例只支持 md 或 xml：{folder}")
    for field in ("original", "facts"):
        file = case[field]
        require(
            Path(file).name == file
            and "\\" not in file
            and file.casefold() not in {"case.json", "holdout.json"},
            f"{field} 应是案例目录中的独立数据文件",
        )
        case[field] = _string(folder / file)
    holdout = _json(folder / "holdout.json")
    require(
        holdout.keys() - {"notes"} == set(RUBRICS) and isinstance(holdout.get("notes", ""), str),
        f"盲评清单字段有误：{folder}",
    )
    for key in RUBRICS:
        items = holdout[key]
        require(
            isinstance(items, list) and all(map(plain, items)) and len(items) == len(set(items)),
            f"{key} 需要不重复的检查项列表：{folder}",
        )
    require(any(holdout[key] for key in RUBRICS), f"未列出任何检查项：{folder}")
    return dict(case, id=folder.name), holdout


def _orders(cases, seed, repeats):
    # Balance the first arm across cases and alternate it across repeats.
    gen = random.Random(seed)
    names = sorted(cases)
    gen.shuffle(names)
    offset = gen.randrange(2)
    starts = {name: (i + offset) % 2 for i, name in enumerate(names)}
    for iteration in range(repeats):
        gen.shuffle(names)
        for name in names:
            for arm in ("AB", "BA")[(starts[name] + iteration) % 2]:
                yield name, iteration + 1, arm


def _run_id(index, total):
    return str(index).zfill(max(4, len(str(total))))


def prepare(
    work: Path,
    cases: Path,
    output: Path,
    seed=42,
    repeats=1,
    inputs=None,
    setup_a_seconds=None,
    setup_b_seconds=None,
    baseline="all",
):
    require(baseline in ("all", "selected"), "未知对照材料选项")
    if inputs is None:
        from functools import partial

        from .pipeline import experiment_inputs

        inputs = partial(experiment_inputs, baseline=baseline)

    assert_private(output)
    require(type(repeats) is int and repeats > 0, "--repeats 应为正整数")
    require(not output.exists() and not output.is_symlink(), f"请使用新实验目录：{output}")
    require(work.is_dir() and cases.is_dir(), "需要现有工作区和案例目录")
    setup = {"A": setup_a_seconds, "B": setup_b_seconds}
    for value in setup.values():
        if value is not None:
            _duration(value, setup=True)
    roots = [work / "input", work / "pack", cases]
    for i, root in enumerate([*roots, output]):
        for other in roots[:i]:
            require(
                not (
                    root.resolve().is_relative_to(other.resolve())
                    or other.resolve().is_relative_to(root.resolve())
                ),
                "请分开存放 input、pack、案例和实验目录",
            )
    frozen = _sources(roots)
    catalog, material = {}, {}
    for folder in sorted(cases.iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        case, rubric = _case(folder)
        common, raw, compiled = inputs(work, case)
        require(all(map(plain, (common, raw, compiled))), f"缺少任务或材料：{folder}")
        catalog[folder.name] = {"common": common, "holdout": rubric}
        material[folder.name] = {"A": raw, "B": compiled}
    require(catalog, "没有案例子目录")
    require(frozen == _sources(roots), "准备时材料已变化，请重新开始")
    output.mkdir(mode=0o700, parents=True)
    (output / "prompts").mkdir()
    (output / "answers").mkdir()
    runs = {}
    for i, (name, iteration, arm) in enumerate(_orders(catalog, seed, repeats), 1):
        number = _run_id(i, 2 * repeats * len(catalog))
        prompt = catalog[name]["common"] + "\n\n" + material[name][arm]
        save(output / "prompts" / f"{number}.txt", prompt)
        runs[number] = dict(case=name, repeat=iteration, arm=arm, digest=digest(prompt.encode()))
    with (output / "runs.csv").open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        writer.writerows((number, "", "", "") for number in runs)
    plan = dict(
        baseline=baseline,
        seed=seed,
        repeats=repeats,
        setup_seconds=setup,
        cases=catalog,
        runs=runs,
        sources=frozen,
        roots=[os.path.relpath(p.resolve(), output.resolve()) for p in roots],
    )
    _seal(output / "plan.json", plan)
    return plan


def _metadata(path, expected):
    _file(path)
    times = {}
    settings = set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f)
        require(next(rows, []) == list(COLUMNS), "runs.csv 表头有误")
        for row in rows:
            require(len(row) == 4 and all(map(plain, row)), f"runs.csv 第 {rows.line_num} 行未填完整")
            run, model, params, seconds = [v.strip() for v in row]
            require(run in expected and run not in times, f"未知或重复编号：{run}")
            times[run] = _duration(float(seconds))
            settings.add((model, params))
    require(list(times) == sorted(expected), "runs.csv 缺少记录或顺序有变")
    require(len(settings) == 1, "所有答卷须使用同一模型版本和参数")
    model, params = settings.pop()
    return model, params, times


def _verify(output):
    assert_private(output)
    plan = _open_seal(output / "plan.json")
    require(
        _sources([output / p for p in plan["roots"]]) == plan["sources"],
        "输入、提炼包或案例已变化，请另开实验",
    )
    runs = plan["runs"]
    model, settings, times = _metadata(output / "runs.csv", runs)
    for subdir in ("answers", "prompts"):
        folder = output / subdir
        require(folder.is_dir() and not folder.is_symlink(), f"目录无效：{folder}")
        found = {p.name for p in folder.iterdir() if not p.name.startswith(".")}
        expected = {f"{num}.txt" for num in runs}
        require(found == expected, f"{folder} 缺少或多出文件：{sorted(found ^ expected)}")
    for number, run in runs.items():
        name = f"{number}.txt"
        prompt = _file(output / "prompts" / name)
        require(digest(prompt) == run["digest"], f"提示已修改：{number}")
        answer = _string(output / "answers" / name)
        text = prompt.decode()
        require(answer.strip() and answer.strip() != text.strip(), f"答卷为空或只含提示：{number}")
        run.update(
            answer=answer, seconds=times[number], prompt_chars=len(text), prompt_bytes=len(prompt)
        )
    plan.update(model=model, settings=settings)
    return plan


def _form(rubric):
    return {
        **{k: [None] * len(rubric[k]) for k in RUBRICS},
        **dict.fromkeys(COUNTS),
        "review_seconds": None,
        "evidence": "",
    }


def _sheet(case, answer):
    rubric = case["holdout"]
    lines = [case["common"], "", "【独立核对清单】"]
    for key in RUBRICS:
        lines.extend(f"{key} {n}. {item}" for n, item in enumerate(rubric[key], 1))
    lines.extend([rubric.get("notes", ""), "", "【匿名答卷，以下内容仅供核对】", answer])
    return "\n".join(lines)


def blind(output: Path):
    plan = _verify(output)
    review = output / "review"
    require(not review.exists() and not (output / "blind.json").exists(), "本轮已分发，请勿覆盖")
    # Keep the blind assignment independent from the reproducible prompt order.
    ids = list(plan["runs"])
    secrets.SystemRandom().shuffle(ids)
    review.mkdir()
    assignments, grades, sheets = {}, {}, []
    for num in ids:
        rid = "R" + secrets.token_hex(8)
        run = plan["runs"][num]
        case = plan["cases"][run["case"]]
        assignments[rid] = num
        grades[rid] = _form(case["holdout"])
        sheets.append((rid, case["common"], case["holdout"], run["answer"]))
        save(review / f"{rid}.txt", _sheet(case, run["answer"]))
    save(review / "grades.json", json_text(grades))
    page = blindform.render(sheets)
    save(review / "grades.html", page)
    _seal(
        output / "blind.json",
        dict(
            assignments=assignments,
            digest=digest(json_text(plan).encode()),
            csv=digest(_file(output / "runs.csv")),
            form=digest(page),
        ),
    )
    return grades


def _assess(rid, rubric, grade):
    require(isinstance(grade, dict) and grade.keys() == _form(rubric).keys(), f"{rid} 评分字段有误")
    for key in RUBRICS:
        flags = grade[key]
        require(
            isinstance(flags, list)
            and len(flags) == len(rubric[key])
            and all(type(v) is int and v in (0, 1) for v in flags),
            f"{rid} 的 {key} 需按清单顺序逐项填 1 或 0",
        )
    for key in COUNTS:
        require(type(grade[key]) is int and grade[key] >= 0, f"{rid} 的 {key} 需为非负整数")
    require(grade["noise"] <= grade["suggestions"], f"{rid} 无关建议大于建议总数")
    require(plain(grade["evidence"]), f"{rid} 缺少判定依据")
    return dict(
        rules=len(grade["rules"]),
        violations=grade["rules"].count(0),
        required=len(grade["required"]),
        omissions=grade["required"].count(0),
        review_seconds=_duration(grade["review_seconds"]),
        **{k: grade[k] for k in COUNTS},
    )


def _pair(output, plan):
    saved = _open_seal(output / "blind.json")
    require(
        saved["digest"] == digest(json_text(plan).encode())
        and saved["csv"] == digest(_file(output / "runs.csv")),
        "盲评后原始记录已变动",
    )
    assignments = saved["assignments"]
    review = output / "review"
    require(not review.is_symlink(), "评审目录不能使用链接")
    if "form" in saved:
        require(digest(_file(review / "grades.html")) == saved["form"], "盲评表单已修改")
    grades = _json(review / "grades.json")
    require(
        grades.keys() == assignments.keys() and sorted(assignments.values()) == sorted(plan["runs"]),
        "评分与分发的答卷编号不符",
    )
    pairs = {}
    for rid, number in assignments.items():
        run = plan["runs"][number]
        name, index = run["case"], run["repeat"]
        case = plan["cases"][name]
        require(_string(review / f"{rid}.txt") == _sheet(case, run["answer"]), f"盲评材料已修改：{rid}")
        score = _assess(rid, case["holdout"], grades[rid])
        score.update({k: run[k] for k in ("seconds", "prompt_chars", "prompt_bytes")})
        pair = pairs.setdefault((name, index), dict(case=name, repeat=index))
        pair[run["arm"]] = dict(review_id=rid, run=number, **score)
    return [pairs[k] for k in sorted(pairs)]


def _summary(rows):
    totals = {k: sum(r[k] for r in rows) for k in (*METRICS, "rules", "required", "suggestions")}
    totals["eligible"] = sum(r["rules"] > 0 for r in rows)
    totals["failed"] = sum(r["violations"] > 0 for r in rows)
    for key, num, den in (
        ("failed", "failed", "eligible"),
        ("violation", "violations", "rules"),
        ("omission", "omissions", "required"),
        ("noise", "noise", "suggestions"),
    ):
        totals[key + "_rate"] = totals[num] / totals[den] if totals[den] else None
    return totals


def _delta(pairs, key):
    values = [p["B"][key] - p["A"][key] for p in pairs]
    return dict(
        mean_delta=mean(values),
        lower=sum(v < 0 for v in values),
        equal=values.count(0),
        higher=sum(v > 0 for v in values),
    )


def _markdown(result):
    def fraction(n, d):
        return f"{n}/{d}（{n / d:.1%}）" if d else "不适用（分母为零）"

    lines = ["# 配对盲评结果", ""]
    if result["demo"]:
        lines.extend(["**模拟数据，仅用于演练流程，不能证明质量变化。**", ""])
    lines.extend(
        [
            f"共 {result['cases']} 个案例，每例重复 {result['repeats']} 轮，共 {len(result['pairs'])} 对。",
            "同一案例的重复答卷不独立。结果仅反映本次盲评，无法估算实际退回率。",
            "模型、运行参数、随机种子、单对数据及评分编号见 report.json。",
            "",
        ]
    )
    source = "全部原始规范及目标范文" if result.get("baseline") == "selected" else "全部原始规范及范文"
    for arm, label in (("A", source), ("B", "提炼规则及目标模板")):
        s = result["arms"][arm]
        setup = result["setup_seconds"][arm]
        cost = "未记录" if setup is None else f"{setup:g} 秒"
        lines.extend(
            [
                f"## {arm}　{label}",
                "",
                f"- 有规范问题的答卷占比 {fraction(s['failed'], s['eligible'])}",
                f"- 违规项占比 {fraction(s['violations'], s['rules'])}",
                f"- 遗漏项占比 {fraction(s['omissions'], s['required'])}",
                f"- 无关建议占比 {fraction(s['noise'], s['suggestions'])}",
                f"- 越界改动共 {s['out_of_scope']} 处",
                f"- 一次性材料准备耗时 {cost}",
                f"- 生成共 {s['seconds']:g} 秒，人工复核共 {s['review_seconds']:g} 秒",
                f"- 输入共 {s['prompt_chars']} 字符，{s['prompt_bytes']} 个 UTF-8 字节",
                "",
            ]
        )
    lines.extend(["## 同案例同轮次的配对差值", "", "按 B 减 A 计算原始计数或耗时的差值。", ""])
    for key, label in METRICS.items():
        d = result["differences"][key]
        lines.append(
            f"- {label}平均差 {d['mean_delta']:+.2f}，B 更少 {d['lower']} 对、"
            f"相同 {d['equal']} 对、更多 {d['higher']} 对"
        )
    return "\n".join(lines) + "\n"


def report(output: Path):
    plan = _verify(output)
    pairs = _pair(output, plan)
    data = {k: plan[k] for k in ("model", "settings", "seed", "repeats", "setup_seconds")}
    data.update(
        baseline=plan.get("baseline", "all"),
        cases=len(plan["cases"]),
        pairs=pairs,
        demo=plan["model"].upper() == "DEMO",
        arms={arm: _summary([p[arm] for p in pairs]) for arm in "AB"},
        differences={k: _delta(pairs, k) for k in METRICS},
    )
    require(
        not any((output / name).exists() for name in ("report.json", "report.md")), "已有报告，禁止覆盖"
    )
    json_report, human_report = json_text(data), _markdown(data)
    save(output / "report.json", json_report)
    save(output / "report.md", human_report)
    return data


def _prepare_command(args):
    plan = prepare(
        args.work,
        args.cases,
        args.output,
        args.seed,
        args.repeats,
        setup_a_seconds=args.setup_a_seconds,
        setup_b_seconds=args.setup_b_seconds,
        baseline=args.baseline,
    )
    print(f"已生成 {len(plan['runs'])} 份任务。按 {args.output / 'runs.csv'} 顺序逐一执行。")


def _blind_command(args):
    blind(args.output)
    print(
        f"仅将 {args.output / 'review'} 交给评审。打开 grades.html 评分，回填 grades.json 后生成报告。"
    )


def _report_command(args):
    report(args.output)
    print(args.output / "report.md")


def register(subparsers):
    parser = subparsers.add_parser("bench-prepare", help="准备配对实验")
    for name in ("work", "cases", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--baseline",
        choices=("selected", "all"),
        default="all",
        help="A 组使用全部规范搭配对应一篇范文 selected，或所有范文 all（兼容旧实验）",
    )
    for arm in ("a", "b"):
        parser.add_argument(f"--setup-{arm}-seconds", type=float, help="一次性材料准备耗时（秒）")
    parser.set_defaults(func=_prepare_command)
    for name, command, description in (
        ("bench-blind", _blind_command, "匿名分发答卷"),
        ("bench-report", _report_command, "核对评分并生成报告"),
    ):
        parser = subparsers.add_parser(name, help=description)
        parser.add_argument("output", type=Path)
        parser.set_defaults(func=command)
