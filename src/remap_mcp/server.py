"""The MCP server: one tool per thing a person does in Remap.

Tools are thin: they check and describe their arguments, run the matching
function of service.Remap in a worker thread (USB calls block), and turn
RemapError into a tool error the model can act on.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from . import __version__, config, render
from .service import ERRORS, Remap, RemapError

INSTRUCTIONS = """\
Read and change the keymap of a QMK keyboard that runs VIA firmware, like the Remap web app does, and flash \
Pro Micro (Caterina) firmware.

- Start with remap_list_keyboards. A keyboard whose firmware has no VIA can only be flashed or backed up.
- A key is "row,col" in the switch matrix; remap_get_keymap shows every key in physical order.
- Keycodes are written as in QMK's keymap.c: KC_A, LT(2,KC_SPC), LCTL_T(KC_ESC), MO(1), _______ (transparent), \
XXXXXXX (no key). remap_search_keycodes finds names.
- Changes made by remap_set_keys and the other set tools take effect at once and are stored in the keyboard; \
no flashing is needed. Tell the user what changed.
- Before a larger change, save the keymap with remap_save_keymap so it can be restored.
- Flashing replaces the firmware and resets the stored keymap if the firmware is a different build. \
Only flash when the user asked for it.
"""

mcp = MCPServer(
    "remap_mcp",
    title="Remap MCP",
    description="Read, change, draw and flash QMK/VIA keyboards, like the Remap web app.",
    instructions=INSTRUCTIONS,
    version=__version__,
)

_remap: Remap | None = None
_lock = anyio.Lock()  # one conversation with a keyboard at a time


def remap() -> Remap:
    global _remap
    if _remap is None:
        try:
            _remap = Remap(config.load(), os.environ.get("REMAP_MCP_SIMULATE"))
        except (config.ConfigError, RemapError) as error:
            raise ToolError(str(error)) from None
    return _remap


async def _run(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run blocking work off the event loop. Anything it reports comes back as
    a tool error whose text the model can act on."""
    async with _lock:
        try:
            return await anyio.to_thread.run_sync(partial(function, *args, **kwargs))
        except ERRORS as error:
            raise ToolError(str(error)) from None
        except OSError as error:  # a file that cannot be read or written
            raise ToolError(f"{error.strerror or error}: {error.filename or ''}".rstrip(": ")) from None


Keyboard = Annotated[
    str | None,
    Field(
        description="Which keyboard: its name or USB id from remap_list_keyboards (e.g. 'Keyball61' or '5957:0100'). "
        "Leave out when only one is connected, or when reading a file that says which keyboard it is for."
    ),
]
Source = Annotated[
    str,
    Field(
        description="Where to read the keymap from: 'keyboard' (the live keymap, default), or the path of a keymap "
        "saved by remap_save_keymap (.json), a firmware (.hex) or a flash dump (.bin)."
    ),
]
Layers = Annotated[
    list[int | str] | None,
    Field(description="Only these layers, by number or name (e.g. [0, 'LOWER']). Leave out for all layers."),
]

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Changes nothing on a keyboard, but writes a file the caller names.
FILES = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)


class KeyChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    layer: int | str = Field(description="Layer number or name, e.g. 0 or 'LOWER'.")
    key: str = Field(description="The key as 'row,col' in the switch matrix, e.g. '4,5' (see remap_get_keymap).")
    keycode: str = Field(
        description="The new keycode as in keymap.c, e.g. 'KC_ESC', 'LT(2,KC_SPC)', 'LCTL_T(KC_ESC)', 'MO(1)', "
        "'_______' (transparent), 'XXXXXXX' (no key)."
    )


def _keymap_text(data: dict) -> str:
    """The keymap as a table in physical order: compact, and readable in a chat."""
    lines = [f"{data['keyboard']} ({data['usb_id']}), {data['layer_count']} layers; {data['source']}"]
    for layer in data["layers"]:
        lines += ["", f"Layer {layer['number']}" + (f": {layer['name']}" if layer["name"] else "")]
        for row in data["rows"]:
            codes = [layer["keys"][key] for key in row]
            widths = [max(len(key), len(code)) for key, code in zip(row, codes)]
            lines.append("  " + "  ".join(f"{key:<{width}}" for key, width in zip(row, widths)).rstrip())
            lines.append("  " + "  ".join(f"{code:<{width}}" for code, width in zip(codes, widths)).rstrip())
    lines += [
        "",
        "Each pair of lines is one physical row, left to right: key positions (row,col), then their keycodes.",
    ]
    return "\n".join(lines)


@mcp.tool(title="List keyboards", annotations=READ)
async def remap_list_keyboards() -> dict[str, Any]:
    """List the connected keyboards this server can work with.

    For each: name, usb_id, whether its firmware has VIA, the VIA protocol version, how many layers it has
    (and the user's names for them, when set) and its layout options. `problem` explains a keyboard that cannot be used yet (no VIA in the firmware, no
    definition, in the bootloader). Call this first.
    """
    keyboards = await _run(remap().list_keyboards)
    return {"count": len(keyboards), "keyboards": keyboards}


@mcp.tool(title="Read the keymap", annotations=READ, structured_output=False)
async def remap_get_keymap(
    keyboard: Keyboard = None,
    source: Source = "keyboard",
    layers: Layers = None,
    response_format: Annotated[
        Literal["text", "json"],
        Field(description="'text': a compact table in physical order (default). 'json': the same as data."),
    ] = "text",
) -> str:
    """Read a keymap: which keycode is on which key, layer by layer.

    Keys are named 'row,col' (their place in the switch matrix) and listed in physical order, top row first,
    left to right. Keycodes are written as in keymap.c. `source` can also be a saved keymap, a firmware file
    or a flash dump, which works even when the keyboard's firmware has no VIA.
    """
    data = await _run(remap().get_keymap, keyboard, source, layers)
    return json.dumps(data, ensure_ascii=False) if response_format == "json" else _keymap_text(data)


@mcp.tool(title="Change keys", annotations=WRITE)
async def remap_set_keys(
    changes: Annotated[list[KeyChange], Field(description="The keys to change.", min_length=1, max_length=200)],
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Change one or more keys on the keyboard. Takes effect at once and is stored in the keyboard.

    Every change is checked first; if one is wrong (unknown keycode, no such key or layer) nothing is written.
    Returns the old and new keycode of each key, so a change can be undone by setting the old one.
    """
    done = await _run(remap().set_keys, [change.model_dump() for change in changes], keyboard)
    return {"changed": sum(item["changed"] for item in done), "keys": done}


@mcp.tool(title="Search keycodes", annotations=READ)
async def remap_search_keycodes(
    query: Annotated[
        str,
        Field(description="Part of a name, alias or legend: 'vol', 'henk', 'scroll', 'F1', 'boot'. Empty lists all."),
    ] = "",
    limit: Annotated[int, Field(description="Most results to return.", ge=1, le=200)] = 40,
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Find keycode names to use with remap_set_keys.

    Searches QMK's keycodes, the JIS names (JP_*) and the connected keyboard's own keycodes. Wrappers are not
    listed because they are built from these: LT(layer,kc), MO(layer), TG(layer), TO(layer), OSL(layer),
    LCTL_T(kc) and the other *_T(kc), MT(mods,kc), S(kc), LCTL(kc), OSM(mods), LM(layer,mods).
    """
    return await _run(remap().search_keycodes, query, limit, keyboard)


@mcp.tool(title="Draw the keymap", annotations=FILES, structured_output=False)
async def remap_render_keymap(
    keyboard: Keyboard = None,
    source: Source = "keyboard",
    layers: Layers = None,
    output_path: Annotated[
        str | None,
        Field(description="Also save the drawing here; must end in .svg or .png. Leave out to only return it."),
    ] = None,
    title: Annotated[str | None, Field(description="Heading of the drawing. Default: the keyboard's name.")] = None,
) -> list[Any]:
    """Draw the keymap as a picture of the keyboard, one drawing per layer, and return it as an image.

    Use it to show the user their layout. Legends follow the configured OS layout (US or JIS) and language.
    """

    def work() -> tuple[str, list[str], bytes | None, str | None]:
        svg, problems = remap().render(keyboard, source, layers, title)
        try:
            png: bytes | None = render.png(svg, zoom=1.0)
        except ImportError:
            png = None
        saved = None
        if output_path:
            target = Path(output_path).expanduser()
            if target.suffix not in (".svg", ".png"):
                raise RemapError("output_path must end in .svg or .png")
            if target.suffix == ".png" and png is None:
                raise RemapError("PNG output needs the resvg-py package; use a .svg path instead")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.suffix == ".svg":
                    target.write_text(svg)
                else:
                    target.write_bytes(render.png(svg, zoom=2.0))
            except OSError as error:
                raise RemapError(f"cannot write {target}: {error.strerror}") from None
            saved = str(target)
        return svg, problems, png, saved

    svg, problems, png, saved = await _run(work)
    notes = [f"Saved to {saved}." if saved else "Not saved to a file (pass output_path to keep it)."]
    notes += [f"Legend problem: {problem}" for problem in problems]
    if png is None:
        return ["\n".join([*notes, "PNG rendering is unavailable (resvg-py is not installed); the SVG follows.", svg])]
    return ["\n".join(notes), Image(data=png, format="png")]


@mcp.tool(title="Save the keymap to a file", annotations=FILES)
async def remap_save_keymap(
    path: Annotated[str, Field(description="File to write, e.g. '~/keymaps/keyball61-2026-01-31.json'.")],
    keyboard: Keyboard = None,
    source: Source = "keyboard",
) -> dict[str, Any]:
    """Save a keymap (and, from a keyboard, its macros and layout options) to a JSON file.

    The file is what remap_restore_keymap reads. Save before flashing or before a large change.
    """
    return await _run(remap().save_keymap, path, keyboard, source)


@mcp.tool(title="Restore a keymap from a file", annotations=DESTRUCTIVE)
async def remap_restore_keymap(
    path: Annotated[
        str, Field(description="A keymap saved by remap_save_keymap (.json), a firmware (.hex) or a dump (.bin).")
    ],
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Overwrite the keyboard's keymap with the one in a file. Only keys that differ are written.

    Returns every key that changed with its old keycode. A saved .json also restores the macros.
    """
    return await _run(remap().restore_keymap, path, keyboard)


@mcp.tool(title="Reset the keymap to the firmware's default", annotations=DESTRUCTIVE)
async def remap_reset_keymap(keyboard: Keyboard = None) -> dict[str, Any]:
    """Throw away every key change and go back to the keymap compiled into the firmware.

    Save the current keymap first (remap_save_keymap) unless the user does not want it.
    """
    return await _run(remap().reset_keymap, keyboard)


@mcp.tool(title="Read layout options", annotations=READ)
async def remap_get_layout_options(keyboard: Keyboard = None) -> dict[str, Any]:
    """Read the keyboard's layout options: physical variants such as a split spacebar or where a trackball sits.

    They decide which keys exist in remap_get_keymap and in drawings.
    """
    return await _run(remap().get_layout_options, keyboard)


@mcp.tool(title="Set layout options", annotations=WRITE)
async def remap_set_layout_options(
    options: Annotated[
        dict[str, str],
        Field(
            description="Option name to choice, as remap_get_layout_options lists them, e.g. {'Ball availability': 'Right'}."
        ),
    ],
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Tell the keyboard which physical variant it is. Stored in the keyboard; Remap and VIA read the same value.

    This changes which keys are shown, not what any key does.
    """
    return await _run(remap().set_layout_options, options, keyboard)


@mcp.tool(title="Read lighting", annotations=READ)
async def remap_get_lighting(keyboard: Keyboard = None) -> dict[str, Any]:
    """Read the lighting settings: brightness, effect, effect_speed (0-255) and color [hue, saturation].

    `channels` holds one entry per kind of lighting the firmware has: backlight, rgblight, rgb_matrix,
    led_matrix. Effect 0 is off.
    """
    return await _run(remap().get_lighting, keyboard)


@mcp.tool(title="Set lighting", annotations=WRITE)
async def remap_set_lighting(
    channel: Annotated[
        Literal["backlight", "rgblight", "rgb_matrix", "led_matrix"],
        Field(description="Which lighting, as listed by remap_get_lighting."),
    ],
    values: Annotated[
        dict[str, int | list[int]],
        Field(
            description="What to change: brightness, effect, effect_speed (each 0-255) and/or color as "
            "[hue, saturation] (each 0-255). E.g. {'brightness': 120, 'color': [170, 255]}. Effect 0 turns it off."
        ),
    ],
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Change the keyboard's lighting: brightness, effect, effect speed or colour of one lighting channel.

    Takes effect at once and is saved in the keyboard. Only the values given are changed. Returns the
    channel's values after the change. Read the current ones first with remap_get_lighting.
    """
    return await _run(remap().set_lighting, channel, values, keyboard)


@mcp.tool(title="Read macros", annotations=READ)
async def remap_get_macros(keyboard: Keyboard = None) -> dict[str, Any]:
    """Read the keyboard's macros as text, and how much macro memory is used.

    Macro n plays when a key with keycode QK_MACRO_n is pressed. In the text, plain characters are typed,
    {KC_ENT} taps a key, {+KC_LSFT} presses and {-KC_LSFT} releases one, {250} waits 250 ms, {{ is a brace.
    """
    return await _run(remap().get_macros, keyboard)


@mcp.tool(title="Write a macro", annotations=WRITE)
async def remap_set_macro(
    index: Annotated[int, Field(description="Which macro, from 0.", ge=0, le=255)],
    text: Annotated[
        str,
        Field(
            description="The macro: plain ASCII is typed; {KC_ENT} taps a key; {+KC_LCTL} presses and {-KC_LCTL} "
            "releases; {250} waits 250 ms; {{ is a literal brace. Empty clears it. Example: '{+KC_LCTL}c{-KC_LCTL}'."
        ),
    ],
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Store a macro in the keyboard. Put it on a key with remap_set_keys and keycode QK_MACRO_<index>.

    Plain characters are sent as US-layout keystrokes: on an OS set to another layout (JIS), symbols come out
    different, so spell those as keys in braces. Do not store passwords in a macro.
    """
    return await _run(remap().set_macro, index, text, keyboard)


@mcp.tool(title="Test the switches", annotations=READ)
async def remap_watch_keys(
    seconds: Annotated[float, Field(description="How long to watch.", ge=0, le=60)] = 5.0,
    keyboard: Keyboard = None,
) -> dict[str, Any]:
    """Report which switches are pressed during the next `seconds` seconds (Remap's Test Matrix).

    Ask the user to press the keys in question while this runs. `pressed` lists the keys seen, in the order
    first seen; `not_pressed` the rest. Use it to find a dead switch or to learn which 'row,col' a physical
    key is.
    """
    return await _run(remap().watch_keys, seconds, keyboard)


@mcp.tool(title="Inspect a firmware file", annotations=READ)
async def remap_inspect_firmware(
    path: Annotated[str, Field(description="A firmware (.hex) or a flash dump (.bin).")],
    keyboard: Keyboard = None,
    compare_with: Annotated[
        str | None, Field(description="Another firmware or dump: reports whether the two are the same program.")
    ] = None,
) -> dict[str, Any]:
    """Look inside a firmware file without touching the keyboard.

    Reports its size, checksum, whether it has VIA, whether it is built for this keyboard, and how many
    keymap layers it holds. Read that keymap with remap_get_keymap(source=path).
    """
    return await _run(remap().inspect_firmware, path, keyboard, compare_with)


def _progress(ctx: Context) -> tuple[Callable[[str], None], list[str]]:
    """A reporter for long work: each step goes to the client as a progress
    notification, and is kept so the result can list what happened."""
    steps: list[str] = []

    def report(message: str) -> None:
        steps.append(message)
        with contextlib.suppress(Exception):  # progress is a courtesy; never fail a flash over it
            anyio.from_thread.run(ctx.report_progress, len(steps), None, message)

    return report, steps


@mcp.tool(title="Flash firmware", annotations=DESTRUCTIVE)
async def remap_flash_firmware(
    ctx: Context,
    path: Annotated[
        str | None,
        Field(
            description="The .hex file to write. Leave out to use the firmware set for this keyboard in the settings."
        ),
    ] = None,
    keyboard: Keyboard = None,
    wait_seconds: Annotated[
        float, Field(description="How long to wait for the bootloader to appear.", ge=1, le=600)
    ] = 60.0,
    force: Annotated[
        bool, Field(description="Write even if the file does not look like a firmware for this keyboard.")
    ] = False,
) -> dict[str, Any]:
    """Write a firmware to the keyboard's Pro Micro (Caterina bootloader), verify it and restart the keyboard.

    Only when the user asked to flash. The half with the USB cable is flashed. The keyboard has to be in its
    bootloader, and that takes a person: tell the user to press the reset button twice (or a Boot key of their
    keymap) right after you call this, while it waits `wait_seconds`. A bootloader that is already waiting is
    used at once. (Firmware older than QMK 0.19, or one whose keymap adds the VIA command back, restarts by
    itself.) The keyboard does not type for about 10 seconds. The bootloader itself is never overwritten, so a
    failed flash can be repeated. A firmware of a different build resets the stored keymap to its own
    default: save the keymap first if it should survive.
    """
    report, steps = _progress(ctx)
    result = await _run(remap().flash_firmware, path, keyboard, wait_seconds, force, report)
    return {**result, "steps": steps}


@mcp.tool(title="Back up the firmware", annotations=FILES)
async def remap_backup_firmware(
    ctx: Context,
    directory: Annotated[str, Field(description="Directory for flash.bin and eeprom.bin; created if missing.")],
    keyboard: Keyboard = None,
    wait_seconds: Annotated[
        float, Field(description="How long to wait for the bootloader to appear.", ge=1, le=600)
    ] = 60.0,
) -> dict[str, Any]:
    """Copy the keyboard's whole flash and EEPROM to files through the bootloader. Nothing is written to it.

    Works without VIA, so it is how to learn what an unknown firmware does: afterwards read its keymap with
    remap_get_keymap(source=<flash.bin>). The user has to put the keyboard into its bootloader as for
    remap_flash_firmware (reset button twice while this waits); the keyboard restarts when done.
    """
    report, steps = _progress(ctx)
    result = await _run(remap().backup_firmware, directory, keyboard, wait_seconds, report)
    return {**result, "steps": steps}


def serve() -> None:
    mcp.run(transport="stdio")
