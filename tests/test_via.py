import pytest

from remap_mcp import simulator, via


@pytest.fixture
def pair():
    keyboard = simulator.SimulatedKeyboard(10, 8, [[4 + i % 20 for i in range(80)], [1] * 80, [0] * 80])
    return keyboard, via.Via(keyboard.connect(), 10, 8)


def test_identity(pair):
    _, device = pair
    assert device.protocol_version() == 12 and device.layer_count() == 3 and device.uptime_ms() == 5000


def test_keymap_read_and_write(pair):
    keyboard, device = pair
    assert device.keymap() == keyboard.keymap
    device.set(1, 17, 0x4229)
    assert keyboard.keymap[1][17] == 0x4229 and device.get(1, 17) == 0x4229
    assert device.write(keyboard.default) == [(1, 17, 0x4229, 1)]
    assert device.write(keyboard.default) == []


def test_write_refuses_more_layers_than_the_keyboard_has(pair):
    keyboard, device = pair
    with pytest.raises(via.ViaError, match="has 3 layers"):
        device.write([*keyboard.default, [0] * 80])


def test_reset(pair):
    keyboard, device = pair
    device.set(0, 0, 0x29)
    device.reset_keymap()
    assert device.keymap() == keyboard.default


def test_layout_options_and_switches(pair):
    keyboard, device = pair
    device.set_layout_options(2)
    assert device.layout_options() == 2 == keyboard.layout_options
    keyboard.pressed = {0, 9, 79}
    assert device.pressed() == [0, 9, 79]


def test_lighting(pair):
    _, device = pair
    assert device.lighting("rgblight") == {"brightness": 128, "effect": 1, "effect_speed": 0, "color": [0, 255]}
    device.set_lighting("rgblight", "color", [10, 20])
    assert device.lighting("rgblight")["color"] == [10, 20]
    with pytest.raises(via.ViaError, match="hue, saturation"):
        device.set_lighting("rgblight", "color", 5)
    with pytest.raises(via.ViaError, match="does not support"):
        device.lighting("backlight")


def test_macro_buffer(pair):
    _, device = pair
    device.set_macro_buffer(b"hi\0yo\0")
    buffer = device.macro_buffer()
    assert buffer.startswith(b"hi\0yo\0") and buffer[-1] == 0 and len(buffer) == simulator.MACRO_BYTES
    with pytest.raises(via.ViaError, match="room for"):
        device.set_macro_buffer(b"x" * 200)


def test_old_firmware_is_refused():
    old = simulator.SimulatedKeyboard(4, 12, [[4] * 48], protocol=9)
    device = via.Via(old.connect(), 4, 12)
    with pytest.raises(via.ViaError, match="protocol 9"):
        device.keymap()
    with pytest.raises(via.ViaError, match="protocol 9"):
        device.set(0, 0, 4)


def test_replies_meant_for_others_are_skipped(pair):
    _, device = pair
    connection = device.connection
    connection.replies.append(bytes([0xC0, 1, 2]).ljust(32, b"\0"))  # another program's reply
    assert device.layer_count() == 3


def test_no_reply(pair):
    keyboard, device = pair
    keyboard.handle = lambda report: None
    with pytest.raises(via.ViaError, match="no reply"):
        device.call(0x11, timeout=0.01)


def test_bootloader_jump(pair):
    keyboard, device = pair
    device.bootloader()
    assert keyboard.in_bootloader
