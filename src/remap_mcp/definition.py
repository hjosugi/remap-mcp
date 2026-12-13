"""VIA keyboard definitions: the matrix size and where each key sits.

The VIA protocol does not tell what a keyboard looks like. That comes from a
definition file, the same JSON that VIA and Remap use: a name, USB ids, the
matrix size, and the layout in Keyboard Layout Editor (KLE) form where each
key's top-left legend is its "row,col" in the matrix.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

BUNDLED = Path(__file__).parent / "data/definitions"


class DefinitionError(ValueError):
    """A definition file that cannot be used; the message says why."""


@dataclass(frozen=True)
class Key:
    row: int | None  # matrix position; None for a spot with no switch (decoration)
    col: int | None
    x: float  # top-left corner in key units, before rotation
    y: float
    w: float = 1.0
    h: float = 1.0
    r: float = 0.0  # rotation in degrees, clockwise, around (rx, ry)
    rx: float = 0.0
    ry: float = 0.0
    option: tuple[int, int] | None = None  # (layout option, choice) this key belongs to
    x2: float = 0.0  # offset of the second rectangle of an ISO-like key
    y2: float = 0.0

    @property
    def id(self) -> str:
        """The key's name in tool input and output: "row,col"."""
        return f"{self.row},{self.col}"

    @property
    def center(self) -> tuple[float, float]:
        """Where the middle of the key ends up after rotation."""
        x, y = self.x + self.w / 2, self.y + self.h / 2
        if not self.r:
            return x, y
        angle = math.radians(self.r)
        dx, dy = x - self.rx, y - self.ry
        return (
            self.rx + dx * math.cos(angle) - dy * math.sin(angle),
            self.ry + dx * math.sin(angle) + dy * math.cos(angle),
        )


@dataclass
class Definition:
    name: str
    vendor_id: int
    product_id: int
    rows: int
    cols: int
    keys: list[Key]  # every key of every layout option
    options: list[list[str]] = field(default_factory=list)  # [name, choice 0, choice 1, ...] per option
    custom_keycodes: list[dict] = field(default_factory=list)
    path: Path | None = None

    @property
    def usb_id(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"

    @property
    def layer_size(self) -> int:
        return self.rows * self.cols

    def index(self, key: Key) -> int:
        """Where the key's keycode is in a layer (matrix order)."""
        return key.row * self.cols + key.col

    def unused(self) -> list[int]:
        """Matrix positions that no key uses under any layout option."""
        used = {self.index(key) for key in self.keys if key.row is not None}
        return sorted(set(range(self.layer_size)) - used)

    def option_bits(self) -> list[int]:
        return [max(1, math.ceil(math.log2(max(2, len(option) - 1)))) for option in self.options]

    def choices(self, value: int) -> list[int]:
        """The choice of each layout option from the number the keyboard stores.
        The last option sits in the lowest bits. A number that names no
        choice (never set, or set for another definition) counts as the first."""
        picked, shift = [], 0
        for bits, option in zip(reversed(self.option_bits()), reversed(self.options)):
            choice = (value >> shift) & ((1 << bits) - 1)
            picked.append(choice if choice < len(option) - 1 else 0)
            shift += bits
        return picked[::-1]

    def options_value(self, choices: list[int]) -> int:
        value, shift = 0, 0
        for bits, choice in zip(reversed(self.option_bits()), reversed(choices)):
            value |= choice << shift
            shift += bits
        return value

    def layout(self, choices: list[int] | None = None, decorations: bool = False) -> list[Key]:
        """The keys that exist with these layout option choices (default: the
        first choice of each). In a KLE drawing the keys of another choice are
        drawn somewhere else; like VIA, they are moved so that the group's
        pivot key lands on the pivot key of the first choice.
        decorations: also return spots without a switch.
        """
        choices = list(choices or [])
        choices += [0] * (len(self.options) - len(choices))
        out = []
        for key in self.keys:
            if key.option is None:
                out.append(key)
                continue
            option, choice = key.option
            if option >= len(choices) or choices[option] != choice:
                continue
            if choice:
                base = [k for k in self.keys if k.option == (option, 0)]
                mine = [k for k in self.keys if k.option == (option, choice)]
                if base:
                    (bx, by), (mx, my) = _pivot(base), _pivot(mine)
                    key = replace(key, x=key.x + bx - mx, y=key.y + by - my)
            out.append(key)
        return out if decorations else [key for key in out if key.row is not None]

    def physical_rows(self, choices: list[int] | None = None) -> list[list[Key]]:
        """The keys as rows a person would read: top to bottom, left to right.

        Keys that share a rotation (a tilted half, a thumb cluster) are put
        into rows in their own, untilted frame, where a row is a group of
        keys starting at about the same height. Rows of different frames
        that end up at the same height on the board are then joined.
        """
        keys = self.layout(choices)
        if not keys:
            return []
        # Work on the first choice of every option as well: it has the most
        # keys, so the rows do not shift when a choice removes a few.
        wanted = {id(key) for key in keys}
        everything = keys + [key for key in self.layout() if not any(_same_place(key, other) for other in keys)]
        frames: dict[tuple[float, float, float], list[Key]] = {}
        for key in everything:
            frames.setdefault((key.r, key.rx, key.ry) if key.r else (0.0, 0.0, 0.0), []).append(key)
        segments = sorted(
            (segment for frame in frames.values() for segment in _frame_rows(frame)),
            key=lambda segment: segment[0],
        )
        rows: list[tuple[list[float], list[Key]]] = []
        for height, members in segments:
            if rows and height - sum(rows[-1][0]) / len(rows[-1][0]) <= 0.5:
                rows[-1][0].append(height)
                rows[-1][1].extend(members)
            else:
                rows.append(([height], list(members)))
        out = [
            sorted((key for key in members if id(key) in wanted), key=lambda key: key.center[0]) for _, members in rows
        ]
        return [row for row in out if row]

    def find(self, position: str, choices: list[int] | None = None) -> Key:
        """The key at "row,col"."""
        try:
            row, col = (int(part) for part in str(position).split(","))
        except ValueError:
            raise DefinitionError(f"a key is 'row,col' in the switch matrix (like '0,0'), not {position!r}") from None
        for key in self.layout(choices):
            if (key.row, key.col) == (row, col):
                return key
        if any((key.row, key.col) == (row, col) for key in self.keys):
            raise DefinitionError(f"key {row},{col} does not exist with the current layout options")
        raise DefinitionError(f"{self.name} has no key at {row},{col}; remap_get_keymap lists the keys")


def _pivot(keys: list[Key]) -> tuple[float, float]:
    """The point VIA lines layout option groups up by: the top-left corner of
    the group's top-most (then left-most) key, on its upper rectangle."""
    key = min(keys, key=lambda key: (key.y, key.x))
    second = key.x > key.x + key.x2 if key.y2 == 0 else key.y2 < 0
    return (key.x + key.x2, key.y + key.y2) if second else (key.x, key.y)


def _same_place(a: Key, b: Key) -> bool:
    return abs(a.x - b.x) < 0.01 and abs(a.y - b.y) < 0.01 and (a.r, a.rx, a.ry) == (b.r, b.rx, b.ry)


def _row_heights(tops: list[float]) -> list[float] | None:
    """The height of each row when the sorted key tops fall into clear rows:
    groups whose members follow each other within 0.3 of a key, no group
    taller than 0.55, and at least 0.45 between groups. None when they do
    not (columns staggered by more than half a key)."""
    groups: list[list[float]] = []
    for top in tops:
        if groups and top - groups[-1][-1] <= 0.3:
            groups[-1].append(top)
        else:
            groups.append([top])
    if any(group[-1] - group[0] > 0.55 for group in groups):
        return None
    if any(later[0] - earlier[-1] < 0.45 for earlier, later in pairwise(groups)):
        return None
    return [sum(group) / len(group) for group in groups]


def _frame_rows(keys: list[Key]) -> list[tuple[float, list[Key]]]:
    """Rows of keys that share one rotation, in that untilted frame, each
    with the height on the board of its middle (after rotation).

    A tall key belongs to the row it starts in, so rows go by the keys' tops.
    Where columns are staggered by more than half a key the tops run into
    each other; there the row heights are taken from the columns that have
    the most keys, halfway between the highest and the lowest of them.
    """
    heights = _row_heights(sorted(key.y for key in keys))
    if heights is None:
        columns: list[list[Key]] = []
        for key in sorted(keys, key=lambda key: key.x + key.w / 2):
            if columns and (key.x + key.w / 2) - (columns[-1][0].x + columns[-1][0].w / 2) < 0.3:
                columns[-1].append(key)
            else:
                columns.append([key])
        tallest = max(len(column) for column in columns)
        full = [sorted(key.y for key in column) for column in columns if len(column) == tallest]
        heights = [(min(column[i] for column in full) + max(column[i] for column in full)) / 2 for i in range(tallest)]
    rows: list[list[Key]] = [[] for _ in heights]
    for key in keys:
        rows[min(range(len(heights)), key=lambda i: abs(heights[i] - key.y))].append(key)
    return [(sum(key.center[1] for key in row) / len(row), row) for row in rows if row]


def _number(value: str | int) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


# Where each legend of a key sits, by KLE's alignment flag `a` (kle-serial's
# labelMap): position 0 is the top-left legend, 8 the bottom-right one.
_LABEL_MAP = [
    [0, 6, 2, 8, 9, 11, 3, 5, 1, 4, 7, 10],
    [1, 7, -1, -1, 9, 11, 4, -1, -1, -1, -1, 10],
    [3, -1, 5, -1, 9, 11, -1, -1, 4, -1, -1, 10],
    [4, -1, -1, -1, 9, 11, -1, -1, -1, -1, -1, 10],
    [0, 6, 2, 8, 10, -1, 3, 5, 1, 4, 7, -1],
    [1, 7, -1, -1, 10, -1, 4, -1, -1, -1, -1, -1],
    [3, -1, 5, -1, 10, -1, -1, -1, 4, -1, -1, -1],
    [4, -1, -1, -1, 10, -1, -1, -1, -1, -1, -1, -1],
]


def _pair(text: str) -> tuple[int, int] | None:
    parts = text.strip().split(",")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def parse_kle(rows: list) -> list[Key]:
    """Keys from KLE's serialized form, read the way VIA reads a definition:
    the top-left legend is the matrix position "row,col", the bottom-right
    one is "option,choice", and a decal (`d`) is decoration, not a key."""
    keys: list[Key] = []
    x = y = r = rx = ry = 0.0
    align = 4
    for row in rows:
        if not isinstance(row, list):
            continue  # keyboard metadata
        w = h = 1.0
        x2 = y2 = 0.0
        decal = False
        for item in row:
            if isinstance(item, dict):
                if "r" in item:
                    r = float(item["r"])
                if "rx" in item:
                    rx = float(item["rx"])
                    x, y = rx, ry
                if "ry" in item:
                    ry = float(item["ry"])
                    x, y = rx, ry
                x += float(item.get("x", 0))
                y += float(item.get("y", 0))
                w, h = float(item.get("w", w)), float(item.get("h", h))
                x2, y2 = float(item.get("x2", x2)), float(item.get("y2", y2))
                decal = bool(item.get("d", decal))
                align = int(item.get("a", align))
                continue
            legends = [""] * 12
            for place, text in zip(_LABEL_MAP[align if 0 <= align < 8 else 4], str(item).split("\n")):
                if place >= 0:
                    legends[place] = text
            position = None if decal else _pair(legends[0])
            if legends[0].strip() and position is None and not decal and "," in legends[0]:
                raise DefinitionError(f"key legend {legends[0]!r} is not 'row,col'")
            option = _pair(legends[8])
            if position is not None or option is not None:
                row_, col_ = position if position is not None else (None, None)
                keys.append(Key(row_, col_, x, y, w, h, r, rx, ry, option, x2, y2))
            x += w
            w = h = 1.0
            x2 = y2 = 0.0
            decal = False
        y += 1
        x = rx
    return keys


def load(path: str | Path) -> Definition:
    path = Path(path)
    try:
        data = json.loads(path.read_text())
        matrix, layouts = data["matrix"], data["layouts"]
        options = [[label] if isinstance(label, str) else list(label) for label in layouts.get("labels", [])]
        # A bare string is an on/off option: choices "off" and "on".
        options = [option if len(option) > 1 else [option[0], "No", "Yes"] for option in options]
        definition = Definition(
            name=data["name"],
            vendor_id=_number(data["vendorId"]),
            product_id=_number(data["productId"]),
            rows=int(matrix["rows"]),
            cols=int(matrix["cols"]),
            keys=parse_kle(layouts["keymap"]),
            options=options,
            custom_keycodes=list(data.get("customKeycodes") or []),
            path=path,
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        if isinstance(error, DefinitionError):
            raise
        raise DefinitionError(f"{path} is not a VIA keyboard definition: {error!r}") from None
    for key in definition.keys:
        if key.row is not None and not (0 <= key.row < definition.rows and 0 <= key.col < definition.cols):
            raise DefinitionError(f"{path}: key {key.id} is outside the {definition.rows}x{definition.cols} matrix")
    return definition


def available(directories: list[Path] | None = None) -> list[Definition]:
    """Every definition: the user's directories first, then the bundled ones.
    A file that does not parse is skipped."""
    found = []
    for directory in [*(directories or []), BUNDLED]:
        for path in sorted(Path(directory).expanduser().glob("*.json")):
            try:
                found.append(load(path))
            except DefinitionError:
                continue
    return found


def find(vendor_id: int, product_id: int, directories: list[Path] | None = None) -> Definition | None:
    for definition in available(directories):
        if (definition.vendor_id, definition.product_id) == (vendor_id, product_id):
            return definition
    return None
