"""Builders for the firmware images the tests feed to the package."""

from __future__ import annotations

import struct

from remap_mcp import definition


def make_image(definition_: definition.Definition, keymap: list[list[int]], via: bool = True, pad: int = 301) -> bytes:
    """A firmware image as far as this package looks at one: the USB product
    name, the raw HID usage page when it has VIA, and the keymap table at an
    odd offset."""
    image = bytearray(b"\x0c\x94" * (pad // 2) + b"\x00")
    image += definition_.name.encode("utf-16-le")
    image += bytes.fromhex("0660ff0961") if via else b""
    image += b"\x91" * (pad - len(image) % 2)
    for layer in keymap:
        image += struct.pack(f"<{len(layer)}H", *layer)
    return bytes(image + b"\x08\x95" * 50)


def to_hex(image: bytes) -> str:
    """Intel HEX text of an image."""
    lines = []
    for address in range(0, len(image), 16):
        chunk = image[address : address + 16]
        record = bytes([len(chunk), address >> 8, address & 0xFF, 0]) + chunk
        lines.append(":" + (record + bytes([-sum(record) & 0xFF])).hex().upper())
    return "\n".join([*lines, ":00000001FF"]) + "\n"
