"""Build a local walkthrough from the five fixed, fictional exercises."""

import argparse
import contextlib
import io
import sys
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE.parent), str(HERE / "xml")]

import audit  # noqa: E402
import compare  # noqa: E402
import edits  # noqa: E402
import replay  # noqa: E402

from docspec import preview  # noqa: E402
from docspec.common import assert_private, get_json, read, require, save  # noqa: E402


def scores(path):
    def result(folder):
        data = get_json(path / folder / "trial/trial.json")
        return f"{data['passed']} / {len(data['cases'])}"

    checks = get_json(path / "accuracy/scores.json")
    base, scope = checks["base"], checks["scope"]
    runs = get_json(path / "edits/report.json")
    before = f"{base['passed']} / {base['pairs']}"
    after = f"{scope['passed']} / {scope['pairs']}"

    def count(only, fields):
        return sum(v[k] for v in runs.values() if v["only"] is only for k in fields)

    def savings(*fields):
        return f"{1 - count(True, fields) / count(False, fields):.1%}"

    return dict(
        first=result("quickstart"),
        second=result("xml"),
        base=f"{base['flagged']} / {len(base['negative'])}",
        scoped=f"{scope['flagged']} / {len(scope['negative'])}",
        paired=f"均为 <strong>{before}</strong>" if before == after else f"从 {before} 变为 {after}",
        output=savings("output_chars"),
        total=savings("input_chars", "output_chars"),
        exact=f"{sum(row['exact'] for row in runs.values())} / {len(runs)}",
    )


def tour(path):
    assert_private(path)
    require(not path.exists(), "目标已存在，请换用新目录。")
    template = Template(read(HERE / "tour.html"))
    replay.fixed_inputs()
    path.mkdir(mode=0o700, exist_ok=False, parents=True)
    save(path / ".gitignore", "*\n")
    for folder, build in (
        ("quickstart", preview.create),
        ("xml", replay.replay),
        ("accuracy", compare.main),
        ("edits", edits.replay),
        ("audit", audit.run),
    ):
        print(f"正在生成 {folder}", flush=True)
        with contextlib.redirect_stdout(io.StringIO()):
            build(path / folder)
        require((path / folder / "index.html").is_file(), "缺少子页面")
    save(path / "index.html", template.substitute(scores(path)))
    print(f"请打开 {path / 'index.html'}。仅虚构样本，未审批正文。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="一次生成五份虚构离线练习")
    parser.add_argument("destination", type=Path, help="软件目录之外的新路径")
    try:
        tour(parser.parse_args().destination.absolute())
    except (ValueError, KeyError, OSError, ZeroDivisionError) as err:
        print(f"演练停止，{err}", file=sys.stderr)
        sys.exit(2)
