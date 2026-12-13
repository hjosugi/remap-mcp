"""Everything the tools do, as plain functions over one `Remap` object.

The MCP server and the command line are thin layers over this module. All
calls here block; the server runs them in a worker thread.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import bootloader, definition, firmware, hid, macros, render, simulator, via
from .config import Config, KeyboardSettings
from .definition import Definition, Key
from .keycodes import KC_NO, KeycodeError, Keycodes, parse_layer

Progress = Callable[[str], None]


class RemapError(Exception):
    """The request cannot be done; the message says what to do instead."""


# Everything below may raise these; each message is written for the person
# (or model) who made the request, so callers show it as it is.
ERRORS = (
    RemapError,
    via.ViaError,
    hid.HidError,
    bootloader.BootloaderError,
    definition.DefinitionError,
    firmware.FirmwareError,
    macros.MacroError,
    KeycodeError,
)


def _is_json(path: Path) -> bool:
    """A keymap saved by save_keymap(), whatever the file is called."""
    try:
        with open(path, "rb") as file:
            return file.read(64).lstrip().startswith(b"{")
    except OSError:
        return False


@dataclass
class Board:
    """A keyboard this server knows the shape of."""

    definition: Definition
    settings: KeyboardSettings
    keycodes: Keycodes
    interface: hid.Interface | None = None  # the VIA interface, when the firmware has one
    connected: bool = False
    simulated: simulator.SimulatedKeyboard | None = None

    @property
    def usb_id(self) -> str:
        return self.definition.usb_id

    @property
    def has_via(self) -> bool:
        return self.simulated is not None or self.interface is not None

    def layer_names(self, count: int) -> list[str]:
        """The user's names for the layers; "" for a layer they did not name."""
        return [self.settings.layers[number] if number < len(self.settings.layers) else "" for number in range(count)]


def _reset_help(board: Board) -> str:
    return (
        f"Ask the user to put the {board.definition.name} into its bootloader: press the reset button twice "
        "quickly on the half that has the USB cable, or press a Boot (QK_BOOT) key of the keymap. The bootloader "
        "stays for 8 seconds, so call this tool first and have them press while it waits."
    )


class Remap:
    def __init__(self, config: Config, simulate: str | None = None):
        self.config = config
        self.simulated: dict[str, simulator.SimulatedKeyboard] = {}
        self.simulated_bootloader: simulator.SimulatedCaterina | None = None
        if simulate:
            self._simulate(simulate)

    # Finding keyboards

    def definitions(self) -> list[Definition]:
        return definition.available(self.config.definitions)

    def _board(self, found: Definition) -> Board:
        keycodes = Keycodes(self.config.os_layout, self.config.language, found.custom_keycodes)
        return Board(found, self.config.keyboard(found.usb_id), keycodes)

    def _simulate(self, name: str) -> None:
        found = self._definition_named(name)
        sample = Path(__file__).parent / "data/simulated" / f"{found.path.stem}.json"
        board = self._board(found)
        if sample.is_file():
            keymap = self._keymap_from_json(board, json.loads(sample.read_text()), sample)
        else:
            keymap = [[KC_NO] * found.layer_size for _ in range(4)]
        self.simulated[found.usb_id] = simulator.SimulatedKeyboard(found.rows, found.cols, keymap)

    def _definition_named(self, name: str) -> Definition:
        wanted = name.strip().lower()
        matches = [
            item
            for item in self.definitions()
            if wanted in (item.usb_id, item.name.lower(), item.path.stem.lower() if item.path else "")
        ]
        if not matches:
            known = ", ".join(f"{item.name} ({item.usb_id})" for item in self.definitions())
            raise RemapError(
                f"no keyboard definition matches {name!r}. Known: {known}. For another VIA keyboard, put its "
                "definition JSON in a directory listed under `definitions` in the settings file."
            )
        return matches[0]

    def boards(self) -> list[Board]:
        """Connected keyboards that have a definition, VIA ones first."""
        found: dict[str, Board] = {}
        for usb_id, fake in self.simulated.items():
            board = self._board(self._definition_named(usb_id))
            board.connected, board.simulated = not fake.in_bootloader, fake
            found[usb_id] = board
        known = {item.usb_id: item for item in self.definitions()}
        for interface in hid.interfaces():
            if interface.usb_id not in known or interface.usb_id in self.simulated:
                continue
            board = found.setdefault(interface.usb_id, self._board(known[interface.usb_id]))
            board.connected = True
            if interface.raw:
                board.interface = interface
        return sorted(found.values(), key=lambda board: (not board.has_via, board.definition.name))

    def unknown_via_keyboards(self) -> list[hid.Interface]:
        """VIA keyboards that are plugged in but have no definition here."""
        known = {item.usb_id for item in self.definitions()}
        return [item for item in hid.interfaces() if item.raw and item.usb_id not in known]

    def _board_for_file(self, path: str) -> Board | None:
        """The keyboard a file is for, read from the file itself: the USB
        product name inside a firmware, or the usb_id of a saved keymap."""
        target = Path(path).expanduser()
        if not target.is_file():
            return None
        if _is_json(target):
            try:
                usb_id = str(json.loads(target.read_text()).get("usb_id", "")).lower()
            except (OSError, ValueError, AttributeError):
                return None
            matches = [item for item in self.definitions() if item.usb_id == usb_id]
        else:
            try:
                image = firmware.load(target)
            except firmware.FirmwareError:
                return None
            matches = [item for item in self.definitions() if firmware.names_product(image, item.name)]
        return self._board(matches[0]) if len(matches) == 1 else None

    def board(self, keyboard: str | None = None, need_via: bool = True, file: str | None = None) -> Board:
        """The keyboard a tool call means: by name or USB id, or the only one
        connected. With nothing connected, a `file` being read says which."""
        boards = [board for board in self.boards() if board.connected]
        if keyboard:
            wanted = self._definition_named(keyboard).usb_id
            boards = [board for board in boards if board.usb_id == wanted]
            if not boards:
                if need_via:
                    raise RemapError(f"{self._definition_named(keyboard).name} is not connected. Check the USB cable.")
                return self._board(self._definition_named(keyboard))
        if not boards and file and not need_via:
            detected = self._board_for_file(file)
            if detected is not None:
                return detected
        if not boards:
            unknown = self.unknown_via_keyboards()
            if unknown:
                names = ", ".join(f"{item.product or 'unnamed'} ({item.usb_id})" for item in unknown)
                raise RemapError(
                    f"a VIA keyboard is connected ({names}) but there is no definition for it. Put its VIA "
                    "definition JSON in a directory listed under `definitions` in the settings file."
                )
            raise RemapError("no known keyboard is connected. Check the USB cable, then remap_list_keyboards.")
        if len(boards) > 1 and not keyboard:
            names = ", ".join(f"{board.definition.name} ({board.usb_id})" for board in boards)
            raise RemapError(f"several keyboards are connected: {names}. Pass `keyboard` to pick one.")
        board = boards[0]
        if need_via and not board.has_via:
            raise RemapError(
                f"the {board.definition.name} is connected, but its firmware has no VIA support, so its keymap "
                "cannot be read or changed over USB. Flash a firmware built with VIA_ENABLE = yes "
                "(remap_flash_firmware), or read the keymap out of the flash with remap_backup_firmware "
                "and remap_get_keymap(source=<the dump>)."
            )
        return board

    def open(self, board: Board) -> via.Via:
        if board.simulated is not None:
            connection: hid.Connection = board.simulated.connect()
        else:
            try:
                connection = hid.open_path(board.interface.path)
            except hid.HidError as error:
                raise RemapError(str(error)) from None
        return via.Via(connection, board.definition.rows, board.definition.cols)

    def choices(self, board: Board, keyboard: via.Via | None = None) -> list[int]:
        """The layout option choices: what the keyboard has stored, or, when
        it cannot be asked, what the settings file says (else all first)."""
        if keyboard is None:
            return self._choices_from_labels(board, board.settings.layout_options)
        return board.definition.choices(keyboard.layout_options())

    # Keyboards

    def list_keyboards(self) -> list[dict]:
        out = []
        for board in self.boards():
            entry: dict = {
                "name": board.definition.name,
                "usb_id": board.usb_id,
                "connected": board.connected,
                "via": board.has_via,
                "simulated": board.simulated is not None,
            }
            if board.connected and board.has_via:
                try:
                    with self.open(board) as keyboard:
                        entry["via_protocol"] = keyboard.protocol_version()
                        entry["layer_count"] = keyboard.layer_count()
                        if board.settings.layers:
                            entry["layer_names"] = board.settings.layers[: entry["layer_count"]]
                        entry["uptime_seconds"] = keyboard.uptime_ms() // 1000
                        choices = self.choices(board, keyboard)
                        entry["layout_options"] = {
                            option[0]: option[1 + choice] for option, choice in zip(board.definition.options, choices)
                        }
                except (via.ViaError, RemapError) as error:
                    entry["problem"] = str(error)
            elif board.connected:
                entry["problem"] = (
                    "the firmware on this keyboard has no VIA support: its keymap cannot be read or changed "
                    "over USB until a firmware built with VIA_ENABLE = yes is flashed (remap_flash_firmware)"
                )
            else:
                entry["problem"] = "in the bootloader, waiting for a firmware"
            out.append(entry)
        for interface in self.unknown_via_keyboards():
            out.append(
                {
                    "name": interface.product or "unnamed",
                    "usb_id": interface.usb_id,
                    "connected": True,
                    "via": True,
                    "simulated": False,
                    "problem": "no definition for this keyboard: add its VIA definition JSON to use it",
                }
            )
        return out

    # Keymaps

    def _keymap_from_json(self, board: Board, saved: dict, path: Path) -> list[list[int]]:
        found, names = board.definition, saved.get("layer_names") or board.settings.layers
        try:
            keymap = []
            for layer in saved["layers"]:
                codes = [KC_NO] * found.layer_size
                for position, code in layer.items():
                    row, col = (int(part) for part in position.split(","))
                    codes[row * found.cols + col] = board.keycodes.parse(code, names)
                keymap.append(codes)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
            raise RemapError(f"{path} is not a keymap saved by remap_save_keymap: {error}") from None
        return keymap

    def _saved(self, path: Path) -> dict:
        try:
            saved = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            raise RemapError(f"{path} is not JSON: {error}") from None
        if not isinstance(saved, dict) or not isinstance(saved.get("layers"), list):
            raise RemapError(f"{path} is not a keymap saved by remap_save_keymap")
        return saved

    def load_keymap(self, board: Board, source: str) -> tuple[list[list[int]], dict, list[int]]:
        """(keymap, where it came from, layout option choices).

        source: "keyboard", or the path of a saved keymap (.json), a
        firmware (.hex) or a flash dump (.bin). The origin is what
        render.describe() turns into a sentence.
        """
        today = date.today().isoformat()
        if source == "keyboard":
            with self.open(board) as keyboard:
                origin = {"kind": "keyboard", "name": board.definition.name, "date": today}
                return keyboard.keymap(), origin, self.choices(board, keyboard)
        path = Path(source).expanduser()
        if not path.is_file():
            raise RemapError(
                f"{path} does not exist. `source` is 'keyboard' or the path of a .json, .hex or .bin file."
            )
        choices = self.choices(board)
        if board.has_via and board.connected:
            with self.open(board) as keyboard:
                choices = self.choices(board, keyboard)
        if _is_json(path):
            saved = self._saved(path)
            if "layout_options" in saved:
                choices = self._choices_from_labels(board, saved["layout_options"])
            origin = {"kind": "saved", "name": path.name, "date": str(saved.get("saved", "?"))}
            return self._keymap_from_json(board, saved, path), origin, choices
        try:
            keymap = firmware.find_keymap(firmware.load(path), board.definition, board.keycodes)
        except firmware.FirmwareError as error:
            raise RemapError(str(error)) from None
        return keymap, {"kind": "firmware", "name": path.name, "date": today}, choices

    def get_keymap(
        self, keyboard: str | None = None, source: str = "keyboard", layers: list[str | int] | None = None
    ) -> dict:
        board = self.board(keyboard, need_via=source == "keyboard", file=source)
        keymap, origin, choices = self.load_keymap(board, source)
        names = board.layer_names(len(keymap))
        wanted = self._layers(board, layers, len(keymap))
        rows = board.definition.physical_rows(choices)
        return {
            "keyboard": board.definition.name,
            "usb_id": board.usb_id,
            "source": render.describe(origin),
            "layer_count": len(keymap),
            "rows": [[key.id for key in row] for row in rows],
            "layers": [
                {
                    "number": number,
                    "name": names[number],
                    "keys": {
                        key.id: board.keycodes.name(keymap[number][board.definition.index(key)])
                        for row in rows
                        for key in row
                    },
                }
                for number in wanted
            ],
        }

    def _layers(self, board: Board, layers: list[str | int] | None, count: int) -> list[int]:
        if not layers:
            return list(range(count))
        out = []
        for layer in layers:
            number = self._layer(board, layer, count)
            if number not in out:
                out.append(number)
        return out

    def _layer(self, board: Board, layer: str | int, count: int) -> int:
        try:
            number = parse_layer(layer, board.settings.layers)
        except KeycodeError as error:
            raise RemapError(str(error)) from None
        if number >= count:
            raise RemapError(f"layer {layer} does not exist: this keymap has layers 0 to {count - 1}")
        return number

    def set_keys(self, changes: list[dict], keyboard: str | None = None) -> list[dict]:
        """Apply [{"layer", "key", "keycode"}], all or nothing: every change
        is checked before the first is written."""
        board = self.board(keyboard)
        with self.open(board) as device:
            count, choices = device.layer_count(), self.choices(board, device)
            planned: list[tuple[int, Key, int]] = []
            for number, change in enumerate(changes, 1):
                try:
                    layer = self._layer(board, change["layer"], count)
                    key = board.definition.find(change["key"], choices)
                    code = board.keycodes.parse(str(change["keycode"]), board.settings.layers)
                except KeyError as error:
                    raise RemapError(f"change {number} needs layer, key and keycode; {error} is missing") from None
                except (definition.DefinitionError, KeycodeError) as error:
                    raise RemapError(f"change {number}: {error}") from None
                planned.append((layer, key, code))
            done: list[dict] = []
            applied: list[tuple[int, int, int]] = []  # layer, index, the keycode before
            try:
                for layer, key, code in planned:
                    index = board.definition.index(key)
                    old = device.get(layer, index)
                    if old != code:
                        device.set(layer, index, code)
                        applied.append((layer, index, old))
                    done.append(
                        {
                            "layer": layer,
                            "key": key.id,
                            "old": board.keycodes.name(old),
                            "new": board.keycodes.name(code),
                            "changed": old != code,
                        }
                    )
            except via.ViaError as error:
                # The keyboard stopped cooperating halfway: put back what was written.
                try:
                    for layer, index, old in reversed(applied):
                        device.set(layer, index, old)
                    state = f"the {len(applied)} written before it were undone" if applied else "nothing was changed"
                except via.ViaError:
                    kept = ", ".join(f"layer {item['layer']} key {item['key']}" for item in done if item["changed"])
                    state = f"these changes could not be undone and are in the keyboard: {kept}"
                raise RemapError(f"change {len(done) + 1} failed ({error}); {state}") from None
        return done

    def search_keycodes(self, query: str = "", limit: int = 40, keyboard: str | None = None) -> dict:
        try:
            keycodes = self.board(keyboard, need_via=False).keycodes
        except RemapError:
            keycodes = Keycodes(self.config.os_layout, self.config.language)
        found, total = keycodes.search(query, limit)
        return {"total": total, "count": len(found), "has_more": total > len(found), "keycodes": found}

    def render(
        self,
        keyboard: str | None = None,
        source: str = "keyboard",
        layers: list[str | int] | None = None,
        title: str | None = None,
    ) -> tuple[str, list[str]]:
        """(SVG text, problems) for a drawing of the keymap."""
        board = self.board(keyboard, need_via=source == "keyboard", file=source)
        keymap, origin, choices = self.load_keymap(board, source)
        return render.svg(
            keymap,
            board.definition,
            board.keycodes,
            title or board.definition.name,
            render.describe(origin, self.config.language),
            board.settings.layers or None,
            board.settings.notes,
            board.settings.keycaps,
            choices,
            self._layers(board, layers, len(keymap)) if layers else None,
        )

    def save_keymap(self, path: str, keyboard: str | None = None, source: str = "keyboard") -> dict:
        board = self.board(keyboard, need_via=source == "keyboard", file=source)
        keymap, _, choices = self.load_keymap(board, source)
        found = board.definition
        data: dict = {
            "keyboard": found.name,
            "usb_id": found.usb_id,
            "saved": date.today().isoformat(),
            "layer_names": board.settings.layers[: len(keymap)],
            "layout_options": {option[0]: option[1 + choice] for option, choice in zip(found.options, choices)},
            "layers": [
                {
                    key.id: board.keycodes.name(layer[found.index(key)])
                    for row in found.physical_rows(choices)
                    for key in row
                }
                for layer in keymap
            ],
        }
        if source == "keyboard":
            data["macros"] = self.get_macros(keyboard)["macros"]
        target = Path(path).expanduser()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        except OSError as error:
            raise RemapError(f"cannot write {target}: {error.strerror}") from None
        return {"path": str(target), "layers": len(keymap), "keys_per_layer": len(data["layers"][0])}

    def restore_keymap(self, source: str, keyboard: str | None = None) -> dict:
        """Make the keyboard's keymap equal to a saved one (or a firmware's).

        A saved keymap also brings its macros back. Everything in the file is
        checked before the first key is written.
        """
        if source == "keyboard":
            raise RemapError("`source` must be a file: a saved keymap, a firmware (.hex) or a dump (.bin)")
        board = self.board(keyboard)
        keymap, origin, _ = self.load_keymap(board, source)
        found = board.definition
        by_index = {found.index(key): key for key in found.keys if key.row is not None}
        path = Path(source).expanduser()
        saved = self._saved(path) if _is_json(path) else {}
        with self.open(board) as device:
            current = device.keymap()
            if len(keymap) > len(current):
                raise RemapError(f"the file has {len(keymap)} layers, and the keyboard has {len(current)}")
            # Positions a saved keymap does not mention keep what the keyboard has.
            for number, layer in enumerate(saved.get("layers", [])):
                mentioned = {int(p.split(",")[0]) * found.cols + int(p.split(",")[1]) for p in layer}
                keymap[number] = [
                    code if i in mentioned else current[number][i] for i, code in enumerate(keymap[number])
                ]
            macro_data = None
            if "macros" in saved:
                count, room = device.macro_count(), len(device.macro_buffer())
                texts = ([str(text) for text in saved["macros"]] + [""] * count)[:count]
                try:
                    macro_data = macros.join([macros.encode(text, board.keycodes) for text in texts])
                except macros.MacroError as error:
                    raise RemapError(f"a macro in {path.name} cannot be stored: {error}") from None
                if len(macro_data) > room:
                    raise RemapError(
                        f"the macros in {path.name} take {len(macro_data)} bytes, and the keyboard has room for {room}"
                    )
            changes = device.write(keymap)
            out: dict = {
                "source": render.describe(origin),
                "changed": [
                    {
                        "layer": layer,
                        "key": by_index[index].id,
                        "old": board.keycodes.name(old),
                        "new": board.keycodes.name(new),
                    }
                    for layer, index, old, new in changes
                    if index in by_index
                ],
            }
            if macro_data is not None and macro_data.ljust(room, b"\0") != device.macro_buffer():
                device.set_macro_buffer(macro_data)
                out["macros_restored"] = True
        return out

    def reset_keymap(self, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        with self.open(board) as device:
            before = device.keymap()
            device.reset_keymap()
            after = device.keymap()
        changed = sum(a != b for old, new in zip(before, after) for a, b in zip(old, new))
        return {"keyboard": board.definition.name, "keys_changed": changed}

    # Layout options

    def _choices_from_labels(self, board: Board, wanted: dict) -> list[int]:
        options = board.definition.options
        choices = [0] * len(options)
        for name, label in wanted.items():
            match = [i for i, option in enumerate(options) if option[0].lower() == str(name).lower()]
            if not match:
                known = ", ".join(option[0] for option in options) or "none"
                raise RemapError(f"{board.definition.name} has no layout option {name!r}; it has: {known}")
            labels = options[match[0]][1:]
            picked = [i for i, text in enumerate(labels) if text.lower() == str(label).lower()]
            if not picked:
                raise RemapError(f"layout option {name!r} is one of: {', '.join(labels)}")
            choices[match[0]] = picked[0]
        return choices

    def get_layout_options(self, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        with self.open(board) as device:
            choices = self.choices(board, device)
        return {
            "keyboard": board.definition.name,
            "options": [
                {"name": option[0], "choice": option[1 + choice], "choices": option[1:]}
                for option, choice in zip(board.definition.options, choices)
            ],
        }

    def set_layout_options(self, options: dict[str, str], keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        with self.open(board) as device:
            choices = self.choices(board, device)
            for index, choice in enumerate(self._choices_from_labels(board, options)):
                name = board.definition.options[index][0].lower()
                if any(str(given).lower() == name for given in options):
                    choices[index] = choice
            device.set_layout_options(board.definition.options_value(choices))
        return self.get_layout_options(keyboard)

    # Lighting

    def get_lighting(self, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        channels = {}
        with self.open(board) as device:
            for channel in via.LIGHTING:
                try:
                    channels[channel] = device.lighting(channel)
                except via.ViaUnsupported:
                    continue  # this firmware has no such lighting
        return {"keyboard": board.definition.name, "channels": channels}

    def set_lighting(self, channel: str, values: dict, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        if channel not in via.LIGHTING:
            raise RemapError(f"channel is one of: {', '.join(via.LIGHTING)}")
        known = via.LIGHTING[channel][1]
        unknown = set(values) - set(known)
        if unknown or not values:
            raise RemapError(f"{channel} takes: {', '.join(known)} (0-255 each; color is [hue, saturation])")
        with self.open(board) as device:
            try:
                device.lighting(channel)
            except via.ViaUnsupported:
                raise RemapError(
                    f"this firmware has no {channel} lighting; remap_get_lighting shows what it has"
                ) from None
            for name, value in values.items():
                device.set_lighting(channel, name, value)
            return {"keyboard": board.definition.name, "channel": channel, "values": device.lighting(channel)}

    # Macros

    def get_macros(self, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        with self.open(board) as device:
            count, buffer = device.macro_count(), device.macro_buffer()
        parts = macros.split(buffer, count)
        return {
            "keyboard": board.definition.name,
            "bytes_used": len(macros.join(parts)),
            "bytes_total": len(buffer),
            "macros": [macros.decode(part, board.keycodes) for part in parts],
        }

    def _write_macros(self, board: Board, texts: list[str]) -> None:
        data = macros.join([macros.encode(text, board.keycodes) for text in texts])
        with self.open(board) as device:
            device.set_macro_buffer(data)

    def set_macro(self, index: int, text: str, keyboard: str | None = None) -> dict:
        board = self.board(keyboard)
        current = self.get_macros(keyboard)["macros"]
        if not 0 <= index < len(current):
            raise RemapError(f"this keyboard has macros 0 to {len(current) - 1}")
        current[index] = text
        self._write_macros(board, current)
        out = self.get_macros(keyboard)
        out["keycode"] = f"QK_MACRO_{index}"
        return out

    # Switch test

    def watch_keys(self, seconds: float = 5.0, keyboard: str | None = None) -> dict:
        """Which switches close during `seconds`: Remap's Test Matrix."""
        board = self.board(keyboard)
        found = board.definition
        by_index = {found.index(key): key.id for key in found.keys if key.row is not None}
        seen: dict[int, None] = {}
        with self.open(board) as device:
            deadline = time.monotonic() + max(0.0, min(seconds, 60.0))
            while True:
                for index in device.pressed():
                    seen.setdefault(index)
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
            choices = self.choices(board, device)
        every = [key.id for row in found.physical_rows(choices) for key in row]
        pressed = [by_index.get(index, f"{index // found.cols},{index % found.cols}") for index in seen]
        return {
            "keyboard": found.name,
            "seconds": seconds,
            "pressed": pressed,
            "not_pressed": [key for key in every if key not in pressed],
        }

    # Firmware

    def inspect_firmware(self, path: str, keyboard: str | None = None, compare_with: str | None = None) -> dict:
        board = self.board(keyboard, need_via=False, file=path)
        try:
            image = firmware.load(path)
        except firmware.FirmwareError as error:
            raise RemapError(str(error)) from None
        out: dict = {
            "path": str(Path(path).expanduser()),
            "format": "Intel HEX" if firmware.is_hex(Path(path).expanduser()) else "raw image",
            "bytes": len(image),
            "sha256": firmware.sha256(image),
            "has_via": firmware.has_via(image),
            "built_for": board.definition.name if firmware.names_product(image, board.definition.name) else None,
            "fits_pro_micro": len(image) <= bootloader.APP_SIZE,
        }
        try:
            keymap = firmware.find_keymap(image, board.definition, board.keycodes)
            out["keymap_layers"] = len(keymap)
        except firmware.FirmwareError:
            out["keymap_layers"] = 0
        if compare_with:
            try:
                other = firmware.load(compare_with)
            except firmware.FirmwareError as error:
                raise RemapError(str(error)) from None
            # A dump is the whole flash: compare the application part only.
            size = min(len(image), len(other), bootloader.APP_SIZE)
            same = image[:size] == other[:size] and not (
                image[size : bootloader.APP_SIZE] + other[size : bootloader.APP_SIZE]
            ).strip(b"\xff")
            out["identical_to_compared"] = same
        return out

    def _enter_bootloader(self, board: Board, wait: float, progress: Progress) -> bootloader.Caterina:
        if board.simulated is not None:
            # Nobody can press a simulated reset button, so it presses itself.
            board.simulated.in_bootloader = True
            self.simulated_bootloader = self.simulated_bootloader or simulator.SimulatedCaterina()
            self.simulated_bootloader.left = False
            return bootloader.Caterina(self.simulated_bootloader)
        before = set(bootloader.serial_ports())
        restarting = False
        if board.connected and board.has_via:
            with self.open(board) as device:
                restarting = device.bootloader()
        if restarting:
            progress("the keyboard is restarting into its bootloader")
        else:
            # Current QMK has no VIA command for this: it takes a key press.
            progress(
                f"waiting up to {wait:.0f} s for the bootloader: press the reset button twice now "
                "(or a Boot key of the keymap)"
            )
        device_path = bootloader.find_port(before, wait)
        if device_path is None:
            raise RemapError(f"no bootloader appeared within {wait:.0f} seconds. " + _reset_help(board))
        progress(f"bootloader found on {device_path}")
        caterina = bootloader.Caterina(bootloader.open_port(device_path))
        try:
            caterina.identify()
        except bootloader.BootloaderError:
            caterina.close()
            raise
        return caterina

    def _after_bootloader(self, board: Board, image: bytes | None = None) -> bool:
        """Wait for the keyboard to come back; True when it has VIA."""
        if board.simulated is not None:
            fake = board.simulated
            fake.in_bootloader = False
            if image is not None:
                try:
                    fake.default = firmware.find_keymap(image, board.definition, board.keycodes)
                    fake.keymap = [list(layer) for layer in fake.default]
                except firmware.FirmwareError:
                    pass
            return True
        vendor, product = board.definition.vendor_id, board.definition.product_id
        if not hid.wait_for(vendor, product, 15):
            return False
        time.sleep(1.5)  # its interfaces do not all appear at once, and the firmware needs a moment
        return any(item.raw for item in hid.wait_for(vendor, product, 0))

    def flash_firmware(
        self,
        path: str | None = None,
        keyboard: str | None = None,
        wait: float = 60.0,
        force: bool = False,
        progress: Progress = lambda message: None,
    ) -> dict:
        board = self.board(keyboard, need_via=False, file=path)
        source = Path(path).expanduser() if path else board.settings.firmware
        if source is None:
            raise RemapError("pass `path`: the .hex file to write (no default firmware is set for this keyboard)")
        if not source.is_file():
            raise RemapError(f"{source} does not exist")
        if not firmware.is_hex(source):
            raise RemapError(f"{source} is not an Intel HEX file. A Pro Micro is flashed from a .hex.")
        try:
            image = firmware.load(source)
        except firmware.FirmwareError as error:
            raise RemapError(str(error)) from None
        if len(image) > bootloader.APP_SIZE:
            raise RemapError(f"{source.name} is {len(image)} bytes; a Pro Micro holds {bootloader.APP_SIZE}")
        if not force and not firmware.names_product(image, board.definition.name):
            raise RemapError(
                f"{source.name} does not look like a firmware for the {board.definition.name}: the USB product name "
                "is not in it. Flashing another keyboard's firmware leaves this one unusable until it is reflashed. "
                "Pass force=true only if the user confirms the file is right."
            )
        caterina = self._enter_bootloader(board, wait, progress)
        try:
            progress(f"writing {len(image)} bytes")
            caterina.write_flash(image, progress)
            caterina.leave()
        finally:
            caterina.close()
        progress("waiting for the keyboard to come back")
        via_after = self._after_bootloader(board, image)
        return {
            "keyboard": board.definition.name,
            "firmware": str(source),
            "bytes": len(image),
            "sha256": firmware.sha256(image),
            "verified": True,
            "via_after_flash": via_after,
            "note": (
                "Only the half with the USB cable was flashed. On a split keyboard, flash the other half too "
                "when the firmware changed how the halves talk to each other."
            ),
        }

    def backup_firmware(
        self,
        directory: str,
        keyboard: str | None = None,
        wait: float = 60.0,
        progress: Progress = lambda message: None,
    ) -> dict:
        """Read the whole flash and EEPROM through the bootloader. Nothing is
        written to the keyboard."""
        board = self.board(keyboard, need_via=False)
        target = Path(directory).expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise RemapError(f"cannot create {target}: {error.strerror}") from None
        if not os.access(target, os.W_OK):
            raise RemapError(f"cannot write to {target}")
        caterina = self._enter_bootloader(board, wait, progress)
        try:
            flash = caterina.read(b"F", bootloader.FLASH_SIZE, progress)
            eeprom = caterina.read(b"E", bootloader.EEPROM_SIZE)
            caterina.leave()
        finally:
            caterina.close()
        (target / "flash.bin").write_bytes(flash)
        (target / "eeprom.bin").write_bytes(eeprom)
        self._after_bootloader(board)
        info = self.inspect_firmware(str(target / "flash.bin"), board.usb_id)
        return {
            "flash": str(target / "flash.bin"),
            "eeprom": str(target / "eeprom.bin"),
            "has_via": info["has_via"],
            "keymap_layers": info["keymap_layers"],
            "sha256": info["sha256"],
        }
