import pytest

from remap_mcp import config


def test_defaults_without_a_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "none"))
    loaded = config.load()
    assert (loaded.language, loaded.os_layout, loaded.path) == ("en", "us", None)
    assert loaded.keyboard("5957:0100").layers == []


def test_file_in_the_working_directory(tmp_path, monkeypatch):
    (tmp_path / "remap-mcp.toml").write_text(
        """
language = "ja"
os_layout = "jis"
definitions = ["defs"]

[keyboards."5957:0100"]
layers = ["BASE", "MOUSE"]
firmware = "firmware/kb.hex"
layout_options = { "Ball availability" = "Right" }
[keyboards."5957:0100".notes]
1 = "auto"
[keyboards."5957:0100".keycaps]
"2,0" = "Fn"
"""
    )
    monkeypatch.chdir(tmp_path)
    loaded = config.load()
    board = loaded.keyboard("5957:0100")
    assert (loaded.language, loaded.os_layout) == ("ja", "jis")
    assert loaded.definitions == [tmp_path / "defs"]
    assert board.layers == ["BASE", "MOUSE"] and board.notes == {1: "auto"} and board.keycaps == {"2,0": "Fn"}
    assert board.firmware == tmp_path / "firmware/kb.hex"  # relative to the settings file
    assert board.layout_options == {"Ball availability": "Right"}


def test_environment_overrides(tmp_path, monkeypatch):
    path = tmp_path / "custom.toml"
    path.write_text('language = "ja"\n')
    monkeypatch.setenv("REMAP_MCP_CONFIG", str(path))
    monkeypatch.setenv("REMAP_MCP_LANGUAGE", "en")
    monkeypatch.setenv("REMAP_MCP_OS_LAYOUT", "jis")
    loaded = config.load()
    assert (loaded.language, loaded.os_layout, loaded.path) == ("en", "jis", path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('language = "fr"', "language must be"),
        ('os_layout = "dvorak"', "os_layout must be"),
        ("language = ", "cannot read"),
    ],
)
def test_bad_files(tmp_path, monkeypatch, text, message):
    path = tmp_path / "bad.toml"
    path.write_text(text)
    monkeypatch.setenv("REMAP_MCP_CONFIG", str(path))
    with pytest.raises(config.ConfigError, match=message):
        config.load()


def test_named_file_must_exist(tmp_path, monkeypatch):
    monkeypatch.setenv("REMAP_MCP_CONFIG", str(tmp_path / "missing.toml"))
    with pytest.raises(config.ConfigError, match="does not exist"):
        config.load()
