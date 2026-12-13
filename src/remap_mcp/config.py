"""Settings: how to read the keys, and what the user calls their layers.

Read from the first of: the file named by REMAP_MCP_CONFIG, ./remap-mcp.toml
in the working directory, ~/.config/remap-mcp/config.toml. No file is fine.

    language = "ja"         # words on drawn keycaps: "en" or "ja"
    os_layout = "jis"       # the layout the OS is set to: "us" or "jis"
    definitions = ["~/keyboards"]   # more VIA definition files (*.json)

    [keyboards."5957:0100"]          # by USB vendor:product id
    layers = ["BASE", "MOUSE", "LOWER", "RAISE", "ADJUST"]
    firmware = "firmware/keyboard.hex"   # what remap_flash_firmware writes by default
    layout_options = { "Ball availability" = "Right" }   # used when the keyboard cannot be asked
    [keyboards."5957:0100".notes]        # a sentence under a layer's name in drawings
    1 = "Turns on while the trackball moves"
    [keyboards."5957:0100".keycaps]      # what is printed on a cap, by "row,col"
    "2,0" = "Fn"

REMAP_MCP_LANGUAGE and REMAP_MCP_OS_LAYOUT override the file.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """A settings file that cannot be used; the message says why."""


@dataclass
class KeyboardSettings:
    layers: list[str] = field(default_factory=list)
    notes: dict[int, str] = field(default_factory=dict)
    keycaps: dict[str, str] = field(default_factory=dict)
    firmware: Path | None = None
    layout_options: dict[str, str] = field(default_factory=dict)


@dataclass
class Config:
    language: str = "en"
    os_layout: str = "us"
    definitions: list[Path] = field(default_factory=list)
    keyboards: dict[str, KeyboardSettings] = field(default_factory=dict)
    path: Path | None = None

    def keyboard(self, usb_id: str) -> KeyboardSettings:
        return self.keyboards.get(usb_id.lower(), KeyboardSettings())


def _candidates() -> list[Path]:
    paths = []
    if os.environ.get("REMAP_MCP_CONFIG"):
        paths.append(Path(os.environ["REMAP_MCP_CONFIG"]).expanduser())
    paths.append(Path.cwd() / "remap-mcp.toml")
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    paths.append(base / "remap-mcp/config.toml")
    return paths


def load(path: Path | None = None) -> Config:
    if path is None:
        named = os.environ.get("REMAP_MCP_CONFIG")
        path = next((candidate for candidate in _candidates() if candidate.is_file()), None)
        if named and path != Path(named).expanduser():
            raise ConfigError(f"REMAP_MCP_CONFIG names {named}, which does not exist")
    config = Config(path=path)
    if path is not None:
        try:
            data = tomllib.loads(path.read_text())
        except (OSError, tomllib.TOMLDecodeError) as error:
            raise ConfigError(f"cannot read {path}: {error}") from None
        root = path.parent

        def resolve(value: str) -> Path:
            found = Path(value).expanduser()
            return found if found.is_absolute() else root / found

        try:
            config.language = str(data.get("language", config.language))
            config.os_layout = str(data.get("os_layout", config.os_layout))
            config.definitions = [resolve(item) for item in data.get("definitions", [])]
            for usb_id, entry in data.get("keyboards", {}).items():
                config.keyboards[usb_id.lower()] = KeyboardSettings(
                    layers=[str(name) for name in entry.get("layers", [])],
                    notes={int(number): str(note) for number, note in entry.get("notes", {}).items()},
                    keycaps={str(key): str(cap) for key, cap in entry.get("keycaps", {}).items()},
                    firmware=resolve(entry["firmware"]) if "firmware" in entry else None,
                    layout_options={str(k): str(v) for k, v in entry.get("layout_options", {}).items()},
                )
        except (TypeError, ValueError, AttributeError) as error:
            raise ConfigError(f"{path}: {error}") from None
    config.language = os.environ.get("REMAP_MCP_LANGUAGE", config.language)
    config.os_layout = os.environ.get("REMAP_MCP_OS_LAYOUT", config.os_layout)
    if config.language not in ("en", "ja"):
        raise ConfigError(f"language must be 'en' or 'ja', not {config.language!r}")
    if config.os_layout not in ("us", "jis"):
        raise ConfigError(f"os_layout must be 'us' or 'jis', not {config.os_layout!r}")
    return config
