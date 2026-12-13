"""QMK keycodes: numbers, names as written in keymap.c, and keycap legends.

The numbers are those of QMK 0.19 and later (data/keycodes.json, made by
scripts/gen_keycodes.py from QMK 0.22.14), which is what a keyboard speaking
VIA protocol 11 or newer uses. Older firmware numbers its keycodes
differently and is refused before it gets here (see via.py).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "data/keycodes.json").read_text())
_R: dict[str, int] = _DATA["ranges"]

NAMES: dict[int, list[str]] = {int(number, 16): group for number, group in _DATA["names"].items()}
VALUES: dict[str, int] = {name: number for number, group in NAMES.items() for name in group}
JP: dict[str, int] = {name: entry["code"] for name, entry in _DATA["jp"].items()}

KC_NO, KC_TRNS = 0x0000, 0x0001
QK_KB = _R["QK_KB"]  # a keyboard's own keycodes start here (customKeycodes of a VIA definition)

# Modifier bits of MT(), LM(), OSM() and the QK_MODS range.
MODS = {"LCTL": 0x01, "LSFT": 0x02, "LALT": 0x04, "LGUI": 0x08, "RCTL": 0x11, "RSFT": 0x12, "RALT": 0x14, "RGUI": 0x18}
_MOD_ALIASES = {
    "CTL": "LCTL",
    "SFT": "LSFT",
    "ALT": "LALT",
    "GUI": "LGUI",
    "C": "LCTL",
    "S": "LSFT",
    "A": "LALT",
    "G": "LGUI",
}

# Layer keys: name -> range start. All take a layer number in the low 5 bits.
_LAYER_KEYS = {
    "TO": _R["QK_TO"],
    "MO": _R["QK_MOMENTARY"],
    "DF": _R["QK_DEF_LAYER"],
    "TG": _R["QK_TOGGLE_LAYER"],
    "OSL": _R["QK_ONE_SHOT_LAYER"],
    "TT": _R["QK_LAYER_TAP_TOGGLE"],
}


class KeycodeError(ValueError):
    """A keycode that cannot be read; the message says what is accepted."""


def _in(code: int, name: str) -> bool:
    return _R[name] <= code <= _R[name + "_MAX"]


def _short(code: int) -> str | None:
    """The shortest QMK name of a keycode that has one."""
    group = NAMES.get(code)
    return min(group, key=len) if group else None


# JIS names worth using instead of the KC_ name: the key means something else
# on a JIS layout (JP_AT is KC_LBRC), or it is a shifted symbol (JP_TILD).
_JP_NAME: dict[int, str] = {}
for _name, _code in JP.items():
    _kc = _short(_code)
    if _kc is None or _kc.split("_", 1)[1] != _name.split("_", 1)[1]:
        _JP_NAME.setdefault(_code, _name)

# Keycap legends for the keys whose meaning depends on the OS layout:
# basic keycode name -> (plain, with Shift).
_SYMBOLS = {
    "us": {
        "KC_1": ("1", "!"), "KC_2": ("2", "@"), "KC_3": ("3", "#"), "KC_4": ("4", "$"), "KC_5": ("5", "%"),
        "KC_6": ("6", "^"), "KC_7": ("7", "&"), "KC_8": ("8", "*"), "KC_9": ("9", "("), "KC_0": ("0", ")"),
        "KC_MINS": ("-", "_"), "KC_EQL": ("=", "+"), "KC_LBRC": ("[", "{"), "KC_RBRC": ("]", "}"),
        "KC_BSLS": ("\\", "|"), "KC_NUHS": ("#", "~"), "KC_SCLN": (";", ":"), "KC_QUOT": ("'", '"'),
        "KC_GRV": ("`", "~"), "KC_COMM": (",", "<"), "KC_DOT": (".", ">"), "KC_SLSH": ("/", "?"),
        "KC_NUBS": ("\\", "|"), "KC_CAPS": ("Caps", ""),
        "KC_INT1": ("Ro", ""), "KC_INT2": ("Kana", ""), "KC_INT3": ("Yen", ""), "KC_INT4": ("Henkan", ""), "KC_INT5": ("Muhen", ""),
    },
    "jis": {
        "KC_1": ("1", "!"), "KC_2": ("2", '"'), "KC_3": ("3", "#"), "KC_4": ("4", "$"), "KC_5": ("5", "%"),
        "KC_6": ("6", "&"), "KC_7": ("7", "'"), "KC_8": ("8", "("), "KC_9": ("9", ")"), "KC_0": ("0", ""),
        "KC_MINS": ("-", "="), "KC_EQL": ("^", "~"), "KC_INT3": ("¥", "|"),
        "KC_LBRC": ("@", "`"), "KC_RBRC": ("[", "{"), "KC_NUHS": ("]", "}"), "KC_BSLS": ("]", "}"),
        "KC_SCLN": (";", "+"), "KC_QUOT": (":", "*"),
        "KC_COMM": (",", "<"), "KC_DOT": (".", ">"), "KC_SLSH": ("/", "?"), "KC_INT1": ("\\", "_"),
        "KC_GRV": ("半角\n全角", ""), "KC_CAPS": ("Caps\n英数", ""), "KC_INT2": ("かな", ""),
        "KC_INT4": ("変換", ""), "KC_INT5": ("無変換", ""),
    },
}  # fmt: skip

# Legends that do not depend on the OS layout, by language. A legend may have
# two lines; keep a line within five full-width characters.
_KEYS = {
    "en": {
        "KC_ENT": "Enter", "KC_ESC": "Esc", "KC_BSPC": "Bksp", "KC_TAB": "Tab", "KC_SPC": "Space",
        "KC_PSCR": "PrtSc", "KC_SCRL": "ScrLk", "KC_PAUS": "Pause", "KC_INS": "Ins", "KC_DEL": "Del",
        "KC_HOME": "Home", "KC_END": "End", "KC_PGUP": "PgUp", "KC_PGDN": "PgDn",
        "KC_LEFT": "←", "KC_DOWN": "↓", "KC_UP": "↑", "KC_RGHT": "→", "KC_APP": "Menu", "KC_NUM": "NumLk",
        "KC_LNG1": "Lang1", "KC_LNG2": "Lang2",
        "KC_LCTL": "Ctrl", "KC_LSFT": "Shift", "KC_LALT": "Alt", "KC_LGUI": "GUI",
        "KC_RCTL": "RCtrl", "KC_RSFT": "RShift", "KC_RALT": "RAlt", "KC_RGUI": "RGUI",
        "KC_BTN1": "Left\nClick", "KC_BTN2": "Right\nClick", "KC_BTN3": "Middle\nClick", "KC_BTN4": "Back", "KC_BTN5": "Forward",
        "KC_WH_U": "Wheel\nUp", "KC_WH_D": "Wheel\nDown", "KC_WH_L": "Wheel\nLeft", "KC_WH_R": "Wheel\nRight",
        "KC_MS_U": "Mouse\nUp", "KC_MS_D": "Mouse\nDown", "KC_MS_L": "Mouse\nLeft", "KC_MS_R": "Mouse\nRight",
        "KC_MUTE": "Mute", "KC_VOLU": "Vol +", "KC_VOLD": "Vol -", "KC_MPLY": "Play", "KC_MNXT": "Next", "KC_MPRV": "Prev",
        "KC_BRIU": "Bright\n+", "KC_BRID": "Bright\n-",
        "QK_BOOT": "Boot", "QK_RBT": "Reboot", "EE_CLR": "EEPROM\nClear",
        "RGB_TOG": "RGB\nOn/Off", "RGB_MOD": "RGB\nMode +", "RGB_RMOD": "RGB\nMode -",
        "RGB_VAI": "RGB\nBright +", "RGB_VAD": "RGB\nBright -",
        "RGB_HUI": "RGB\nHue +", "RGB_HUD": "RGB\nHue -", "RGB_SAI": "RGB\nSat +", "RGB_SAD": "RGB\nSat -",
        "RGB_SPI": "RGB\nSpeed +", "RGB_SPD": "RGB\nSpeed -",
    },
    "ja": {
        "KC_ENT": "Enter", "KC_ESC": "Esc", "KC_BSPC": "BS", "KC_TAB": "Tab", "KC_SPC": "Space",
        "KC_PSCR": "PrtSc", "KC_SCRL": "ScrLk", "KC_PAUS": "Pause", "KC_INS": "Ins", "KC_DEL": "Del",
        "KC_HOME": "Home", "KC_END": "End", "KC_PGUP": "PgUp", "KC_PGDN": "PgDn",
        "KC_LEFT": "←", "KC_DOWN": "↓", "KC_UP": "↑", "KC_RGHT": "→", "KC_APP": "Menu", "KC_NUM": "NumLk",
        "KC_LNG1": "LANG1", "KC_LNG2": "LANG2",
        "KC_LCTL": "Ctrl", "KC_LSFT": "Shift", "KC_LALT": "Alt", "KC_LGUI": "Win",
        "KC_RCTL": "右 Ctrl", "KC_RSFT": "右 Shift", "KC_RALT": "右 Alt", "KC_RGUI": "右 Win",
        "KC_BTN1": "左\nクリック", "KC_BTN2": "右\nクリック", "KC_BTN3": "中\nクリック", "KC_BTN4": "戻る", "KC_BTN5": "進む",
        "KC_WH_U": "ホイール\n上", "KC_WH_D": "ホイール\n下", "KC_WH_L": "ホイール\n左", "KC_WH_R": "ホイール\n右",
        "KC_MS_U": "マウス\n上", "KC_MS_D": "マウス\n下", "KC_MS_L": "マウス\n左", "KC_MS_R": "マウス\n右",
        "KC_MUTE": "消音", "KC_VOLU": "音量 +", "KC_VOLD": "音量 −", "KC_MPLY": "再生\n停止", "KC_MNXT": "次の曲", "KC_MPRV": "前の曲",
        "KC_BRIU": "画面\n明るく", "KC_BRID": "画面\n暗く",
        "QK_BOOT": "Boot", "QK_RBT": "再起動", "EE_CLR": "EEPROM\n消去",
        "RGB_TOG": "LED\n入/切", "RGB_MOD": "LED\nモード", "RGB_RMOD": "LED\nモード戻",
        "RGB_VAI": "LED\n明るく", "RGB_VAD": "LED\n暗く",
        "RGB_HUI": "LED\n色相 +", "RGB_HUD": "LED\n色相 −", "RGB_SAI": "LED\n彩度 +", "RGB_SAD": "LED\n彩度 −",
        "RGB_SPI": "LED\n速く", "RGB_SPD": "LED\n遅く",
    },
}  # fmt: skip

# Words on a keycap for what holding or tapping does, by language.
_WORDS = {
    "en": {
        "hold": "hold", "MO": "while held", "TO": "switch to", "DF": "set default", "TG": "toggle",
        "OSL": "next key only", "TT": "hold / tap-toggle", "one_shot": "next key only", "boot": "bootloader",
        "layer": "L{}", "mods": {0x01: "Ctrl", 0x02: "Shift", 0x04: "Alt", 0x08: "GUI"},
    },
    "ja": {
        "hold": "長押し", "MO": "押す間", "TO": "切り替え", "DF": "既定にする", "TG": "入/切",
        "OSL": "次の 1 打だけ", "TT": "押す間/連打で固定", "one_shot": "次の 1 打だけ", "boot": "書き込み",
        "layer": "L{}", "mods": {0x01: "Ctrl", 0x02: "Shift", 0x04: "Alt", 0x08: "Win"},
    },
}  # fmt: skip


@dataclass(frozen=True)
class Legend:
    """What to print on a keycap."""

    main: str = ""  # may hold one newline
    shift: str = ""  # what Shift makes of it
    hold: str = ""  # what holding does; may hold one newline
    layer: int | None = None  # the layer this key switches to
    kind: str = "key"  # "key", "layer", "transparent" or "none"


def _split_args(text: str) -> list[str]:
    args, depth, start = [], 0, 0
    for i, char in enumerate(text):
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            args.append(text[start:i])
            start = i + 1
    return [arg.strip() for arg in [*args, text[start:]]]


def _mods_name(mods: int) -> str:
    parts = [name for name, bits in MODS.items() if (mods & 0x10) == (bits & 0x10) and mods & bits & 0x0F]
    return "|".join("MOD_" + part for part in parts) or "0"


def _parse_mods(text: str) -> int:
    bits = 0
    for part in text.split("|"):
        part = part.strip().removeprefix("MOD_")
        part = _MOD_ALIASES.get(part, part)
        if part not in MODS:
            raise KeycodeError(f"unknown modifier {part!r}; use MOD_LCTL, MOD_LSFT, MOD_LALT, MOD_LGUI or the R ones")
        bits |= MODS[part]
    return bits


def parse_layer(text: str | int, layers: list[str] | None = None) -> int:
    """A layer number from a number or one of the names in `layers`."""
    text = str(text).strip()
    if text.isdigit():
        number = int(text)
    else:
        wanted = text.lstrip("_").upper()
        found = [i for i, layer in enumerate(layers or []) if layer.upper() == wanted]
        if not found:
            known = f" or one of {', '.join(layers)}" if layers else ""
            raise KeycodeError(f"unknown layer {text!r}; use a number{known}")
        number = found[0]
    if not 0 <= number <= 31:
        raise KeycodeError(f"layer {number} is out of range")
    return number


class Keycodes:
    """Keycode names and legends for one keyboard and one way of reading it.

    os_layout: "us" or "jis", the layout the OS is set to. It decides what a
    key types, so it decides the legends and which names read best.
    language: "en" or "ja", for the words on keycaps ("hold", "長押し").
    custom: the customKeycodes of the keyboard's VIA definition.
    """

    def __init__(self, os_layout: str = "us", language: str = "en", custom: list[dict] | None = None):
        if os_layout not in _SYMBOLS:
            raise ValueError(f"os_layout must be one of {', '.join(_SYMBOLS)}, not {os_layout!r}")
        if language not in _WORDS:
            raise ValueError(f"language must be one of {', '.join(_WORDS)}, not {language!r}")
        self.os_layout, self.language = os_layout, language
        self.words = _WORDS[language]
        self.custom = {entry["name"]: QK_KB + index for index, entry in enumerate(custom or [])}
        self._custom_name = {code: name for name, code in self.custom.items()}
        self._custom_info = {QK_KB + index: entry for index, entry in enumerate(custom or [])}
        self._legends: dict[int, tuple[str, str]] = {}
        for name, text in _KEYS[language].items():
            self._legends[VALUES[name]] = (text, "")
        for name, pair in _SYMBOLS[os_layout].items():
            self._legends[VALUES[name]] = pair

    # Names

    def name(self, code: int) -> str:
        """The keycode as it would be written in keymap.c, e.g. LT(2,KC_SPC).

        Always something parse() turns back into the same number: a number
        with no faithful spelling (a mod-tap with no modifier, an unassigned
        code) comes out as hex.
        """
        text = self._name(code)
        try:
            if self.parse(text) == code:
                return text
        except KeycodeError:
            pass
        return f"0x{code:04X}"

    def _name(self, code: int) -> str:
        if self.os_layout == "jis" and code in _JP_NAME:
            return _JP_NAME[code]
        if code in self._custom_name:
            return self._custom_name[code]
        if code == KC_TRNS:
            return "_______"
        if code == KC_NO:
            return "XXXXXXX"
        if _in(code, "QK_BASIC"):
            return _short(code) or f"0x{code:04X}"
        if _in(code, "QK_MODS"):
            mods, inner = code >> 8, self._name(code & 0xFF)
            side = "R" if mods & 0x10 else "L"
            for mod, bit in (("GUI", 8), ("ALT", 4), ("SFT", 2), ("CTL", 1)):
                if mods & bit:
                    inner = f"{side}{mod}({inner})"
            return inner
        if _in(code, "QK_MOD_TAP"):
            mods, tap = (code >> 8) & 0x1F, self._name(code & 0xFF)
            single = [mod for mod, bits in MODS.items() if bits == mods]
            return f"{single[0]}_T({tap})" if single else f"MT({_mods_name(mods)},{tap})"
        if _in(code, "QK_LAYER_TAP"):
            return f"LT({(code >> 8) & 0xF},{self._name(code & 0xFF)})"
        if _in(code, "QK_LAYER_MOD"):
            return f"LM({(code >> 5) & 0xF},{_mods_name(code & 0x1F)})"
        if _in(code, "QK_ONE_SHOT_MOD"):
            return f"OSM({_mods_name(code & 0x1F)})"
        if _in(code, "QK_TAP_DANCE"):
            return f"TD({code - _R['QK_TAP_DANCE']})"
        for key, start in _LAYER_KEYS.items():
            if start <= code <= start + 0x1F:
                return f"{key}({code - start})"
        return _short(code) or f"0x{code:04X}"

    def is_known(self, code: int) -> bool:
        """False for numbers no keycode uses (a sign of not-a-keymap)."""
        if code in NAMES or code in self._custom_name:
            return True
        if _in(code, "QK_MODS") or _in(code, "QK_MOD_TAP") or _in(code, "QK_LAYER_TAP"):
            return (code & 0xFF) in NAMES
        # Ranges where every number is a keycode, named here or not: a
        # firmware's own tap dances, macros and custom keys.
        if any(
            _in(code, name)
            for name in ("QK_LAYER_MOD", "QK_ONE_SHOT_MOD", "QK_TAP_DANCE", "QK_MACRO", "QK_KB", "QK_USER")
        ):
            return True
        return any(start <= code <= start + 0x1F for start in _LAYER_KEYS.values())

    def parse(self, text: str, layers: list[str] | None = None) -> int:
        """The number of a keycode written as in keymap.c.

        Takes KC_ and JP_ names, the keyboard's own keycodes, _______ and
        XXXXXXX, hex numbers, and the usual wrappers: LT(layer,kc), MO(layer),
        LCTL_T(kc), MT(mods,kc), S(kc), LCTL(kc), LM(layer,mods), OSM(mods),
        TD(n).
        A layer is a number or one of the names in `layers`.
        """
        text = str(text).strip()
        if text in ("_______", "KC_TRNS", "KC_TRANSPARENT"):
            return KC_TRNS
        if text in ("XXXXXXX", "KC_NO"):
            return KC_NO
        if re.fullmatch(r"0[xX][0-9a-fA-F]{1,4}", text):
            return int(text, 16)
        for table in (VALUES, JP, self.custom):
            if text in table:
                return table[text]
        call = re.fullmatch(r"(\w+)\((.*)\)", text, re.S)
        if not call:
            raise KeycodeError(f"unknown keycode {text!r}; search the names with remap_search_keycodes")
        func, args = call.group(1), _split_args(call.group(2))

        def basic(arg: str) -> int:
            code = self.parse(arg, layers)
            if code > 0xFF:
                raise KeycodeError(f"{func}() takes a basic key (KC_A, KC_SPC, ...), and {arg} is not one")
            return code

        def need(count: int) -> None:
            if len(args) != count:
                raise KeycodeError(f"{func}() takes {count} argument{'s' if count > 1 else ''}")

        if func in _LAYER_KEYS:
            need(1)
            return _LAYER_KEYS[func] | parse_layer(args[0], layers)
        if func == "LT":
            need(2)
            layer = parse_layer(args[0], layers)
            if layer > 15:
                raise KeycodeError("LT() reaches layers 0 to 15 only")
            return _R["QK_LAYER_TAP"] | layer << 8 | basic(args[1])
        if func == "MT":
            need(2)
            return _R["QK_MOD_TAP"] | _parse_mods(args[0]) << 8 | basic(args[1])
        if func == "LM":
            need(2)
            layer = parse_layer(args[0], layers)
            if layer > 15:
                raise KeycodeError("LM() reaches layers 0 to 15 only")
            return _R["QK_LAYER_MOD"] | layer << 5 | _parse_mods(args[1])
        if func == "OSM":
            need(1)
            return _R["QK_ONE_SHOT_MOD"] | _parse_mods(args[0])
        if func == "TD":
            need(1)
            if not args[0].isdigit() or int(args[0]) > 0xFF:
                raise KeycodeError("TD() takes a tap dance number, 0 to 255")
            return _R["QK_TAP_DANCE"] | int(args[0])
        if func.endswith("_T") and _MOD_ALIASES.get(func[:-2], func[:-2]) in MODS:
            need(1)
            return _R["QK_MOD_TAP"] | MODS[_MOD_ALIASES.get(func[:-2], func[:-2])] << 8 | basic(args[0])
        if _MOD_ALIASES.get(func, func) in MODS:
            need(1)
            inner = self.parse(args[0], layers)
            if inner > 0x1FFF:
                raise KeycodeError(f"{func}() takes a basic key, and {args[0]} is not one")
            return MODS[_MOD_ALIASES.get(func, func)] << 8 | inner
        raise KeycodeError(f"unknown keycode {text!r}; search the names with remap_search_keycodes")

    # Legends

    def _basic_legend(self, code: int, shifted: bool = False) -> str:
        if 0x04 <= code <= 0x1D:
            return chr(ord("A") + code - 4)
        if code in self._legends:
            plain, shift = self._legends[code]
            return (shift or "Shift+\n" + plain.replace("\n", " ")) if shifted else plain
        if code in self._custom_info:
            entry = self._custom_info[code]
            return entry.get(f"shortName_{self.language}") or entry.get("shortName") or entry["name"]
        short = _short(code)
        if short is None:
            return f"0x{code:04X}"
        return re.sub(r"^(KC|QK)_", "", short).replace("_", "\n", 1)

    def _mods_legend(self, mods: int) -> str:
        return "+".join(text for bit, text in self.words["mods"].items() if mods & bit)

    def layer_name(self, number: int, layers: list[str] | None = None) -> str:
        return layers[number] if layers and number < len(layers) else self.words["layer"].format(number)

    def legend(self, code: int, layers: list[str] | None = None) -> Legend:
        words = self.words
        if code == KC_TRNS:
            return Legend(kind="transparent")
        if code == KC_NO:
            return Legend(kind="none")
        if _in(code, "QK_BASIC"):
            return Legend(self._basic_legend(code), self._legends.get(code, ("", ""))[1])
        if _in(code, "QK_MODS"):
            mods = code >> 8
            if mods & 0x0F == 0x02:
                return Legend(self._basic_legend(code & 0xFF, shifted=True))
            return Legend(f"{self._mods_legend(mods)}+\n{self._basic_legend(code & 0xFF)}")
        if _in(code, "QK_MOD_TAP"):
            return Legend(self._basic_legend(code & 0xFF), hold=f"{words['hold']}\n{self._mods_legend(code >> 8)}")
        if _in(code, "QK_LAYER_TAP"):
            layer = (code >> 8) & 0xF
            hold = f"{words['hold']}\n{self.layer_name(layer, layers)}"
            return Legend(self._basic_legend(code & 0xFF), hold=hold, layer=layer, kind="layer")
        if _in(code, "QK_LAYER_MOD"):
            layer = (code >> 5) & 0xF
            return Legend(self.layer_name(layer, layers), hold="+" + self._mods_legend(code), layer=layer, kind="layer")
        if _in(code, "QK_ONE_SHOT_MOD"):
            return Legend(self._mods_legend(code), hold=words["one_shot"])
        for key, start in _LAYER_KEYS.items():
            if start <= code <= start + 0x1F:
                return Legend(self.layer_name(code - start, layers), hold=words[key], layer=code - start, kind="layer")
        hold = words["boot"] if code == VALUES["QK_BOOT"] else ""
        return Legend(self._basic_legend(code), hold=hold)

    # Search

    def search(self, query: str = "", limit: int = 40) -> tuple[list[dict], int]:
        """Keycodes whose name, aliases, legend or description contain query.

        Returns (matches, total): each match has name, aliases, code, legend
        and, for the keyboard's own keycodes, description.
        """
        query = query.lower().strip()
        entries: dict[int, dict] = {}
        for code, group in NAMES.items():
            entries[code] = {"name": self.name(code), "aliases": sorted(set(group) - {self.name(code)})}
        for name, code in JP.items():
            entry = entries.setdefault(code, {"name": self.name(code), "aliases": []})
            if name != entry["name"] and name not in entry["aliases"]:
                entry["aliases"].append(name)
        for code, info in self._custom_info.items():
            entries[code] = {
                "name": info["name"],
                "aliases": [f"QK_KB_{code - QK_KB}"],
                "description": info.get("title", ""),
            }
        found = []
        for code, entry in entries.items():
            entry["code"] = f"0x{code:04X}"
            entry["legend"] = self.legend(code).main.replace("\n", " ")
            haystack = " ".join([entry["name"], *entry["aliases"], entry["legend"], entry.get("description", "")])
            if query in haystack.lower():
                found.append(entry)
        found.sort(key=lambda entry: (not entry["name"].lower().startswith(query), int(entry["code"], 16)))
        return found[:limit], len(found)
