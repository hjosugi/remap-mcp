"""VIA keyboard definitions: the matrix size and where each key sits.

The VIA protocol does not tell what a keyboard looks like. That comes from a
definition file, the same JSON that VIA and Remap use: a name, USB ids, the
matrix size, and the layout in Keyboard Layout Editor (KLE) form where each
key's top-left legend is its "row,col" in the matrix.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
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
        The last option sits in the lowest bits."""
        picked, shift = [], 0
        for bits in reversed(self.option_bits()):
            picked.append((value >> shift) & ((1 << bits) - 1))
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
        drawn somewhere else, so they are moved onto the place of choice 0.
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
                    dx = min(k.x for k in base) - min(k.x for k in mine)
                    dy = min(k.y for k in base) - min(k.y for k in mine)
                    key = Key(key.row, key.col, key.x + dx, key.y + dy, key.w, key.h, key.r, key.rx, key.ry, key.option)
            out.append(key)
        return out if decorations else [key for key in out if key.row is not None]

    def physical_rows(self, choices: list[int] | None = None) -> list[list[Key]]:
        """The keys as rows a person would read: top to bottom, left to right.

        Columns are often staggered by a good part of a key, so rows cannot be
        cut by height alone. The row heights are taken from the columns that
        have the most keys, and each key joins the row nearest to its own
        height.
        """
        keys = self.layout(choices)
        if not keys:
            return []
        # Row heights come from the first choice of every option, which has
        # the most keys; another choice only removes or moves a few.
        columns: list[list[Key]] = []
        for key in sorted(self.layout(), key=lambda key: key.center[0]):
            if columns and key.center[0] - columns[-1][0].center[0] < 0.3:
                columns[-1].append(key)
            else:
                columns.append([key])
        tallest = max(len(column) for column in columns)
        full = [sorted(key.center[1] for key in column) for column in columns if len(column) == tallest]
        # Halfway between the highest and the lowest column, row by row.
        heights = [(min(column[i] for column in full) + max(column[i] for column in full)) / 2 for i in range(tallest)]
        rows: list[list[Key]] = [[] for _ in heights]
        for key in keys:
            nearest = min(range(len(heights)), key=lambda i: abs(heights[i] - key.center[1]))
            rows[nearest].append(key)
        return [sorted(row, key=lambda key: key.center[0]) for row in rows if row]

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


def _number(value: str | int) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def parse_kle(rows: list) -> list[Key]:
    """Keys from KLE's serialized form (the rules of kle-serial)."""
    keys: list[Key] = []
    x = y = r = rx = ry = 0.0
    for row in rows:
        if not isinstance(row, list):
            continue  # keyboard metadata
        w = h = 1.0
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
                continue
            labels = str(item).split("\n")
            position = labels[0].strip()
            option = labels[3].strip() if len(labels) > 3 else ""
            row_col: tuple[int | None, int | None] = (None, None)
            if "," in position:
                try:
                    row_col = tuple(int(part) for part in position.split(","))  # type: ignore[assignment]
                except ValueError:
                    raise DefinitionError(f"key legend {position!r} is not 'row,col'") from None
            picked = None
            if "," in option:
                picked = tuple(int(part) for part in option.split(","))
            if row_col[0] is not None or picked is not None:
                keys.append(Key(row_col[0], row_col[1], x, y, w, h, r, rx, ry, picked))  # type: ignore[arg-type]
            x += w
            w = h = 1.0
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
