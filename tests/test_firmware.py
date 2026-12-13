import pytest

from helpers import make_image, to_hex
from remap_mcp import firmware


@pytest.fixture
def keymap(remap):
    return next(iter(remap.simulated.values())).keymap


def test_keymap_is_found_in_a_raw_image_and_in_hex(tmp_path, keyball61, keycodes, keymap):
    image = make_image(keyball61, keymap)
    raw, hexed = tmp_path / "fw.bin", tmp_path / "fw.hex"
    raw.write_bytes(image)
    hexed.write_text(to_hex(image))
    for path in (raw, hexed):
        loaded = firmware.load(path)
        assert loaded == image
        assert firmware.find_keymap(loaded, keyball61, keycodes) == keymap
    assert firmware.is_hex(hexed) and not firmware.is_hex(raw)


def test_facts(keyball61, keymap):
    with_via, without = make_image(keyball61, keymap), make_image(keyball61, keymap, via=False)
    assert firmware.has_via(with_via) and not firmware.has_via(without)
    assert firmware.names_product(with_via, "Keyball61") and not firmware.names_product(with_via, "Keyball39")
    assert len(firmware.sha256(with_via)) == 64


def test_no_keymap(keyball61, keycodes):
    with pytest.raises(firmware.FirmwareError, match="no Keyball61 keymap"):
        firmware.find_keymap(b"\x12\x34" * 4000, keyball61, keycodes)


def test_bad_files(tmp_path):
    path = tmp_path / "bad.hex"
    path.write_text(":10000000FFFF\n")
    with pytest.raises(firmware.FirmwareError, match="not a valid Intel HEX"):
        firmware.load(path)
    with pytest.raises(firmware.FirmwareError, match="cannot read"):
        firmware.load(tmp_path / "missing.hex")
