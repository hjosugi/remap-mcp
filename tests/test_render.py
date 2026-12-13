import xml.etree.ElementTree as ET

import pytest

from remap_mcp import render
from remap_mcp.keycodes import Keycodes

LAYERS = ["BASE", "MOUSE", "LOWER", "RAISE", "ADJUST"]


@pytest.fixture
def keymap(remap):
    return next(iter(remap.simulated.values())).keymap


@pytest.mark.parametrize(("os_layout", "language"), [("us", "en"), ("jis", "ja")])
def test_every_legend_fits_its_keycap(keyball61, keymap, os_layout, language):
    keycodes = Keycodes(os_layout, language, keyball61.custom_keycodes)
    svg, problems = render.svg(
        keymap, keyball61, keycodes, "Keyball61", "test", LAYERS, {1: "note"}, {"2,0": "Fn"}, [1]
    )
    assert problems == []
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    texts = ["".join(node.itertext()) for node in root.iter("{http://www.w3.org/2000/svg}text")]
    assert "Fn" in texts and any(text.startswith("BASE") for text in texts)


def test_layout_options_remove_keys(keyball61, keycodes, keymap):
    count = lambda svg: svg.count("<rect")  # noqa: E731
    everything, _ = render.svg(keymap, keyball61, keycodes, "t", choices=[0], only=[0])
    right_ball, _ = render.svg(keymap, keyball61, keycodes, "t", choices=[1], only=[0])
    assert count(everything) - count(right_ball) == 3


def test_only_some_layers(keyball61, keycodes, keymap):
    one, _ = render.svg(keymap, keyball61, keycodes, "t", only=[2])
    every, _ = render.svg(keymap, keyball61, keycodes, "t")
    assert ">Layer 2<" in one and ">Layer 0<" not in one
    assert float(ET.fromstring(one).get("height")) < float(ET.fromstring(every).get("height")) / 3


def test_a_legend_too_wide_is_reported(keyball61, keymap):
    keycodes = Keycodes("us", "en", [{"name": "LONG", "shortName": "An unreasonably long legend"}])
    keymap = [list(layer) for layer in keymap]
    keymap[0][0] = keycodes.parse("LONG")
    _, problems = render.svg(keymap, keyball61, keycodes, "t", only=[0])
    assert problems == ["layer 0 key 0,0: 'An unreasonably long legend' is wider than the keycap"]


def test_png(keyball61, keycodes, keymap):
    svg, _ = render.svg(keymap, keyball61, keycodes, "t", only=[0])
    assert render.png(svg, zoom=1.0).startswith(b"\x89PNG")
