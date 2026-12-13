"""Tests never touch real hardware: the HID and serial port lists are empty,
and every keyboard is the simulated Keyball61."""

from __future__ import annotations

import pytest

from remap_mcp import bootloader, definition, hid
from remap_mcp.config import Config, KeyboardSettings
from remap_mcp.keycodes import Keycodes
from remap_mcp.service import Remap

LAYERS = ["BASE", "MOUSE", "LOWER", "RAISE", "ADJUST"]


@pytest.fixture(autouse=True)
def no_hardware(monkeypatch):
    monkeypatch.setattr(hid, "interfaces", lambda: [])
    monkeypatch.setattr(bootloader, "serial_ports", lambda: {})
    for name in ("REMAP_MCP_CONFIG", "REMAP_MCP_LANGUAGE", "REMAP_MCP_OS_LAYOUT", "REMAP_MCP_SIMULATE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def keyball61() -> definition.Definition:
    return definition.find(0x5957, 0x0100)


@pytest.fixture
def keycodes(keyball61) -> Keycodes:
    return Keycodes("us", "en", keyball61.custom_keycodes)


@pytest.fixture
def remap() -> Remap:
    config = Config(keyboards={"5957:0100": KeyboardSettings(layers=LAYERS)})
    return Remap(config, simulate="keyball61")
