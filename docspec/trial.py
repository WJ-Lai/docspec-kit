"""Run an unapproved proposal or a portable pack against separate author examples."""

import re
import tempfile
from html import escape
from pathlib import Path

from . import lint, pipeline, probes, review
from .common import assert_output, dump, get_json, plain, read, require, save

_FIELDS = {"id", "kind", "template", "format", "before", "bad", "good", "target"}
_SUPPORTED = (set(lint._OPTIONS) - {"manual"}) | set(probes._FIELDS)


def _lf(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _name(rule):
    op = rule["check"]
    return op.get("probe", op)["kind"]


def _change_only_at_hit(bad, good, pos, hit, kind, limit):
    """Count a hit only if the matched source is completely inside the target.

    Decline to score discontinuous mixed text or entity expansions, where the
    raw XML offset alone is insufficient to reconstruct the source range.
    """
    value = hit["match"]
    if kind == "xml_attr":
        tag = re.match(r"""<(?:[^'"><]|"[^"]*"|'[^']*')+>""", bad[pos:])
        if not tag:
            return False
        value = tag[0]
    if not bad.startswith(value, pos) or pos + len(value) > limit:
        return False
    if kind in ("unit_gap", "quantity_group", "time_colon"):
        return good == bad[:pos] + hit["suggestion"] + bad[pos + len(value) :]
    head, tail = bad[:pos], bad[pos + len(value) :]
    return len(good) >= len(head) + len(tail) and good.startswith(head) and good.endswith(tail)


def _repaired_parent(case, hit, rules):
    # Compare the original characters outside the target, including CR and LF.
    head, separator, tail = case["bad"].partition(case["target"])
    good = case["good"]
    parent = hit["xml_parent"]
    prefix = _lf(head)
    if (
        not separator
        or prefix.count("\n") + 1 != parent["line"]
        or len(prefix) - prefix.rfind("\n") != parent["column"]
        or len(good) <= len(head) + len(tail)
        or not good.startswith(head)
        or not good.endswith(tail)
    ):
        return False
    changed = good[len(head) : len(good) - len(tail)]
    if not lint.same_xml_parent(separator, changed, parent["tag"]):
        return False
    # A bad parent in the proposed correction might be paired with a similar
    # historical one. Check the corrected element independently of that history.
    rule = next(r for r in rules if r["id"] == hit["id"])
    return not lint.lint(changed, [rule], "xml")


def _run_case(pack, c):
    require(isinstance(c, dict) and set(c) == _FIELDS, "案例字段不完整或有未知字段")
    require(
        all(plain(c[k]) for k in _FIELDS - {"before"}) and isinstance(c["before"], str),
        "案例字段应为文字，只有 before 可为空",
    )
    require(c["format"] in ("md", "xml") and c["kind"] in _SUPPORTED, "未知检查类别或格式")
    before, bad, good, target = (_lf(c[k]) for k in ("before", "bad", "good", "target"))
    fmt = c["format"]
    start = bad.find(target)
    require(
        start >= 0 and bad.find(target, start + 1) < 0 and len(target) <= 160 and bad != good,
        f"{c['id']} 请为不同的正误稿指定唯一且不超过 160 字符的 target",
    )
    for value in (before, bad, good):
        if value:
            review._validate(value, fmt)
    rules = lint.for_format(pipeline.select(pack, c["template"]), fmt)
    names = {r["id"]: _name(r) for r in rules}
    known = {bad.strip()}
    if c["kind"] in probes.STRUCTURAL:
        # A parent used to configure this probe is still the same sample
        # when placed inside a different topic or section.
        known.add(target.strip())
    reused = any(
        _lf(x["bad"]).strip() in known
        for rule in pack["rules"]
        for x in rule.get("examples", [])
        if x["format"] == fmt
    )
    error_result, clean_result = [lint.compare(before, v, rules, fmt) for v in (bad, good)]
    found, noise = error_result["new"], clean_result["new"]
    for h in found + noise:
        require(h["id"] != "XML_PARSE", "试跑文稿格式不支持")
    offsets = [0] + [i + 1 for i, ch in enumerate(bad) if ch == "\n"]
    target_hits = [
        h
        for h in found
        if names[h["id"]] == c["kind"]
        and start <= offsets[h["line"] - 1] + h["column"] - 1 < start + len(target)
    ]
    issues = []
    if reused:
        issues.append("复用了提炼阶段示例，不能独立计分")
    if c["kind"] not in names.values():
        issues.append("所选手册与格式未覆盖此类检查")
    elif not target_hits:
        issues.append("目标位置未收到对应提醒")
    elif any(h.get("verify_value") for h in target_hits):
        issues.append("取值需人工判定，尚不能给出明确建议")
    elif len(target_hits) == 1:
        hit = target_hits[0]
        pos = offsets[hit["line"] - 1] + hit["column"] - 1
        repaired = (
            _repaired_parent(c, hit, rules)
            if c["kind"] in probes.STRUCTURAL
            else _change_only_at_hit(bad, good, pos, hit, c["kind"], start + len(target))
        )
        if not repaired:
            issues.append("目标未完整覆盖命中，或两稿差异不止此处预期修正")
    if len(found) > len(target_hits) or len(target_hits) > 1:
        issues.append("错误稿另有新增或重复提醒")
    if noise:
        issues.append("合规稿出现新增提醒")

    def history(report):
        return sorted((h["id"], h["match"], bool(h.get("verify_value"))) for h in report["historical"])

    if history(error_result) != history(clean_result):
        issues.append("两稿的历史问题不一致，请核对位置和语境")
    return {
        **c,
        "pass": not issues,
        "reason": "。".join(issues) if issues else "只在错误稿的目标位置提醒一次",
        "reused": reused,
        "bad_hits": found,
        "good_hits": noise,
        "bad_history": error_result["historical"],
        "good_history": clean_result["historical"],
    }


def _document(pack, candidate, template, original, fmt):
    require(plain(template), "请指定试跑手册 --template")
    fmt = fmt or (
        "xml"
        if any(f and f.suffix.lower() in (".dita", ".xml", ".ditamap") for f in (original, candidate))
        else "md"
    )
    old, new = (read(original) if original else ""), read(candidate)
    if old:
        review._validate(old, fmt)
    review._validate(new, fmt)
    rules = lint.for_format(pipeline.select(pack, template), fmt)
    result = lint.compare(old, new, rules, fmt)
    require(
        all(
            h["id"] != "XML_PARSE" for group in ("new", "historical", "resolved") for h in result[group]
        ),
        "不支持该 XML 文档",
    )
    coverage = dict(
        applicable=len(rules),
        automatic=sum(r["check"]["kind"] != "manual" for r in rules),
        partial=sum("probe" in r["check"] for r in rules),
        manual=len(result["manual"]),
    )
    return dict(
        template=template,
        format=fmt,
        coverage=coverage,
        result=result,
        rules={
            r["id"]: {
                key: r[key] for key in ("text", "source", "scope", "exceptions", "check", "severity")
            }
            for r in rules
        },
    )


def _controls(pack, rows, cases):
    """Check already acceptable drafts separately. Silence can mean no coverage."""
    seen = {r["id"] for r in cases}
    used = {(r["format"], _lf(r["good"]).strip()) for r in cases}
    examples = {
        (x["format"], _lf(x[side]).strip())
        for rule in pack["rules"]
        for x in rule.get("examples", [])
        for side in ("bad", "good")
    }
    controls = []
    for c in rows:
        require(
            isinstance(c, dict)
            and set(c) == {"id", "format", "kind", "template", "before", "good", "why"}
            and all(plain(c[k]) for k in c if k != "before")
            and isinstance(c["before"], str),
            "合规稿需有 id、format、kind、template、before、good 和保留理由 why",
        )
        fmt = c["format"]
        require(fmt in ("md", "xml") and c["kind"] in _SUPPORTED, "合规稿的检查类别或格式无效")
        old, text = _lf(c["before"]), _lf(c["good"])
        key = (fmt, text.strip())
        require(
            c["id"] not in seen and key not in used and key not in examples and text != old,
            "题号或合规稿重复，沿用了提炼样例，或没有新增内容",
        )
        seen.add(c["id"])
        used.add(key)
        if old:
            review._validate(old, fmt)
        review._validate(text, fmt)
        rules = lint.for_format(pipeline.select(pack, c["template"]), fmt)
        names = [r["id"] for r in rules if _name(r) == c["kind"]]
        result = lint.compare(old, text, rules, fmt)
        require(all(h["id"] != "XML_PARSE" for h in result["new"]), "合规稿 XML 不受支持")
        controls.append({**c, "coverage": names, "new": result["new"], "history": result["historical"]})
    return controls, dict(
        total=len(controls),
        uncovered=sum(not row["coverage"] for row in controls),
        flagged=sum(bool(row["new"]) for row in controls),
        alerts=sum(len(row["new"]) for row in controls),
    )


def run(work, out, *, candidate=None, template=None, original=None, fmt=None, cases=None):
    work, out = Path(work), Path(out)
    assert_output(work, out)
    require(not out.exists() and not out.is_symlink(), "请为试跑指定新的输出目录")
    require(cases or candidate, "至少提供 --cases 或 --candidate")
    require(
        candidate or not (original or template or fmt),
        "未提供 --candidate。独立案例要在 JSON 中逐题写明模板与格式",
    )
    portable = (work / "compiled.json").is_file()
    require(
        not (work / "mode.json").exists(), "原文模式没有已提炼规则。请使用提案工作区或已生成的写作包"
    )
    pack = pipeline.load_pack(work) if portable else pipeline.inspect(work)
    report = dict(
        stage="pack" if portable else "proposal",
        proposal_sha=pack["proposal_sha"],
        cases=[],
        passed=None,
        document=None,
    )
    if cases:
        obj = get_json(cases)
        rows = obj.get("cases", [])
        controls = obj.get("controls", [])
        require(
            set(obj) <= {"cases", "controls"}
            and isinstance(rows, list)
            and isinstance(controls, list)
            and (rows or controls),
            "需要包含非空 cases 或 controls 数组的对象",
        )
        seen = set()
        questions = set()
        for c in rows:
            result = _run_case(pack, c)
            require(result["id"] not in seen, "案例编号重复")
            seen.add(result["id"])
            content = (c["template"], c["format"], c["kind"], _lf(c["bad"]).strip())
            if content in questions:
                result["pass"] = False
                result["reason"] = "本批重复错误稿，不重复计分"
            questions.add(content)
            report["cases"].append(result)
        if rows:
            report["passed"] = sum(r["pass"] for r in report["cases"])
        if controls:
            report["controls"], report["control_summary"] = _controls(pack, controls, report["cases"])
    if candidate:
        report["document"] = _document(pack, candidate, template, original, fmt)
    html = render(report)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as staging:
        folder = Path(staging) / "report"
        dump(folder / "trial.json", report)
        save(folder / "trial.html", html)
        folder.rename(out)
    return report


def register(command):
    p = command("trial", "试跑提案或便携包，检查单份拟稿或独立正误例", _main)
    for name, label in (
        ("cases", "独立正误例 JSON"),
        ("original", "可选原稿"),
        ("candidate", "本次拟稿"),
    ):
        p.add_argument("--" + name, type=Path, help=label)
    p.add_argument("--template", help="拟稿模板键")
    p.add_argument("--format", choices=("xml", "md"))
    p.add_argument("--out", required=True, type=Path, help="新的输出目录")


def _main(args):
    r = run(
        args.work,
        args.out,
        candidate=args.candidate,
        template=args.template,
        original=args.original,
        fmt=args.format,
        cases=args.cases,
    )
    if r["cases"]:
        print(f"独立用例通过 {r['passed']} / {len(r['cases'])}。未验证全套规范。")
    control = r.get("control_summary")
    if control:
        print(_summary(control))
    if r["document"]:
        i = r["document"]["result"]
        print(
            f"拟稿新增 {len(i['new'])} 处，历史 {len(i['historical'])} 处。没有标准答案，不能计算准确率。"
        )
    print("只读试跑结果", args.out / "trial.html")
    failed = r["passed"] is not None and r["passed"] != len(r["cases"])
    return int(failed or bool(control and (control["flagged"] or control["uncovered"])))


_STYLE = """
*{box-sizing:border-box} body{margin:0;background:#f2f6f7;color:#143249;font:16px/1.65 system-ui,sans-serif}
header{background:#143249;color:white;padding:28px 0} main,header div{max-width:960px;margin:auto;padding:0 20px;overflow-wrap:anywhere}
header small{color:#8ce2d0}h1,h2,h3,p{margin:.35em 0}h1{font-size:clamp(26px,4vw,34px)}h2{font-size:22px;margin-top:1.3em}h3{font-size:17px}
article,details{background:white;border:1px solid #d1dfe6;border-radius:9px;padding:14px 18px;margin:12px 0}
b{color:#02675a}.miss{color:#9d4009}pre{font:15px/1.7 ui-monospace,monospace;background:#eff5f5;padding:12px;white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}
small{color:#496375}main{padding-bottom:50px}.item{padding:8px 0;border-top:1px solid #e9eff1}
"""


def _evidence(items):
    return "".join(
        f'<div class="item">第 {h["line"]} 行，第 {h["column"]} 列　{escape(h["id"])}<pre>{escape(h["sample"])}</pre>{escape(h.get("suggestion", h["message"]))}</div>'
        for h in items
    )


def _report_doc(doc):
    c, r = doc["coverage"], doc["result"]
    parts = [
        f"<h2>拟稿试跑 · {escape(doc['template'])} / {doc['format']}</h2>",
        "<p>没有标准答案，不计算准确率。取值含义先与产品资料核对。历史问题另列。</p>",
        f"<article>适用规则 {c['applicable']} 条　程序检查 {c['automatic']} 条　人工核对 {c['manual']} 条（含局部提醒 {c['partial']} 条）</article>",
    ]
    if not c["applicable"]:
        parts.append('<b class="miss">没有适用规则，需核实手册和格式。</b>')
    parts.append(f"<h3>新增 {len(r['new'])} 处</h3>")
    groups = {}
    for h in r["new"]:
        groups.setdefault((h["id"], bool(h.get("verify_value"))), []).append(h)
    for (key, value), hits in groups.items():
        rule = doc["rules"][key]
        src = rule["source"]
        label = "先确认取值含义" if value else "局部提醒" if hits[0].get("probe") else "程序检查"
        extra = (
            f"<details><summary>另有 {len(hits) - 3} 处</summary>{_evidence(hits[3:])}</details>"
            if len(hits) > 3
            else ""
        )
        parts.append(
            f"<article><b>{label} · {len(hits)} 处</b><h3>{escape(rule['text'])}</h3><small>{escape(src['file'])} L{src['line']}　例外　{escape(rule['exceptions'])}</small>{_evidence(hits[:3])}{extra}</article>"
        )
    for name, label in (("historical", "历史问题"), ("resolved", "拟解决问题")):
        parts.append(
            f"<details><summary>{label} · {len(r[name])}</summary>{_evidence(r[name])}</details>"
        )
    manual = "".join(
        f"<li>{escape(doc['rules'][k]['text'])}　<small>{escape(k)}</small></li>" for k in r["manual"]
    )
    parts.append(
        f"<details><summary>需人工核对的要求 · {c['manual']}</summary><ul>{manual}</ul></details>"
    )
    return "".join(parts)


def _summary(s):
    return (
        f"合规稿被提醒 {s['flagged']} / {s['total']} 篇，新增提醒 {s['alerts']} 处，"
        f"所选类别未覆盖 {s['uncovered']} 篇。仅靠合规稿不能判断漏报。"
    )


def _control_report(report):
    body = [
        f"<h2>合规稿复查</h2><p>{_summary(report['control_summary'])}</p>",
        "<p>列出启用的同类检查编号。范围、例外和保留理由须人工核对。下列合规判断由出题人提供。</p>",
    ]
    for r in report["controls"]:
        marked = r["new"] or not r["coverage"]
        label = escape("、".join(r["coverage"]) or "未覆盖此类检查")
        body.append(
            f"<details{' open' if marked else ''}><summary>{escape(r['id'])}　{r['kind']}　"
            f"新增 {len(r['new'])} 处　{label}</summary>"
            f"<p>{escape(r['template'])} / {r['format']}　{escape(r['why'])}</p>"
            f"<small>原稿</small><pre>{escape(r['before']) or '（空）'}</pre>"
            f"<small>合规稿</small><pre>{escape(r['good'])}</pre>" + _evidence(r["new"])
        )
        if r["history"]:
            body.append("<small>历史问题</small>" + _evidence(r["history"]))
        body.append("</details>")
    return "".join(body)


def render(report):
    name = "提案" if report["stage"] == "proposal" else "便携写作包"
    body = []
    if report["cases"]:
        body.append(
            f"<h2>独立用例通过 {report['passed']} / {len(report['cases'])}</h2><p>只统计在错误稿标定位置提醒一次、合规稿无新增提醒的用例。自带示例复用不计通过。</p>"
        )
        for c in sorted(report["cases"], key=lambda r: r["pass"]):
            mark = "<b>通过</b>" if c["pass"] else '<b class="miss">复核</b>'
            details = f"<summary>{mark}　{escape(c['id'])}　{escape(c['reason'])}</summary>"
            details += f"<p>{escape(c['template'])} / {c['format']}　{c['kind']}　预期位置 <b>{escape(c['target'])}</b></p>"
            for k, label in [("before", "原稿"), ("bad", "错误稿"), ("good", "合规稿")]:
                details += f"<small>{label}</small><pre>{escape(c[k]) or '（空）'}</pre>"
                if k != "before":
                    details += _evidence(c[k + "_hits"])
                    if c[k + "_history"]:
                        details += "<small>被归为历史问题，请核对语境</small>" + _evidence(
                            c[k + "_history"]
                        )
            body.append(f"<details{'' if c['pass'] else ' open'}>{details}</details>")
    if report.get("controls"):
        body.append(_control_report(report))
    if report["document"]:
        body.append(_report_doc(report["document"]))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>写作规则试跑</title><style>{_STYLE}</style>
<header><div><small>DocSpec　/　{name} {escape(report["proposal_sha"][:16])}</small><h1>写作规则试跑</h1>
<p>此页只展示检查行为，不能核准规则或批准改稿。</p></div></header><main>{"".join(body)}</main></html>"""
