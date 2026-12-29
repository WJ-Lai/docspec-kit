"""Review a fixed pair of local documents and replay explicitly chosen edits."""

import base64
import difflib
import hashlib
import json
import os
import re
import unicodedata
from html import escape
from pathlib import Path
from xml.etree import ElementTree

from . import bounds, probes
from .common import clean_dir, digest, get_json, json_text, read, require, save
from .lint import compare, for_format
from .provenance import verify_draft


def _validate(text, fmt):
    """Validate supported structure. Return an XML signature for human review."""
    if "\x00" in text or fmt not in ("md", "xml"):
        raise ValueError("仅支持不含空字符的 UTF-8 Markdown 和 XML")
    if fmt == "xml":
        if "<!DOCTYPE" in text:
            raise ValueError("XML 暂不支持 DTD")
        declared = re.match(r"""^\ufeff?<\?xml\s+[^?]*?encoding\s*=\s*['"]([^'"]+)['"]""", text)
        if declared and declared[1].lower() != "utf-8":
            raise ValueError("XML 声明的编码与 UTF-8 导出格式不一致")
        try:
            document = ElementTree.fromstring(text)
        except ElementTree.ParseError as error:
            raise ValueError(f"无效 XML，{error}") from error
        return [(e.tag, len(e), e.attrib) for e in document.iter()]

    fence = ""
    for physical in bounds.physical_lines(text.removeprefix("\ufeff")):
        line = physical.rstrip("\r\n")
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)", line)
        if match:
            marker, tail = match.groups()
            if fence and marker.startswith(fence) and not tail.strip(" \t"):
                fence = ""
            elif not fence and not (marker.startswith("`") and "`" in tail):
                fence = marker
    if fence:
        raise ValueError("Markdown 顶层代码块围栏未闭合")


def _edits(left, right, guard=None):
    edits = []
    changes = bounds.bounded_edits(guard, left, right)
    if changes is None:
        changes = difflib.SequenceMatcher(None, left, right).get_opcodes()
    for kind, first, end, new_first, new_end in changes:
        if kind == "equal":
            continue
        entry = dict(
            kind=kind,
            start=first,
            end=end,
            candidate_start=new_first,
            before="".join(left[first:end]),
            after="".join(right[new_first:new_end]),
        )
        entry["id"] = f"C{len(edits) + 1:03d}-{digest(json_text(entry))[:10]}"
        edits.append(entry)
    return edits


def _instruction(rule):
    lines = [f"{rule['id']}　{rule['text']}"]
    if rule.get("scope"):
        lines.append(f"适用范围　{rule['scope']}　例外　{rule.get('exceptions', '未说明')}")
    ref = rule.get("source")
    if ref:
        lines.append(f"依据　{ref['file']} L{ref['line']}")
    if rule.get("quote"):
        lines.append(f"原文短引　{rule['quote']}")
    return "\n".join(lines)


def _grouped_checks(checks, manual_rules):
    """Index display groups by structured provenance, not by parsing model copy."""
    locations = {}
    for i, rule in enumerate(manual_rules):
        ref = rule.get("source")
        if ref:
            key = (ref["file"], ref["line"])
            locations.setdefault(key, []).append(i)
    if len(locations) == sum(map(len, locations.values())):
        return []
    groups = [
        dict(label=f"{file} L{line}", indices=indices) for (file, line), indices in locations.items()
    ]
    covered = {i for group in groups for i in group["indices"]}
    other = [i for i in range(len(checks)) if i not in covered]
    if other:
        groups.append(dict(label="其他核对项", indices=other, other=True))
    return groups


def _bundle(original, candidate, rules, fmt, reference, template, pack_sha, draft, guard=None):
    source = _validate(original, fmt) if original else None
    target = _validate(candidate, fmt)
    if draft and draft.get("guard"):
        require(guard is None or draft["guard"] == guard, "不能覆盖已关联的设计范围")
        guard = draft["guard"]
    bounds.validate(guard, original, fmt)
    issues = compare(original, candidate, rules, fmt)
    by_id = {r["id"]: r for r in rules}
    manual_rules = [by_id[key] for key in issues["manual"]]
    checks = [_instruction(r) for r in manual_rules]
    if pack_sha and not for_format(rules, fmt):
        checks.insert(0, f"所选模板对 {fmt} 没有适用规则。仅做基础格式检查，请核对规则覆盖范围。")
    if original and source != target:
        checks.append("XML 层级或属性变化。请核对标签、标识符、引用、复用及条件属性是否在允许范围内。")
    left, right = bounds.physical_lines(original), bounds.physical_lines(candidate)
    plan = dict(
        schema=2,
        format=fmt,
        template=template,
        pack_sha256=pack_sha,
        draft=draft,
        original_sha256=digest(original),
        candidate_sha256=digest(candidate),
        rules_sha256=digest(json_text(rules)),
        candidate_path=reference,
        changes=_edits(left, right, guard),
        issues=issues,
        manual=checks,
    )
    if any(r["id"].startswith("RAW-") for r in rules):
        plan["direct"] = True
    if guard:
        plan["guard"] = guard
        for change in plan["changes"]:
            reason = bounds.check_hunk(guard, original, fmt, change)
            if reason:
                change["outside"] = reason
        if guard.get("keep_xml_structure") and bounds.signature(original) != bounds.signature(
            candidate
        ):
            checks.append("候选稿中存在 XML 标记变化。请拒绝相关改动，导出前将重新比较所选结果。")
    groups = _grouped_checks(checks, manual_rules)
    if groups:
        plan["manual_groups"] = groups
    plan["review_id"] = digest(json_text(plan))
    md, html = _present(plan)
    patch = difflib.unified_diff(left, right, "original", "candidate")
    diff = "".join(s if s.endswith("\n") else s + "\n\\ No newline at end of file\n" for s in patch)
    return plan, {
        "changes.json": json_text(plan),
        "changes.diff": diff,
        "candidate.txt": candidate,
        "review.md": md,
        "review.html": html,
    }


def _blank(plan):
    decisions = dict.fromkeys((c["id"] for c in plan["changes"]), "pending")
    form = {"review_id": plan["review_id"], "decisions": decisions}
    if plan["manual"]:
        form["manual_checked"] = False
    return form


def review(
    original: str,
    candidate: str,
    rules: list[dict],
    fmt: str,
    output: Path,
    *,
    candidate_path: Path | None = None,
    template: str | None = None,
    pack_sha: str | None = None,
    guard: dict | None = None,
) -> dict:
    """Create a new offline review folder. Do not modify either input."""
    path = os.path.relpath(candidate_path, output) if candidate_path else None
    draft = verify_draft(candidate_path, candidate, original, fmt, template, pack_sha)
    plan, files = _bundle(original, candidate, rules, fmt, path, template, pack_sha, draft, guard)
    output.mkdir(parents=True, exist_ok=False)
    files["decisions.json"] = json_text(_blank(plan))
    for name, text in files.items():
        save(output / name, text)
    return plan


def _approved(plan, form):
    expected = _blank(plan)
    if form.keys() != expected.keys() or form["review_id"] != plan["review_id"]:
        raise ValueError("审批单与本次评审不匹配")
    answers = form["decisions"]
    if not isinstance(answers, dict) or answers.keys() != expected["decisions"].keys():
        raise ValueError("审批单有遗漏或未知变更编号")
    if any(x not in ("approve", "reject") for x in answers.values()):
        raise ValueError("尚有未决定的变更，请逐项选择 approve 或 reject")
    if plan["manual"] and form["manual_checked"] is not True:
        raise ValueError("存在人工核对项，完成后再将 manual_checked 设为 true")
    return {key for key, vote in answers.items() if vote == "approve"}


def apply(
    original: str,
    rules: list[dict],
    review_dir: Path,
    decisions: Path | None = None,
    *,
    template: str | None = None,
    pack_sha: str | None = None,
) -> str:
    """Recheck every artifact and compose a result only from the verified text."""
    clean_dir(review_dir)
    manifest = get_json(review_dir / "changes.json")
    if manifest.get("template") != template:
        raise ValueError("请用 --template 选择生成本次评审时使用的模板")
    fmt, path = manifest.get("format"), manifest.get("candidate_path")
    snapshot = read(review_dir / "candidate.txt")
    draft = manifest.get("draft")
    if draft is not None and not isinstance(draft, dict):
        raise ValueError("评审目录中的稿件记录无效")
    plan, frozen = _bundle(
        original, snapshot, rules, fmt, path, template, pack_sha, draft, manifest.get("guard")
    )
    for name, text in frozen.items():
        if read(review_dir / name) != text:
            raise ValueError(f"{name} 与当前原稿、候选稿或规则不符，请重新评审")
    selected = _approved(plan, get_json(decisions or review_dir / "decisions.json"))
    if path is not None and (not isinstance(path, str) or read(review_dir / path) != snapshot):
        raise ValueError("候选文件已变化，请重新评审")
    candidate_path = review_dir / path if path is not None else None
    if verify_draft(candidate_path, snapshot, original, fmt, template, pack_sha) != draft:
        raise ValueError("设计稿关联记录已变化，请重新评审")

    lines = bounds.physical_lines(original)
    # Walking backwards keeps original line coordinates valid even for deletions.
    for hunk in reversed(plan["changes"]):
        if hunk["id"] in selected:
            if hunk.get("outside"):
                raise ValueError(f"{hunk['id']} 超出授权范围，{hunk['outside']}")
            lines[hunk["start"] : hunk["end"]] = bounds.physical_lines(hunk["after"])
    result = "".join(lines)
    require(bounds.physical_lines(result) == lines, "所选改动合并了原有行边界，请重新拟稿并评审")
    shape = _validate(result, fmt)
    if fmt == "xml" and original and result not in (original, snapshot):
        prior = _validate(original, fmt)
        if shape != prior and prior == _validate(snapshot, fmt):
            raise ValueError("部分批准引入未展示的 XML 结构变化，请按所选内容重新拟稿并评审")
    if plan.get("guard", {}).get("keep_xml_structure"):
        require(
            bounds.signature(result) == bounds.signature(original), "所选改动更改了受保护的 XML 结构"
        )
    final = compare(original, result, rules, fmt)
    if fmt == "xml" and result not in (original, snapshot):
        # Do not silently accept a new advisory caused by combining choices.
        def child_points(report):
            return {
                (h["id"], h["line"], h["column"])
                for h in report["new"]
                if h.get("probe") in probes.STRUCTURAL
            }

        points = child_points(final)
        if points and points & child_points(compare(snapshot, result, rules, fmt)):
            raise ValueError("部分批准后出现新的子元素提醒，请按组合稿重新评审")
    problems = [
        f"{item['id']} 第 {item['line']} 行 {item['message']}"
        for item in final["new"]
        if item["severity"] == "error"
    ]
    if problems:
        raise ValueError("所选改动产生新增错误，已停止导出\n" + "\n".join(problems))
    return result


def _run(args):
    from .pipeline import load_pack, select

    original = read(args.original)
    pack = load_pack(args.work)
    rules = select(pack, args.template)
    pack_sha = digest(json_text(pack))
    if hasattr(args, "candidate"):
        xml = any(
            p.suffix.lower() in (".xml", ".dita", ".ditamap") for p in (args.original, args.candidate)
        )
        fmt = args.format or ("xml" if xml else "md")
        plan = review(
            original,
            read(args.candidate),
            rules,
            fmt,
            args.output_dir,
            candidate_path=args.candidate,
            template=args.template,
            pack_sha=pack_sha,
            guard=bounds.from_args(args, original, fmt),
        )
        print(f"请审阅 {len(plan['changes'])} 处改动，打开 {args.output_dir / 'review.html'}")
    else:
        approved = apply(
            original, rules, args.review_dir, args.decisions, template=args.template, pack_sha=pack_sha
        )
        save(args.output_file, approved)
        print(f"已生成本地副本 {args.output_file}")
    return 0


def register(subparsers):
    for mode, end, help_text in [
        ("review", ("candidate", "output_dir"), "逐处审阅原文与完整拟稿"),
        ("apply", ("review_dir", "output_file"), "只将批准的改动导出到新文件"),
    ]:
        parser = subparsers.add_parser(mode, help=help_text)
        for name in ("work", "original", *end):
            parser.add_argument(name, type=Path, metavar=name.upper())
        parser.add_argument("--template", metavar="NAME", help="选择模板适用的规则")
        if mode == "review":
            bounds.options(parser)
            parser.add_argument(
                "--format", choices=["md", "xml"], help="默认根据原稿和候选稿扩展名识别"
            )
        else:
            parser.add_argument("--decisions", type=Path, help="默认使用评审目录下的 decisions.json")
        parser.set_defaults(func=_run)


def _literal(text):
    # A quoted example may itself contain code fences or raw HTML.
    width = max([2] + [len(t) for t in re.findall(r"`+", text)]) + 1
    marker = "`" * width
    return marker + "text\n" + text + ("" if text.endswith("\n") else "\n") + marker


def _where(offset, excerpt):
    if not excerpt:
        return f"第 {offset} 行之后" if offset else "文首"
    size = len(bounds.physical_lines(excerpt))
    return f"第 {offset + 1} 行" if size == 1 else f"第 {offset + 1} 至 {offset + size} 行"


def _quoted(text):
    # Reveal zero-width and direction controls next to readable non-ASCII words.
    controls = {ord(c): json.dumps(c)[1:-1] for c in set(text) if unicodedata.category(c) == "Cf"}
    return json.dumps(text, ensure_ascii=False).translate(controls)


def _present(plan):
    rid = plan["review_id"]
    title = f"设计评审 · {len(plan['changes'])} 处改动"
    help_text = "请核对改动范围、产品事实、引用和表格列。导出审批单后，仍需在本地执行 apply。"
    md = [
        f"# {title}",
        rid,
        help_text,
        "在 decisions.json 中逐项填写 approve 或 reject。如有人工核对项，核对完毕后将 manual_checked 设为 true。",
    ]
    html = [f"<h1>{title}</h1><p>{help_text}</p>"]
    outside = sum(bool(item.get("outside")) for item in plan["changes"])
    errors = sum(x["severity"] == "error" for x in plan["issues"]["new"])
    counts = (
        f"越界 {outside} 处　新增错误 {errors} 处　其余提醒 {len(plan['issues']['new']) - errors} 处"
    )
    html.append(f'<div class="totals">{counts}</div>')
    md.append(counts)
    if plan.get("guard"):
        desc = bounds.describe(plan["guard"])
        html.append(f"<aside>{escape(desc)}</aside>")
        md.append(desc)
    direct = plan.get("direct", False)
    if direct:
        mode = "原文模式，未启用自动风格检查。请逐份核对正式规范。"
        html.append(f"<aside>{mode}</aside>")
        md.append(mode)
    elif plan["draft"] and plan["draft"].get("read_originals"):
        mode = "原文起草。模型读全部正式原文和选中范文，另按核准包检查。请确认原文与核准要求一致。"
        html.append(f"<aside>{mode}</aside>")
        md.append(mode)
    if plan["pack_sha256"]:
        version = ("原始材料版本　" if direct else "写作包版本　") + plan["pack_sha256"][:16]
        if plan["draft"] and plan["draft"].get("linked"):
            message = "已关联原稿、任务、产品依据和设计说明，导出前将复查版本。"
        elif plan["draft"]:
            message = "已关联设计说明。未关联任务和产品依据，请人工核对版本。"
        else:
            message = "独立候选稿。未关联任务、产品依据和设计说明，请人工核对版本。"
        md.extend([version, message])
        html.append(f"<p>{escape(version)}</p><p>{message}</p>")
    if plan["template"]:
        md.extend(["适用模板", _literal(plan["template"])])
        html.append(f"<p>适用模板　{escape(plan['template'])}</p>")
    if plan["draft"]:
        if plan["draft"].get("edits_only"):
            note = "模型仅回传变动行，已从关联原稿本地重建完整拟稿。请核对以下每处实际改动。"
            html.append(f"<aside>{note}</aside>")
            md.append(note)
        if plan["draft"].get("linked"):
            d = plan["draft"]
            require(
                all(isinstance(d.get(k), str) for k in ("task", "facts_file", "facts_sha256")),
                "缺少关联任务，请重新评审",
            )
            context = (
                d["task"]
                + "\n依据文件　"
                + d["facts_file"]
                + "（摘要前 16 位 "
                + d["facts_sha256"][:16]
                + "，请另开原文件核对）"
            )
            md.extend(["## 任务与依据", _literal(context)])
            html.append(f"<details><summary>任务与依据</summary><pre>{escape(context)}</pre></details>")
        note = plan["draft"].get("design")
        require(isinstance(note, str), "缺少已核对的设计说明，请重新评审")
        md.extend(["## 设计说明（模型拟稿）", _literal(note)])
        html.append(
            f"<details open><summary>设计说明（模型拟稿，需以产品依据核实）</summary><pre>{escape(note)}</pre></details>"
        )
    if plan["manual"] and "没有适用规则" in plan["manual"][0]:
        html.append("<aside>" + escape(plan["manual"][0]) + "</aside>")
    for key, category in (("new", "新增问题"), ("historical", "历史问题"), ("resolved", "拟解决问题")):
        found = plan["issues"][key]
        heading = f"{category} · {len(found)}"
        md.append(f"## {heading}")
        if found:
            rows = [
                f"{x['severity']}  {x['id']}  第 {x['line']} 行，第 {x['column']} 列  {x['message']}\n{x['sample']}"
                + ("  局部提醒，建议核对 " + x["suggestion"] if x.get("probe") else "")
                for x in found
            ]
            report = "\n\n".join(rows)
            md.append(_literal(report))
            if key != "new":
                html.append(
                    f"<details><summary>{heading}</summary><pre>{escape(report)}</pre></details>"
                )
                continue
            groups = {}
            for x, row in zip(found, rows):
                if x.get("verify_value"):
                    name = "先确认取值含义"
                elif x.get("probe"):
                    name = "局部提醒　" + x["message"]
                else:
                    name = ("新增错误　" if x["severity"] == "error" else "提醒　") + x["message"]
                groups.setdefault(name, []).append(row)
            for name, group in groups.items():
                opened = (
                    " open"
                    if name.startswith("新增错误") or (len(group) <= 3 and name != "先确认取值含义")
                    else ""
                )
                body = escape("\n\n".join(group))
                html.append(
                    f"<details{opened}><summary>{escape(name)} · {len(group)}</summary><pre>{body}</pre></details>"
                )
        elif key == "new" and not direct and not any("没有适用规则" in s for s in plan["manual"]):
            html.append("<p>已启用的检查未发现新增规范问题。请另行核对改动边界和人工项。</p>")

    for item in plan["changes"]:
        cid = item["id"]
        kind = {"replace": "修改", "delete": "删除", "insert": "新增"}[item["kind"]]
        md.append(f"## {kind} {cid}")
        if item.get("outside"):
            reason = "超出授权范围，请拒绝此项。" + item["outside"]
            md.append(reason)
            html.append(f"<aside>{escape(reason)}</aside>")
        html.append(
            f'<section><div class="tools"><h2>{kind} <code>{cid}</code></h2>'
            f'<div role="group" aria-label="{cid}">'
        )
        for value, label in (("pending", "待定"), ("approve", "批准"), ("reject", "拒绝")):
            checked = " checked" if value == "pending" else ""
            disabled = " disabled" if item.get("outside") and value == "approve" else ""
            html.append(
                f'<label><input type="radio" name="{cid}" value="{value}"{checked}{disabled}>{label}</label>'
            )
        html.append('</div></div><div class="compare">')
        raw = []
        for column, pos, caption in (("before", "start", "原文"), ("after", "candidate_start", "拟稿")):
            text = item[column]
            location = f"{caption} · {_where(item[pos], text)}"
            md.extend([location, _literal(text) if text else "（空）"])
            value = escape(text) if text else "<i>（空）</i>"
            html.append(f"<div><b>{location}</b><pre><span>{value}</span></pre></div>")
            raw.append(f"{caption}  {_quoted(text)}")
        exact = "\n".join(raw)
        html.append(
            f"</div><details><summary>查看空格与换行</summary><pre>{escape(exact)}</pre></details></section>"
        )
        md.append("逐字核对\n\n" + _literal(exact))

    if plan["manual"]:
        checklist = "\n\n".join(plan["manual"])
        md.extend(["## 人工核对项", _literal(checklist)])
        body = f"<pre>{escape(checklist)}</pre>"
        summary = f"完整人工核对清单 · {len(plan['manual'])} 项"
        if plan.get("manual_groups"):
            items = []
            total = 0
            for group in plan["manual_groups"]:
                text = "\n\n".join(plan["manual"][i] for i in group["indices"])
                items.append(
                    f"<details><summary>{escape(group['label'])} · {len(group['indices'])} 项</summary>"
                    f"<pre>{escape(text)}</pre></details>"
                )
                total += int(not group.get("other"))
            summary += f" · {total} 个来源位置"
            body = "".join(items)
        html.append(
            f"<aside><h2>人工核对项</h2><p>这些是适用要求，条数不代表发现了问题。</p>"
            f"<details><summary>{summary}</summary>{body}</details>"
            '<label><input type="checkbox" id="manual">我已按以上要求核对所选改动</label></aside>'
        )
    signature = base64.b64encode(hashlib.sha256(_JS.encode()).digest()).decode()
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{signature}'; base-uri 'none'; form-action 'none'">
<title>{title}</title><style>{_CSS}</style></head><body>
<header><div class="tools"><strong>DocSpec <code>{rid[:10]}</code></strong>
<output aria-live="polite"></output><button disabled>导出审批单</button></div></header>
<main data-id="{rid}"><noscript>本地脚本未运行，请改用 decisions.json。</noscript>
{"".join(html)}
<p>选择只保留在当前页面。刷新或关闭前请导出审批单。</p></main>
<script>{_JS}</script></body></html>"""
    return "\n\n".join(md) + "\n", page


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f8fbfe;color:#183049;font:16px/1.6 "Noto Sans SC",system-ui,sans-serif}
main,header .tools{max-width:1100px;margin:auto;padding:0 clamp(14px,4vw,46px)}
.tools{display:flex;align-items:center;gap:.6rem;justify-content:space-between;flex-wrap:wrap}
header{background:#19304a;color:white;position:sticky;top:0;z-index:1}
header .tools{padding-block:12px}output{margin-left:auto}
button{background:#a9f0da;border:0;color:#134249;border-radius:6px;padding:8px 16px;font:inherit;font-weight:700}
button:disabled{background:#d8e0e8;color:#45596c}button:enabled,summary,label{cursor:pointer}
:focus-visible{outline:3px solid #cc7a00;outline-offset:3px}
h1{font-size:clamp(25px,4vw,36px);margin:1em 0 .2em}h2{font-size:18px;margin:0}
p{margin:.35rem 0 1.2rem;color:#425b72;overflow-wrap:anywhere}summary{font-size:14px;color:#425b72}
details{margin-top:.6rem}code{font-size:.9em;font-weight:400}
.totals{padding:12px 16px;border-radius:6px;background:#e5eff6;color:#244860;font-weight:600;margin-bottom:1em}
details{background:#fff;border:1px solid #d6e1eb;border-radius:6px;padding:10px 14px;overflow-wrap:anywhere}
summary{font-size:15px;color:#144f62;font-weight:600}details[open]>summary{margin-bottom:.6em}
section{border-top:2px solid #d1dde8;margin-top:20px;padding-top:18px}
label{display:inline-flex;align-items:center;gap:7px;padding:8px;border-radius:6px}
input{accent-color:#00746c;flex:none;width:16px;height:16px;margin:0}
label:has(:checked){background:#d8e4f1;font-weight:600}
label:has([value=approve]:checked){background:#c5eee2;color:#005746}
label:has([value=reject]:checked){background:#ffdcca;color:#853c24}
.compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;margin-top:12px}
.compare div{padding:16px 18px;background:#fcedea}.compare div+div{background:#e1f5ec}
.compare b{font-size:14px;color:#933e25}.compare div+div b{color:#005b47}
pre{font:15px/1.7 "Sarasa Mono SC",ui-monospace,monospace;margin:.3em 0;unicode-bidi:plaintext;
white-space:pre-wrap;overflow-wrap:anywhere;tab-size:4}
aside{padding:16px 20px;background:#fff1d6;border-left:4px solid #b26100;color:#663900;margin:1.5em 0}
@media(max-width:650px){
.compare{grid-template-columns:minmax(0,1fr)}header code{display:none}
header .tools{padding-block:8px;font-size:14px}button{padding:8px}
section .tools{flex-direction:column;align-items:flex-start}}
"""

_JS = """
const button=document.querySelector('button'), manual=document.querySelector('#manual');
function update(){
  const decisions={};
  for (const input of document.querySelectorAll('input[type=radio]:checked')) decisions[input.name]=input.value;
  const pending=Object.values(decisions).filter(x=>x==='pending').length;
  const form={review_id:document.querySelector('main').dataset.id,decisions};
  if (manual) {
    manual.disabled=pending>0;
    form.manual_checked=manual.checked;
  }
  button.disabled=pending>0 || (manual && !manual.checked);
  document.querySelector('output').textContent=pending ? '待定 '+pending+' 处' : button.disabled ? '待人工核对' : '可导出';
  return form;
}
document.addEventListener('change',event=>{
  if (manual && event.target!==manual) manual.checked=false;
  update();
});
button.addEventListener('click',()=>{
  const data=update();
  if (button.disabled) return;
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  link.download='decisions.approved.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),10000);
});
update();
"""
