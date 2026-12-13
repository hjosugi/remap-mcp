import pytest

from remap_mcp import bootloader, simulator


def test_write_verifies_and_leaves_the_bootloader_alone():
    image = bytes(range(256)) * 20 + b"tail"
    fake = simulator.SimulatedCaterina(flash=b"old firmware")
    fake.flash[0x7000:] = b"B" * 0x1000  # the bootloader's own code
    caterina = bootloader.Caterina(fake)
    caterina.identify()
    messages = []
    caterina.write_flash(image, messages.append)
    caterina.leave()
    assert bytes(fake.flash[: len(image)]) == image
    assert set(fake.flash[len(image) : 0x7000]) == {0xFF}
    assert fake.flash[0x7000:] == b"B" * 0x1000
    assert fake.left and messages[-1].startswith("verified")


def test_read_flash_and_eeprom():
    fake = simulator.SimulatedCaterina(flash=b"abc" * 100, eeprom=bytes(range(256)) * 4)
    caterina = bootloader.Caterina(fake)
    assert caterina.read(b"E", bootloader.EEPROM_SIZE) == bytes(range(256)) * 4
    assert caterina.read(b"F", bootloader.FLASH_SIZE)[:300] == b"abc" * 100


def test_a_bad_write_is_noticed():
    fake = simulator.SimulatedCaterina()
    fake.corrupt = 5000
    with pytest.raises(bootloader.BootloaderError, match="first difference at 0x1388"):
        bootloader.Caterina(fake).write_flash(b"\x55" * 9000)


def test_only_caterina():
    with pytest.raises(bootloader.BootloaderError, match="not a Caterina bootloader"):
        bootloader.Caterina(simulator.SimulatedCaterina(name=b"DFUBOOT")).identify()


def test_too_large():
    fake = simulator.SimulatedCaterina(flash=b"keep")
    with pytest.raises(bootloader.BootloaderError, match="at most 28672"):
        bootloader.Caterina(fake).write_flash(b"x" * (bootloader.APP_SIZE + 1))
    assert bytes(fake.flash[:4]) == b"keep"  # nothing was erased


def test_silence_is_explained():
    fake = simulator.SimulatedCaterina()
    fake.write = lambda data: None  # the bootloader has left
    with pytest.raises(bootloader.BootloaderError, match="stopped answering"):
        bootloader.Caterina(fake).identify()


def test_a_bootloader_that_is_already_waiting_is_found(monkeypatch):
    monkeypatch.setattr(bootloader, "serial_ports", lambda: {"/dev/ttyACM0": (0x1B4F, 0x9205)})
    assert bootloader.find_port({"/dev/ttyACM0"}, 0) == "/dev/ttyACM0"


def test_an_unrelated_port_that_was_already_there_is_left_alone(monkeypatch):
    monkeypatch.setattr(bootloader, "serial_ports", lambda: {"/dev/ttyUSB0": (0x0403, 0x6001)})
    assert bootloader.find_port({"/dev/ttyUSB0"}, 0.05) is None


def test_a_new_port_counts_and_a_known_one_wins(monkeypatch):
    scans = iter([{}, {}, {"/dev/ttyACM3": (0x1234, 0x5678)}])
    monkeypatch.setattr(bootloader, "serial_ports", lambda: next(scans))
    assert bootloader.find_port(set(), 5) == "/dev/ttyACM3"
    both = {"/dev/ttyACM1": (0x1234, 0x5678), "/dev/ttyACM9": (0x2341, 0x0036)}
    monkeypatch.setattr(bootloader, "serial_ports", lambda: both)
    assert bootloader.find_port(set(), 0) == "/dev/ttyACM9"


def test_a_lost_port_is_explained():
    fake = simulator.SimulatedCaterina()

    def unplugged(data):
        raise OSError(5, "Input/output error")

    fake.write = unplugged
    with pytest.raises(bootloader.BootloaderError, match="lost the connection"):
        bootloader.Caterina(fake).identify()


def test_stale_input_is_dropped_before_the_handshake():
    fake = simulator.SimulatedCaterina()
    fake.out += b"??"  # answers to a modem prober's questions
    fake.reset_input_buffer = fake.out.clear
    bootloader.Caterina(fake).identify()


def test_flash_and_eeprom_addresses():
    """The address command counts words for the flash and bytes for the EEPROM."""
    flash = bytes(range(256)) * 4
    fake = simulator.SimulatedCaterina(flash=flash, eeprom=bytes(reversed(range(256))) * 4)
    caterina = bootloader.Caterina(fake)
    assert caterina.read(b"F", 1024) == flash
    assert fake.address == 512  # words
    assert caterina.read(b"E", 300) == (bytes(reversed(range(256))) * 2)[:300]
    assert fake.address == 300  # bytes
