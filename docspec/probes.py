"""Optional, deliberately incomplete observations for human-reviewed rules.

No string from a document or model becomes executable. A miss never certifies compliance.
"""

import re
import string
from functools import lru_cache
from html.entities import html5

from .common import require

STRUCTURAL = ("xml_children", "xml_required")
_FIELDS = {
    "xml_required": {"tag", "one_of"},
    "xml_children": {"tag", "sequence", "allow_more"},
    "quantity_group": {"min_digits"},
    "unit_gap": {"units"},
    "heading_end": {"marks"},
    "time_colon": set(),
    "drop_multiple": set(),
    "ascii_punct": {"marks"},
}
_MARKS = string.punctuation + "。，；：、？！…—"


def validate(op):
    kind = op.get("kind") if isinstance(op, dict) else None
    require(isinstance(kind, str) and kind in _FIELDS, "未知 probe 类型")
    require(set(op) == {"kind"} | _FIELDS[kind], f"{kind} 的 probe 字段不匹配")
    if kind in STRUCTURAL:
        names = op["sequence"] if kind == "xml_children" else op["one_of"]
        require(
            isinstance(names, list)
            and 1 <= len(names) <= 16
            and all(
                isinstance(s, str) and re.fullmatch(r"[^\W\d][\w.\-]{0,79}", s)
                for s in [op["tag"], *names]
            )
            and (
                type(op["allow_more"]) is bool
                if kind == "xml_children"
                else len(names) == len(set(names))
            ),
            f"{kind} 需指定父元素、1 至 16 个子元素局部名称。顺序检查须声明 allow_more 布尔值，必需元素不能重复",
        )
    if kind == "unit_gap":
        units = op["units"]
        require(
            isinstance(units, list)
            and 0 < len(units) <= 64
            and all(isinstance(u, str) and re.fullmatch("[A-Za-z]{1,12}", u) for u in units)
            and len(set(units)) == len(units),
            "unit_gap 需列明不重复的英文单位，最多 64 个",
        )
    if kind == "quantity_group":
        n = op["min_digits"]
        require(type(n) is int and 4 <= n <= 12, "min_digits 应为 4 到 12 的整数")
    if "marks" in op:
        marks = op["marks"]
        valid = string.punctuation if kind == "ascii_punct" else _MARKS
        require(
            isinstance(marks, str) and 0 < len(marks) <= 32 and not set(marks) - set(valid),
            "请指定允许检查的标点",
        )


# Punctuation and full-width Chinese separate tokens. A period *before* a digit,
# a slash, and an embedded hyphen can also indicate a version, path or identifier.
_LEFT = r"(?<![A-Za-z0-9_./\\#@=$])(?<![A-Za-z0-9_]-)(?<![0-9],)"
_RIGHT = r"(?![A-Za-z0-9_])"
_NOT_AMOUNT = re.compile(
    r"(?:端口号?|编号|型号|序号|号码|单号|工单|订单|编号为|标识符?|版本号?|日期|电话|"
    r"时间戳|状态码|错误码|邮编|区号|编码|\b(?:port|id|no\.?|build|issue|pr|pid|uid))"
    r"\s*(?:为|是|号|等于)?\s*[:：=]?\s*$",
    re.I,
)
_AMOUNT = re.compile(
    r"(?:最大值|最小值|默认值|初始值|取值|数值|上限|下限|限额|个数|数量|行数|条数|记录数|"
    r"总数|大小|容量|次数|并发数|连接数|阈值|限制|总计|合计|最多|至少|共计|达到|超过)"
    r"\s*(?:若|如果|应|需)?\s*(?:为|是|约|(?:不)?(?:高于|低于|大于|小于|超过|等于|少于|多于)|"
    r"至少为|至多为|设为|设置为)?\s*[:：]?\s*$"
)
_DEFAULT = re.compile(r"^\s*(?:(?:[+*>|-]|[0-9]{1,9}[.)])\s*)?(?:默认|缺省|预设)值?\s*[:：|]\s*$")
_RANGE_START = re.compile(r"[0-9]{1,30}\s*(?:～|~|至|到|—|–)\s*$")
_RANGE_CONTEXT = re.compile(
    r"数量|个数|行数|条数|记录数|总数|并发数|容量|批量|大小|次数|连接数|字节数|条目数"
)
_RANGE_BLOCK = re.compile(r"编号|标识|单号|端口|版本|号码|地址|时间戳|序号|型号|\b(?:id|port)\b", re.I)
_MEASUREMENT = re.compile(
    r"\b[A-Za-z]+\s+(?:latency|time|size|duration|speed|usage|rate)\s*=\s*$", re.I
)
_EMPHASIS = re.compile(r"(?<![A-Za-z0-9_*])(\*\*|__)([^*_\n\0]{1,200})\1(?![A-Za-z0-9_*])")


def _standalone_default(left, right):
    # A grouping and a spacing probe can see the same value. Do not advise
    # inserting commas while asking whether its unit is part of a literal.
    return bool(_DEFAULT.fullmatch(left) and re.fullmatch(r"\s*(?:[A-Za-z]{1,12}\s*)?\|?\s*", right))


def _quantity_range(left):
    if not _RANGE_START.search(left):
        return False
    phrase = re.split(r"[。！？；，\n]", left)[-1]
    return bool(_RANGE_CONTEXT.search(phrase) and not _RANGE_BLOCK.search(phrase))


def unstyle(text):
    # Preserve offsets even when the number or the count cue is in bold.
    return _EMPHASIS.sub(lambda m: "  " + m[2] + "  ", text)


_COUNTED = re.compile(
    r"\s*(?:个|次|行|条|列|份|台|组|字节|字符|秒|毫秒|分钟|小时|天|年内|页|项|批|片|"
    r"张|笔|封|元|块|段|人|核|记录|分片|节点|连接|文件|(?:[KMGTP]i?B|ms|Hz)(?![A-Za-z0-9_])|%)"
)
_CLOCK = re.compile(
    r"(?<![0-9A-Za-z_])(?:[01]?[0-9]|2[0-3])[:：][0-5][0-9](?:[:：][0-5][0-9])?(?![0-9A-Za-z_])"
)
_DECLINE = re.compile(
    r"(?:降低|减少)(?:了|到)?[ \t]*(?:[0-9]+(?:\.[0-9]+)?|[零一二三四五六七八九十百千万两半]+)[ \t]*倍"
)
_NUMBER = re.compile(_LEFT + r"[1-9][0-9]{3,}(?![0-9_@/#\\]|[.,][0-9])")
_TIME_EXCEPTION = re.compile(r"(?:比分|比值|比例|配比|分辨率)\s*(?:为|是)?\s*[:：]?\s*$")


@lru_cache(maxsize=128)
def _measure(units):
    suffix = "|".join(re.escape(u) for u in sorted(units, key=len, reverse=True))
    number = r"((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)"
    return re.compile(_LEFT + number + "(" + suffix + ")" + _RIGHT)


def _group_digits(digits):
    # Do not parse identifiers or unbounded document strings as Python integers.
    first = (len(digits) - 1) % 3 + 1
    return digits[:first] + "".join("," + digits[i : i + 3] for i in range(first, len(digits), 3))


def _markup(text, index, symbol):
    if symbol == "!" and text.startswith("![", index):
        return "]" in text[index + 2 : index + 1026]
    if symbol == ";":
        match = re.search(
            r"&(#(?:[0-9]{1,8}|[xX][0-9a-fA-F]{1,8})|[A-Za-z][0-9A-Za-z]{1,31});$",
            text[max(index - 34, 0) : index + 1],
        )
        return bool(match and (match[1].startswith("#") or match[1] + ";" in html5))
    if symbol == ".":
        return text.startswith("...", index) or (index >= 2 and text[index - 2 : index + 1] == "...")
    return False


def hits(text, op, heading, punctuation, *, markdown=False):
    """Yield offsets and display-only proposals, never replacement operations."""
    kind = op["kind"]
    if kind == "heading_end":
        if heading and text and text[-1] in op["marks"]:
            yield len(text) - 1, len(text), "核对并去掉标题末尾的点号"
    elif kind == "quantity_group":
        for m in _NUMBER.finditer(text):
            if not op["min_digits"] <= len(m[0]) <= 30:
                continue
            left = text[max(0, m.start() - 150) : m.start()]
            right = text[m.end() : m.end() + 24]
            if _standalone_default(left, right):
                yield m.start(), m.end(), None
                continue
            if _NOT_AMOUNT.search(left) or re.search(r"[A-Za-z0-9\]]:$", left):
                continue
            if re.match(r"\s*(?:版|年|号)", right):
                continue
            if re.match(r"[A-Za-z]", right) and not _COUNTED.match(right):
                continue
            if _AMOUNT.search(left) or _COUNTED.match(right) or _quantity_range(left):
                yield m.start(), m.end(), _group_digits(m[0])
    elif kind == "unit_gap":
        for m in _measure(tuple(op["units"])).finditer(text):
            if len(m[0]) > 48:
                continue
            left = text[max(0, m.start() - 32) : m.start()]
            suffix = text[m.end() : m.end() + 20]
            if _standalone_default(left, suffix):
                yield m.start(), m.end(), None
                continue
            escaped = markdown and re.match(r"\\[~\]\[(){}*.,!?]", suffix)
            if not escaped and re.match(
                r"(?:\.[A-Za-z0-9]|\\|/(?!(?:s|min|h)(?![A-Za-z0-9_])))", suffix
            ):
                continue
            assigned = re.search(r"[A-Za-z0-9._-]\s*=\s*$", left)
            if not _NOT_AMOUNT.search(left) and (not assigned or _MEASUREMENT.search(left)):
                yield m.start(), m.end(), f"{m[1]} {m[2]}"
    elif kind == "time_colon":
        for m in _CLOCK.finditer(text):
            if "：" in m[0] and not _TIME_EXCEPTION.search(text[max(0, m.start() - 12) : m.start()]):
                yield m.start(), m.end(), m[0].replace("：", ":")
    elif kind == "drop_multiple":
        for m in _DECLINE.finditer(text):
            yield m.start(), m.end(), "核对前后值，改用百分比说明降幅"
    elif kind == "ascii_punct":
        for m in punctuation(op).finditer(text):
            if markdown and _markup(text, m.start(), m[0]):
                continue
            yield m.start(), m.end(), "核对是否需要全角标点"
