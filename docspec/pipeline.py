"""Create portable Skills from reviewed, traceable extractions."""

import json
import tempfile
from pathlib import Path

from . import probes, prompts
from .common import (
    assert_private,
    clean_dir,
    digest,
    dump,
    get_json,
    json_text,
    plain,
    read,
    require,
    save,
)

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
SKILL = "docspec-writing"
ACCEPTED = {".md", ".txt", ".xml", ".dita", ".ditamap"}


def init(work):
    work = Path(work)
    assert_private(work)
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("standards", "templates"):
        (work / "input" / name).mkdir(parents=True)
    save(work / ".gitignore", "*\n")
    quick(work)
    print(f"已创建 {work}，请把规范放入 input/standards，范文放入 input/templates。")


_QUICK = {"mode": "originals", "version": 1}


def quick(work):
    work = Path(work)
    assert_private(work)
    clean_dir(work)
    for name in ("standards", "templates"):
        clean_dir(work / "input" / name)
    dest = work / "quick"
    dest.mkdir(mode=0o700)
    save(dest / "SKILL.md", read(ROOT / "skills/docspec-quick/SKILL.md"))
    dump(dest / "mode.json", _QUICK)
    print(f"原文模式入口 {dest / 'SKILL.md'}，依赖本地 input 目录，不做自动风格检查。")


def _direct_pack(work):
    clean_dir(work)
    work = work.resolve()
    require(
        work.name == "quick"
        and not (work / "compiled.json").exists()
        and get_json(work / "mode.json") == _QUICK,
        "原文模式标记异常，不能代替正式包",
    )
    assert_private(work)
    rows = materials(work.parent)
    rules = []
    for item in rows:
        if item["kind"] == "standard":
            rules.append(
                dict(
                    id="RAW-" + digest(item["file"])[:12],
                    text="原文模式，按此份规范核对本次改动（未自动检查风格）",
                    severity="warning",
                    templates=["*"],
                    check={"kind": "manual"},
                    source={"file": item["file"], "line": 1},
                )
            )
    return dict(
        mode="originals",
        rules=rules,
        templates={r["key"]: [] for r in rows if r["kind"] == "template"},
        source_material=rows,
    )


CHECKED_INPUT = "原文起草。逐份核对正式规范，范文只作参考。评审另用核准包检查。规范冲突时列入待决事项。"


def _direct_material(rows, key, *, checked=False):
    selected = [r for r in rows if r["kind"] == "template" and r["key"] == key]
    require(len(selected) == 1, "未知模板，请使用 list 显示的模板键")
    data = {
        "使用说明": (
            CHECKED_INPUT
            if checked
            else "原文模式。逐份核对正式规范，未启用自动风格检查。范文只作参考。"
        ),
        "正式规范": [r for r in rows if r["kind"] == "standard"],
        "参考范文": selected[0],
    }
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


def materials(work):
    root = Path(work) / "input"
    clean_dir(root)
    result = []
    for name, kind in (("standards", "standard"), ("templates", "template")):
        part = root / name
        clean_dir(part)
        files = []
        for file in sorted(part.rglob("*")):
            require(not file.is_symlink(), f"不接受链接 {file.name}")
            if file.is_dir():
                continue
            if file.name in (".DS_Store", "Thumbs.db"):
                continue
            require(
                file.suffix.lower() in ACCEPTED and file.is_file(),
                f"不支持 {file.name}，先导出为 UTF-8 Markdown 或文本",
            )
            require(file.stat().st_nlink == 1, f"不接受硬链接 {file.name}")
            text = read(file).lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
            key = file.relative_to(part).with_suffix("").as_posix()
            require(
                plain(text) and all(c.isprintable() for c in key) and key != "*",
                f"材料为空或名称无效 {file.name}",
            )
            files.append(dict(kind=kind, key=key, file=file.relative_to(root).as_posix(), text=text))
        require(files, f"请先放入材料 {part}")
        require(len({x["key"].casefold() for x in files}) == len(files), f"{name} 有同名材料")
        result.extend(files)
    return result


def snippets(text, size):
    # Prefer heading/line boundaries. Split pathological single-line XML as a last resort.
    start = 0
    first = 1
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            for marker in ("\n#", "\n\n", "\n"):
                at = text.rfind(marker, start + size // 2, end)
                if at >= 0:
                    end = at + 1
                    break
        value = text[start:end]
        if value.strip():
            yield first, value
        start = end
        first += value.count("\n")


def plan(work, size, version=4):
    require(type(version) is int and version in (1, 2, 3, 4), "不支持的提炼清单版本")
    require(type(size) is int and 500 <= size <= 200000, "chunk-size 需在 500 到 200000 之间")
    source = materials(work)
    keys = [x["key"] for x in source if x["kind"] == "template"]
    jobs, chunks = [], {}
    for entry in source:
        for first, block in snippets(entry["text"], size):
            ident = f"part-{len(jobs) + 1:04d}"
            kind, filename = entry["kind"], entry["file"]
            body = prompts.extract_prompt(kind, filename, first, block, keys, version=version)
            jobs.append(
                dict(
                    id=ident,
                    kind=kind,
                    key=entry["key"],
                    file=filename,
                    first=first,
                    last=first + block.count("\n") - int(block.endswith("\n")),
                    prompt_sha=digest(body),
                )
            )
            chunks[ident] = (body, block)
    return {
        "version": version,
        "chunk_size": size,
        "source_sha": digest(json_text(source)),
        "jobs": jobs,
    }, chunks


def prepare(work, size=12000, *, version=4):
    work = Path(work)
    assert_private(work)
    manifest, chunks = plan(work, size, version=version)
    path = work / "extract"
    path.mkdir(exist_ok=False)
    (path / "responses").mkdir()
    for ident, (body, _) in chunks.items():
        save(path / "prompts" / (ident + ".txt"), body)
    dump(path / "manifest.json", manifest)
    print(f"已生成 {len(chunks)} 个提炼任务。逐份返回 responses/同名.json。")


def verify(work):
    path = Path(work) / "extract"
    for p in (path, path / "prompts", path / "responses"):
        clean_dir(p)
    saved = get_json(path / "manifest.json")
    current, chunks = plan(work, saved.get("chunk_size"), version=saved.get("version"))
    require(current == saved, "原材料或提炼清单已变化，请在新工作区重新准备。")
    for ident, (body, _) in chunks.items():
        require(read(path / "prompts" / (ident + ".txt")) == body, f"{ident} 提示文件已变化")
    return current, chunks


def string_list(items):
    return isinstance(items, list) and all(plain(x) for x in items)


def collect(work):
    work = Path(work)
    manifest, chunks = verify(work)
    items = {}
    for job in manifest["jobs"]:
        key = job["id"]
        items[key] = get_json(work / "extract/responses" / (key + ".json"), model=True)
    proposal = {"source_sha": manifest["source_sha"], "items": items}
    compile_review(proposal, manifest, chunks)
    if manifest["version"] >= 3:
        # Downgrade only a model's optional, context-dependent suggestion.
        # Retain original responses for inspection. Never change approved packs,
        # old extraction jobs, explicit hard checks or a human-edited proposal.
        for key, item in items.items():
            for i, rule in enumerate(item.get("rules", []), 1):
                if rule["check"].get("probe", {}).get("kind") == "ascii_punct":
                    rule["check"] = {"kind": "manual"}
                    rule.pop("examples")
                    note = f"{key} 第 {i} 条初次汇总时保留为人工标点规则，未启用 ascii_punct 局部提醒。可从原答复取回配置后用 trial 试跑。"
                    item["notes"] = (item.get("notes", "") + "\n" + note).strip()
                    print(note)
        compile_review(proposal, manifest, chunks)
    dump(work / "proposal.json", proposal)
    print("已生成 proposal.json。先对照原文核对规则范围、遗漏、例外和范文建议，再运行 inspect。")


def verify_examples(rule, ref):
    """Require a runnable pair for every declared format of a partial probe."""
    from .lint import lint, same_xml_parent

    if "probe" not in rule["check"]:
        require("examples" not in rule, f"{ref} 仅带 probe 的规则可写 examples")
        return
    samples = rule.get("examples")
    require(isinstance(samples, list) and 1 <= len(samples) <= 16, f"{ref} 需要 1～16 对 examples")
    covered = set()
    for i, row in enumerate(samples, 1):
        label = f"{ref} examples 第 {i} 对"
        require(
            isinstance(row, dict)
            and set(row) == {"format", "bad", "good"}
            and row["format"] in rule["formats"]
            and all(plain(row[k]) and len(row[k]) <= 2000 for k in ("bad", "good")),
            label + " 需要适用的 format 及各 2000 字符内的 bad、good 文稿",
        )
        fmt = row["format"]
        bad, good = (lint(row[k], [rule], fmt) for k in ("bad", "good"))
        require(
            len(bad) == 1 and bad[0]["id"] == rule["id"] and not good,
            label + " 未通过。bad 应仅命中一次，good 不应报警，XML 必须可解析",
        )
        if bad[0].get("probe") in probes.STRUCTURAL:
            where = bad[0]["xml_parent"]
            require(
                where["line"] == where["column"] == 1
                and same_xml_parent(row["bad"], row["good"], where["tag"]),
                label + " 请提供能独立解析的完整父元素正误例，保留父元素名与属性",
            )
        covered.add(fmt)
    require(covered == set(rule["formats"]), f"{ref} examples 必须覆盖该规则的每种格式")


def compile_review(proposal, manifest, chunks):
    from .lint import validate_check

    items = proposal.get("items")
    require(
        proposal.get("source_sha") == manifest["source_sha"]
        and isinstance(items, dict)
        and set(items) == set(chunks),
        "提案缺少材料、存在额外条目或来源已变化",
    )
    templates = {j["key"]: [] for j in manifest["jobs"] if j["kind"] == "template"}
    rules, notes, seen = [], [], set()
    for job in manifest["jobs"]:
        jid = job["id"]
        data = items[jid]
        ref = f"{jid} {job['file']} L{job['first']}-{job['last']}"
        require(
            isinstance(data, dict) and isinstance(data.get("notes", ""), str),
            f"{ref} 需要对象及字符串 notes",
        )
        if data.get("notes", "").strip():
            notes.append(f"{ref} {data['notes']}")
        template = job["kind"] == "template"
        allowed = (
            {"quote", "purpose", "advice", "sections", "notes"} if template else {"rules", "notes"}
        )
        require(set(data) <= allowed, f"{ref} 不支持额外字段 {set(data) - allowed}")
        entries = [data] if template else data.get("rules")
        require(
            isinstance(entries, list) and (entries or data.get("notes", "").strip()),
            f"{ref} 没有规则需在 notes 解释原因",
        )
        for index, item in enumerate(entries, 1):
            require(isinstance(item, dict), f"{ref} 第 {index} 条格式错误")
            quote = item.get("quote")
            block = chunks[jid][1]
            require(plain(quote) and quote in block, f"{ref} 第 {index} 条引文无法在本段定位")
            src = {
                "file": job["file"],
                "part": jid,
                "line": job["first"] + block[: block.index(quote)].count("\n"),
            }
            if template:
                require(
                    plain(item.get("purpose"))
                    and string_list(item.get("sections"))
                    and string_list(item.get("advice")),
                    f"{ref} 需要 purpose/sections/advice",
                )
                templates[job["key"]].append({**item, "source": src})
                continue
            fields = {
                "quote",
                "text",
                "scope",
                "exceptions",
                "severity",
                "check",
                "templates",
                "formats",
                "examples",
            }
            require(
                set(item) <= fields
                and all(plain(item.get(k)) for k in ("text", "scope", "exceptions"))
                and item.get("severity") in ("error", "warning"),
                f"{ref} 第 {index} 条缺字段或级别错误",
            )
            applies = item.get("templates", ["*"])
            require(
                string_list(applies)
                and (applies == ["*"] or (applies and set(applies) <= set(templates))),
                f"{ref} 第 {index} 条模板键不存在",
            )
            check = item.get("check")
            require(isinstance(check, dict), f"{ref} 未声明检查方式")
            try:
                validate_check(check)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{ref} 第 {index} 条 {exc}") from exc
            formats = item.get("formats", ["xml"] if check["kind"] == "xml_attr" else ["md", "xml"])
            require(
                string_list(formats)
                and formats
                and set(formats) <= {"md", "xml"}
                and (check["kind"] != "xml_attr" or formats == ["xml"])
                and (check.get("probe", {}).get("kind") not in probes.STRUCTURAL or formats == ["xml"])
                and ("xml_in" not in check or formats == ["xml"]),
                f"{ref} 格式范围错误",
            )
            key = digest(json_text([item, src]))[:12]
            identity = json_text([{k: v for k, v in item.items() if k != "examples"}, src])
            require(identity not in seen, f"{ref} 出现重复规则")
            seen.add(identity)
            rule = {**item, "formats": formats, "templates": applies, "id": "R-" + key, "source": src}
            verify_examples(rule, f"{ref} 第 {index} 条")
            rules.append(rule)
    require(rules, "尚未提取可供核对的规则")
    spacing = {}
    children = set()
    for rule in rules:
        op = rule["check"].get("probe", rule["check"])
        if op["kind"] in probes.STRUCTURAL:
            for template in templates if rule["templates"] == ["*"] else rule["templates"]:
                key = (template, op["tag"], op["kind"])
                require(
                    key not in children,
                    f"{template} <{op['tag']}> 子元素检查冲突或重复，请核对来源和适用范围",
                )
                children.add(key)
        if op["kind"] not in ("unit_space", "unit_gap"):
            continue
        for template in templates if rule["templates"] == ["*"] else rule["templates"]:
            for fmt in rule["formats"]:
                for unit in op.get("units", ["GB", "MB"]):
                    scope = (template, fmt, unit)
                    value = op.get("space", True)
                    if scope not in spacing:
                        spacing[scope] = (value, rule["id"], op["kind"])
                        continue
                    previous, origin, kind = spacing[scope]
                    require(
                        value == previous and op["kind"] == kind == "unit_space",
                        f"{template} {fmt} {unit} 空格要求冲突或重复检查 {origin} 与 {rule['id']}，请核对来源和适用范围",
                    )
    return {
        "version": 1,
        "source_sha": manifest["source_sha"],
        "proposal_sha": digest(json_text(proposal)),
        "rules": rules,
        "templates": templates,
        "notes": notes,
    }


def inspect(work):
    manifest, chunks = verify(work)
    return compile_review(get_json(Path(work) / "proposal.json"), manifest, chunks)


def show(pack):
    for r in pack["rules"]:
        s = r["source"]
        print(
            f"{r['id']} [{r['severity']} / {r['check']['kind']}] {r['text']}  ({s['file']} L{s['line']})"
        )
        print(
            f"  原文 {r['quote']!r}  范围 {r['scope']}  例外 {r['exceptions']}  模板 {r['templates']}"
        )
        print(f"  格式 {r['formats']}  检查 {r['check']}")
        if "examples" in r:
            print("  局部提醒，仍需人工核对。已验证", r["examples"])
    for key, segments in pack["templates"].items():
        print(f"范文 {key}，{len(segments)} 段")
        for s in segments:
            print(" ", s["purpose"], s["sections"], s["advice"])
            print(f"  依据 {s['source']['file']} L{s['source']['line']} {s['quote']!r}")
    for n in pack["notes"]:
        print("核对", n)
    print("人工确认 proposal.json 以及对应原文后，使用 --approve", pack["proposal_sha"][:16])


def write_skill(dest, pack):
    save(dest / "LICENSE", read(ROOT / "LICENSE"))
    dump(dest / "compiled.json", pack)
    save(dest / "compiled.sha256", digest(json_text(pack)) + "\n")
    skill_text = read(ROOT / "skills" / SKILL / "SKILL.md")
    lines = ["# 选取模板", "", "使用文件名对应的精确键。不要猜测相近版本。", ""]
    for key, segments in pack["templates"].items():
        lines.append(f"- {key}　{segments[0]['purpose']}")
    save(dest / "references/templates.md", "\n".join(lines) + "\n")
    for ref in ("checks.md", "review.md", "trial.md"):
        skill_text = skill_text.replace(f"](../../docs/{ref})", f"](references/{ref})")
        save(dest / "references" / ref, read(ROOT / "docs" / ref))
    save(dest / "SKILL.md", skill_text)
    portable = (
        "__init__",
        "common",
        "lint",
        "probes",
        "bounds",
        "cli",
        "pipeline",
        "prompts",
        "review",
        "trial",
        "driver",
        "provenance",
    )
    for src in [ROOT / "docspec.py", *(PACKAGE / (name + ".py") for name in portable)]:
        save(dest / "scripts" / src.relative_to(ROOT), read(src))


def build(work, approve):
    work = Path(work)
    assert_private(work)
    pack = inspect(work)
    require(approve == pack["proposal_sha"][:16], "未确认当前提案版本，请核对后运行 inspect。")
    folder = work / "pack"
    folder.mkdir(exist_ok=True)
    clean_dir(folder)
    require(not (folder / SKILL).exists(), "本版本已生成。请在新工作区制作下一版。")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        target = Path(temp) / SKILL
        write_skill(target, pack)
        target.rename(folder / SKILL)
    print("已生成", folder / SKILL)


def load_pack(work):
    work = Path(work)
    if (work / "mode.json").exists() or (work / "mode.json").is_symlink():
        return _direct_pack(work)
    portable = (work / "compiled.json").is_file() and (work / "SKILL.md").is_file()
    folder = work if portable else work / "pack" / SKILL
    clean_dir(folder)
    text = read(folder / "compiled.json")
    require(digest(text) == read(folder / "compiled.sha256").strip(), "资料包有变更，请重新构建。")
    pack = get_json(folder / "compiled.json")
    if not portable:
        require(inspect(work) == pack, "来源或提案已经更新，请重新构建。")
    return pack


def select(pack, template=None):
    if not template:
        require(
            all(r["templates"] == ["*"] for r in pack["rules"]),
            "存在专用规则，请用 --template 指定模板",
        )
        return pack["rules"]
    require(template in pack["templates"], f"未知模板 {template}，可用：{list(pack['templates'])}")
    return [r for r in pack["rules"] if r["templates"] == ["*"] or template in r["templates"]]


def load_rules(work, template=None):
    return select(load_pack(work), template)


def guidance(pack, key, case):
    """Suggest relevant mechanical patterns once. Run the full ruleset locally."""
    from .lint import for_format, triggered

    if pack.get("mode") == "originals":
        return _direct_material(pack["source_material"], key)

    selected = for_format(select(pack, key), case["format"])
    context = "\n".join(case[k] for k in ("task", "facts", "original"))
    manual, patterns = [], {}
    columns = ("id", "text", "scope", "exceptions", "severity")
    for r in selected:
        op = r["check"]
        kind = op["kind"]
        if kind == "manual":
            if triggered(op, context):
                manual.append([r[k] for k in columns])
            continue
        if kind == "forbid":
            where = "仅在 " + "、".join(op["xml_in"]) + " 文字块中" if "xml_in" in op else ""
            hints = [where + "禁用 " + op["term"]] if op["term"] in context else []
        elif kind == "unit_space":
            space = "一个半角空格" if op.get("space", True) else "不留空格"
            hints = [
                f"数字与 {unit} 间{space}" for unit in op.get("units", ["GB", "MB"]) if unit in context
            ]
        elif kind == "ascii_punct":
            hints = ["汉字旁不用 " + op.get("marks", ",")]
        elif kind == "caption_end":
            hints = ["图题表题末尾不用 " + op.get("marks", "。.")]
        else:
            hints = [f"<{op['tag']}> 需非空 {op['attr']} 属性"] if op["tag"] in context else []
        for hint in hints:
            if len(hint) <= 100:
                patterns.setdefault(hint, None)
    examples = [{k: s[k] for k in ("purpose", "sections", "advice")} for s in pack["templates"][key]]
    # One header, one JSON record per rule. Never rank or omit applicable manual
    # rows to meet an input ceiling. Keep free text inside JSON strings.
    return (
        json.dumps(
            {
                "人工判断列": columns,
                "人工判断": manual,
                "正文提示（节选，完整机械检查在本地运行）": list(patterns)[:16],
                "参考模板的写法（按需取舍）": examples,
                **(
                    {}
                    if selected
                    else {"覆盖缺口": "所选模板对本格式没有适用规则。请加入待决事项，先核对规则范围。"}
                ),
            },
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    )


def experiment_inputs(work, case, baseline="all"):
    pack = load_pack(work)
    require(not pack.get("mode"), "对照实验需要正式包工作区。原文组会自动按输入生成。")
    require(baseline in ("all", "selected"), "未知对照材料选项")
    rows = materials(work)
    return (
        prompts.task_prompt(case),
        _direct_material(rows, case["template"])
        if baseline == "selected"
        else json_text({"原始规范与范文": rows}),
        guidance(pack, case["template"], case),
    )


def approved_material(work, pack, template):
    """Never guess a source location, even for a portable pack beside its inputs."""
    require(
        not pack.get("mode") and not (Path(work) / "compiled.json").exists(),
        "--read-originals 需要已核准且保留原文的完整私有工作区",
    )
    rows = materials(Path(work))
    require(digest(json_text(rows)) == pack["source_sha"], "核准后原始材料已变化，请重新核对")
    return _direct_material(rows, template, checked=True)


def design(work, case, output, max_chars=None, *, read_originals=False):
    pack = load_pack(work)
    prefix = prompts.task_prompt(case) + "\n\n"
    compiled = guidance(pack, case["template"], case)
    material = compiled
    if read_originals or (not pack.get("mode") and not (Path(work) / "compiled.json").exists()):
        raw = approved_material(work, pack, case["template"])
        print(
            f"提炼材料任务 {len(prefix + compiled)} 字符，原文起草任务 {len(prefix + raw)} 字符"
            "（--read-originals）。两种方式均使用核准包评审。"
        )
        if read_originals:
            material = raw
    payload = prefix + material
    if max_chars is not None:
        require(
            type(max_chars) is int and 0 < max_chars and len(payload) <= max_chars,
            f"完整输入 {len(payload)} 字符，超出指定长度 {max_chars}。请按任务拆分或调整预算，未截断。",
        )
    save(output, payload)
    if pack.get("mode") == "originals":
        print(
            f"原文模式任务 {output}，共 {len(payload)} 字符。包含 {len(pack['rules'])} 份规范及一篇匹配范文，不做自动风格检查。"
        )
    elif read_originals:
        print(f"原文起草任务 {output}，共 {len(payload)} 字符。含全部正式规范与一篇范文。")
    else:
        print(
            f"已生成写作任务 {output}，共 {len(payload)} 字符，人工判断 {len(json.loads(material)['人工判断'])} 条。"
        )
    return digest(json_text(pack))


def unpack(answer, out, fmt="md", *, task=None):
    result = get_json(answer, model=True)
    only = bool(task and task.get("edits_only"))
    field = "edits" if only else "candidate"
    require(
        set(result) == {"design", field, "risks", "pending"}
        and plain(result["design"])
        and string_list(result["risks"])
        and string_list(result["pending"]),
        f"答复应包含 design、{field} 和数组 risks、pending。变动行答复须提供对应 --prompt",
    )
    blocked = bool(result["pending"])
    if only:
        from .bounds import assemble

        require(not blocked or result["edits"] == [], "有待决事项时请返回空 edits")
        candidate = "" if blocked else assemble(task["base_text"], fmt, task["guard"], result["edits"])
    else:
        candidate = result["candidate"]
    require(isinstance(candidate, str) and (plain(candidate) or blocked), "缺少候选全文")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    report = ["# 资料设计", "", result["design"]]
    for field, label in [("pending", "待决事项"), ("risks", "风险及依据")]:
        report += ["", "## " + label, ""] + (["- " + x for x in result[field]] or ["无"])
    name = "incomplete.txt" if blocked else "candidate." + fmt
    save(out / "design.md", "\n".join(report) + "\n")
    save(out / name, candidate)
    print(
        "有未决问题，仅输出不完整稿，补充依据后重新设计。"
        if blocked
        else "请核对设计稿，再发起本地评审。"
    )
    return blocked
