"""A keyboard that exists only in memory and answers like VIA firmware.

Used by the tests, and by REMAP_MCP_SIMULATE=<definition name> to try the
server without hardware: every tool works, and nothing real is touched.
It follows quantum/via.c of QMK 0.22 (VIA protocol 12).
"""

from __future__ import annotations

import struct
from collections import deque

from .hid import REPORT_SIZE

PROTOCOL = 12
MACRO_COUNT = 16
MACRO_BYTES = 128


class SimulatedKeyboard:
    """State of the fake keyboard; `connect()` gives a Connection to it."""

    def __init__(
        self,
        rows: int,
        cols: int,
        keymap: list[list[int]],
        protocol: int = PROTOCOL,
        bootloader_jump: bool = False,
    ):
        self.rows, self.cols, self.protocol = rows, cols, protocol
        # QMK took the jump command out of VIA in 0.19; only firmware whose
        # keymap handles it (or older firmware) restarts on request.
        self.bootloader_jump = bootloader_jump
        self.default = [list(layer) for layer in keymap]
        self.keymap = [list(layer) for layer in keymap]
        self.layout_options = 0
        self.macros = bytearray(MACRO_BYTES)
        self.lighting = {(2, 1): [128], (2, 2): [1], (2, 3): [0], (2, 4): [0, 255]}  # rgblight
        self.saved_lighting = dict(self.lighting)
        self.pressed: set[int] = set()
        self.in_bootloader = False
        self.uptime_ms = 5000

    def connect(self) -> SimulatedConnection:
        return SimulatedConnection(self)

    def handle(self, report: bytes) -> bytes | None:
        """The reply to one report, as raw_hid_receive() would give it."""
        data = bytearray(report.ljust(REPORT_SIZE, b"\0"))
        command, args = data[0], data[1:]
        flat = [code for layer in self.keymap for code in layer]
        if command == 0x01:
            data[1:3] = struct.pack(">H", self.protocol)
        elif command == 0x02 and args[0] == 0x01:
            data[2:6] = struct.pack(">I", self.uptime_ms)
        elif command == 0x02 and args[0] == 0x02:
            data[2:6] = struct.pack(">I", self.layout_options)
        elif command == 0x02 and args[0] == 0x03:
            width = (self.cols + 7) // 8
            offset = args[1] if self.protocol >= 12 else 0
            start = 3 if self.protocol >= 12 else 2
            for row in range(offset, min(self.rows, offset + 28 // width)):
                bits = sum(1 << col for col in range(self.cols) if row * self.cols + col in self.pressed)
                data[start : start + width] = bits.to_bytes(width, "big")
                start += width
        elif command == 0x03 and args[0] == 0x02:
            # VIA_EEPROM_LAYOUT_OPTIONS_SIZE is one byte unless a keyboard asks for more.
            self.layout_options = struct.unpack_from(">I", args, 1)[0] & 0xFF
        elif command == 0x04:
            layer, row, col = args[0], args[1], args[2]
            inside = layer < len(self.keymap) and row < self.rows and col < self.cols
            data[4:6] = struct.pack(">H", self.keymap[layer][row * self.cols + col] if inside else 0)
        elif command == 0x05:
            layer, row, col = args[0], args[1], args[2]
            if layer < len(self.keymap) and row < self.rows and col < self.cols:  # else ignored, as in dynamic_keymap.c
                self.keymap[layer][row * self.cols + col] = args[3] << 8 | args[4]
        elif command == 0x06:
            self.keymap = [list(layer) for layer in self.default]
        elif command in (0x07, 0x08, 0x09) and args[0] == 2:  # rgblight only
            key = (args[0], args[1])
            if command == 0x09:
                self.saved_lighting = dict(self.lighting)
            elif key not in self.lighting:
                data[0] = 0xFF
            elif command == 0x07:
                self.lighting[key] = list(args[2 : 2 + len(self.lighting[key])])
            else:
                value = self.lighting[key]
                data[3 : 3 + len(value)] = bytes(value)
        elif command == 0x0B and self.bootloader_jump:
            self.in_bootloader = True
            return None  # gone before it can answer
        elif command == 0x0C:
            data[1] = MACRO_COUNT
        elif command == 0x0D:
            data[1:3] = struct.pack(">H", MACRO_BYTES)
        elif command == 0x0E:
            offset, size = args[0] << 8 | args[1], args[2]
            data[4 : 4 + size] = self.macros[offset : offset + size]
        elif command == 0x0F:
            offset, size = args[0] << 8 | args[1], args[2]
            self.macros[offset : offset + size] = args[3 : 3 + size]
        elif command == 0x11:
            data[1] = len(self.keymap)
        elif command == 0x12:
            offset, size = args[0] << 8 | args[1], args[2]
            raw = struct.pack(f">{len(flat)}H", *flat)
            data[4 : 4 + size] = raw[offset : offset + size].ljust(size, b"\0")
        else:
            data[0] = 0xFF  # id_unhandled
        return bytes(data)


class SimulatedConnection:
    def __init__(self, keyboard: SimulatedKeyboard):
        self.keyboard = keyboard
        self.replies: deque[bytes] = deque()
        self.closed = False

    def write(self, report: bytes) -> None:
        reply = self.keyboard.handle(report)
        if reply is not None:
            self.replies.append(reply)

    def read(self, timeout: float) -> bytes | None:
        return self.replies.popleft() if self.replies else None

    def close(self) -> None:
        self.closed = True


class SimulatedCaterina:
    """A serial port with a Caterina bootloader behind it (AVR109)."""

    def __init__(self, flash: bytes = b"", eeprom: bytes = b"", name: bytes = b"CATERIN"):
        self.flash = bytearray(flash.ljust(0x8000, b"\xff"))
        self.eeprom = bytearray(eeprom.ljust(0x400, b"\xff"))
        self.name = name
        self.address = 0  # in bytes; the host sends words for flash
        self.out = bytearray()
        self.left = False
        self.corrupt: int | None = None  # flip one byte of what is written, to test verification

    def write(self, data: bytes) -> int:
        command, args = data[:1], data[1:]
        if command == b"S":
            self.out += self.name
        elif command == b"s":
            self.out += bytes([0x87, 0x95, 0x1E])
        elif command in (b"P", b"L"):
            self.out += b"\r"
        elif command == b"E":
            self.left = True
            self.out += b"\r"
        elif command == b"e":
            self.flash[:0x7000] = b"\xff" * 0x7000
            self.out += b"\r"
        elif command == b"A":
            self.address = int.from_bytes(args[:2], "big")
            self.out += b"\r"
        elif command == b"B":
            size, payload = int.from_bytes(args[:2], "big"), bytearray(args[3 : 3 + int.from_bytes(args[:2], "big")])
            start = self.address * 2
            if self.corrupt is not None and start <= self.corrupt < start + size:
                payload[self.corrupt - start] ^= 0xFF
            self.flash[start : start + size] = payload
            self.address += size // 2
            self.out += b"\r"
        elif command == b"g":
            size, memory = int.from_bytes(args[:2], "big"), args[2:3]
            if memory == b"F":
                self.out += self.flash[self.address * 2 : self.address * 2 + size]
                self.address += size // 2
            else:
                self.out += self.eeprom[self.address : self.address + size]
                self.address += size
        return len(data)

    def read(self, size: int) -> bytes:
        data, self.out = bytes(self.out[:size]), self.out[size:]
        return data

    def close(self) -> None:
        pass
