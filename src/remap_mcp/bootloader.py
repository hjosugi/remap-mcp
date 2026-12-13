"""Caterina bootloader (Pro Micro, ATmega32U4): write and read the flash.

Caterina shows up as a serial port and speaks AVR109, the protocol avrdude
calls "avr109" and Remap uses from the browser. It stays for 8 seconds after
a reset, and only block reads and writes restart that clock, so the first
thing done here is a read.

The bootloader's own flash (the top 4 KB) is never written: an image that
would reach it is refused, so a failed or wrong flash can always be redone.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import Protocol

FLASH_SIZE = 0x8000
APP_SIZE = 0x7000  # the bootloader owns the last 4 KB
EEPROM_SIZE = 0x400
PAGE = 128
SIGNATURE = bytes([0x87, 0x95, 0x1E])  # ATmega32U4, in the order the bootloader sends it

# USB ids of the common Caterina bootloaders (QMK's 50-qmk.rules).
KNOWN_IDS = {
    (0x1B4F, 0x9203), (0x1B4F, 0x9205), (0x1B4F, 0x9207),  # SparkFun Pro Micro
    (0x2341, 0x0036), (0x2341, 0x0037), (0x2A03, 0x0036), (0x2A03, 0x0037),  # Arduino Leonardo, Micro
    (0x1FFB, 0x0101), (0x239A, 0x000C),  # Pololu A-Star, Adafruit Feather 32u4
}  # fmt: skip

Progress = Callable[[str], None]


class BootloaderError(Exception):
    """Flashing or reading failed; the message says what to do next."""


class SerialPort(Protocol):
    def write(self, data: bytes) -> int | None: ...
    def read(self, size: int) -> bytes: ...
    def close(self) -> None: ...


def serial_ports() -> dict[str, tuple[int, int]]:
    """USB serial ports on this computer: {device: (vendor id, product id)}."""
    from serial.tools import list_ports

    return {port.device: (port.vid, port.pid) for port in list_ports.comports() if port.vid is not None}


def find_port(before: set[str], seconds: float) -> str | None:
    """The serial port of a Caterina bootloader, or None after `seconds`.

    A port with one of the known Caterina USB ids counts even if it was
    there before the call (the reset button was pressed first). Any other
    port counts only if it appeared after `before` was taken; identify()
    then checks that it really is Caterina.
    """
    deadline = time.monotonic() + seconds
    while True:
        ports = serial_ports()
        known = sorted(device for device, ids in ports.items() if ids in KNOWN_IDS)
        new = sorted(device for device in ports if device not in before)
        if known or new:
            return (known or new)[0]
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)


def open_port(device: str) -> SerialPort:
    """Open the port, retrying while the OS is still setting it up."""
    import serial

    deadline = time.monotonic() + 3
    while True:
        try:
            return serial.Serial(device, 57600, timeout=5, write_timeout=5)
        except (serial.SerialException, OSError) as error:
            if time.monotonic() >= deadline:
                raise BootloaderError(
                    f"cannot open {device}: {error}. On Linux the bootloader's serial port needs a udev rule "
                    "(QMK's 50-qmk.rules) or membership of the dialout/uucp group."
                ) from None
            time.sleep(0.2)


class Caterina:
    def __init__(self, port: SerialPort):
        self.port = port

    def close(self) -> None:
        self.port.close()

    def _ask(self, command: bytes, size: int) -> bytes:
        try:
            self.port.write(command)
            reply = self.port.read(size)
        except OSError as error:  # serial.SerialException is one
            raise BootloaderError(
                f"lost the connection to the bootloader ({error}). Enter the bootloader again and retry."
            ) from None
        if len(reply) != size:
            raise BootloaderError(
                "the bootloader stopped answering (it leaves after 8 idle seconds). "
                "Enter the bootloader again and retry; nothing is broken."
            )
        return reply

    def _ok(self, command: bytes) -> None:
        if self._ask(command, 1) != b"\r":
            raise BootloaderError(f"the bootloader refused command {command[:1]!r}")

    def identify(self) -> None:
        """Make sure this is Caterina on an ATmega32U4, and restart its clock."""
        # Drop anything a modem prober sent the port an answer for.
        discard = getattr(self.port, "reset_input_buffer", None)
        if discard is not None:
            with contextlib.suppress(OSError):
                discard()
        name = self._ask(b"S", 7)
        if name != b"CATERIN":
            raise BootloaderError(
                f"the device on this port is not a Caterina bootloader (it answered {name!r}). "
                "Only Caterina (Pro Micro and compatibles) is supported; DFU and UF2 boards are not."
            )
        self._set_address(0)
        self._read_block(PAGE, b"F")  # a block read restarts the 8 second clock
        if self._ask(b"s", 3) != SIGNATURE:
            raise BootloaderError("the microcontroller is not an ATmega32U4")

    def _set_address(self, address: int) -> None:
        self._ok(b"A" + address.to_bytes(2, "big"))

    def _read_block(self, size: int, memory: bytes) -> bytes:
        return self._ask(b"g" + size.to_bytes(2, "big") + memory, size)

    def read(self, memory: bytes, size: int, progress: Progress | None = None) -> bytes:
        """`size` bytes of flash (b"F") or EEPROM (b"E") from address 0."""
        self._set_address(0)
        data = bytearray()
        while len(data) < size:
            data += self._read_block(min(PAGE, size - len(data)), memory)
            if progress and len(data) % (PAGE * 32) == 0:
                progress(f"read {len(data)} of {size} bytes")
        return bytes(data)

    def write_flash(self, image: bytes, progress: Progress | None = None) -> None:
        """Erase the application, write `image` at address 0 and read it back."""
        if len(image) > APP_SIZE:
            raise BootloaderError(f"the firmware is {len(image)} bytes; at most {APP_SIZE} fit below the bootloader")
        image = image.ljust(-(-len(image) // PAGE) * PAGE, b"\xff")
        self._ok(b"P")
        self._ok(b"e")
        self._set_address(0)
        for offset in range(0, len(image), PAGE):
            self._ok(b"B" + PAGE.to_bytes(2, "big") + b"F" + image[offset : offset + PAGE])
            if progress and (offset // PAGE) % 32 == 31:
                progress(f"wrote {offset + PAGE} of {len(image)} bytes")
        written = self.read(b"F", len(image))
        if written != image:
            where = next(i for i, (a, b) in enumerate(zip(written, image)) if a != b)
            raise BootloaderError(
                f"the flash does not match what was written (first difference at 0x{where:04X}). "
                "The keyboard has no working firmware now, but the bootloader is intact: "
                "enter it with the reset button and flash again."
            )
        self._ok(b"L")
        if progress:
            progress(f"verified {len(image)} bytes")

    def leave(self) -> None:
        """Start the firmware."""
        with contextlib.suppress(BootloaderError):  # it may already be gone
            self._ok(b"E")
