"""Raw HID: find keyboards and exchange 32-byte reports with them.

VIA talks over a vendor-defined HID interface (usage page 0xFF60, usage
0x61). On Linux this module reads /sys and /dev/hidraw* directly and needs
nothing installed. Elsewhere it uses the hidapi package.
"""

from __future__ import annotations

import os
import select
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

USAGE_PAGE, USAGE = 0xFF60, 0x61
_USAGE_PAGE_ITEM = bytes([0x06, USAGE_PAGE & 0xFF, USAGE_PAGE >> 8])  # as it appears in a report descriptor
REPORT_SIZE = 32


class HidError(Exception):
    """A keyboard that cannot be opened or does not answer."""


@dataclass(frozen=True)
class Interface:
    """One HID interface of a connected device."""

    path: str
    vendor_id: int
    product_id: int
    product: str
    raw: bool  # the interface VIA uses

    @property
    def usb_id(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


class Connection(Protocol):
    def write(self, report: bytes) -> None: ...

    def read(self, timeout: float) -> bytes | None:
        """The next report, or None when `timeout` seconds pass without one."""
        ...

    def close(self) -> None: ...


class _Hidraw:
    def __init__(self, path: str):
        try:
            self.fd = os.open(path, os.O_RDWR)
        except PermissionError:
            raise HidError(
                f"no permission to open {path}. Add a udev rule that tags the keyboard's hidraw node "
                'with uaccess, e.g. KERNEL=="hidraw*", ATTRS{idVendor}=="<vendor id>", TAG+="uaccess"'
            ) from None
        except OSError as error:
            raise HidError(f"cannot open {path}: {error.strerror}") from None

    def write(self, report: bytes) -> None:
        # hidraw: the first byte is the report ID, 0 for a device without them.
        try:
            os.write(self.fd, b"\0" + report.ljust(REPORT_SIZE, b"\0"))
        except OSError as error:
            raise HidError(f"the keyboard stopped answering ({error.strerror}); was it unplugged?") from None

    def read(self, timeout: float) -> bytes | None:
        try:
            if not select.select([self.fd], [], [], max(0.0, timeout))[0]:
                return None
            return os.read(self.fd, 64)
        except OSError as error:
            raise HidError(f"the keyboard stopped answering ({error.strerror}); was it unplugged?") from None

    def close(self) -> None:
        os.close(self.fd)


class _Hidapi:
    def __init__(self, path: str):
        import hid  # the hidapi package

        self.device = hid.device()
        try:
            self.device.open_path(path.encode())
        except OSError as error:
            raise HidError(f"cannot open the keyboard: {error}") from None

    def write(self, report: bytes) -> None:
        if self.device.write(b"\0" + report.ljust(REPORT_SIZE, b"\0")) < 0:
            raise HidError("the keyboard stopped answering; was it unplugged?")

    def read(self, timeout: float) -> bytes | None:
        data = self.device.read(64, max(1, int(timeout * 1000)))
        return bytes(data) if data else None

    def close(self) -> None:
        self.device.close()


def _linux_interfaces() -> list[Interface]:
    found = []
    for node in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        try:
            uevent = dict(
                line.split("=", 1) for line in (node / "device/uevent").read_text().splitlines() if "=" in line
            )
            descriptor = (node / "device/report_descriptor").read_bytes()
            # HID_ID=<bus>:<vendor>:<product>, eight hex digits each.
            _, vendor, product = uevent["HID_ID"].split(":")
        except (OSError, KeyError, ValueError):
            continue
        found.append(
            Interface(
                path=str(Path("/dev") / node.name),
                vendor_id=int(vendor, 16),
                product_id=int(product, 16),
                product=uevent.get("HID_NAME", ""),
                raw=_USAGE_PAGE_ITEM in descriptor,
            )
        )
    return found


def _hidapi_interfaces() -> list[Interface]:
    try:
        import hid
    except ImportError:
        raise HidError("this platform needs the hidapi package: pip install hidapi") from None
    return [
        Interface(
            path=info["path"].decode(),
            vendor_id=info["vendor_id"],
            product_id=info["product_id"],
            product=info.get("product_string") or "",
            raw=(info.get("usage_page"), info.get("usage")) == (USAGE_PAGE, USAGE),
        )
        for info in hid.enumerate()
    ]


def interfaces() -> list[Interface]:
    """Every HID interface on this computer."""
    return _linux_interfaces() if sys.platform == "linux" else _hidapi_interfaces()


def open_path(path: str) -> Connection:
    return _Hidraw(path) if sys.platform == "linux" else _Hidapi(path)


def wait_for(vendor_id: int, product_id: int, seconds: float) -> list[Interface]:
    """Wait for a device to (re)appear; its interfaces, or [] after `seconds`."""
    deadline = time.monotonic() + seconds
    while True:
        found = [item for item in interfaces() if (item.vendor_id, item.product_id) == (vendor_id, product_id)]
        if found or time.monotonic() >= deadline:
            return found
        time.sleep(0.3)
