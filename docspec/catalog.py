"""Read-only, single-file proposal inspection. No model output is markup."""

import json
from base64 import b64encode
from hashlib import sha256
from html import escape

from .common import save

JS = """const byId = id => document.getElementById(id);
const rows = Array.from(document.querySelectorAll('article'));
function filter(){
  let shown = 0;
  const term = byId('query').value.trim().toLowerCase();
  const kind = byId('kind').value, template = byId('template').value;
  for(const row of rows){
    const keys = JSON.parse(row.dataset.keys);
    row.hidden = (kind && row.dataset.type !== kind)
      || (template && !keys.includes('*') && !keys.includes(template))
      || !row.textContent.toLowerCase().includes(term);
    if(!row.hidden) shown++;
  }
  byId('summary').textContent = '显示 ' + shown + ' / ' + rows.length;
}
document.addEventListener('input',filter);
filter();"""

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:#152e39;font:16px/1.65 system-ui,sans-serif}
header{color:white;background:#173a43;padding:24px 0 20px}
section,main,nav{margin:auto;max-width:990px;padding:0 20px;overflow-wrap:anywhere}
h1{margin:6px 0;font-size:clamp(24px,4vw,34px)}p,h2{margin:6px 0}h2{font-size:18px}
small{color:#527077}header small{color:#a3e5d8;letter-spacing:1px}
nav{display:flex;align-items:center;gap:8px;padding-block:14px;background:#f4f7f6;position:sticky;top:0}
input,select{font:inherit;color:inherit;min-width:0;padding:7px 10px;background:white;border:1px solid #acc4c2;border-radius:6px}
input{flex:1}select{max-width:23%}output{font-variant-numeric:tabular-nums}
article,aside{background:white;border:1px solid #d2e0dc;border-radius:10px;margin-bottom:14px;padding:18px 22px}
b{color:#006760;font-weight:600}aside{background:#fff3dc;border-color:#ecd5ab}
code{font:14px/1.6 ui-monospace,monospace}blockquote{white-space:pre-wrap;padding:9px 14px;background:#f3f8f7;border-left:3px solid #5faca2;margin:10px 0}
@media(max-width:640px){nav{flex-wrap:wrap;font-size:14px}input{flex-basis:100%}select{max-width:32%;padding:5px}article,aside{padding:14px}}
"""


def _card(item, kind, keys, title, detail):
    ref = item["source"]
    label = f"{ref['file']} · L{ref['line']} · {ref['part']}"
    templates = escape(json.dumps(keys, ensure_ascii=False))
    return f"""<article data-keys="{templates}" data-type="{escape(kind)}">
<small>出处　{escape(label)}</small>
<h2>{escape(title)}</h2>{detail}
<blockquote>{escape(item["quote"])}</blockquote></article>"""


def render(pack, destination):
    code = pack["proposal_sha"][:16]
    script_hash = b64encode(sha256(JS.encode()).digest()).decode()
    rules = pack["rules"]
    templates = pack["templates"]
    count = sum(r["check"]["kind"] == "manual" for r in rules)
    options = "".join(f"<option>{escape(name)}</option>" for name in templates)
    cards = []
    for rule in rules:
        keys = rule["templates"]
        kind = "人工" if rule["check"]["kind"] == "manual" else "程序"
        label = "全部手册" if keys == ["*"] else "、".join(keys)
        meta = f"{kind} · {rule['severity']} · {label} · {', '.join(rule['formats'])}"
        op = json.dumps(rule["check"], ensure_ascii=False, sort_keys=True)
        detail = f"""<b>{escape(meta)}</b><p>范围　{escape(rule["scope"])}<br>例外　{escape(rule["exceptions"])}</p>
<code>{escape(rule["id"])}　{escape(op)}</code>"""
        if "examples" in rule:
            pairs = "".join(
                f"<p>{escape(x['format'])} 应提醒</p><blockquote>{escape(x['bad'])}</blockquote>"
                f"<p>应保留</p><blockquote>{escape(x['good'])}</blockquote>"
                for x in rule["examples"]
            )
            detail += (
                "<details><summary>局部提醒 · 正反例已通过，仍须人工判断</summary>"
                + pairs
                + "</details>"
            )
        cards.append(_card(rule, kind, keys, rule["text"], detail))
    for name, segments in templates.items():
        for seg in segments:
            detail = f"""<b>范文参考 · {escape(name)}</b>
<p>栏目　{escape(" / ".join(seg["sections"]) or "无")}</p>
<p>{"<br>".join(escape(a) for a in seg["advice"])}</p>"""
            cards.append(_card(seg, "范文", [name], seg["purpose"], detail))
    notes = ""
    if pack["notes"]:
        notes = (
            "<aside><h2>提炼备注 · 始终显示</h2>"
            + "".join("<p>" + escape(n) + "</p>" for n in pack["notes"])
            + "</aside>"
        )
    save(
        destination,
        f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>核对规范与模板</title><style>{CSS}</style>
<header><section><small>DocSpec　/　核对码 {code}</small><h1>核对规范与模板</h1>
<p>{len(rules)} 条规范　·　{len(rules) - count} 条程序检查　·　{count} 条人工判断　·　{len(templates)} 份范文</p>
<p>对照原文核实遗漏和例外。修订 proposal.json 后请重新生成此页，旧核对码会失效。</p></section></header>
<nav><input type="search" id="query" placeholder="筛选条款、出处、关键词…" aria-label="筛选条款">
<select id="kind" aria-label="检查方式"><option value="">全部类型</option><option>程序</option><option>人工</option><option>范文</option></select>
<select id="template" aria-label="模板"><option value="">全部模板</option>{options}</select><output id="summary" aria-live="polite"></output></nav>
<main>{notes}{"".join(cards)}</main><script>{JS}</script></html>""",
    )
