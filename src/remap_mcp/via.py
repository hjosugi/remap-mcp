"""The VIA protocol: what Remap and VIA send to a keyboard.

Reports are 32 bytes, the first byte is the command, and the keyboard answers
with the same report filled in. Other programs may use the interface at the
same time (an open Remap tab, a status daemon); every reader sees every
reply, so a reply is matched by the bytes it echoes.

Reference: quantum/via.h and quantum/via.c in QMK.
"""

from __future__ import annotations

import struct
import time

from .hid import REPORT_SIZE, Connection, HidError

CHUNK = 28  # most payload bytes one report carries

GET_PROTOCOL_VERSION = 0x01
GET_KEYBOARD_VALUE = 0x02
SET_KEYBOARD_VALUE = 0x03
GET_KEYCODE = 0x04
SET_KEYCODE = 0x05
KEYMAP_RESET = 0x06
CUSTOM_SET_VALUE = 0x07
CUSTOM_GET_VALUE = 0x08
CUSTOM_SAVE = 0x09
BOOTLOADER_JUMP = 0x0B
MACRO_GET_COUNT = 0x0C
MACRO_GET_BUFFER_SIZE = 0x0D
MACRO_GET_BUFFER = 0x0E
MACRO_SET_BUFFER = 0x0F
GET_LAYER_COUNT = 0x11
GET_BUFFER = 0x12
UNHANDLED = 0xFF

VALUE_UPTIME = 0x01
VALUE_LAYOUT_OPTIONS = 0x02
VALUE_SWITCH_MATRIX = 0x03

# QMK 0.19 renumbered the keycodes and moved to protocol 11 with it. Older
# firmware would be read and written with the wrong names.
MIN_PROTOCOL = 11

# Lighting: channel -> {value name: (id, bytes)}. quantum/via.h.
LIGHTING = {
    "backlight": (1, {"brightness": (1, 1), "effect": (2, 1)}),
    "rgblight": (2, {"brightness": (1, 1), "effect": (2, 1), "effect_speed": (3, 1), "color": (4, 2)}),
    "rgb_matrix": (3, {"brightness": (1, 1), "effect": (2, 1), "effect_speed": (3, 1), "color": (4, 2)}),
    "led_matrix": (5, {"brightness": (1, 1), "effect": (2, 1), "effect_speed": (3, 1)}),
}


class ViaError(Exception):
    """The keyboard did not do what was asked; the message says why."""


class ViaUnsupported(ViaError):
    """The firmware answered that it does not know the command."""


class Via:
    """One keyboard. `layer_size` is rows x cols of its switch matrix."""

    def __init__(self, connection: Connection, rows: int, cols: int):
        self.connection = connection
        self.rows, self.cols = rows, cols
        self._protocol: int | None = None

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Via:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def call(self, *request: int, echo: int | None = None, timeout: float = 1.0) -> bytes:
        """Send a report and return the reply whose first `echo` bytes match."""
        data = bytes(request)
        echo = len(data) if echo is None else echo
        sent = data.ljust(REPORT_SIZE, b"\0")
        try:
            self.connection.write(data)
            deadline = time.monotonic() + timeout
            while (left := deadline - time.monotonic()) > 0:
                reply = self.connection.read(left)
                if reply is None:
                    break
                reply = reply.ljust(REPORT_SIZE, b"\0")[:REPORT_SIZE]
                # An unknown command comes back whole with its first byte set
                # to 0xFF. Comparing the whole report keeps another program's
                # refusal from being taken for ours.
                if reply[0] == UNHANDLED and reply[1:] == sent[1:]:
                    raise ViaUnsupported(f"this firmware does not support VIA command 0x{data[0]:02X}")
                if reply[:echo] == data[:echo]:
                    return reply
        except HidError as error:
            raise ViaError(str(error)) from None
        raise ViaError("no reply from the keyboard; is it still plugged in?")

    # Identity

    def protocol_version(self) -> int:
        if self._protocol is None:
            reply = self.call(GET_PROTOCOL_VERSION)
            self._protocol = reply[1] << 8 | reply[2]
        return self._protocol

    def require_modern(self) -> None:
        """Refuse firmware whose keycodes are numbered the old way."""
        version = self.protocol_version()
        if version < MIN_PROTOCOL:
            raise ViaError(
                f"this firmware speaks VIA protocol {version} (QMK 0.18 or older), whose keycode numbers differ. "
                f"Protocol {MIN_PROTOCOL} or newer is needed: rebuild the firmware with a current QMK."
            )

    def uptime_ms(self) -> int:
        return struct.unpack_from(">I", self.call(GET_KEYBOARD_VALUE, VALUE_UPTIME), 2)[0]

    def layer_count(self) -> int:
        return self.call(GET_LAYER_COUNT)[1]

    # Keymap

    def keymap(self) -> list[list[int]]:
        """Every layer: lists of rows x cols keycodes in matrix order."""
        self.require_modern()
        size = self.rows * self.cols
        total = self.layer_count() * size * 2
        data = bytearray()
        for offset in range(0, total, CHUNK):
            count = min(CHUNK, total - offset)
            data += self.call(GET_BUFFER, offset >> 8, offset & 0xFF, count)[4 : 4 + count]
        codes = struct.unpack(f">{total // 2}H", data)
        return [list(codes[start : start + size]) for start in range(0, len(codes), size)]

    def get(self, layer: int, index: int) -> int:
        self.require_modern()
        row, col = divmod(index, self.cols)
        reply = self.call(GET_KEYCODE, layer, row, col)
        return reply[4] << 8 | reply[5]

    def set(self, layer: int, index: int, code: int) -> None:
        """Change one key. The keyboard saves it to its EEPROM at once."""
        self.require_modern()
        row, col = divmod(index, self.cols)
        self.call(SET_KEYCODE, layer, row, col, code >> 8, code & 0xFF)
        if self.get(layer, index) != code:
            raise ViaError(f"the keyboard did not keep the change at layer {layer}, key {row},{col}")

    def write(self, keymap: list[list[int]]) -> list[tuple[int, int, int, int]]:
        """Make the keyboard's keymap equal to `keymap`. Returns the changes
        as (layer, index, old, new). Keys that already match are not written."""
        current = self.keymap()
        if len(keymap) > len(current):
            raise ViaError(f"the keyboard has {len(current)} layers, and this keymap has {len(keymap)}")
        changes = []
        for layer, (old, new) in enumerate(zip(current, keymap)):
            for index, (before, after) in enumerate(zip(old, new)):
                if before != after:
                    self.set(layer, index, after)
                    changes.append((layer, index, before, after))
        return changes

    def reset_keymap(self) -> None:
        """Back to the keymap compiled into the firmware."""
        self.call(KEYMAP_RESET, timeout=10.0)

    # Layout options, switch matrix

    def layout_options(self) -> int:
        return struct.unpack_from(">I", self.call(GET_KEYBOARD_VALUE, VALUE_LAYOUT_OPTIONS), 2)[0]

    def set_layout_options(self, value: int) -> None:
        self.call(SET_KEYBOARD_VALUE, VALUE_LAYOUT_OPTIONS, *struct.pack(">I", value), echo=2)
        if self.layout_options() != value:
            raise ViaError("the keyboard did not keep the layout options")

    def pressed(self) -> list[int]:
        """Matrix indexes of the switches held down right now."""
        width = (self.cols + 7) // 8  # bytes per row, most significant first
        if self.protocol_version() < 12:
            # Before protocol 12 the answer has no row offset: one report only.
            if self.rows * width > CHUNK:
                raise ViaError("this firmware cannot report a matrix this large; it needs VIA protocol 12")
            data = bytes(self.call(GET_KEYBOARD_VALUE, VALUE_SWITCH_MATRIX)[2 : 2 + self.rows * width])
        else:
            data, per_report = b"", CHUNK // width
            for offset in range(0, self.rows, per_report):
                count = min(per_report, self.rows - offset)
                data += self.call(GET_KEYBOARD_VALUE, VALUE_SWITCH_MATRIX, offset)[3 : 3 + count * width]
        down = []
        for row in range(self.rows):
            bits = int.from_bytes(data[row * width : (row + 1) * width], "big")
            down += [row * self.cols + col for col in range(self.cols) if bits >> col & 1]
        return down

    # Lighting

    def lighting(self, channel: str) -> dict[str, int | list[int]]:
        """The channel's values: brightness, effect, ... (0-255; color is [hue, saturation])."""
        self.require_modern()  # these commands meant something else before protocol 11
        number, values = LIGHTING[channel]
        out: dict[str, int | list[int]] = {}
        for name, (value_id, size) in values.items():
            reply = self.call(CUSTOM_GET_VALUE, number, value_id)
            out[name] = reply[3] if size == 1 else list(reply[3 : 3 + size])
        return out

    def set_lighting(self, channel: str, name: str, value: int | list[int], save: bool = True) -> None:
        self.require_modern()
        number, values = LIGHTING[channel]
        value_id, size = values[name]
        data = [value] if isinstance(value, int) else list(value)
        if len(data) != size or not all(0 <= byte <= 255 for byte in data):
            what = "a number 0-255" if size == 1 else "[hue, saturation], each 0-255"
            raise ViaError(f"{name} takes {what}")
        self.call(CUSTOM_SET_VALUE, number, value_id, *data, echo=3)
        if save:
            self.call(CUSTOM_SAVE, number)

    # Macros

    def macro_count(self) -> int:
        self.require_modern()  # older firmware stores macros in another encoding
        return self.call(MACRO_GET_COUNT)[1]

    def macro_buffer(self) -> bytes:
        """The macro memory: each macro's bytes followed by a zero."""
        reply = self.call(MACRO_GET_BUFFER_SIZE)
        total = reply[1] << 8 | reply[2]
        data = bytearray()
        for offset in range(0, total, CHUNK):
            count = min(CHUNK, total - offset)
            data += self.call(MACRO_GET_BUFFER, offset >> 8, offset & 0xFF, count)[4 : 4 + count]
        return bytes(data)

    def set_macro_buffer(self, data: bytes) -> None:
        self.require_modern()
        reply = self.call(MACRO_GET_BUFFER_SIZE)
        total = reply[1] << 8 | reply[2]
        if len(data) > total:
            raise ViaError(f"the macros take {len(data)} bytes, and the keyboard has room for {total}")
        data = data.ljust(total, b"\0")
        last = ((total - 1) >> 8, (total - 1) & 0xFF, 1)
        # Like VIA: a non-zero last byte marks the buffer as being written, so
        # a macro key pressed halfway does not play half-written bytes. The
        # firmware plays no macro at all until that byte is zero again, so it
        # is put back even when a write in between fails.
        self.call(MACRO_SET_BUFFER, *last, 0xFF)
        try:
            for offset in range(0, total - 1, CHUNK):
                count = min(CHUNK, total - 1 - offset)
                self.call(MACRO_SET_BUFFER, offset >> 8, offset & 0xFF, count, *data[offset : offset + count])
        finally:
            self.call(MACRO_SET_BUFFER, *last, data[total - 1])

    # Bootloader

    def bootloader(self) -> bool:
        """Ask the firmware to restart into its bootloader. False when it
        refuses: QMK dropped this command from VIA in 0.19, so current
        firmware only has it if its keymap adds it back."""
        try:
            self.call(BOOTLOADER_JUMP, timeout=0.5)
        except ViaUnsupported:
            return False
        except ViaError:
            pass  # gone before it could answer
        return True
