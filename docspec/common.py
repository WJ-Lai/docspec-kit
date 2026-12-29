"""Small file primitives shared by local workflows."""

import hashlib
import json
import re
from pathlib import Path


def digest(value):
    if not isinstance(value, bytes):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def parse_json(text, *, model=False):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"重复 JSON 键 {k!r}")
            out[k] = v
        return out

    def invalid(_):
        raise ValueError("JSON 不能包含非有限数字")

    text = text.lstrip("\ufeff").strip()
    if model:
        fence = re.fullmatch(r"\x60{3}(?:json)?\s*\n(.*)\n\x60{3}", text, re.S | re.I)
        if fence:
            text = fence[1]
    obj = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(obj, dict):
        raise ValueError("需要一个 JSON 对象")
    return obj


def read(file):
    file = Path(file)
    if file.is_symlink() or not file.is_file():
        raise ValueError(f"需要已存在的普通文件，禁止符号链接：{file.name}")
    text = file.read_bytes().decode("utf-8")
    if "\x00" in text:
        raise ValueError(f"请使用 UTF-8 文本：{file.name}")
    return text


def dump(file, obj):
    save(file, json_text(obj))


def save(file, text):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("xb") as out:
        out.write(text.encode("utf-8"))


def get_json(file, *, model=False):
    try:
        return parse_json(read(file), model=model)
    except (ValueError, RecursionError) as err:
        raise ValueError(f"{file} 读取失败，{err}") from err


def require(condition, message):
    if not condition:
        raise ValueError(message)


def plain(s):
    return isinstance(s, str) and bool(s.strip()) and "\x00" not in s


def assert_private(directory):
    root = Path(__file__).resolve().parents[1]
    if root.name == "scripts" and (root.parent / "compiled.json").is_file():
        root = root.parent
    folder = Path(directory).resolve()
    require(not folder.is_relative_to(root), "请将工作区建在软件目录之外，避免误发布内部资料。")


def clean_dir(folder):
    folder = Path(folder)
    require(folder.is_dir() and not folder.is_symlink(), f"目录缺失或为链接：{folder.name}")


def assert_output(work, target):
    """Keep business output separate from inputs, source code and published packs."""
    assert_private(target)
    root = Path(work).resolve()
    out = Path(target).resolve()
    if (root / "mode.json").exists():
        require(not out.is_relative_to(root), "请将业务输出放在 quick 目录之外")
        root = root.parent
    if (root / "compiled.json").is_file():
        require(not out.is_relative_to(root), "请将业务输出放在写作包之外")
        if root.parent.name == "pack" and (root.parent.parent / "input").is_dir():
            root = root.parent.parent
    for protected in ("input", "pack", "quick"):
        require(
            not out.is_relative_to((root / protected).resolve()),
            "请将业务输出放在 input、pack 和 quick 目录之外",
        )
