"""VIA macros as text.

In the keyboard a macro is a string for QMK's send_string(): plain characters
are typed, and the byte 1 starts an action (tap, press, release or wait).
Macros sit one after another in a small buffer, each ended by a zero byte.

As text: plain characters stand for themselves, `{KC_ENT}` taps a key,
`{+KC_LSFT}` presses and `{-KC_LSFT}` releases one, `{250}` waits 250 ms, and
`{{` is a literal brace. Keys inside braces are basic keycodes.
"""

from __future__ import annotations

import re

from .keycodes import Keycodes

PREFIX, TAP, DOWN, UP, DELAY = 1, 1, 2, 3, 4


class MacroError(ValueError):
    """Macro text that cannot be stored; the message says what is accepted."""


def decode(data: bytes, keycodes: Keycodes) -> str:
    out, i = [], 0
    while i < len(data):
        byte = data[i]
        if byte != PREFIX:
            out.append("{{" if byte == ord("{") else chr(byte))
            i += 1
            continue
        action = data[i + 1] if i + 1 < len(data) else 0
        if action in (TAP, DOWN, UP) and i + 2 < len(data):
            sign = {TAP: "", DOWN: "+", UP: "-"}[action]
            out.append("{" + sign + keycodes.name(data[i + 2]) + "}")
            i += 3
        elif action == DELAY and b"|" in data[i + 2 :]:
            end = data.index(b"|", i + 2)
            out.append("{" + data[i + 2 : end].decode("ascii", "replace") + "}")
            i = end + 1
        else:
            out.append(f"{{?0x{action:02X}}}")
            i += 2
    return "".join(out)


def encode(text: str, keycodes: Keycodes) -> bytes:
    out = bytearray()
    for literal, action in re.findall(r"(\{\{|[^{])|\{([^{}]*)\}", text):
        if literal:
            char = "{" if literal == "{{" else literal
            if not 32 <= ord(char) < 127:
                raise MacroError(
                    f"{char!r} cannot be typed by a macro: only printable ASCII is sent as text. "
                    "Use a key in braces instead, like {KC_ENT} or {KC_TAB}."
                )
            out += char.encode("ascii")
        elif action.strip().isdigit():
            if not 1 <= int(action) <= 9999:
                raise MacroError("a wait is 1 to 9999 ms")
            out += bytes([PREFIX, DELAY]) + str(int(action)).encode() + b"|"
        else:
            name = action.strip()
            kind = {"+": DOWN, "-": UP}.get(name[:1], TAP)
            try:
                code = keycodes.parse(name.lstrip("+-"))
            except ValueError as error:
                raise MacroError(f"in {{{action}}}: {error}") from None
            if not 4 <= code <= 0xFF:
                raise MacroError(f"{{{action}}}: a macro can only press basic keys (KC_A, KC_ENT, KC_LSFT, ...)")
            out += bytes([PREFIX, kind, code])
    if len(re.sub(r"\{\{|[^{]|\{[^{}]*\}", "", text)):
        raise MacroError("unbalanced braces: write {{ for a literal brace")
    return bytes(out)


def split(buffer: bytes, count: int) -> list[bytes]:
    """The macros in the keyboard's buffer."""
    parts = buffer.split(b"\0")
    return (parts + [b""] * count)[:count]


def join(macros: list[bytes]) -> bytes:
    return b"".join(macro + b"\0" for macro in macros)
