import json

import pytest

from remap_mcp import definition


def test_bundled_definitions_load():
    found = {item.name: item for item in definition.available()}
    assert set(found) == {"Keyball39", "Keyball44", "Keyball61", "KeyballONE47"}
    for item in found.values():
        assert len(item.custom_keycodes) == 16
        # No two keys of one layout share a matrix position.
        for choice in range(len(item.options[0]) - 1):
            positions = [key.id for key in item.layout([choice])]
            assert len(positions) == len(set(positions))


@pytest.mark.parametrize(
    ("choice", "label", "keys"), [(0, "None", 64), (1, "Right", 61), (2, "Left", 61), (3, "Dual", 58)]
)
def test_keyball61_layout_options(keyball61, choice, label, keys):
    assert keyball61.options[0][1 + choice] == label
    rows = keyball61.physical_rows([choice])
    assert sum(len(row) for row in rows) == keys
    assert [len(row) for row in rows][:4] == [12, 12, 12, 14]


def test_physical_rows_follow_the_columns_stagger(keyball61):
    rows = [[key.id for key in row] for row in keyball61.physical_rows([1])]
    assert rows[0] == ["0,0", "0,1", "0,2", "0,4", "0,5", "0,6", "5,6", "5,5", "5,4", "5,2", "5,1", "5,0"]
    assert rows[4] == ["4,0", "4,1", "4,2", "4,4", "4,5", "4,6", "4,7", "9,7", "9,6", "9,1", "9,0"]


def test_option_value_round_trip(keyball61):
    assert keyball61.option_bits() == [2]
    for choice in range(4):
        assert keyball61.choices(keyball61.options_value([choice])) == [choice]


def test_matrix_positions(keyball61):
    assert (keyball61.rows, keyball61.cols, keyball61.layer_size) == (10, 8, 80)
    assert len(keyball61.unused()) == 16
    key = keyball61.find("4,5")
    assert keyball61.index(key) == 37 and key.id == "4,5"


def test_find_explains_what_is_wrong(keyball61):
    with pytest.raises(definition.DefinitionError, match="row,col"):
        keyball61.find("L45")
    with pytest.raises(definition.DefinitionError, match="no key at 0,3"):
        keyball61.find("0,3")
    with pytest.raises(definition.DefinitionError, match="layout options"):
        keyball61.find("9,4", [1])  # under the trackball when it is on the right


def test_kle_rotation_and_sizes():
    keys = definition.parse_kle(
        [[{"w": 2}, "0,0", "0,1"], [{"r": 90, "rx": 4, "ry": 1}, "1,0", {"x": 1, "h": 2}, "1,1"]]
    )
    assert [(key.id, key.x, key.y, key.w, key.h) for key in keys] == [
        ("0,0", 0, 0, 2, 1),
        ("0,1", 2, 0, 1, 1),
        ("1,0", 4, 1, 1, 1),
        ("1,1", 6, 1, 1, 2),
    ]
    assert keys[2].r == 90 and keys[2].center == pytest.approx((3.5, 1.5))


def test_user_definitions_come_first(tmp_path):
    data = {
        "name": "Tiny",
        "vendorId": "0xFEED",
        "productId": "0x0001",
        "matrix": {"rows": 1, "cols": 2},
        "layouts": {"labels": ["Split"], "keymap": [["0,0", "0,1\n\n\n0,0"]]},
    }
    (tmp_path / "tiny.json").write_text(json.dumps(data))
    (tmp_path / "broken.json").write_text("{")
    tiny = definition.find(0xFEED, 0x0001, [tmp_path])
    assert tiny.name == "Tiny" and tiny.usb_id == "feed:0001"
    assert tiny.options == [["Split", "No", "Yes"]]
    assert [key.id for key in tiny.layout([1])] == ["0,0"]
    assert definition.find(0xFEED, 0x0001) is None


def test_bad_definition(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps(
            {
                "name": "x",
                "vendorId": "0x1",
                "productId": "0x2",
                "matrix": {"rows": 1, "cols": 1},
                "layouts": {"keymap": [["3,3"]]},
            }
        )
    )
    with pytest.raises(definition.DefinitionError, match="outside the 1x1 matrix"):
        definition.load(path)
    path.write_text("[]")
    with pytest.raises(definition.DefinitionError, match="not a VIA keyboard definition"):
        definition.load(path)
