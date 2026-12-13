import json

import pytest

from helpers import make_image, to_hex
from remap_mcp import hid
from remap_mcp.config import Config, KeyboardSettings
from remap_mcp.service import ERRORS, Remap, RemapError


@pytest.fixture
def fake(remap):
    return next(iter(remap.simulated.values()))


def test_list_keyboards(remap):
    (keyboard,) = remap.list_keyboards()
    assert keyboard["name"] == "Keyball61" and keyboard["via"] and keyboard["simulated"]
    assert keyboard["layer_count"] == 5 and keyboard["layer_names"] == ["BASE", "MOUSE", "LOWER", "RAISE", "ADJUST"]
    assert keyboard["layout_options"] == {"Ball availability": "None"} and keyboard["via_protocol"] == 12


def test_keyboard_without_via_is_explained(monkeypatch):
    interface = hid.Interface("/dev/hidraw9", 0x5957, 0x0100, "Yowkees Keyball61", raw=False)
    monkeypatch.setattr(hid, "interfaces", lambda: [interface])
    remap = Remap(Config())
    (keyboard,) = remap.list_keyboards()
    assert not keyboard["via"] and "no VIA support" in keyboard["problem"]
    with pytest.raises(RemapError, match="has no VIA support"):
        remap.get_keymap()


def test_unknown_via_keyboard_is_explained(monkeypatch):
    interface = hid.Interface("/dev/hidraw9", 0xFEED, 0x1234, "Mystery", raw=True)
    monkeypatch.setattr(hid, "interfaces", lambda: [interface])
    remap = Remap(Config())
    assert remap.list_keyboards()[0]["problem"].startswith("no definition")
    with pytest.raises(RemapError, match="no definition for it"):
        remap.get_keymap()


def test_settings_give_the_layout_options_when_the_keyboard_cannot_be_asked(keyball61, fake, tmp_path):
    path = tmp_path / "fw.hex"
    path.write_text(to_hex(make_image(keyball61, fake.default)))
    settings = KeyboardSettings(layout_options={"Ball availability": "Right"})
    remap = Remap(Config(keyboards={"5957:0100": settings}))
    assert len(remap.get_keymap("keyball61", str(path))["rows"][4]) == 11
    assert len(Remap(Config()).get_keymap("keyball61", str(path))["rows"][4]) == 14
    settings.layout_options = {"Ball availability": "Sideways"}
    with pytest.raises(RemapError, match="one of: None, Right, Left, Dual"):
        remap.get_keymap("keyball61", str(path))


def test_a_file_says_which_keyboard_it_is_for(keyball61, fake, tmp_path):
    remap = Remap(Config())  # nothing connected
    firmware_file, saved = tmp_path / "fw.hex", tmp_path / "saved.json"
    firmware_file.write_text(to_hex(make_image(keyball61, fake.default)))
    assert remap.get_keymap(source=str(firmware_file))["keyboard"] == "Keyball61"
    assert remap.inspect_firmware(str(firmware_file))["built_for"] == "Keyball61"
    remap.save_keymap(str(saved), source=str(firmware_file))
    assert remap.get_keymap(source=str(saved))["layers"][0]["keys"]["0,0"] == "KC_ESC"
    assert remap.render(source=str(saved))[0].startswith("<svg")
    unknown = tmp_path / "other.bin"
    unknown.write_bytes(b"\x00" * 400)
    with pytest.raises(RemapError, match="no known keyboard is connected"):
        remap.get_keymap(source=str(unknown))


def test_nothing_connected():
    with pytest.raises(RemapError, match="no known keyboard is connected"):
        Remap(Config()).get_keymap()


def test_get_keymap(remap):
    data = remap.get_keymap(layers=["LOWER", 0])
    assert [layer["number"] for layer in data["layers"]] == [2, 0]
    assert data["layers"][1]["keys"]["0,0"] == "KC_ESC" and data["layers"][0]["name"] == "LOWER"
    assert data["rows"][0][0] == "0,0" and data["layer_count"] == 5
    with pytest.raises(RemapError, match="layers 0 to 4"):
        remap.get_keymap(layers=[7])
    with pytest.raises(RemapError, match="one of BASE"):
        remap.get_keymap(layers=["NOPE"])


def test_keyboard_by_name(remap):
    assert remap.get_keymap("keyball61")["usb_id"] == "5957:0100"
    assert remap.get_keymap("5957:0100")["keyboard"] == "Keyball61"
    with pytest.raises(RemapError, match="Keyball39 is not connected"):
        remap.get_keymap("Keyball39")
    with pytest.raises(RemapError, match="no keyboard definition matches"):
        remap.get_keymap("planck")


def test_set_keys(remap, fake):
    done = remap.set_keys(
        [
            {"layer": "BASE", "key": "0,0", "keycode": "KC_GRV"},
            {"layer": 2, "key": "4,6", "keycode": "MO(ADJUST)"},
            {"layer": 0, "key": "0,1", "keycode": "KC_1"},
        ]
    )
    assert done[0] == {"layer": 0, "key": "0,0", "old": "KC_ESC", "new": "KC_GRV", "changed": True}
    assert done[1]["new"] == "MO(4)" and not done[2]["changed"]
    assert fake.keymap[0][0] == 0x35 and fake.keymap[2][38] == 0x5224


def test_set_keys_is_all_or_nothing(remap, fake):
    before = [list(layer) for layer in fake.keymap]
    with pytest.raises(RemapError, match="change 2: unknown keycode 'KC_NOPE'"):
        remap.set_keys(
            [{"layer": 0, "key": "0,0", "keycode": "KC_A"}, {"layer": 0, "key": "0,1", "keycode": "KC_NOPE"}]
        )
    with pytest.raises(RemapError, match="change 1: Keyball61 has no key at 0,3"):
        remap.set_keys([{"layer": 0, "key": "0,3", "keycode": "KC_A"}])
    with pytest.raises(RemapError, match=r"keycode.*is missing"):
        remap.set_keys([{"layer": 0, "key": "0,0"}])
    assert fake.keymap == before


def test_save_restore_reset(remap, fake, tmp_path):
    path = tmp_path / "saved/keymap.json"
    remap.set_macro(0, "hello")
    assert remap.save_keymap(str(path))["layers"] == 5
    saved = json.loads(path.read_text())
    assert saved["layers"][0]["0,0"] == "KC_ESC" and saved["macros"][0] == "hello"
    assert saved["layer_names"][2] == "LOWER"

    remap.set_keys([{"layer": 0, "key": "0,0", "keycode": "KC_A"}, {"layer": 3, "key": "9,0", "keycode": "KC_B"}])
    remap.set_macro(0, "changed")
    result = remap.restore_keymap(str(path))
    assert [(item["layer"], item["key"], item["old"], item["new"]) for item in result["changed"]] == [
        (0, "0,0", "KC_A", "KC_ESC"),
        (3, "9,0", "KC_B", "_______"),
    ]
    assert result["macros_restored"] and remap.get_macros()["macros"][0] == "hello"
    assert remap.restore_keymap(str(path))["changed"] == []

    remap.set_keys([{"layer": 0, "key": "0,0", "keycode": "KC_A"}])
    assert remap.reset_keymap()["keys_changed"] == 1 and fake.keymap == fake.default


def test_restore_keeps_keys_the_file_does_not_mention(remap, fake, tmp_path):
    path = tmp_path / "partial.json"
    path.write_text(json.dumps({"layers": [{"0,0": "KC_Z"}]}))
    result = remap.restore_keymap(str(path))
    assert [(item["key"], item["new"]) for item in result["changed"]] == [("0,0", "KC_Z")]
    assert fake.keymap[0][1] == fake.default[0][1]


def test_restore_rejects_other_files(remap, tmp_path):
    path = tmp_path / "x.json"
    path.write_text('{"layers": [{"0,0": "KC_NOPE"}]}')
    with pytest.raises(RemapError, match="not a keymap saved by remap_save_keymap"):
        remap.restore_keymap(str(path))
    with pytest.raises(RemapError, match="does not exist"):
        remap.restore_keymap(str(tmp_path / "missing.json"))


def test_layout_options(remap):
    assert remap.get_layout_options()["options"][0]["choice"] == "None"
    assert remap.set_layout_options({"ball availability": "right"})["options"][0]["choice"] == "Right"
    assert len(remap.get_keymap()["rows"][4]) == 11  # three keys are under the ball
    with pytest.raises(RemapError, match="change 1: key 9,4 does not exist with the current layout options"):
        remap.set_keys([{"layer": 0, "key": "9,4", "keycode": "KC_A"}])
    with pytest.raises(RemapError, match="one of: None, Right, Left, Dual"):
        remap.set_layout_options({"Ball availability": "Up"})
    with pytest.raises(RemapError, match="has no layout option 'Split'"):
        remap.set_layout_options({"Split": "Yes"})


def test_lighting(remap):
    assert list(remap.get_lighting()["channels"]) == ["rgblight"]
    result = remap.set_lighting("rgblight", {"brightness": 40, "color": [170, 200]})
    assert result["values"]["brightness"] == 40 and result["values"]["color"] == [170, 200]
    with pytest.raises(RemapError, match="has no rgb_matrix lighting"):
        remap.set_lighting("rgb_matrix", {"brightness": 1})
    with pytest.raises(RemapError, match="rgblight takes"):
        remap.set_lighting("rgblight", {"colour": 1})
    with pytest.raises(ERRORS, match="0-255"):
        remap.set_lighting("rgblight", {"brightness": 999})


def test_macros(remap):
    empty = remap.get_macros()
    assert empty["macros"] == [""] * 16 and empty["bytes_used"] == 16
    result = remap.set_macro(3, "{+KC_LCTL}c{-KC_LCTL}")
    assert result["macros"][3] == "{+KC_LCTL}c{-KC_LCTL}" and result["keycode"] == "QK_MACRO_3"
    assert remap.set_macro(3, "")["macros"][3] == ""
    with pytest.raises(RemapError, match="macros 0 to 15"):
        remap.set_macro(16, "x")
    with pytest.raises(ERRORS, match="room for 128"):
        remap.set_macro(0, "x" * 200)
    with pytest.raises(ERRORS, match="basic keys"):
        remap.set_macro(0, "{MO(1)}")


def test_watch_keys(remap, fake):
    fake.pressed = {0, 37}
    result = remap.watch_keys(0)
    assert result["pressed"] == ["0,0", "4,5"] and "0,1" in result["not_pressed"] and len(result["not_pressed"]) == 62


def test_search_keycodes_without_a_keyboard():
    result = Remap(Config()).search_keycodes("boot")
    assert result["keycodes"][0]["name"] == "QK_BOOT" and not result["has_more"]


@pytest.fixture
def new_firmware(remap, fake, keyball61, tmp_path):
    keymap = [list(layer) for layer in fake.default]
    keymap[0][0] = 0x35  # KC_GRV where Esc was
    image = make_image(keyball61, keymap)
    path = tmp_path / "new.hex"
    path.write_text(to_hex(image))
    return path, image


def test_inspect_firmware(remap, new_firmware, tmp_path):
    path, image = new_firmware
    info = remap.inspect_firmware(str(path), "keyball61")
    assert info["format"] == "Intel HEX" and info["has_via"] and info["built_for"] == "Keyball61"
    assert info["keymap_layers"] == 5 and info["bytes"] == len(image) and info["fits_pro_micro"]
    dump = tmp_path / "flash.bin"
    dump.write_bytes(image.ljust(0x7000, b"\xff") + b"bootloader")
    assert remap.inspect_firmware(str(dump), compare_with=str(path))["identical_to_compared"]
    other = tmp_path / "other.bin"
    other.write_bytes(b"\x00" + image[1:])
    assert not remap.inspect_firmware(str(other), compare_with=str(path))["identical_to_compared"]
    assert remap.get_keymap(source=str(path))["layers"][0]["keys"]["0,0"] == "KC_GRV"


def test_flash(remap, fake, new_firmware):
    path, image = new_firmware
    messages = []
    result = remap.flash_firmware(str(path), progress=messages.append)
    assert result["verified"] and result["via_after_flash"] and result["bytes"] == len(image)
    assert bytes(remap.simulated_bootloader.flash[: len(image)]) == image
    assert not fake.in_bootloader and fake.keymap[0][0] == 0x35  # the new firmware's keymap is live
    assert any("verified" in message for message in messages)


def test_flash_refuses_the_wrong_file(remap, fake, keyball61, tmp_path):
    wrong = tmp_path / "wrong.hex"
    wrong.write_text(
        to_hex(
            make_image(keyball61, fake.default).replace(
                "Keyball61".encode("utf-16-le"), "Keyball39".encode("utf-16-le")
            )
        )
    )
    with pytest.raises(RemapError, match="does not look like a firmware for the Keyball61"):
        remap.flash_firmware(str(wrong))
    assert remap.flash_firmware(str(wrong), force=True)["verified"]
    raw = tmp_path / "fw.bin"
    raw.write_bytes(b"not hex")
    with pytest.raises(RemapError, match="not an Intel HEX file"):
        remap.flash_firmware(str(raw))
    with pytest.raises(RemapError, match="no default firmware is set"):
        remap.flash_firmware()
    with pytest.raises(RemapError, match="does not exist"):
        remap.flash_firmware(str(tmp_path / "missing.hex"))
    assert not fake.in_bootloader


def test_flash_without_via_waits_for_the_reset_button(monkeypatch, new_firmware):
    interface = hid.Interface("/dev/hidraw9", 0x5957, 0x0100, "Yowkees Keyball61", raw=False)
    monkeypatch.setattr(hid, "interfaces", lambda: [interface])
    path, _ = new_firmware
    messages = []
    with pytest.raises(RemapError, match=r"no bootloader appeared within 0 seconds.*press the reset button twice"):
        Remap(Config()).flash_firmware(str(path), wait=0.2, progress=messages.append)
    assert "press the reset button twice now" in messages[0]


def test_backup(remap, fake, new_firmware, tmp_path):
    path, image = new_firmware
    remap.flash_firmware(str(path))
    result = remap.backup_firmware(str(tmp_path / "backup"))
    assert (tmp_path / "backup/flash.bin").read_bytes()[: len(image)] == image
    assert len((tmp_path / "backup/eeprom.bin").read_bytes()) == 1024
    assert result["has_via"] and result["keymap_layers"] == 5
    assert remap.inspect_firmware(result["flash"], compare_with=str(path))["identical_to_compared"]
