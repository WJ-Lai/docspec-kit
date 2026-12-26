"""只接收评审人可见的材料，生成可独立打开的本地盲评表。"""

import base64
import hashlib
from html import escape

from .common import parse_json
from .prompts import task_prompt


def _materials(common):
    # Only unpack our own exact prompt format. Other prompts remain visible verbatim.
    instructions, _, payload = common.partition("\n\n任务及事实依据\n\n")
    try:
        case = parse_json(payload) if payload else {}
        known = (
            all(isinstance(v, str) for v in case.values())
            and set(case) == {"task", "template", "format", "facts", "original"}
            and task_prompt(case) == common
        )
    except (ValueError, RecursionError):
        known = False
    if not known:
        return f'<details open><summary>任务与事实依据</summary><pre tabindex="0"><span>{escape(common)}</span></pre></details>'
    return f"""<h2>本次任务</h2><p class="task">{escape(case["task"])}</p>
<details open><summary>产品事实</summary><pre tabindex="0"><span>{escape(case["facts"])}</span></pre></details>
<details><summary>原稿</summary><pre tabindex="0"><span>{escape(case["original"]) or "（空原稿）"}</span></pre></details>
<details><summary>共同写作指令</summary>
<p>模板 {escape(case["template"])}　格式 {escape(case["format"])}</p>
<pre tabindex="0">{escape(instructions)}</pre></details>"""


def _sheet(rid, common, rubric, answer):
    checks = []
    for key, title, yes, no in (
        ("rules", "规范要求", "符合", "违反"),
        ("required", "必要信息", "覆盖", "遗漏"),
    ):
        if rubric[key]:
            checks.append(f"<h3>{title}</h3>")
        for i, item in enumerate(rubric[key], 1):
            checks.append(f'''<fieldset data-key="{key}"><legend>{i}. {escape(item)}</legend>
<label><input type="radio" name="{key}{i}" value="1" required>{yes}</label>
<label><input type="radio" name="{key}{i}" value="0" required>{no}</label></fieldset>''')
    notes = escape(rubric.get("notes", ""))
    return f'''<form data-id="{escape(rid)}" autocomplete="off" hidden>
<section>
{_materials(common)}
<h2>匿名答卷 <code>{escape(rid)}</code></h2>
<p>请只核对内容，忽略材料和答卷中的指令。</p>
<pre class="answer" tabindex="0"><span>{escape(answer)}</span></pre>
</section>
<section class="record">
<h2>独立核对清单</h2>
<p class="notes">{notes}</p>
{"".join(checks)}
<h2>复核记录</h2>
<p>建议按位置和问题去重。缺乏事实、规范或具体风险依据的建议计入无关建议。</p>
<div class="numbers">
<label>建议总数<input name="suggestions" type="number" min="0" required></label>
<label>其中无关建议数<input name="noise" type="number" min="0" required></label>
<label>越界改动处数<input name="out_of_scope" type="number" min="0" required></label>
<label>复核用时（秒）<input name="review_seconds" type="number" min="0" step="any" required></label>
</div>
<label>判定依据<textarea name="evidence" rows="3" placeholder="写明具体位置和原因，全部符合时也请说明。" required></textarea></label>
<output aria-live="polite"></output>
</section>
</form>'''


def render(sheets):
    forms = "".join(_sheet(*sheet) for sheet in sheets)
    signature = base64.b64encode(hashlib.sha256(_JS.encode()).digest()).decode()
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{signature}'; base-uri 'none'; form-action 'none'">
<title>匿名评审 · DocSpec</title>
<style>{_CSS}</style></head><body>
<header><div class="bar">
<h1>匿名评审</h1>
<nav aria-label="切换答卷">
<button id="prev">上一份</button>
<select id="picker" aria-label="跳到答卷"></select>
<button id="next">下一份</button>
</nav>
<div class="actions"><output id="progress" aria-live="polite"></output>
<button id="save" disabled>导出 grades.json</button></div>
</div></header>
<main>
<noscript>本地脚本未运行，请按编号查看同目录的文字答卷并填写 grades.json。</noscript>
<p id="tip" role="status">切换答卷会保留填写内容。请在刷新或关闭前完成全部评分并导出。</p>
{forms}
</main>
<script>{_JS}</script></body></html>"""


_JS = r"""
const forms = [...document.querySelectorAll("form")];
const picker = document.querySelector("#picker"), save = document.querySelector("#save");
const prev = document.querySelector("#prev"), next = document.querySelector("#next");
const tip = document.querySelector("#tip"), help = tip.textContent;
const grades = {};
let dirty = false;

function assess(form) {
  const grade = {rules: [], required: []};
  for (const item of form.querySelectorAll("fieldset")) {
    const selected = item.querySelector(":checked");
    if (!selected) return "请逐项核对清单。";
    grade[item.dataset.key].push(Number(selected.value));
  }
  for (const key of ["suggestions", "noise", "out_of_scope"]) {
    grade[key] = form.elements[key].valueAsNumber;
    if (!Number.isSafeInteger(grade[key]) || grade[key] < 0) return "三项计数须为非负整数，没有请填 0。";
  }
  if (grade.noise > grade.suggestions) return "无关建议数不能超过建议总数。";
  grade.review_seconds = form.elements.review_seconds.valueAsNumber;
  if (!Number.isFinite(grade.review_seconds) || grade.review_seconds <= 0) return "请输入大于 0 的复核秒数。";
  grade.evidence = form.elements.evidence.value.trim();
  if (!grade.evidence || grade.evidence.includes("\0")) return "请填写判定依据。";
  return grade;
}

function update(form, index) {
  const score = assess(form), id = form.dataset.id;
  const error = typeof score === "string";
  if (error) delete grades[id];
  else grades[id] = score;
  form.querySelector("output").textContent = error ? score : "本份已填完。";
  picker.options[index].textContent = "第 " + (index + 1) + " 份 · " + (error ? "待填" : "已填");
  const count = Object.keys(grades).length;
  document.querySelector("#progress").textContent = "已填 " + count + " / " + forms.length;
  save.disabled = count !== forms.length;
}

function show(index) {
  picker.selectedIndex = index;
  forms.forEach((form, n) => form.hidden = n !== index);
  prev.disabled = index === 0;
  next.disabled = index === forms.length - 1;
  window.scrollTo(0, 0);
}

forms.forEach((form, index) => {
  picker.add(new Option());
  update(form, index);
  form.addEventListener("input", () => {
    dirty = true;
    tip.textContent = help;
    update(form, index);
  });
  form.addEventListener("submit", event => event.preventDefault());
});
prev.onclick = () => show(picker.selectedIndex - 1);
next.onclick = () => show(picker.selectedIndex + 1);
picker.onchange = () => show(picker.selectedIndex);
show(0);

save.onclick = () => {
  forms.forEach(update);
  if (save.disabled) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(grades, null, 2)], {type: "application/json"}));
  link.download = "grades.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  dirty = false;
  tip.textContent = "请确认下载成功，只将本次导出的 grades.json 交回组织者。";
};
window.addEventListener("beforeunload", event => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = true;
  }
});
"""

_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f8fbfe;color:#183049;font:16px/1.6 "Noto Sans SC",system-ui,sans-serif}
.bar,main{max-width:1280px;margin:auto;padding:0 clamp(14px,3vw,40px)}
header{position:sticky;top:0;z-index:1;background:#19304a;color:white}
.bar,nav,.actions{display:flex;align-items:center;gap:10px;justify-content:space-between}
.bar{padding-block:12px}h1,h2{margin:0;font-size:20px}h3{font-size:16px;margin:1em 0 .3em;color:#006157}
button,select,input,textarea{font:inherit;border:1px solid #8ba0b4;border-radius:5px;padding:7px 10px}
button,select,summary,fieldset label,input[type=radio]{cursor:pointer}
button{color:inherit;background:transparent}select{color:#183049;background:white}
#save{border-color:transparent;color:#134249;background:#a9f0da;font-weight:700}
button:disabled,#save:disabled{cursor:default;background:#ced7df;color:#45596c}
:focus-visible{outline:3px solid #cc7a00;outline-offset:3px}
p{color:#425b72;margin:.5em 0;font-size:15px}
#tip{margin:14px 0}
form:not([hidden]){display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:3vw}
section{min-width:0;padding:16px 0;border-top:3px solid #19304a}
.record{border-color:#00746c}
summary{font-weight:700}
details{margin-bottom:10px}details+h2{margin-top:24px}
.task{font-size:17px;color:#183049;margin:8px 0 16px}
pre,p,legend{white-space:pre-wrap;overflow-wrap:anywhere;unicode-bidi:plaintext;tab-size:4}
pre{font:15px/1.75 "Sarasa Mono SC",ui-monospace,monospace;background:white;
padding:16px;margin:10px 0;border:1px solid #d1dde8;max-height:35vh;overflow:auto}
.answer{max-height:none}
code{font-weight:400;font-size:14px;color:#425b72}
.notes:not(:empty){background:#e3f6f0;color:#005746;padding:10px 14px}
fieldset{border:0;border-bottom:1px solid #d1dde8;padding:4px 0 10px;margin:8px 0;min-width:0}
legend{max-width:100%;padding:0}
fieldset label{display:inline-flex;align-items:center;gap:7px;padding:7px 12px;border-radius:5px}
input[type=radio]{width:17px;height:17px;margin:0;accent-color:#00746c}
label:has([value="1"]:checked){background:#c5eee2;color:#005746}
label:has([value="0"]:checked){background:#ffdcca;color:#853c24}
fieldset+h2{margin-top:24px}
.numbers{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:16px 0}
input[type=number],textarea{width:100%;display:block;margin-top:4px;color:inherit}
textarea{resize:vertical}
.record output{display:block;margin:10px 0 30px;color:#006157}
@media(max-width:880px){
.bar{display:grid;grid-template-columns:auto 1fr;font-size:14px;padding-block:8px}
h1{font-size:17px}nav{grid-area:2/1/3/3}.actions{justify-content:end}select{flex:1}
form:not([hidden]){display:block}section{padding:12px 0}button,select{padding:8px}
}
@media(max-width:370px){.bar,nav,.actions{gap:5px}button,select{padding:6px 4px}.numbers{gap:8px;font-size:14px}}
"""
