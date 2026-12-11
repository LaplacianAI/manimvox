"""Registry folders: the name rule and listing a registry with a broken or shadowed block.json."""
import pytest

from manimvox.blocks import all_blocks, all_blocks_multi, get_block_multi
from manimvox.cli import main
from tests.test_blocks import _project, _registry


@pytest.mark.parametrize("name", ["venn\n", "\nvenn", "venn\n\n"])
def test_a_name_with_a_newline_is_refused(tmp_path, name):
    with pytest.raises(ValueError, match="no block named"):
        get_block_multi(name, [_registry(tmp_path, "team")])


def test_a_name_with_a_trailing_newline_is_refused_everywhere(tmp_path, monkeypatch, capsys):
    from manimvox import blocks

    assert blocks.NAME.fullmatch("venn") and not blocks.NAME.fullmatch("venn\n")
    team = _registry(tmp_path, "team")
    with pytest.raises(ValueError, match="no block named"):
        get_block_multi("venn\n", [team])
    d = _project(tmp_path, monkeypatch)
    assert main(["add", "venn\n", "--root", str(team)]) == 1
    assert "no block named" in capsys.readouterr().err
    assert not (d / "blocks").exists()
    bad = _registry(tmp_path, "bad")
    f = bad / "venn" / "block.json"
    f.write_text(f.read_text(encoding="utf-8").replace('"name": "venn"', '"name": "venn\\n"'), encoding="utf-8")
    with pytest.raises(ValueError, match="must equal the folder name"):
        all_blocks(bad)


def test_a_broken_block_json_fails_the_listing_naming_the_file_unless_the_block_is_shadowed(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MANIMVOX_BLOCKS", raising=False)
    a = _registry(tmp_path, "a", ("venn", "only-a"))
    b = _registry(tmp_path, "b", ("venn", "only-b"))
    broken = b / "venn" / "block.json"
    broken.write_text("{not json", encoding="utf-8")
    assert {x.name for x in all_blocks_multi([a, b])} == {"venn", "only-a", "only-b"}  # shadowed: not read
    assert main(["add", "--list", "--root", str(a), "--root", str(b)]) == 0
    assert "only-b" in capsys.readouterr().out
    with pytest.raises(ValueError, match="block.json") as e:  # not shadowed: a clear error naming the file
        all_blocks_multi([b, a])
    assert str(broken) in str(e.value)
    assert main(["add", "--list", "--root", str(b)]) == 1
    assert str(broken) in capsys.readouterr().err


def test_add_copies_no_block_when_a_gpu_block_needs_the_feature(tmp_path, monkeypatch, capsys):
    d = _project(tmp_path, monkeypatch)
    monkeypatch.delenv("MANIMVOX_EXPERIMENTAL", raising=False)
    assert main(["add", "venn", "nebula-bg"]) == 1
    assert "experimental and off" in capsys.readouterr().err
    assert not (d / "blocks").exists()  # not even venn
    monkeypatch.setenv("MANIMVOX_EXPERIMENTAL", "gpu")
    assert main(["add", "venn", "nebula-bg"]) == 0
    assert (d / "blocks" / "venn.py").exists() and (d / "blocks" / "nebula-bg" / "block.wgsl").exists()
