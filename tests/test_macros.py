import pytest

from remap_mcp import macros


def test_round_trip(keycodes):
    text = "Hi{KC_ENT}{+KC_LSFT}ab{-KC_LSFT}{250}{{x}"
    data = macros.encode(text, keycodes)
    assert data == b"Hi\x01\x01\x28\x01\x02\xe1ab\x01\x03\xe1\x01\x04250|{x}"
    assert macros.decode(data, keycodes) == text


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{KC_NOPE}", "unknown keycode"),
        ("あ", "printable ASCII"),
        ("{MO(1)}", "basic keys"),
        ("{abc", "unbalanced"),
        ("{0}", "1 to 9999"),
    ],
)
def test_rejects(keycodes, text, message):
    with pytest.raises(macros.MacroError, match=message):
        macros.encode(text, keycodes)


def test_buffer(keycodes):
    buffer = macros.join([b"a", b"", b"cd"]) + b"\0" * 10
    assert macros.split(buffer, 4) == [b"a", b"", b"cd", b""]
    assert macros.split(b"", 2) == [b"", b""]
