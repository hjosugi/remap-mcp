"""remap-mcp: the MCP server, and the same operations from a terminal.

    remap-mcp                       run the MCP server on stdio (what an MCP client starts)
    remap-mcp keyboards             what is plugged in
    remap-mcp keymap [--layer N]    print the keymap
    remap-mcp set LAYER KEY CODE    change a key:  remap-mcp set 0 4,7 'LCTL_T(KC_ESC)'
    remap-mcp image -o keymap.png   draw the keymap (.png or .svg)
    remap-mcp save FILE / restore FILE / reset
    remap-mcp keycodes [QUERY]      search keycode names
    remap-mcp options [NAME=CHOICE] layout options
    remap-mcp lighting [CHANNEL NAME=VALUE ...]
    remap-mcp macros / macro INDEX TEXT
    remap-mcp watch [SECONDS]       which switches are pressed
    remap-mcp inspect FILE          look inside a firmware file
    remap-mcp flash [FILE.hex]      write a firmware (Pro Micro / Caterina)
    remap-mcp backup DIR            copy the flash and EEPROM to files

Most commands take --keyboard NAME (or USB id) and --from SOURCE, where
SOURCE is `keyboard`, a saved keymap (.json), a firmware (.hex) or a dump
(.bin). --json prints data instead of text.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, config, render
from .service import ERRORS, Remap, RemapError


def _print(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=1))


def _keyboards(remap: Remap, args: argparse.Namespace) -> int:
    keyboards = remap.list_keyboards()
    if args.json:
        _print(keyboards)
    for item in [] if args.json else keyboards:
        state = "VIA" if item["via"] else "no VIA"
        extra = f", {item['layer_count']} layers" if "layer_count" in item else ""
        extra += f" ({', '.join(item['layer_names'])})" if "layer_names" in item else ""
        print(f"{item['name']} ({item['usb_id']}): {state}{extra}")
        if "problem" in item:
            print(f"  {item['problem']}")
    if not keyboards:
        print("no known keyboard is connected", file=sys.stderr)
    return 0 if keyboards else 1


def _keymap(remap: Remap, args: argparse.Namespace) -> int:
    from .server import _keymap_text

    data = remap.get_keymap(args.keyboard, args.source, args.layer)
    _print(data) if args.json else print(_keymap_text(data))
    return 0


def _set(remap: Remap, args: argparse.Namespace) -> int:
    for item in remap.set_keys([{"layer": args.layer, "key": args.key, "keycode": args.keycode}], args.keyboard):
        print(f"layer {item['layer']} key {item['key']}: {item['old']} -> {item['new']}")
    return 0


def _image(remap: Remap, args: argparse.Namespace) -> int:
    svg, problems = remap.render(args.keyboard, args.source, args.layer, args.title)
    for problem in problems:
        print(f"warning: {problem}", file=sys.stderr)
    target = Path(args.output).expanduser()
    if target.suffix == ".svg":
        target.write_text(svg)
    elif target.suffix == ".png":
        target.write_bytes(render.png(svg, zoom=args.zoom))
    else:
        raise RemapError("the output must end in .svg or .png")
    print(target)
    return 0


def _save(remap: Remap, args: argparse.Namespace) -> int:
    print(remap.save_keymap(args.file, args.keyboard, args.source)["path"])
    return 0


def _restore(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.restore_keymap(args.file, args.keyboard)
    for item in result["changed"]:
        print(f"layer {item['layer']} key {item['key']}: {item['old']} -> {item['new']}")
    print(f"{len(result['changed'])} keys changed" + (", macros restored" if result.get("macros_restored") else ""))
    return 0


def _reset(remap: Remap, args: argparse.Namespace) -> int:
    print(f"{remap.reset_keymap(args.keyboard)['keys_changed']} keys went back to the firmware's default")
    return 0


def _keycodes(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.search_keycodes(args.query, args.limit, args.keyboard)
    if args.json:
        _print(result)
        return 0
    for item in result["keycodes"]:
        print(f"{item['name']:<14} {item['code']}  {item['legend']:<12} {' '.join(item['aliases'])}")
    if result["has_more"]:
        print(f"... {result['total'] - result['count']} more; narrow the search or raise --limit")
    return 0


def _options(remap: Remap, args: argparse.Namespace) -> int:
    if args.assign:
        wanted = dict(item.split("=", 1) for item in args.assign if "=" in item)
        if len(wanted) != len(args.assign):
            raise RemapError("write NAME=CHOICE, e.g. 'Ball availability=Right'")
        result = remap.set_layout_options(wanted, args.keyboard)
    else:
        result = remap.get_layout_options(args.keyboard)
    for option in result["options"]:
        print(f"{option['name']}: {option['choice']}  (choices: {', '.join(option['choices'])})")
    return 0


def _lighting(remap: Remap, args: argparse.Namespace) -> int:
    if args.channel:
        values: dict = {}
        for item in args.assign:
            name, _, text = item.partition("=")
            numbers = [int(part) for part in text.split(",")]
            values[name] = numbers if len(numbers) > 1 else numbers[0]
        _print(remap.set_lighting(args.channel, values, args.keyboard))
    else:
        _print(remap.get_lighting(args.keyboard)["channels"])
    return 0


def _macros(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.get_macros(args.keyboard)
    for index, text in enumerate(result["macros"]):
        if text or args.all:
            print(f"{index}: {text}")
    print(f"{result['bytes_used']} of {result['bytes_total']} bytes used")
    return 0


def _macro(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.set_macro(args.index, args.text, args.keyboard)
    print(f"macro {args.index} set; put {result['keycode']} on a key to play it")
    return 0


def _watch(remap: Remap, args: argparse.Namespace) -> int:
    print(f"press keys for {args.seconds:g} seconds...", file=sys.stderr)
    result = remap.watch_keys(args.seconds, args.keyboard)
    print("pressed:", " ".join(result["pressed"]) or "none")
    return 0


def _inspect(remap: Remap, args: argparse.Namespace) -> int:
    _print(remap.inspect_firmware(args.file, args.keyboard, args.compare))
    return 0


def _flash(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.flash_firmware(
        args.file, args.keyboard, args.wait, args.force, lambda text: print(text, file=sys.stderr)
    )
    print(
        f"flashed and verified {result['bytes']} bytes; VIA after flash: {'yes' if result['via_after_flash'] else 'no'}"
    )
    return 0


def _backup(remap: Remap, args: argparse.Namespace) -> int:
    result = remap.backup_firmware(args.directory, args.keyboard, args.wait, lambda text: print(text, file=sys.stderr))
    print(result["flash"], result["eeprom"], sep="\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="remap-mcp", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"remap-mcp {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--keyboard", help="name or USB id, when several keyboards are connected")
    common.add_argument("--json", action="store_true", help="print data instead of text")
    source = argparse.ArgumentParser(add_help=False)
    source.add_argument(
        "--from",
        dest="source",
        default="keyboard",
        metavar="SOURCE",
        help="keyboard (default), or a .json, .hex or .bin file",
    )
    source.add_argument("--layer", action="append", help="only this layer (number or name); repeatable")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="run the MCP server on stdio (the default)")
    sub.add_parser("keyboards", parents=[common], help="what is plugged in").set_defaults(run=_keyboards)
    sub.add_parser("keymap", parents=[common, source], help="print the keymap").set_defaults(run=_keymap)
    p = sub.add_parser("set", parents=[common], help="change one key")
    p.add_argument("layer")
    p.add_argument("key", help="row,col (see `keymap`)")
    p.add_argument("keycode", help="as in keymap.c: KC_A, LT(2,KC_SPC), MO(1), _______")
    p.set_defaults(run=_set)
    p = sub.add_parser("image", parents=[common, source], help="draw the keymap")
    p.add_argument("-o", "--output", required=True, help="a .png or .svg file")
    p.add_argument("--title")
    p.add_argument("--zoom", type=float, default=2.0, help="PNG scale (default 2)")
    p.set_defaults(run=_image)
    p = sub.add_parser("save", parents=[common, source], help="save the keymap to a JSON file")
    p.add_argument("file")
    p.set_defaults(run=_save)
    p = sub.add_parser("restore", parents=[common], help="write a saved keymap (.json, .hex, .bin) to the keyboard")
    p.add_argument("file")
    p.set_defaults(run=_restore)
    sub.add_parser("reset", parents=[common], help="back to the firmware's default keymap").set_defaults(run=_reset)
    p = sub.add_parser("keycodes", parents=[common], help="search keycode names")
    p.add_argument("query", nargs="?", default="")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(run=_keycodes)
    p = sub.add_parser("options", parents=[common], help="show or set layout options")
    p.add_argument("assign", nargs="*", metavar="NAME=CHOICE")
    p.set_defaults(run=_options)
    p = sub.add_parser("lighting", parents=[common], help="show or set lighting")
    p.add_argument("channel", nargs="?", choices=["backlight", "rgblight", "rgb_matrix", "led_matrix"])
    p.add_argument("assign", nargs="*", metavar="NAME=VALUE", help="brightness=120 effect=1 color=170,255")
    p.set_defaults(run=_lighting)
    p = sub.add_parser("macros", parents=[common], help="list the macros")
    p.add_argument("--all", action="store_true", help="also show empty ones")
    p.set_defaults(run=_macros)
    p = sub.add_parser("macro", parents=[common], help="set a macro")
    p.add_argument("index", type=int)
    p.add_argument("text", help="e.g. '{+KC_LCTL}c{-KC_LCTL}'; '' clears it")
    p.set_defaults(run=_macro)
    p = sub.add_parser("watch", parents=[common], help="which switches are pressed")
    p.add_argument("seconds", nargs="?", type=float, default=5.0)
    p.set_defaults(run=_watch)
    p = sub.add_parser("inspect", parents=[common], help="look inside a firmware file")
    p.add_argument("file")
    p.add_argument("--compare", metavar="FILE", help="is it the same program as this one?")
    p.set_defaults(run=_inspect)
    p = sub.add_parser("flash", parents=[common], help="write a firmware to the half with the USB cable")
    p.add_argument("file", nargs="?", help="default: the firmware set in the settings file")
    p.add_argument("--wait", type=float, default=60.0, help="seconds to wait for the bootloader")
    p.add_argument("--force", action="store_true", help="skip the check that the file is for this keyboard")
    p.set_defaults(run=_flash)
    p = sub.add_parser("backup", parents=[common], help="copy the flash and EEPROM to a directory")
    p.add_argument("directory")
    p.add_argument("--wait", type=float, default=60.0)
    p.set_defaults(run=_backup)

    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        from .server import serve

        serve()
        return 0
    try:
        return args.run(Remap(config.load(), os.environ.get("REMAP_MCP_SIMULATE")), args)
    except (*ERRORS, config.ConfigError) as error:
        print(f"remap-mcp: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"remap-mcp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
