"""Explicit optional authoring limits, shared by design, review and export."""

import re
from itertools import groupby
from xml.parsers import expat

from .common import require

_FIELDS = ("allow_lines", "insert_after", "table_row_after", "keep_xml_structure", "keep_row_indent")


def physical_lines(text):
    """Use the same CR, LF and CRLF coordinates as XML and our lint locations."""
    return [line for line in re.split(r"(?<=\n)|(?<=\r)(?!\n)", text) if line]


def options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--allow-lines", help="只允许等行替换指定原文行，如 2,4-6")
    group.add_argument("--insert-after", type=int, help="只允许在原文第 N 行后插入，0 表示文首")
    group.add_argument("--table-row-after", type=int, help="在第 N 行结束的表格行后仅增一行，保持列数")
    parser.add_argument("--keep-xml-structure", action="store_true", help="保持 XML 标记及属性原样")
    parser.add_argument(
        "--keep-row-indent", action="store_true", help="XML 表格新增行沿用指定行开标签前的空格与制表符"
    )


def from_args(args, source, fmt):
    return make(source, fmt, **{key: getattr(args, key) for key in _FIELDS})


def _ranges(spec):
    require(
        isinstance(spec, str)
        and re.fullmatch(r"[1-9][0-9]*(?:-[1-9][0-9]*)?(?:,[1-9][0-9]*(?:-[1-9][0-9]*)?)*", spec),
        "请用原稿行号或范围，如 2,4-6",
    )
    for item in spec.split(","):
        start, _, end = item.partition("-")
        yield int(start), int(end or start)


def make(
    source,
    fmt,
    *,
    allow_lines=None,
    insert_after=None,
    table_row_after=None,
    keep_xml_structure=False,
    keep_row_indent=False,
):
    require(type(keep_xml_structure) is bool, "XML 结构保护必须是布尔值")
    require(type(keep_row_indent) is bool, "XML 表格行缩进保护必须是布尔值")
    require(
        not keep_row_indent or (fmt == "xml" and table_row_after is not None),
        "--keep-row-indent 只能与 XML 的 --table-row-after 同用",
    )
    actions = {
        k: v
        for k, v in (
            ("allow_lines", allow_lines),
            ("insert_after", insert_after),
            ("table_row_after", table_row_after),
        )
        if v is not None
    }
    require(len(actions) <= 1, "行级限制只能选择一种")
    if not actions and not keep_xml_structure:
        return None
    lines = physical_lines(source)
    require(fmt in ("md", "xml"), "未知格式")
    if allow_lines is not None:
        for a, b in _ranges(allow_lines):
            require(1 <= a <= b <= len(lines), "改动范围不在原稿内")
    for n in (insert_after, table_row_after):
        if n is not None:
            require(type(n) is int and 0 <= n <= len(lines), "插入位置不在原稿内")
            require(n == 0 or lines[n - 1].endswith(("\r", "\n")), "指定行末没有换行，不能只插入独立行")
    if table_row_after is not None:
        require(table_row_after > 0, "请指定已有的表格行")
        if fmt == "md":
            _md_width(lines, table_row_after)
        else:
            _xml_row(source, table_row_after)
            if keep_row_indent:
                actions["keep_row_indent"] = True
    if keep_xml_structure:
        require(
            fmt == "xml" and source.strip() and table_row_after is None,
            "保护已有 XML 结构时禁止新增表格行",
        )
        signature(source)
        actions["keep_xml_structure"] = True
    return actions


def validate(guard, source, fmt):
    if guard is not None:
        require(isinstance(guard, dict) and set(guard) <= set(_FIELDS), "未知改动边界")
        require(make(source, fmt, **guard) == guard, "改动边界不完整")
    return guard


def validate_assembly(source, fmt, guard):
    validate(guard, source, fmt)
    require(
        source.removeprefix("\ufeff").strip() and guard and any(k in guard for k in _FIELDS[:3]),
        "--edits-only 仅适用于有明确行号边界的存量原稿",
    )
    require(
        not (guard.get("insert_after") == 0 and source.startswith("\ufeff")),
        "有 BOM 的原稿不支持仅改动行模式在文首插入",
    )


def _ending(line):
    return line[len(line.rstrip("\r\n")) :]


def assemble(source, fmt, guard, edits):
    """Only the operator supplies coordinates. No model text can name a file."""
    from .review import _validate

    validate_assembly(source, fmt, guard)
    require(isinstance(edits, list), "edits 应为数组，未改动时请返回空数组")
    original = physical_lines(source)
    assembled = original.copy()
    anchor = guard.get("table_row_after", guard.get("insert_after"))
    if "table_row_after" in guard:
        require(len(edits) <= 1, "只允许新增一个独占行的表格行")
    seen = set()
    inserted = []
    for edit in edits:
        require(
            isinstance(edit, dict)
            and set(edit) == {"line", "text"}
            and type(edit["line"]) is int
            and isinstance(edit["text"], str),
            "edits 每项只接受整数 line 和字符串 text",
        )
        n, text = edit["line"], edit["text"]
        require(
            not re.search(r"[\0\n\r\v\f\x1c-\x1e\x85\u2028\u2029\ufeff]", text),
            "每个 text 只能是一行，不能带换行符、BOM 或空字符",
        )
        if anchor is not None:
            require(n == anchor, "插入点和授权位置不一致")
            inserted.append(text + (_ending(original[max(anchor - 1, 0)]) or "\n"))
            continue
        require(
            n not in seen and any(a <= n <= b for a, b in _ranges(guard["allow_lines"])),
            "替换行号重复或越界",
        )
        seen.add(n)
        old = original[n - 1]
        suffix = _ending(old)
        require(text or suffix, "不允许删除原稿末行")
        prefix = "\ufeff" if n == 1 and old.startswith("\ufeff") else ""
        assembled[n - 1] = prefix + text + suffix
    if inserted:
        assembled[anchor:anchor] = inserted
    result = "".join(assembled)
    _validate(result, fmt)
    require(assembled == physical_lines(result), "行边界发生变化，请重新拟稿")
    for kind, start, end, a, b in bounded_edits(guard, original, assembled) or []:
        reason = check_hunk(
            guard, source, fmt, dict(kind=kind, start=start, end=end, after="".join(assembled[a:b]))
        )
        require(not reason, reason)
    if guard.get("keep_xml_structure"):
        require(signature(source) == signature(result), "拟稿更改了受保护的 XML 结构")
    return result


def describe(guard):
    result = []
    if "allow_lines" in guard:
        result.append(f"只允许等行替换原稿第 {guard['allow_lines']} 行，不得插入或删除行")
    if "insert_after" in guard:
        n = guard["insert_after"]
        result.append(f"只允许在原稿第 {n} 行后插入" if n else "只允许在文首插入")
    if "table_row_after" in guard:
        result.append(
            f"只允许在原稿第 {guard['table_row_after']} 行后插入一行表格，保持列数和简单单元格结构"
        )
    if guard.get("keep_row_indent"):
        result.append("新增表格行的开标签须沿用指定行开标签的缩进，逐字保留前导空格和制表符")
    if guard.get("keep_xml_structure"):
        result.append("保护 XML 原有标签、属性和标记，只改文字")
    return "改动边界　" + "。".join(result) + "。"


def _parser():
    p = expat.ParserCreate(namespace_separator="}")

    def reject(*_):
        raise ValueError("XML 结构限制不支持 DTD 或实体声明")

    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.ExternalEntityRefHandler = reject
    return p


def _run(parser, source):
    try:
        parser.Parse(source, True)
    except expat.ExpatError as exc:
        raise ValueError(f"无效 XML，{exc}") from exc


def signature(source):
    """Capture lexical markup, including comments, declarations and attributes."""
    parser = _parser()
    raw = []
    parser.CharacterDataHandler = lambda text: None
    parser.DefaultHandler = raw.append
    _run(parser, source)
    return raw


def _cells(line):
    require(not line.startswith(("    ", "\t")), "缩进代码不能作为表格行")
    row = line.strip()
    require(row.startswith("|") and row.endswith("|"), "仅支持首尾竖线齐全的单行 Markdown 表格")
    require("<!--" not in row and "-->" not in row, "简单表格不允许注释边界")
    # A pair of backslashes escapes itself, leaving a following pipe structural.
    cells = re.split(r"(?<!\\)\|", row.replace("\\\\", ""))
    require(len(cells) >= 3 and not cells[-1], "无法识别表格列")
    return cells[1:-1]


def _separator(cells):
    return all(re.fullmatch(r":?-{3,}:?", c.strip()) for c in cells)


def _md_width(lines, n):
    from .lint import _FENCED

    if lines[0].startswith("\ufeff"):
        lines = [lines[0][1:], *lines[1:]]
    fence = ""
    comment = False
    for line in lines[:n]:
        raw = line.rstrip("\r\n")
        marker = _FENCED.fullmatch(raw)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            continue
        if marker and not comment and not (marker[1].startswith("`") and "`" in marker[2]):
            fence = marker[1]
        for match in re.finditer("<!--|-->", raw):
            comment = match[0] == "<!--"
    require(not fence and not comment, "示例代码或注释不能作为表格行")
    width = len(_cells(lines[n - 1]))
    for j in range(n - 1, 0, -1):
        row = _cells(lines[j])
        require(len(row) == width, "已有表格列数不一致")
        if _separator(row):
            require(len(_cells(lines[j - 1])) == width, "表头和数据列数不一致")
            return width
    raise ValueError("未找到该行所属的 Markdown 表头及分隔行")


def _xml_row(source, n, start=None):
    """Locate a standalone row ending on line n. No spanning cells or nested rows."""
    parser = _parser()
    path = []
    offsets = []
    row = None
    result = []
    widths = {}
    data = source.encode("utf-8")
    spans = {"colspan", "rowspan", "namest", "nameend", "spanname", "morerows"}

    def enter(name, attrs):
        nonlocal row
        tag = name.split("}")[-1]
        if (
            row is None
            and tag in ("row", "tr", "strow")
            and path
            and path[-1]
            in (
                "table",
                "tbody",
                "simpletable",
            )
        ):
            row = dict(
                name=name,
                level=len(path),
                start=parser.CurrentLineNumber,
                offset=parser.CurrentByteIndex,
                parent=offsets[-1],
                cells=[],
                valid=True,
                tag=tag,
            )
        elif row and len(path) == row["level"] + 1:
            accepted = {"row": {"entry"}, "tr": {"td", "th"}, "strow": {"stentry"}}
            if tag not in accepted[row["tag"]] or any(k.split("}")[-1] in spans for k in attrs):
                row["valid"] = False
            row["cells"].append(name)
        elif row and tag in (
            "table",
            "simpletable",
            "row",
            "tr",
            "strow",
            "entry",
            "td",
            "th",
            "stentry",
        ):
            row["valid"] = False
        path.append(tag)
        offsets.append(parser.CurrentByteIndex)

    def leave(name):
        nonlocal row
        path.pop()
        offsets.pop()
        if row and len(path) == row["level"]:
            widths.setdefault(row["parent"], set()).add(len(row["cells"]) if row["valid"] else -1)
            if parser.CurrentLineNumber == n:
                i = row["offset"]
                prev = max(data.rfind(b"\n", 0, i), data.rfind(b"\r", 0, i))
                j = parser.CurrentByteIndex
                end = data.find(b">", j)
                tail = data[end + 1 :].split(b"\n", 1)[0].split(b"\r", 1)[0]
                require(
                    row["valid"]
                    and row["cells"]
                    and not data[prev + 1 : i].strip()
                    and (start is None or row["start"] == start)
                    and data[j : j + 2] == b"</"
                    and end >= 0
                    and not tail.strip(),
                    "只允许独占行、不跨列的简单 XML 表格行",
                )
                result.append((row["parent"], name, row["cells"], data[prev + 1 : i]))
            row = None

    def contents(s):
        if row and len(path) == row["level"] + 1 and s.strip():
            row["valid"] = False

    parser.StartElementHandler = enter
    parser.EndElementHandler = leave
    parser.CharacterDataHandler = contents
    _run(parser, source)
    require(
        len(result) == 1,
        "请指定完整 XML 表格行的结束行号"
        if start is None
        else "新增内容应恰好是一行完整的 XML 表格行，不能附加其他节点",
    )
    parent, name, cells, indent = result[0]
    require(widths[parent] == {len(cells)}, "同一 XML 行组包含跨行、跨列或不等宽的单元格")
    return (name, cells), indent


def bounded_edits(guard, left, right):
    """Anchor known positions before falling back to a generic alignment."""
    if not guard:
        return None
    n = guard.get("insert_after", guard.get("table_row_after"))
    extra = len(right) - len(left)
    if n is not None and extra > 0 and left[:n] == right[:n] and left[n:] == right[n + extra :]:
        return [("insert", n, n, n, n + extra)]
    if "allow_lines" in guard and not extra:
        allowed = set()
        for a, b in _ranges(guard["allow_lines"]):
            allowed.update(range(a - 1, b))

        def status(i):
            if left[i] == right[i]:
                return None
            return i in allowed

        edits = []
        for kind, indices in groupby(range(len(left)), status):
            if kind is None:
                continue
            start = next(indices)
            end = start + 1 + sum(1 for _ in indices)
            edits.append(("replace", start, end, start, end))
        return edits
    return None


def check_hunk(guard, original, fmt, edit):
    """Return a visible reason to reject a particular hunk, or the empty string."""
    if not guard:
        return ""
    start, end = edit["start"], edit["end"]
    inserted = physical_lines(edit["after"])
    if "allow_lines" in guard:
        ranges = list(_ranges(guard["allow_lines"]))
        if (
            edit["kind"] != "replace"
            or len(inserted) != end - start
            or not all(any(a <= i <= b for a, b in ranges) for i in range(start + 1, end + 1))
        ):
            return "只允许指定原稿行内的等行替换"
    for choice in ("insert_after", "table_row_after"):
        if choice not in guard:
            continue
        if edit["kind"] != "insert" or start != guard[choice]:
            return "插入点或改动类型与指定范围不符"
        if choice == "table_row_after":
            lines = physical_lines(original)
            try:
                if fmt == "md":
                    require(len(inserted) == 1, "须恰好新增一个表格行")
                    row = _cells(inserted[0])
                    require(
                        not _separator(row) and len(row) == _md_width(lines, start), "请保持原表列数"
                    )
                else:
                    combined = "".join(lines[:start] + inserted + lines[start:])
                    shape, indent = _xml_row(combined, start + len(inserted), start + 1)
                    expected, prior = _xml_row(original, start)
                    require(shape == expected, "新增 XML 表格行与原行列数或标签不符")
                    if guard.get("keep_row_indent"):
                        require(indent == prior, "新增 XML 表格行开标签的缩进与指定行不符")
            except ValueError as exc:
                return str(exc)
    return ""
