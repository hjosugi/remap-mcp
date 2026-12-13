"""Firmware images: read a .hex or a flash dump and find the keymap inside.

A firmware without VIA cannot be asked for its keymap, but the keymap is a
plain table of 16-bit keycodes in the image, so it can be read out of a .hex
file or out of a dump taken through the bootloader (see bootloader.py).
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from .definition import Definition
from .keycodes import Keycodes

RAW_HID_USAGE_PAGE = bytes.fromhex("0660ff")  # Usage Page 0xFF60, in the HID report descriptor


class FirmwareError(ValueError):
    """A file that is not a usable firmware image; the message says why."""


def is_hex(path: str | Path) -> bool:
    with open(path, "rb") as file:
        return file.read(64).lstrip().startswith(b":")


def load(path: str | Path) -> bytes:
    """The contents of an Intel HEX file or a raw image, without the erased
    (0xFF) tail."""
    path = Path(path).expanduser()
    try:
        data = path.read_bytes()
    except OSError as error:
        raise FirmwareError(f"cannot read {path}: {error.strerror}") from None
    if not data.lstrip().startswith(b":"):
        return data.rstrip(b"\xff")
    image, base = bytearray(), 0
    try:
        for line in data.decode("ascii").split():
            record = bytes.fromhex(line[1:])
            count, address, kind = record[0], record[1] << 8 | record[2], record[3]
            if not line.startswith(":") or len(record) != count + 5 or sum(record) & 0xFF:
                raise ValueError(f"bad record {line[:20]}")
            if kind == 0:
                start = base + address
                if start + count > len(image):
                    image.extend(b"\xff" * (start + count - len(image)))
                image[start : start + count] = record[4 : 4 + count]
            elif kind in (2, 4):
                base = (record[4] << 8 | record[5]) << (4 if kind == 2 else 16)
    except (ValueError, IndexError, UnicodeDecodeError) as error:
        raise FirmwareError(f"{path} is not a valid Intel HEX file: {error}") from None
    return bytes(image)


def has_via(image: bytes) -> bool:
    """True when the firmware has the raw HID interface that VIA and Remap use."""
    return RAW_HID_USAGE_PAGE in image


def names_product(image: bytes, product: str) -> bool:
    """True when the image holds this USB product name (UTF-16, as in a USB
    string descriptor). A firmware built for another keyboard does not."""
    return product.encode("utf-16-le") in image


def sha256(image: bytes) -> str:
    return hashlib.sha256(image).hexdigest()


def _layer_at(image: bytes, offset: int, size: int, unused: list[int], keycodes: Keycodes) -> list[int] | None:
    """The keycodes at offset if they can be a layer of this keyboard."""
    if offset + size * 2 > len(image):
        return None
    layer = struct.unpack_from(f"<{size}H", image, offset)
    if any(layer[index] for index in unused) or not any(layer):
        return None
    if not all(keycodes.is_known(code) for code in layer):
        return None
    return list(layer)


def find_keymap(image: bytes, definition: Definition, keycodes: Keycodes) -> list[list[int]]:
    """The keymap compiled into a firmware image: layers in matrix order.

    Looks for the table by its shape: every entry is a keycode, matrix
    positions without a switch are KC_NO in every layer, and the first layer
    has the letters on it. Works for little-endian images (AVR, ARM).
    """
    size, unused = definition.layer_size, definition.unused()
    best: tuple[int, int] | None = None
    for offset in range(len(image) - size * 2 + 1):  # the table is not always word-aligned
        if image[offset + 1] > 0x7F:  # cheap first check: no keycode is this large
            continue
        layer = _layer_at(image, offset, size, unused, keycodes)
        if layer is None:
            continue
        letters = len({code for code in layer if 0x04 <= code <= 0x1D})
        if letters >= 20 and (best is None or letters > best[0]):
            best = (letters, offset)
    if best is None:
        raise FirmwareError(
            f"no {definition.name} keymap found in this image. It may be built for another keyboard, "
            "or hold its keymap in a form other than a plain table."
        )
    layers, offset = [], best[1]
    while (layer := _layer_at(image, offset, size, unused, keycodes)) is not None:
        layers.append(layer)
        offset += size * 2
    return layers
