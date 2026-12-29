"""Run approved declarative rules on prose and compare two document revisions."""

import re
import string
from bisect import bisect_right
from collections import defaultdict
from difflib import SequenceMatcher
from xml.etree import ElementTree
from xml.parsers import expat

from . import probes

_OPTIONS = {
    "caption_end": {"marks"},
    "ascii_punct": {"marks"},
    "unit_space": {"space", "units"},
    "forbid": {"term", "xml_in"},
    "xml_attr": {"tag", "attr"},
    "manual": {"when", "probe", "xml_in"},
}

_CONDITIONAL_PARENTS = {
    "table": {
        "table",
        "thead",
        "tbody",
        "tfoot",
        "row",
        "tgroup",
        "entry",
        "simpletable",
        "tr",
        "td",
        "th",
    },
    "figure": {"fig", "figure", "image", "figcaption"},
}


def _word(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[^\s\0]+", value))


def validate_check(check: dict) -> None:
    """Only fixed operators and literal data are accepted, including on recheck."""
    kind = check.get("kind") if isinstance(check, dict) else None
    if not isinstance(kind, str) or kind not in _OPTIONS:
        raise ValueError("未知检查类型")
    if set(check) - {"kind"} - _OPTIONS[kind]:
        raise ValueError(f"{kind} 存在未知参数")
    if kind == "manual" and check.get("when", "always") not in (
        "always",
        "table",
        "figure",
        "parameter",
    ):
        raise ValueError("manual 的 when 仅支持 always、table、figure、parameter")
    if kind == "manual" and "probe" in check:
        probe = check["probe"]
        probes.validate(probe)
        when = check.get("when", "always")
        if when != "always" and not (
            probe["kind"] in probes.STRUCTURAL and probe["tag"] in _CONDITIONAL_PARENTS.get(when, ())
        ):
            raise ValueError("局部检查不能附加无关的 when 过滤条件")
    if "xml_in" in check:
        tags = check["xml_in"]
        if kind == "manual" and check.get("probe", {}).get("kind") in (
            None,
            "heading_end",
            *probes.STRUCTURAL,
        ):
            raise ValueError("xml_in 仅用于正文局部提醒或字面禁词")
        if not (
            isinstance(tags, list)
            and 1 <= len(tags) <= 32
            and all(
                isinstance(tag, str)
                and re.fullmatch(r"[^\W\d][\w.\-]{0,79}", tag)
                and tag not in _INLINE_TAGS
                and tag not in _LITERAL_TAGS
                for tag in tags
            )
            and len(set(tags)) == len(tags)
        ):
            raise ValueError("xml_in 需要 1 至 32 个不重复的 XML 文字块局部名称")
    if kind in {"caption_end", "ascii_punct"}:
        marks = check.get("marks", ",")
        if not _word(marks) or (kind == "ascii_punct" and set(marks) - set(string.punctuation)):
            raise ValueError("marks 须为非空标点字符串，ascii_punct 仅支持 ASCII 标点")
    elif kind == "unit_space":
        units = check.get("units", ["GB", "MB"])
        if not isinstance(units, list) or not units or not all(map(_word, units)):
            raise ValueError("units 须为非空列表，单位不能含空白")
        if type(check.get("space", True)) is not bool:
            raise ValueError("space 须为布尔值")
    elif kind == "forbid":
        term = check.get("term")
        if not isinstance(term, str) or not term.strip() or re.search(r"[\r\n\0]", term):
            raise ValueError("term 须为非空单行文字")
    elif kind == "xml_attr":
        for field in ("tag", "attr"):
            value = check.get(field)
            if not _word(value) or not re.fullmatch(r"[^\W\d][\w.\-]*", value):
                raise ValueError(f"{field} 须为 XML 局部名称")


# Protected material remains a visible placeholder. E.g. a period before
# a UI control is not the last character of that caption.
_BARRIER = "\0"
_LITERAL_TAGS = frozenset(
    """
code pre codeph codeblock screen samp kbd literal script style userinput systemoutput
cmdname filepath parmname varname option menucascade uicontrol ui shortcut button
keycap guibutton guimenu guilabel url uri
""".split()
)
_INLINE_TAGS = frozenset("b i strong em u ph term span sub sup small a xref link emphasis".split())
_HAN = r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_LINK = re.compile(
    r"(?:https?://|ftps?://|file://|www\.|mailto:)[^\s<>\0，。？！：；、（）《》“”【】]+", re.I
)
_MD_PROTECTED = re.compile(
    r"<!--.*?(?:-->|\Z)|(?<![\\`])(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)"
    r"|<(?P<tag>" + "|".join(sorted(_LITERAL_TAGS)) + r")\b[^>]*>.*?(?:</(?P=tag)\s*>|\Z)"
    r"|<[^<>\n]+>|(?<=\])\((?:[^()\n]|\([^()\n]*\))*\)|^ {0,3}\[[^\]\n]+\]:[^\n]*",
    re.S | re.I | re.M,
)
_FENCED = re.compile(r" {0,3}(?:> ?)*(`{3,}|~{3,})(.*)")
_HEADING = re.compile(r" {0,3}(?:>[ \t]?)*#{1,6}[ \t]+")
_LIST = re.compile(r"[ \t]*(?:[+*-]|[0-9]{1,9}[.)])[ \t]+")
_MD_CAPTION = re.compile(
    r"\s*(?:>\s*)*(?:#{1,6}\s+)?[*_]*(?:图|表|Figure|Table)"
    r"\s*(?:[：:]|[0-9]+(?:[-–.][0-9]+)*(?=[\s:：.、*_]))",
    re.I,
)


def _hide(match):
    return re.sub(r"[^\n]", _BARRIER, match[0])


def _title_text(row):
    row = row.rstrip()
    base = row.rstrip("#")
    if len(base) != len(row) and base.endswith((" ", "\t")):
        row = base.rstrip(" \t")
    return row.rstrip("*_")


def _markdown(source, scan):
    fence = ""
    nested_fence = ""
    list_column = None
    lines = []
    in_list = False
    nested = {}
    bom = source.startswith("\ufeff")
    original = source.removeprefix("\ufeff").split("\n")
    for n, row in enumerate(original, 1):
        marker = _FENCED.fullmatch(row)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker and not (marker[1].startswith("`") and "`" in marker[2]):
            in_list = False
            fence = marker[1]
        elif not row.startswith(("    ", "\t")):
            if row.strip():
                bullet = _LIST.match(row)
                in_list = bool(bullet)
                list_column = bullet.end() if bullet else None
                nested_fence = ""
            lines.append(row)
            continue
        elif in_list and scan.advisory:
            # This is a best-effort interpretation. Keep legacy blocking rules
            # out of ambiguous indentation, which may be a code example.
            marker = _FENCED.fullmatch(row.lstrip())
            if nested_fence:
                if marker and marker[1].startswith(nested_fence) and not marker[2].strip():
                    nested_fence = ""
            elif marker:
                nested_fence = marker[1]
            elif (bullet := _LIST.match(row)) or (
                list_column == len(row) - len(row.lstrip(" "))
                and re.search(_HAN, row)
                and re.search("[。！？；]$", row.rstrip())
            ):
                if bullet:
                    list_column = bullet.end()
                nested[n] = row
                # Test if the line is already inside a multiline literal.
                lines.append(" ")
                continue
        lines.append("")
    for index, row in enumerate(_MD_PROTECTED.sub(_hide, "\n".join(lines)).split("\n"), 1):
        if index in nested:
            if _BARRIER in row:
                continue
            row = _MD_PROTECTED.sub(_hide, nested[index])
        if not row.strip():
            continue
        caption = bool(_MD_CAPTION.match(row))
        heading = bool(_HEADING.match(row)) and not caption
        if caption:
            row = _title_text(row)
        scan.prose(
            [(row, index, 2 if bom and index == 1 else 1)],
            caption,
            heading,
            md_heading=original[index - 1] if heading else "",
            advisory_only=index in nested,
        )


def _pattern(check):
    kind = check["kind"]
    if kind == "unit_space":
        units = sorted(check.get("units", ["GB", "MB"]), key=len, reverse=True)
        return re.compile(
            r"(?<![A-Za-z0-9_.])[0-9]+(?:\.[0-9]+)?([^\S\n]*)(?:"
            + "|".join(map(re.escape, units))
            + r")(?![A-Za-z0-9_])"
        )
    if kind == "forbid":
        return re.compile(re.escape(check["term"]))
    if kind == "caption_end":
        return re.compile("[" + re.escape(check.get("marks", "。.")) + r"]\Z")
    signs = "[" + re.escape(check.get("marks", ",")) + "]"
    return re.compile(f"(?<={_HAN}){signs}|{signs}(?={_HAN})")


class _Scan:
    def __init__(self, rules, markdown=False):
        self.markdown = markdown
        self.scoped = False
        self.patterns = []
        self.advisory = []
        self.captions = {}
        self.attributes = []
        self.child_rules = defaultdict(list)
        self.wanted = defaultdict(set)
        self.present = set()
        self.findings = []
        self.failed = False
        for rule in rules:
            check = rule["check"]
            validate_check(check)
            self.scoped |= "xml_in" in check
            if check["kind"] == "xml_attr":
                self.attributes.append(rule)
            elif check.get("probe", {}).get("kind") in probes.STRUCTURAL:
                probe = check["probe"]
                self.child_rules[probe["tag"]].append(rule)
                self.wanted[probe["tag"]].update(probe.get("one_of", ()))
            elif "probe" in check:
                self.advisory.append((rule, check["probe"]))
            elif check["kind"] != "manual":
                self.patterns.append((rule, _pattern(check)))

    def add(self, rule, start, last, token, sample):
        line, col = start
        # Retain the end column internally for precise same-line comparisons.
        item = dict(
            id=rule["id"],
            message=rule["text"],
            severity=rule["severity"],
            line=line,
            column=col,
            match=token,
            sample=sample,
        )
        self.findings.append((item, last[1] if last[0] == line else None))

    def prose(self, chunks, caption, heading=False, *, md_heading="", advisory_only=False, block=None):
        if not chunks or not (self.patterns or self.advisory):
            return
        plain = _LINK.sub(_hide, "".join(t for t, _, _ in chunks)).rstrip()
        boundaries = [0]
        for text, _, _ in chunks:
            boundaries.append(boundaries[-1] + len(text))

        def locate(offset):
            i = bisect_right(boundaries, offset) - 1
            _, line, column = chunks[i]
            return line, column + offset - boundaries[i]

        headline = _title_text(plain) if md_heading else plain
        if md_heading and headline.endswith(_BARRIER):
            label = headline.rstrip(_BARRIER)
            if (
                label.endswith("]")
                and "[" in label
                and re.fullmatch(
                    r"\((?:[^()\n]|\([^()\n]*\))*\)", md_heading[len(label) : len(headline)]
                )
            ):
                headline = label[:-1].rstrip("*_")
        measured = probes.unstyle(plain) if self.markdown and self.advisory else plain
        for rule, probe in self.advisory:
            if block not in rule["check"].get("xml_in", (None,)):
                continue
            visible = headline if probe["kind"] == "heading_end" else plain
            if probe["kind"] in ("unit_gap", "quantity_group"):
                visible = measured
            for start, end, suggestion in probes.hits(
                visible, probe, heading, _pattern, markdown=self.markdown
            ):
                sample = plain[max(0, start - 20) : end + 20].strip()
                self.add(
                    rule,
                    locate(start),
                    locate(end - 1),
                    plain[start:end],
                    re.sub(_BARRIER + "+", "…", sample),
                )
                item = self.findings[-1][0]
                if suggestion is None:
                    item["verify_value"] = True
                    suggestion = "先区分配置原值与说明文字。原值按字面保留"
                item.update(severity="warning", probe=probe["kind"], suggestion=suggestion)
                if probe["kind"] == "heading_end":
                    self.captions[id(item)] = md_heading.rstrip() or headline

        if advisory_only:
            return
        for rule, pattern in self.patterns:
            check = rule["check"]
            if block not in check.get("xml_in", (None,)):
                continue
            kind = check["kind"]
            if kind == "caption_end" and not caption:
                continue
            for hit in pattern.finditer(plain):
                if kind == "unit_space" and hit[1] == (" " if check.get("space", True) else ""):
                    continue
                sample = plain[max(0, hit.start() - 20) : hit.end() + 20].strip()
                self.add(
                    rule,
                    locate(hit.start()),
                    locate(hit.end() - 1),
                    hit[0],
                    re.sub(_BARRIER + "+", "…", sample),
                )
                if kind == "caption_end":
                    # The rule applies to the entire title, not just the last glyph.
                    self.captions[id(self.findings[-1][0])] = plain


def same_xml_parent(before, after, tag):
    """Require an independently parseable, retained element in each example."""

    def parent(text):
        builder = ElementTree.TreeBuilder(insert_comments=True, insert_pis=True)
        node = ElementTree.fromstring(
            "<example>" + text + "</example>", parser=ElementTree.XMLParser(target=builder)
        )
        if len(node) != 1 or node.text or node[0].tail or not isinstance(node[0].tag, str):
            return None
        return node[0].tag, node[0].attrib

    try:
        original = parent(before)
        return original is not None and original[0].split("}")[-1] == tag and original == parent(after)
    except ElementTree.ParseError:
        return False


def _check_children(scan, tag, start, children, node_id, seen):
    """One warning per parent and rule. A text node never becomes a child tag."""
    for rule in scan.child_rules[tag]:
        probe = rule["check"]["probe"]
        scan.present.add(rule["id"])
        parent = {"line": start[0], "column": start[1], "tag": tag, "id": node_id}
        if probe["kind"] == "xml_required":
            if seen.isdisjoint(probe["one_of"]):
                issue = f"<{tag}> 缺少必需的直接子元素"
                scan.add(rule, start, (start[0], start[1] + len(tag)), issue, issue)
                choices = "、".join(f"<{n}>" for n in probe["one_of"])
                scan.findings[-1][0].update(
                    probe="xml_required",
                    severity="warning",
                    xml_parent=parent,
                    suggestion=f"请核对 <{tag}> 的直接子元素是否至少包含以下一种，{choices}",
                )
            continue
        expected = probe["sequence"]
        for i, name in enumerate(expected):
            if i == len(children) or children[i][0] != name:
                location, anchor = start, tag
                if (
                    not probe["allow_more"]
                    and len(children) == len(expected) + 1
                    and [v for v, _ in children[i + 1 :]] == expected[i:]
                ):
                    anchor, location = children[i]
                break
        else:
            if probe["allow_more"] or len(children) == len(expected):
                continue
            i = len(expected)
            anchor, location = children[i]
        actual = f"为 <{children[i][0]}>" if i < len(children) else "缺失"
        difference = f"<{tag}> 的第 {i + 1} 个直接子元素{actual}"
        condition = "开头依次是" if probe["allow_more"] else "仅按顺序包含"
        desired = "、".join(f"<{name}>" for name in expected)
        line, col = location
        scan.add(rule, location, (line, col + len(anchor)), difference, difference)
        scan.findings[-1][0].update(
            probe="xml_children",
            severity="warning",
            suggestion=f"请核对 <{tag}> 的直接子元素是否{condition} {desired}",
            xml_parent=parent,
        )


def _xml(source, scan):
    parser = expat.ParserCreate(namespace_separator="}")
    path = []
    frames = []
    chunks = []
    local = []
    caption = heading = protected = 0

    def at():
        return parser.CurrentLineNumber, parser.CurrentColumnNumber + 1

    def emit():
        scan.prose(chunks, bool(caption), bool(heading))
        chunks.clear()

    # Scope direct block prose independently. A title can contain paragraphs
    # and still needs exactly one end-of-title punctuation check.
    def emit_local():
        if local:
            block = next((tag for tag in reversed(path) if tag not in _INLINE_TAGS), None)
            if block:
                scan.prose(local, False, block=block)
            local.clear()

    def append(text):
        item = (text, *at())
        chunks.append(item)
        if scan.scoped:
            local.append(item)

    def start(name, attributes):
        nonlocal caption, heading, protected
        tag = name.split("}")[-1]
        if scan.child_rules:
            # One surplus plus an overflow marker beyond the longest sequence.
            # Track presence separately so a matching late child still counts.
            if frames and frames[-1]:
                _, kids, _, seen = frames[-1]
                if len(kids) < 18:
                    kids.append((tag, at()))
                if tag in scan.wanted[path[-1]]:
                    seen.add(tag)
            if tag in scan.child_rules:
                ident = next((v for k, v in attributes.items() if k.split("}")[-1] == "id"), None)
                frames.append((at(), [], ident, set()))
            else:
                frames.append(None)
        for rule in scan.attributes:
            check = rule["check"]
            if check["tag"] == tag and not any(
                field.split("}")[-1] == check["attr"] and value.strip()
                for field, value in attributes.items()
            ):
                line, col = at()
                node_id = next((v for k, v in attributes.items() if k.split("}")[-1] == "id"), "")
                label = f"<{tag} id={node_id!r}>" if node_id else f"<{tag}>"
                scan.add(
                    rule, at(), (line, col + len(tag)), label, f"{label} 缺少非空属性 {check['attr']}"
                )
        if not protected:
            if tag in _LITERAL_TAGS:
                append(_BARRIER)
                protected = len(path) + 1
            elif tag not in _INLINE_TAGS:
                emit_local()
                if not (caption or heading):
                    emit()
                    if tag in {"caption", "figcaption", "tablecaption"} or (
                        tag == "title" and path and path[-1] in {"fig", "figure", "table"}
                    ):
                        caption = len(path) + 1
                    elif tag == "title":
                        heading = len(path) + 1
        path.append(tag)

    def end(_name):
        nonlocal caption, heading, protected
        depth = len(path)
        tag = path[-1]
        if frames:
            frame = frames.pop()
            if frame:
                _check_children(scan, tag, *frame)
        if protected:
            if depth == protected:
                protected = 0
        elif tag not in _INLINE_TAGS:
            emit_local()
            if depth in (caption, heading) or not (caption or heading):
                emit()
                caption = heading = 0
        path.pop()

    def content(text):
        if not protected and text:
            append(text)

    def unsupported(*_):
        raise ValueError("DTD")

    parser.StartDoctypeDeclHandler = unsupported
    parser.EntityDeclHandler = unsupported
    parser.ExternalEntityRefHandler = unsupported
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = content
    try:
        parser.Parse(source, True)
        emit()
    except (ValueError, expat.ExpatError) as exc:
        scan.failed = True
        scan.findings.clear()
        why = "拒绝 DTD 和实体声明" if str(exc) == "DTD" else "XML 解析失败"
        error = dict(id="XML_PARSE", text=why + "，规则未完成检查", severity="error")
        position = max(1, parser.ErrorLineNumber), max(1, parser.ErrorColumnNumber + 1)
        scan.add(error, position, position, "", "")


_TRIGGERS = {
    "table": re.compile(
        r"表格|表题|参数表|(?:表|\bTable)\s*[0-9:：]|\|[^\n|]*\||<(\w+:)?(table|row|entry|simpletable|tr|td)\b",
        re.I,
    ),
    "figure": re.compile(
        r"插图|图题|图片|(?:图|\bFigure)\s*[0-9:：]|!\[|<(\w+:)?(fig|figure|image|img)\b", re.I
    ),
    "parameter": re.compile(r"参数|必填|选填|默认值|可选项|<(\w+:)?(parmname|param)\b", re.I),
}


def triggered(check, text):
    """Use only an explicitly approved trigger. Never infer one from prose."""
    trigger = check.get("when", "always")
    return trigger == "always" or bool(_TRIGGERS[trigger].search(text))


def for_format(rules, fmt):
    return [r for r in rules if fmt in r.get("formats", ("md", "xml"))]


def _inspect(source, rules, fmt):
    scan = _Scan(for_format(rules, fmt), markdown=fmt == "md")
    if fmt == "xml":
        _xml(source, scan)
    elif fmt == "md":
        _markdown(source, scan)
    else:
        raise ValueError("fmt 仅支持 md 和 xml")
    scan.findings.sort(key=lambda pair: (pair[0]["line"], pair[0]["column"]))
    return scan


def _lf(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def lint(text: str, rules: list[dict], fmt: str = "md") -> list[dict]:
    """Return findings only. compare() also discloses checks requiring review."""
    return [row for row, _ in _inspect(_lf(text), rules, fmt).findings]


def _align(old, new, affected):
    """Anchor on surrounding clean lines before pairing repeated problem lines."""
    dirty = {old[i] for i in affected}
    auto = max(len(old), len(new)) > 2500
    for op, i, j, k, end_new in SequenceMatcher(
        dirty.__contains__, old, new, autojunk=auto
    ).get_opcodes():
        if op == "replace":
            local = SequenceMatcher(None, old[i:j], new[k:end_new], autojunk=auto)
            for tag, x, y, u, v in local.get_opcodes():
                yield tag, i + x, i + y, k + u, k + v
        else:
            yield op, i, j, k, end_new


def _pairs(old, new, i, j, k, end):
    """Do not zip a modified line with a newly inserted preface."""
    if j - i == end - k:
        yield from zip(range(i, j), range(k, end))
        return
    if not j - i or not end - k or (j - i) * (end - k) > 128:
        return
    # For unequal blocks accept only unambiguous mutual best matches.
    # A conservative unmatched finding remains visible as new.
    scores = {}
    for a in range(i, j):
        for b in range(k, end):
            if max(len(old[a]), len(new[b])) > 3000 or old[a].lstrip()[:4] != new[b].lstrip()[:4]:
                continue
            matcher = SequenceMatcher(None, old[a], new[b])
            if matcher.real_quick_ratio() >= 0.6:
                scores[a, b] = matcher.ratio()
    last = k - 1
    for (a, b), score in scores.items():
        if b <= last or score < 0.6:
            continue
        if any(
            (x == a or y == b) and (x, y) != (a, b) and s >= score - 0.05
            for (x, y), s in scores.items()
        ):
            continue
        last = b
        yield a, b


def _anchor(row):
    # An extra child is displayed at its own location but its violation belongs
    # to its parent. A move from A into B cannot inherit A's old warning.
    parent = row.get("xml_parent")
    if parent:
        return dict(
            row, line=parent["line"], column=parent["column"], match=(parent["id"], row["match"])
        )
    return row


def _project_group(before, after, findings, captions, *, advisory):
    """Project each old occurrence to at most one unchanged source span."""
    by_line = defaultdict(list)
    for index, (row, last) in enumerate(findings):
        if ("probe" in row) != advisory:
            continue
        if "xml_parent" in row:
            row = _anchor(row)
            last = row["column"] + len(row["xml_parent"]["tag"])
        by_line[row["line"] - 1].append((index, row, last))
    if not by_line:
        return {}
    old, new = before.split("\n"), after.split("\n")
    mapping = defaultdict(list)
    for opcode, i, j, k, end_new in _align(old, new, by_line):
        for a, b in _pairs(old, new, i, j, k, end_new):
            if a not in by_line:
                continue
            if opcode == "replace":
                runs = SequenceMatcher(None, old[a], new[b]).get_matching_blocks()
            for index, row, last in by_line[a]:
                shift = 0
                if opcode == "replace":
                    shift = next(
                        (y - x for x, y, n in runs if last and x < row["column"] and last <= x + n),
                        None,
                    )
                    # A numeric XML entity and its literal glyph can leave the
                    # title and the position unchanged, yet share no bytes.
                    if shift is None and id(row) in captions:
                        shift = 0
                    if shift is None:
                        continue
                    if j - i != end_new - k and (
                        not last or old[a][:last].lstrip() != new[b][: last + shift].lstrip()
                    ):
                        # Two different objects can share a row layout and an
                        # offending value after one of them has been deleted.
                        continue
                key = (
                    b + 1,
                    row["column"] + shift,
                    row["id"],
                    row["match"],
                    captions.get(id(row)),
                    bool(row.get("verify_value")),
                )
                mapping[key].append(index)
    return mapping


def _project(before, after, findings, captions):
    # Adding an optional hint must never change whether a blocking rule fires.
    positions = _project_group(before, after, findings, captions, advisory=False)
    positions.update(_project_group(before, after, findings, captions, advisory=True))
    return positions


def compare(before: str, after: str, rules: list[dict], fmt: str = "md") -> dict:
    """Return separate lists for newly introduced, surviving and cleared findings."""
    before, after = _lf(before), _lf(after)
    rules = for_format(rules, fmt)
    old = _inspect(before, rules, fmt) if before else _Scan([])
    current = _inspect(after, rules, fmt)
    context = before + "\n" + after
    manual = [
        r["id"]
        for r in rules
        if current.failed
        or old.failed
        or r["id"] in current.present
        or r["id"] in old.present
        or (r["check"]["kind"] == "manual" and triggered(r["check"], context))
        or (fmt == "md" and r["check"]["kind"] == "xml_attr")
    ]
    result = dict(new=[], historical=[], resolved=[], manual=manual)
    if current.failed:
        result["new"] = [item for item, _ in current.findings]
        return result
    positions = (
        _project(before, after, old.findings, old.captions) if old.findings and not old.failed else {}
    )
    matched = set()
    for row, _ in current.findings:
        anchor = _anchor(row)
        key = (
            anchor["line"],
            anchor["column"],
            row["id"],
            anchor["match"],
            current.captions.get(id(row)),
            bool(row.get("verify_value")),
        )
        if positions.get(key):
            matched.add(positions[key].pop())
            result["historical"].append(row)
        else:
            result["new"].append(row)
    result["resolved"] = [item for i, (item, _) in enumerate(old.findings) if i not in matched]
    return result
