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


def test_home_row_mods_still_count_as_letters(keyball61, keycodes, keymap):
    base = list(keymap[0])
    for index, mods in zip((17, 18, 20, 21, 57, 58, 60, 61), (1, 2, 4, 8, 8, 4, 2, 1)):
        base[index] = 0x2000 | mods << 8 | base[index]  # A, S, D, F and J, K, L, ; as mod-taps
    wanted = [base, *keymap[1:]]
    assert firmware.find_keymap(make_image(keyball61, wanted), keyball61, keycodes) == wanted


def test_a_second_alpha_layer_does_not_shift_the_table(keyball61, keycodes, keymap):
    """Both halves of a Keyball have the same holes in the matrix, so a table
    read from half a layer in still looks like layers."""
    wanted = [keymap[0], list(keymap[0]), keymap[2]]
    assert firmware.find_keymap(make_image(keyball61, wanted), keyball61, keycodes) == wanted


def test_a_layer_of_dead_keys_is_kept_and_padding_is_not(keyball61, keycodes, keymap):
    wanted = [keymap[0], [0] * 80, keymap[2]]
    assert firmware.find_keymap(make_image(keyball61, wanted), keyball61, keycodes) == wanted
    assert len(firmware.find_keymap(make_image(keyball61, keymap, after=b"\x00" * 2000), keyball61, keycodes)) == 5


def test_keycodes_only_the_firmware_knows(keyball61, keycodes, keymap):
    base = list(keymap[0])
    base[0], base[1] = 0x5700, 0x7E45  # TD(0) and a user keycode
    found = firmware.find_keymap(make_image(keyball61, [base, keymap[1]]), keyball61, keycodes)
    assert [keycodes.name(code) for code in found[0][:2]] == ["TD(0)", "QK_USER_5"]


def test_full_matrix_table_after_zero_padding(tmp_path, keycodes):
    """With no holes in the matrix nothing marks the start but the keys."""
    import json

    from remap_mcp import definition

    grid = [[f"{row},{col}" for col in range(12)] for row in range(4)]
    path = tmp_path / "grid.json"
    path.write_text(
        json.dumps(
            {
                "name": "Grid",
                "vendorId": "0x1",
                "productId": "0x2",
                "matrix": {"rows": 4, "cols": 12},
                "layouts": {"keymap": grid},
            }
        )
    )
    found = definition.load(path)
    base = [
        *(0x29, *range(0x14, 0x14 + 10), 0x2A),
        *(0x2B, *range(0x04, 0x04 + 10), 0x28),
        *(0xE1, *range(0x0E, 0x0E + 10), 0xE5),
        *(0xE0, 0xE3, 0xE2, 0x5221, 0x2C, 0x2C, 0x2C, 0x2C, 0x5222, 0x50, 0x51, 0x4F),
    ]
    wanted = [base, [1] * 48]
    assert (
        firmware.find_keymap(make_image(found, wanted, before=b"\x55\xaa" * 50 + b"\x00" * 64), found, keycodes)
        == wanted
    )
