import pytest

from remap_mcp.keycodes import KC_NO, KC_TRNS, KeycodeError, Keycodes


def test_names_and_parse_round_trip(remap):
    keymap = next(iter(remap.simulated.values())).keymap
    for layout in ("us", "jis"):
        keycodes = (
            remap.boards()[0].keycodes
            if layout == "us"
            else Keycodes("jis", "ja", remap.boards()[0].definition.custom_keycodes)
        )
        for layer in keymap:
            for code in layer:
                assert keycodes.parse(keycodes.name(code)) == code, keycodes.name(code)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("KC_A", 0x0004),
        ("KC_ENTER", 0x0028),
        ("KC_ENT", 0x0028),
        ("_______", KC_TRNS),
        ("KC_TRNS", KC_TRNS),
        ("XXXXXXX", KC_NO),
        ("0x7E07", 0x7E07),
        ("MO(2)", 0x5222),
        ("TG(1)", 0x5261),
        ("LT(2,KC_SPC)", 0x422C),
        ("LT(2, KC_SPC)", 0x422C),
        ("LCTL_T(KC_ESC)", 0x2129),
        ("CTL_T(KC_ESC)", 0x2129),
        ("MT(MOD_LCTL|MOD_LSFT,KC_A)", 0x2304),
        ("S(KC_1)", 0x021E),
        ("LCTL(LSFT(KC_A))", 0x0304),
        ("RALT(KC_A)", 0x1404),
        ("OSM(MOD_LSFT)", 0x52A2),
        ("JP_AT", 0x002F),
        ("JP_TILD", 0x022E),
        ("QK_BOOT", 0x7C00),
    ],
)
def test_parse(keycodes, text, code):
    assert keycodes.parse(text) == code


def test_layer_names_in_keycodes(keycodes):
    layers = ["BASE", "MOUSE", "LOWER"]
    assert keycodes.parse("MO(LOWER)", layers) == keycodes.parse("MO(2)")
    assert keycodes.parse("LT(_LOWER,KC_SPC)", layers) == keycodes.parse("LT(2,KC_SPC)")
    with pytest.raises(KeycodeError, match="one of BASE, MOUSE, LOWER"):
        keycodes.parse("MO(NOPE)", layers)


@pytest.mark.parametrize(
    "text", ["KC_NOPE", "LT(2)", "LT(16,KC_A)", "LT(1,MO(2))", "MO(99)", "MT(MOD_X,KC_A)", "", "KC_A)"]
)
def test_parse_rejects(keycodes, text):
    with pytest.raises(KeycodeError):
        keycodes.parse(text)


def test_custom_keycodes_come_from_the_definition(keycodes):
    assert keycodes.parse("KBC_RST") == 0x7E00
    assert keycodes.name(0x7E07) == "SCRL_MO"
    assert Keycodes().name(0x7E07) == "QK_KB_7"
    assert keycodes.legend(0x7E07).main == "Scroll"


def test_os_layout_decides_names_and_legends(keyball61):
    us, jis = Keycodes("us", "en"), Keycodes("jis", "ja", keyball61.custom_keycodes)
    assert us.name(0x002F) == "KC_LBRC" and jis.name(0x002F) == "JP_AT"
    assert us.legend(0x002F).main == "[" and jis.legend(0x002F).main == "@"
    assert us.legend(0x022E).main == "+" and jis.legend(0x022E).main == "~"
    assert jis.name(0x022E) == "JP_TILD"
    assert jis.legend(0x7E07).main == "スクロール"


def test_legends_of_layer_keys(keycodes):
    layers = ["BASE", "MOUSE", "LOWER"]
    tap_hold = keycodes.legend(keycodes.parse("LT(2,KC_SPC)"), layers)
    assert (tap_hold.main, tap_hold.hold, tap_hold.layer, tap_hold.kind) == ("Space", "hold\nLOWER", 2, "layer")
    plain = keycodes.legend(keycodes.parse("MO(2)"))
    assert (plain.main, plain.hold, plain.kind) == ("L2", "while held", "layer")
    assert keycodes.legend(keycodes.parse("LCTL_T(KC_ESC)")).hold == "hold\nCtrl"
    assert keycodes.legend(KC_TRNS).kind == "transparent" and keycodes.legend(KC_NO).kind == "none"


def test_search(keycodes):
    found, total = keycodes.search("scroll", limit=3)
    assert total > 3 and len(found) == 3
    names = [entry["name"] for entry in keycodes.search("scrl")[0]]
    assert "SCRL_MO" in names and "KC_SCRL" in names
    assert keycodes.search("henk")[0][0]["name"] == "KC_INT4"  # found by its JP_HENK alias
    assert keycodes.search("zzzz") == ([], 0)


def test_is_known(keycodes):
    assert keycodes.is_known(0x0004) and keycodes.is_known(0x422C) and keycodes.is_known(0x7E00)
    assert not keycodes.is_known(0x00FE) and not keycodes.is_known(0x6000)
    assert Keycodes().is_known(0x7E00)  # QK_KB_0 is a keycode with or without a nicer name


def test_bad_settings():
    with pytest.raises(ValueError, match="os_layout"):
        Keycodes("dvorak")
    with pytest.raises(ValueError, match="language"):
        Keycodes("us", "fr")
