"""Local version links. Only tool-generated metadata refers to local files."""

import json
import os
from pathlib import Path

from . import bounds
from .common import digest, dump, parse_json, plain, read, require
from .prompts import task_prompt


def task_file(prompt):
    return prompt.with_name(prompt.name + ".task.json")


def _relative(path, folder):
    return Path(os.path.relpath(path, folder)).as_posix()


def _linked(folder, name):
    require(plain(name) and not Path(name).anchor, "关联文件必须使用相对路径")
    return folder / name


def record_task(args, fmt, pack_sha):
    """Store relative references and hashes only. Keep this file local."""
    prompt = args.out
    data = read(prompt)
    original, facts = read(args.original), read(args.facts)
    case = dict(task=args.task, original=original, facts=facts, template=args.template, format=fmt)
    guard = bounds.from_args(args, original, fmt)
    if guard:
        case["guard"] = guard
    if args.edits_only:
        case["edits_only"] = True
    require(data.startswith(task_prompt(case) + "\n\n"), "生成任务时原稿或事实变化，请重新设计")
    dump(
        task_file(prompt),
        dict(
            schema=1,
            guard=guard,
            **({"edits_only": True} if args.edits_only else {}),
            format=fmt,
            template=args.template,
            pack_sha256=pack_sha,
            prompt_sha256=digest(data),
            original=_relative(args.original, prompt.parent),
            original_sha256=digest(original),
            facts=_relative(args.facts, prompt.parent),
            facts_sha256=digest(facts),
            **(
                {"source_work": _relative(args.work, prompt.parent)}
                if getattr(args, "read_originals", False)
                else {}
            ),
        ),
    )


def validate_prompt(prompt, fmt):
    """Check before creating the draft directory and again at each transition."""
    if prompt is None:
        return None, None
    from . import pipeline

    raw = read(task_file(prompt))
    task = parse_json(raw)
    require(
        task.get("schema") == 1
        and task.get("format") == fmt
        and plain(task.get("template"))
        and plain(task.get("pack_sha256")),
        "关联任务的格式或版本不符，请核对 --prompt 和 --format",
    )
    payload = read(prompt)
    require(task.get("prompt_sha256") == digest(payload), "任务提示已变化，请重新设计")
    if "source_work" in task:
        from .common import json_text

        work = _linked(prompt.parent, task["source_work"])
        pack = pipeline.load_pack(work)
        require(digest(json_text(pack)) == task["pack_sha256"], "起草时的核准包已变化")
        source_text = pipeline.approved_material(work, pack, task["template"])
        require(payload.endswith("\n\n" + source_text), "原文起草材料不符，请重新设计")
    _, marker, body = payload.partition("任务及事实依据\n\n")
    require(marker, "无法识别任务提示")
    definition, end = json.JSONDecoder().raw_decode(body)
    require(isinstance(definition, dict), "任务依据需为对象")
    supplied = parse_json(body[end:])
    require(
        (supplied.get("使用说明") == pipeline.CHECKED_INPUT) == ("source_work" in task),
        "原文起草记录缺失或与实际任务不符，请重新设计",
    )
    require(
        definition.get("template") == task["template"]
        and definition.get("format") == fmt
        and plain(definition.get("task")),
        "任务记录与提示中的手册、任务或格式不符",
    )
    for key, title in (("original", "原稿"), ("facts", "产品依据")):
        path = _linked(prompt.parent, task.get(key))
        actual = read(path)
        require(
            task.get(key + "_sha256") == digest(actual) and definition.get(key) == actual,
            f"{title}已变化，请重新设计",
        )
    if task.get("guard") is not None:
        original = read(_linked(prompt.parent, task["original"]))
        bounds.validate(task["guard"], original, fmt)
    expected = bounds.describe(task["guard"]) if task.get("guard") else None
    require(definition.get("改动边界") == expected, "任务记录与提示中的改动边界不一致")
    if "edits_only" in task:
        require(
            task["edits_only"] is True and definition.get("答复形式") == "只返回变动行",
            "答复形式与原任务不一致",
        )
        bounds.validate_assembly(definition["original"], fmt, task.get("guard"))
        task["base_text"] = definition["original"]
    else:
        require("答复形式" not in definition, "任务记录缺少答复形式")
    return {**task, "instruction": definition["task"]}, digest(raw)


def record_draft(out, prompt, blocked, fmt, *, expected=None):
    _, task_sha = validate_prompt(prompt, fmt)
    require(task_sha == expected, "拆分期间任务材料发生变化，请重新生成")
    name = "incomplete.txt" if blocked else "candidate." + fmt
    dump(
        out / "draft.json",
        dict(
            schema=1,
            format=fmt,
            blocked=blocked,
            candidate_sha256=digest(read(out / name)),
            design_sha256=digest(read(out / "design.md")),
            prompt=_relative(prompt, out) if prompt is not None else None,
            task_sha256=task_sha,
        ),
    )


def verify_draft(path, candidate, original, fmt, template, pack_sha):
    """A manually supplied candidate can be reviewed without a model task."""
    if path is None:
        return None
    folder = path.parent
    require(path.name.casefold() != "incomplete.txt", "有未决问题，请补充依据后重新设计")
    marker = folder / "draft.json"
    if not marker.exists() and not marker.is_symlink():
        require(
            not (path.name in ("candidate.md", "candidate.xml") and (folder / "design.md").exists()),
            "缺少 draft.json，请重新拆分答复",
        )
        return None
    raw = read(marker)
    draft = parse_json(raw)
    design = read(folder / "design.md")
    require(draft.get("blocked") is False, "有未决问题，请补充依据后重新设计")
    require(
        draft.get("schema") == 1
        and draft.get("format") == fmt
        and path.name == "candidate." + fmt
        and draft.get("candidate_sha256") == digest(candidate)
        and draft.get("design_sha256") == digest(design),
        "候选稿、格式或设计说明与拆分答复时不符，请重新设计",
    )
    linked = draft.get("prompt") is not None
    require("prompt" in draft and "task_sha256" in draft, "缺少稿件关联记录")
    if linked:
        task, task_sha = validate_prompt(_linked(folder, draft["prompt"]), fmt)
        require(
            task_sha == draft["task_sha256"]
            and task["original_sha256"] == digest(original)
            and task["template"] == template
            and task["pack_sha256"] == pack_sha,
            "原稿、任务、模板或资料包与设计时不符，请核对后重新评审",
        )
    else:
        require(draft["task_sha256"] is None, "缺少关联的任务提示")
    result = dict(draft_sha256=digest(raw), linked=linked, design=design)
    if linked:
        result.update(
            task=task["instruction"],
            facts_file=Path(task["facts"]).name,
            facts_sha256=task["facts_sha256"],
        )
    if linked and task.get("guard"):
        result["guard"] = task["guard"]
    if linked and "source_work" in task:
        result["read_originals"] = True
    if linked and task.get("edits_only"):
        result["edits_only"] = True
    return result
