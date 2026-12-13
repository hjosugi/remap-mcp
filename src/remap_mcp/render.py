"""Draw a keymap as an SVG: the keyboard once per layer, top to bottom.

Type sizes are fixed by role (TITLE, HEADING, BODY, LEGEND, NOTE). A legend
that does not fit its keycap is a fault of the legend, not a reason to shrink
the type: the drawing still comes out, and the fault is reported.
"""

from __future__ import annotations

import math
import unicodedata
from html import escape

from .definition import Definition, Key
from .keycodes import Keycodes

# Type roles, in px.
TITLE, HEADING, BODY, LEGEND, NOTE = 26, 20, 14, 14, 12
FONT = "'Noto Sans CJK JP', 'Noto Sans JP', 'Hiragino Sans', 'Yu Gothic UI', 'Meiryo', 'Segoe UI', sans-serif"

PITCH = 82  # one key unit
GAP = 6  # between neighbouring caps
RADIUS = 8
MARGIN = 32
LAYER_HEAD = 44  # the heading line above each layer's keys
LAYER_GAP = 36

INK, MUTED, PAPER = "#1f2328", "#57606a", "#ffffff"
KEY_FILL, KEY_LINE, FAINT = "#f3f4f6", "#c4c9d0", "#d0d7de"
# The accent marks keys that switch layers, and nothing else.
ACCENT_FILL, ACCENT_LINE, ACCENT_INK = "#dceafb", "#2f6fb5", "#1d4f8a"

_TEXT = {
    "en": {
        "layer": "Layer {}",
        "base": "when nothing is held",
        "held_by": "while {} is held",
        "hold_of": "hold {}",
        "position": "in {}, the {} position",
        "or": ", or ",
        "sentence": ". ",
        "held": "held",
        "none": "off",
        "from_keyboard": "Read from the keyboard on {date}",
        "from_saved": "{name}, saved {date}",
        "from_firmware": "The keymap compiled into {name}",
        "key_layer": "Keys that switch layers (colour, plus “hold” or “while held”)",
        "key_shift": "Small legend at the top right: with Shift",
        "key_transparent": "Dashed outline: same as the layer below",
    },
    "ja": {
        "layer": "レイヤー {}",
        "base": "何も押していないとき",
        "held_by": "{} を押している間",
        "hold_of": "{} を長押し",
        "position": "{} 中に {} の位置",
        "or": "、または ",
        "sentence": "。",
        "held": "押している",
        "none": "無効",
        "from_keyboard": "{date} に実機から読み出し",
        "from_saved": "{name}（{date} に保存）",
        "from_firmware": "{name} に入っているキーマップ",
        "key_layer": "レイヤーを切り替えるキー（色と「長押し」「押す間」の字で示す）",
        "key_shift": "右上の小さい字は Shift を押したとき",
        "key_transparent": "点線の空きは下のレイヤーと同じ",
    },
}


def describe(origin: dict, language: str = "en") -> str:
    """Where a keymap came from, as a sentence: origin is {"kind": "keyboard"
    | "saved" | "firmware", "name", "date"}."""
    return _TEXT[language]["from_" + origin["kind"]].format(**origin)


def text_width(text: str, size: float) -> float:
    """A rough width in px: full-width characters are square, others 0.6."""
    wide = sum(unicodedata.east_asian_width(char) in "WFA" for char in text)
    return round(size * (wide + (len(text) - wide) * 0.6), 1)


def _text(x: float, y: float, text: str, size: int, fill: str = INK, anchor: str = "middle", weight: int = 400) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"'
        f' font-weight="{weight}">{escape(text)}</text>'
    )


def _rect(
    x: float, y: float, w: float, h: float, fill: str, line: str, dash: bool = False, radius: int = RADIUS
) -> str:
    extra = ' stroke-dasharray="4 4"' if dash else ""
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{radius}" fill="{fill}"'
        f' stroke="{line}" stroke-width="1.5"{extra}/>'
    )


def _corners(key: Key) -> list[tuple[float, float]]:
    """The key's corners in key units, after rotation."""
    points = [(key.x, key.y), (key.x + key.w, key.y), (key.x, key.y + key.h), (key.x + key.w, key.y + key.h)]
    if not key.r:
        return points
    angle = math.radians(key.r)
    return [
        (
            key.rx + (x - key.rx) * math.cos(angle) - (y - key.ry) * math.sin(angle),
            key.ry + (x - key.rx) * math.sin(angle) + (y - key.ry) * math.cos(angle),
        )
        for x, y in points
    ]


def svg(
    keymap: list[list[int]],
    definition: Definition,
    keycodes: Keycodes,
    title: str,
    source: str = "",
    layers: list[str] | None = None,
    notes: dict[int, str] | None = None,
    keycaps: dict[str, str] | None = None,
    choices: list[int] | None = None,
    only: list[int] | None = None,
) -> tuple[str, list[str]]:
    """An SVG drawing of the keymap. Returns (svg text, problems).

    layers: layer names. notes: {layer number: a sentence for its heading}.
    keycaps: {"row,col": what is printed on that keycap}, for keys whose
    keycode says nothing about them. choices: the layout option choices.
    only: draw just these layers.
    """
    words = _TEXT[keycodes.language]
    names = [keycodes.layer_name(number, layers) for number in range(len(keymap))]
    full_names = [layers[n] if layers and n < len(layers) else words["layer"].format(n) for n in range(len(keymap))]
    notes, keycaps, problems = notes or {}, keycaps or {}, []
    keys = definition.layout(choices)
    shown = [number for number in range(len(keymap)) if only is None or number in only]

    def legend(layer: int, key: Key):
        return keycodes.legend(keymap[layer][definition.index(key)], layers)

    def cap_name(key: Key) -> str:
        return keycaps.get(key.id) or legend(0, key).main.replace("\n", "") or key.id

    # How to get to each layer, and which keys are held while there.
    reach: dict[int, list[tuple[str, Key]]] = {number: [] for number in range(len(keymap))}
    for source_layer in range(len(keymap)):
        for key in keys:
            info = legend(source_layer, key)
            if info.layer is None or info.layer >= len(keymap) or info.layer == source_layer:
                continue
            if source_layer == 0:
                held = info.hold.endswith(names[info.layer]) and "\n" in info.hold  # a tap-hold key
                how = words["hold_of" if held else "held_by"].format(cap_name(key))
            else:
                how = words["position"].format(full_names[source_layer], cap_name(key))
            reach[info.layer].append((how, key))

    corners = [corner for key in keys for corner in _corners(key)]
    min_x, min_y = min(x for x, _ in corners), min(y for _, y in corners)
    board_w = (max(x for x, _ in corners) - min_x) * PITCH - GAP
    board_h = (max(y for _, y in corners) - min_y) * PITCH - GAP
    key_line = [words["key_layer"], words["key_shift"], words["key_transparent"]]
    sample = 34
    key_line_w = sum(sample + 8 + text_width(text, BODY) + 28 for text in key_line) - 28
    width = MARGIN * 2 + max(board_w, key_line_w, text_width(title, TITLE))
    top = MARGIN + TITLE + 10 + BODY + 16 + sample + 28  # title, source line, key to the drawing
    block = LAYER_HEAD + board_h
    height = top + len(shown) * block + (len(shown) - 1) * LAYER_GAP + MARGIN

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}"'
        f' viewBox="0 0 {width:.0f} {height:.0f}" font-family="{FONT}">',
        f'<rect width="{width:.0f}" height="{height:.0f}" fill="{PAPER}"/>',
        _text(MARGIN, MARGIN + TITLE - 4, title, TITLE, anchor="start", weight=700),
        _text(MARGIN, MARGIN + TITLE + 10 + BODY, source, BODY, MUTED, "start"),
    ]

    # The key to the drawing: three sample caps with what they mean.
    x, y = float(MARGIN), MARGIN + TITLE + 10 + BODY + 16
    for kind, meaning in zip(("layer", "shift", "transparent"), key_line):
        if kind == "layer":
            out.append(_rect(x, y, sample, sample, ACCENT_FILL, ACCENT_LINE, radius=5))
        elif kind == "shift":
            out.append(_rect(x, y, sample, sample, KEY_FILL, KEY_LINE, radius=5))
            out.append(_text(x + sample / 2 - 3, y + sample / 2 + 6, "1", LEGEND, weight=600))
            out.append(_text(x + sample - 5, y + NOTE + 1, "!", NOTE, MUTED, "end"))
        else:
            out.append(_rect(x, y, sample, sample, "none", FAINT, dash=True, radius=5))
        out.append(_text(x + sample + 8, y + sample / 2 + 5, meaning, BODY, MUTED, "start"))
        x += sample + 8 + text_width(meaning, BODY) + 28

    for slot, number in enumerate(shown):
        y0 = top + slot * (block + LAYER_GAP)
        ways = words["or"].join(text for text, _ in reach[number]) if number else words["base"]
        described = words["sentence"].join(part for part in (ways, notes.get(number, "")) if part)
        described = (
            f"{words['layer'].format(number)}　{described}"
            if full_names[number] != words["layer"].format(number)
            else described
        )
        # One <text>, so the description follows the name whatever its width.
        out.append(
            f'<text x="{MARGIN}" y="{y0 + HEADING}" fill="{INK}"><tspan font-size="{HEADING}" font-weight="700">'
            f'{escape(full_names[number])}</tspan><tspan dx="14" font-size="{BODY}" fill="{MUTED}">'
            f"{escape(described)}</tspan></text>"
        )
        if MARGIN + text_width(full_names[number], HEADING) + 14 + text_width(described, BODY) > width - MARGIN:
            problems.append(f"layer {number}: the heading is wider than the drawing")
        held = {key.id for _, key in reach[number]}

        for key in keys:
            kx = MARGIN + (key.x - min_x) * PITCH
            ky = y0 + LAYER_HEAD + (key.y - min_y) * PITCH
            w, h = key.w * PITCH - GAP, key.h * PITCH - GAP
            info = legend(number, key)
            parts: list[str] = []
            if info.kind == "transparent":
                if key.id in held:
                    parts.append(_rect(kx, ky, w, h, "none", ACCENT_LINE, dash=True))
                    parts.append(_text(kx + w / 2, ky + h / 2 + 4, words["held"], NOTE, ACCENT_INK))
                else:
                    parts.append(_rect(kx, ky, w, h, "none", FAINT, dash=True))
            elif info.kind == "none":
                parts.append(_rect(kx, ky, w, h, PAPER, FAINT))
                parts.append(_text(kx + w / 2, ky + h / 2 + 4, words["none"], NOTE, MUTED))
            else:
                main, hold = info.main, info.hold
                if info.kind == "layer" and key.id in keycaps and "\n" not in hold:
                    # A plain layer key with a printed cap (Fn): show the cap, and the layer below it.
                    main, hold = keycaps[key.id], f"{hold}\n{names[info.layer]}" if hold else names[info.layer]
                main_lines, hold_lines = main.split("\n"), hold.split("\n") if hold else []
                for line, size in [(line, LEGEND) for line in main_lines] + [(line, NOTE) for line in hold_lines]:
                    if text_width(line, size) > w - 4:
                        problems.append(f"layer {number} key {key.id}: {line!r} is wider than the keycap")
                if len(main_lines) + len(hold_lines) > 4:
                    problems.append(f"layer {number} key {key.id}: too many lines for a keycap")
                accent = info.kind == "layer"
                parts.append(
                    _rect(kx, ky, w, h, ACCENT_FILL if accent else KEY_FILL, ACCENT_LINE if accent else KEY_LINE)
                )
                if info.shift:
                    parts.append(_text(kx + w - 8, ky + NOTE + 5, info.shift, NOTE, MUTED, "end"))
                # Stack the lines around the middle of the cap.
                sizes = [LEGEND] * len(main_lines) + [NOTE] * len(hold_lines)
                leading = [size + 4 for size in sizes]
                baseline = ky + (h - sum(leading)) / 2 + sizes[0] - 1
                for line, size, step in zip(main_lines + hold_lines, sizes, leading):
                    is_main = size == LEGEND and line in main_lines
                    colour = INK if is_main else (ACCENT_INK if accent else MUTED)
                    parts.append(_text(kx + w / 2, baseline, line, size, colour, weight=600 if is_main else 400))
                    baseline += step
            if key.r:
                ox = MARGIN + (key.rx - min_x) * PITCH
                oy = y0 + LAYER_HEAD + (key.ry - min_y) * PITCH
                out.append(f'<g transform="rotate({key.r:g} {ox:.1f} {oy:.1f})">' + "".join(parts) + "</g>")
            else:
                out.extend(parts)

    out.append("</svg>")
    return "\n".join(out) + "\n", problems


def png(svg_text: str, zoom: float = 1.5) -> bytes:
    """Render with resvg (the resvg-py package), using the system's fonts."""
    import resvg_py

    return bytes(resvg_py.svg_to_bytes(svg_string=svg_text, zoom=zoom))
