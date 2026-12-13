"""The tools as an MCP client sees them, over the SDK's in-memory transport."""

import json

import pytest
from mcp.client import Client

from helpers import make_image, to_hex
from remap_mcp import server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(remap, monkeypatch):
    monkeypatch.setattr(server, "_remap", remap)
    async with Client(server.mcp) as connected:
        yield connected


def text(result) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


async def test_tools_are_described(client):
    tools = (await client.list_tools()).tools
    assert len(tools) == 18
    for tool in tools:
        assert tool.name.startswith("remap_")
        assert tool.title and len(tool.description) > 80, tool.name
        assert tool.annotations.read_only_hint is not None and tool.annotations.open_world_hint is False, tool.name
        for name, schema in tool.input_schema.get("properties", {}).items():
            assert schema.get("description"), f"{tool.name}.{name} has no description"
    by_name = {tool.name: tool for tool in tools}
    assert by_name["remap_get_keymap"].annotations.read_only_hint
    assert by_name["remap_flash_firmware"].annotations.destructive_hint
    assert by_name["remap_reset_keymap"].annotations.destructive_hint
    assert not by_name["remap_set_keys"].annotations.destructive_hint


async def test_server_tells_the_model_how_to_start(client):
    assert "remap_list_keyboards" in server.INSTRUCTIONS and "row,col" in server.INSTRUCTIONS


async def test_list_and_read(client):
    listed = await client.call_tool("remap_list_keyboards", {})
    assert listed.structured_content["keyboards"][0]["name"] == "Keyball61"
    table = text(await client.call_tool("remap_get_keymap", {"layers": ["BASE"]}))
    assert "Layer 0: BASE" in table and "KC_ESC" in table and "Layer 1" not in table
    data = json.loads(text(await client.call_tool("remap_get_keymap", {"layers": ["2"], "response_format": "json"})))
    assert data["layers"][0]["keys"]["0,1"] == "KC_F1"


async def test_change_and_undo(client):
    changed = await client.call_tool(
        "remap_set_keys", {"changes": [{"layer": "BASE", "key": "4,7", "keycode": "LCTL_T(KC_ESC)"}]}
    )
    assert changed.structured_content == {
        "changed": 1,
        "keys": [{"layer": 0, "key": "4,7", "old": "LCTL_T(KC_INT4)", "new": "LCTL_T(KC_ESC)", "changed": True}],
    }
    undone = await client.call_tool(
        "remap_set_keys", {"changes": [{"layer": "0", "key": "4,7", "keycode": "LCTL_T(KC_INT4)"}]}
    )
    assert undone.structured_content["keys"][0]["new"] == "LCTL_T(KC_INT4)"


async def test_errors_reach_the_model_as_text(client):
    failed = await client.call_tool("remap_set_keys", {"changes": [{"layer": "0", "key": "0,0", "keycode": "KC_NOPE"}]})
    assert failed.is_error and "unknown keycode 'KC_NOPE'" in text(failed) and "remap_search_keycodes" in text(failed)
    invalid = await client.call_tool("remap_set_keys", {"changes": []})
    assert invalid.is_error
    missing = await client.call_tool("remap_get_keymap", {"keyboard": "planck"})
    assert missing.is_error and "Known: " in text(missing)


async def test_search(client):
    found = await client.call_tool("remap_search_keycodes", {"query": "scrl", "limit": 2})
    assert found.structured_content["count"] == 2 and found.structured_content["has_more"]


async def test_render_returns_an_image_and_saves(client, tmp_path):
    target = tmp_path / "out/keymap.svg"
    result = await client.call_tool("remap_render_keymap", {"layers": ["0"], "output_path": str(target)})
    kinds = [block.type for block in result.content]
    assert kinds == ["text", "image"] and result.content[1].mime_type == "image/png"
    assert target.read_text().startswith("<svg") and f"Saved to {target}" in text(result)
    bad = await client.call_tool("remap_render_keymap", {"output_path": str(tmp_path / "x.jpg")})
    assert bad.is_error and ".svg or .png" in text(bad)


async def test_save_restore_reset(client, tmp_path):
    path = str(tmp_path / "keymap.json")
    assert (await client.call_tool("remap_save_keymap", {"path": path})).structured_content["layers"] == 5
    await client.call_tool("remap_set_keys", {"changes": [{"layer": "0", "key": "0,0", "keycode": "KC_A"}]})
    restored = await client.call_tool("remap_restore_keymap", {"path": path})
    assert [item["new"] for item in restored.structured_content["changed"]] == ["KC_ESC"]
    await client.call_tool("remap_set_keys", {"changes": [{"layer": "0", "key": "0,0", "keycode": "KC_A"}]})
    assert (await client.call_tool("remap_reset_keymap", {})).structured_content["keys_changed"] == 1


async def test_options_lighting_macros_watch(client):
    options = await client.call_tool("remap_set_layout_options", {"options": {"Ball availability": "Right"}})
    assert options.structured_content["options"][0]["choice"] == "Right"
    assert (await client.call_tool("remap_get_layout_options", {})).structured_content["options"][0]["choices"][
        1
    ] == "Right"
    lit = await client.call_tool("remap_set_lighting", {"channel": "rgblight", "values": {"brightness": 10}})
    assert lit.structured_content["values"]["brightness"] == 10
    assert "rgblight" in (await client.call_tool("remap_get_lighting", {})).structured_content["channels"]
    macro = await client.call_tool("remap_set_macro", {"index": 1, "text": "ok{KC_ENT}"})
    assert macro.structured_content["macros"][1] == "ok{KC_ENT}"
    assert (await client.call_tool("remap_get_macros", {})).structured_content["bytes_used"] == 21
    watched = await client.call_tool("remap_watch_keys", {"seconds": 0})
    assert watched.structured_content["pressed"] == []


async def test_firmware_tools(client, remap, keyball61, tmp_path):
    fake = next(iter(remap.simulated.values()))
    keymap = [list(layer) for layer in fake.default]
    keymap[0][0] = 0x35
    path = tmp_path / "new.hex"
    path.write_text(to_hex(make_image(keyball61, keymap)))
    info = await client.call_tool("remap_inspect_firmware", {"path": str(path)})
    assert info.structured_content["built_for"] == "Keyball61" and info.structured_content["keymap_layers"] == 5
    flashed = await client.call_tool("remap_flash_firmware", {"path": str(path)})
    assert flashed.structured_content["verified"] and fake.keymap[0][0] == 0x35
    assert flashed.structured_content["steps"][-1] == "waiting for the keyboard to come back"
    backup = await client.call_tool("remap_backup_firmware", {"directory": str(tmp_path / "backup")})
    assert backup.structured_content["keymap_layers"] == 5
    refused = await client.call_tool("remap_flash_firmware", {"path": str(tmp_path / "backup/flash.bin")})
    assert refused.is_error and "not an Intel HEX file" in text(refused)
