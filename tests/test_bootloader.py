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
