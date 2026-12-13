#!/usr/bin/env python3
"""Make src/remap_mcp/data/keycodes.json from the QMK headers.

    gen_keycodes.py [TAG]       (default: 0.22.14)

Downloads quantum/keycodes.h and keymap_japanese.h of that QMK tag from
GitHub. Keycode numbers have been stable since QMK 0.19; rerun this when a
newer QMK adds keycodes worth naming.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

tag = sys.argv[1] if len(sys.argv) > 1 else "0.22.14"
out = Path(__file__).resolve().parent.parent / "src/remap_mcp/data/keycodes.json"


def fetch(path: str) -> str:
    url = f"https://raw.githubusercontent.com/qmk/qmk_firmware/{tag}/{path}"
    with urllib.request.urlopen(url) as response:
        return response.read().decode()


def enum_body(text: str, name: str) -> str:
    return re.search(rf"enum {name} \{{(.*?)\n\}};", text, re.S).group(1)


text = fetch("quantum/keycodes.h")
values: dict[str, int] = {}  # every name -> number
ranges: dict[str, int] = {}
for name, value in re.findall(r"^\s*(\w+)\s*=\s*(\w+),", enum_body(text, "qk_keycode_ranges"), re.M):
    ranges[name] = int(value, 16)
names: dict[int, list[str]] = {}  # number -> names, the long name first and then its aliases
for name, value in re.findall(r"^\s*(\w+)\s*=\s*(\w+),", enum_body(text, "qk_keycode_defines"), re.M):
    number = int(value, 16) if value.startswith("0x") else values[value]
    values[name] = number
    names.setdefault(number, []).append(name)

# JIS names: `#define JP_AT KC_LBRC // @` and `#define JP_EXLM S(JP_1) // !`.
jp: dict[str, dict] = {}
for name, expr, legend in re.findall(
    r"^#define (JP_\w+)\s+(\S+)\s*//\s*(.*)$", fetch("quantum/keymap_extras/keymap_japanese.h"), re.M
):
    shifted = re.fullmatch(r"S\((\w+)\)", expr)
    base = shifted.group(1) if shifted else expr
    number = jp[base]["code"] if base in jp else values[base]
    jp[name] = {"code": number | (0x0200 if shifted else 0), "legend": legend.strip()}

data = {
    "qmk": tag,
    "ranges": ranges,
    "names": {f"0x{number:04X}": group for number, group in sorted(names.items())},
    "jp": jp,
}
out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
print(out, len(names), "keycodes,", len(jp), "JIS names")
