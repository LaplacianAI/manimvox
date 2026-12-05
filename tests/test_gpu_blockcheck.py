"""`blocks check` on a GPU block: the function's return value and the uniform declarations (issue #77)."""
import json
import shutil
from pathlib import Path

from manimvox import blockcheck

REG = Path(__file__).resolve().parents[1] / "blocks"


def copy_nebula(tmp_path):
    reg = tmp_path / "reg"
    reg.mkdir()
    shutil.copytree(REG / "nebula-bg", reg / "nebula-bg", ignore=shutil.ignore_patterns("__pycache__"))
    return reg


def errors(found):
    return [f.message for f in found if f.level == blockcheck.ERROR]


def test_a_gpu_block_must_return_a_dict(tmp_path):
    reg = copy_nebula(tmp_path)
    py = reg / "nebula-bg" / "block.py"
    lines = py.read_text(encoding="utf-8").splitlines()
    lines[-1] = '    return ["block", "nebula-bg"]'
    py.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert errors(blockcheck.check_dynamic(reg / "nebula-bg")) == ["nebula_bg() returns list, not a dict"]


def test_the_bundled_gpu_block_returns_a_dict():
    assert errors(blockcheck.check_dynamic(REG / "nebula-bg")) == []


def test_a_gpu_block_uniform_role_default_must_be_a_theme_role(tmp_path):
    reg = copy_nebula(tmp_path)
    f = reg / "nebula-bg" / "block.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["uniforms"][1]["default"] = "magenta"
    f.write_text(json.dumps(data), encoding="utf-8")
    assert any("'magenta' is not a theme role" in m for m in errors(blockcheck.check_static(reg / "nebula-bg", registry=True)))


def test_a_gpu_block_uniform_range_must_be_finite_numbers(tmp_path):
    reg = copy_nebula(tmp_path)
    f = reg / "nebula-bg" / "block.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["uniforms"][0]["max"] = "1"
    f.write_text(json.dumps(data), encoding="utf-8")
    assert any("max must be a finite number" in m for m in errors(blockcheck.check_static(reg / "nebula-bg", registry=True)))


def test_a_huge_integer_range_is_an_error_not_a_crash(tmp_path):
    reg = copy_nebula(tmp_path)
    f = reg / "nebula-bg" / "block.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["uniforms"][0]["max"] = 10**400
    f.write_text(json.dumps(data), encoding="utf-8")
    found = errors(blockcheck.check_static(reg / "nebula-bg", registry=True))
    assert any("max" in m and "too large for a 32-bit float" in m for m in found)
