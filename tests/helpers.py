"""Builders for the firmware images the tests feed to the package."""

from __future__ import annotations

import struct

from remap_mcp import definition


def make_image(
    definition_: definition.Definition,
    keymap: list[list[int]],
    via: bool = True,
    before: bytes = b"\x0c\x94\x5b\x1e" * 80 + b"\x00" * 40,
    after: bytes = b"\x00" * 64 + b"\x08\x95" * 50,
) -> bytes:
    """A firmware image as far as this package looks at one: the USB product
    name, the raw HID usage page when it has VIA, and the keymap table.

    By default the table starts at an odd offset, right after a run of zero
    bytes, and is followed by more zeros: the padding a real image has, which
    a careless search takes for the start of the table or for extra layers.
    """
    image = bytearray(definition_.name.encode("utf-16-le"))
    image += bytes.fromhex("0660ff0961") if via else b""
    image += before
    if len(image) % 2 == 0:
        image += b"\x00"
    for layer in keymap:
        image += struct.pack(f"<{len(layer)}H", *layer)
    return bytes(image + after)


def to_hex(image: bytes) -> str:
    """Intel HEX text of an image."""
    lines = []
    for address in range(0, len(image), 16):
        chunk = image[address : address + 16]
        record = bytes([len(chunk), address >> 8, address & 0xFF, 0]) + chunk
        lines.append(":" + (record + bytes([-sum(record) & 0xFF])).hex().upper())
    return "\n".join([*lines, ":00000001FF"]) + "\n"
