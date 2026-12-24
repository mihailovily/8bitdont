import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.flasher import (
    BOOT_PIDS,
    DAT_TO_BOOT_PID,
    MAGIC,
    OP_CRC,
    OP_ERASE,
    OP_FINISH,
    OP_INIT,
    OP_WRITE,
    SECTOR_SIZE,
    STATUS_BUSY,
    STATUS_OK,
    TracingTransport,
    BootloaderClient,
    DatSection,
    HidTransport,
    boot_selector_for,
    build_enter_boot_packet,
    build_packet,
    crc16_modbus,
    enumerate_devices,
    parse_dat,
    parse_hid_report_caps,
    open_transport,
    select_device,
    verify_dat_section,
    wait_for_bootloader,
)

class MockBootloaderTransport(HidTransport):
    def __init__(self, initial_flash: dict[int, bytes] | None = None, busy_polls: int = 2):
        super().__init__(in_rid=0x02, out_rid=0x81, in_len=64, out_len=64)
        self.flash = bytearray(b"\xFF" * 0x70000)
        if initial_flash:
            for addr, data in initial_flash.items():
                self.flash[addr : addr + len(data)] = data
        self.busy_polls = busy_polls
        self.rx_queue: list[bytes] = []
        self.erased_addrs: list[int] = []
        self.finished = False

    def _reply(self, opcode: int, status: int = STATUS_OK, addr: int = 0, crc: int = 0, payload: bytes = b""):
        buf = bytearray(self.in_len)
        buf[0] = self.in_rid
        buf[1] = MAGIC
        struct.pack_into("<HH", buf, 2, status, opcode)
        struct.pack_into("<I", buf, 14, addr & 0x3FFFFFFF)
        if payload:
            buf[18 : 18 + len(payload)] = payload
        else:
            struct.pack_into("<H", buf, 18, crc & 0xFFFF)
        self.rx_queue.append(bytes(buf))

    def write(self, data: bytes) -> None:
        assert len(data) == self.out_len
        assert data[0] == self.out_rid and data[1] == MAGIC
        opcode, flags, chunk_len, pkt_crc, param_len, addr = struct.unpack_from("<HHHHII", data, 2)
        assert flags == 0

        if opcode == OP_INIT:
            assert chunk_len == 46 and param_len == 48 and pkt_crc == 0 and addr == 0
            self._reply(OP_INIT, STATUS_OK, payload=b"CH585_BOOT_MOCK".ljust(46, b"\x00"))
        elif opcode == OP_CRC:
            assert chunk_len == 12
            payload = data[18 : 18 + 12]
            assert pkt_crc == crc16_modbus(payload)
            q_addr, q_len, q_zero = struct.unpack("<3I", payload)
            assert q_addr == addr and q_len == param_len and q_zero == 0
            sector = bytes(self.flash[q_addr : q_addr + q_len])
            self._reply(OP_CRC, STATUS_OK, q_addr, crc16_modbus(sector))
        elif opcode == OP_ERASE:
            assert chunk_len == SECTOR_SIZE and param_len == SECTOR_SIZE and pkt_crc == 0
            self.flash[addr : addr + SECTOR_SIZE] = b"\xFF" * SECTOR_SIZE
            self.erased_addrs.append(addr)
            for _ in range(self.busy_polls):
                self._reply(OP_ERASE, STATUS_BUSY, addr)
            self._reply(OP_ERASE, STATUS_OK, addr)
        elif opcode == OP_WRITE:
            assert 1 <= chunk_len <= 46
            payload = data[18 : 18 + chunk_len]
            assert pkt_crc == crc16_modbus(payload)
            self.flash[addr : addr + chunk_len] = payload
            self._reply(OP_WRITE, STATUS_OK, addr)
        elif opcode == OP_FINISH:
            assert addr == 0 and param_len == 0 and pkt_crc == 0
            self.finished = True
            self._reply(OP_FINISH, STATUS_OK)
        else:
            raise AssertionError(f"Unexpected opcode 0x{opcode:04x}")

    def read(self, timeout_ms: int = 100) -> bytes:
        return self.rx_queue.pop(0) if self.rx_queue else b""


def run_tests():
    boot_pkt = build_enter_boot_packet()
    assert len(boot_pkt) == 64 and boot_pkt[:4] == b"\x81\x00\x50\x00" and boot_pkt[3:] == b"\x00" * 61
    try:
        build_packet(0x81, OP_INIT, report_len=16)
        raise AssertionError("Expected oversized HID packet rejection")
    except ValueError:
        pass
    assert crc16_modbus(b"123456789") == 0x4B37
    assert BOOT_PIDS == (0x2065, 0x2068)
    assert DAT_TO_BOOT_PID == {0x2066: 0x2065, 0x2069: 0x2068}

    if1_desc = bytes.fromhex(
        "06 a0 ff 09 01 a1 01 85 02 09 02 a1 00 09 03 15 00 25 ff 75 08 95 3f 81 02 85 81 09 05 91 02 c0 c0"
    )
    assert parse_hid_report_caps(if1_desc) == (0x02, 0x81, 64, 64)
    rid0_desc = bytes.fromhex("06 a0 ff 09 01 a1 01 75 08 95 40 81 02 91 02 c0")
    assert parse_hid_report_caps(rid0_desc) == (0, 0, 64, 65)
    push_pop_desc = bytes.fromhex(
        "06 a0 ff 85 02 75 08 95 3f a4 05 01 85 01 95 08 81 02 91 02 b4 81 02 85 81 91 02"
    )
    assert parse_hid_report_caps(push_pop_desc) == (0x02, 0x81, 64, 64)
    long_item_desc = bytes.fromhex(
        "06 a0 ff 09 01 a1 01 fe 02 01 aa bb 85 02 75 08 95 3f 81 02 85 81 91 02 c0"
    )
    assert parse_hid_report_caps(long_item_desc) == (0x02, 0x81, 64, 64)
    prio_desc = bytes.fromhex(
        "05 01 85 01 75 08 95 08 81 02 91 02 06 a0 ff 85 02 75 08 95 3f 81 02 85 81 91 02"
    )
    assert parse_hid_report_caps(prio_desc) == (0x02, 0x81, 64, 64)

    import os
    import tempfile

    with tempfile.TemporaryDirectory(prefix="8bitdont_fl_ci_") as ci_td:
        if os.environ.get("EIGHTBITDONT_CI") == "1":
            from tests.helpers import make_synthetic_dat

            stock_dat = make_synthetic_dat(Path(ci_td) / "Ultimate_3C_Plus_r79_V1.02.dat", pid=0x2066, sectors=4)
        else:
            from tests.test_patch_sim import find_stock_dat

            stock_dat = find_stock_dat()
        patched_dat = stock_dat.with_name(f"{stock_dat.stem}_XboxElite2.dat")
        stock_secs = parse_dat(stock_dat)
        assert len(stock_secs) == 1 and stock_secs[0].base_addr == 0x6000 and stock_secs[0].addr_flag == 0
        exp_sectors = (stock_secs[0].payload_len + SECTOR_SIZE - 1) // SECTOR_SIZE
        chk = verify_dat_section(stock_secs[0])
        assert chk["size"] == stock_secs[0].payload_len
        bad_pl = bytearray(stock_secs[0].payload)
        bad_pl[100] ^= 0xFF
        try:
            verify_dat_section(DatSection(102, 0x6000, len(bad_pl), 0x2066, 0, 79, 0, bytes(bad_pl)))
            raise AssertionError("Expected corrupt .dat checksum rejection")
        except ValueError:
            pass

        tr_full = MockBootloaderTransport()
        client_full = BootloaderClient(tr_full, sleep_fn=lambda _: None)
        assert client_full.query_info(15) == b"CH585_BOOT_MOCK"
        st1 = client_full.flash_sections(stock_secs)
        assert tr_full.finished and st1["skipped_sectors"] == 0 and st1["written_sectors"] == exp_sectors
        assert bytes(tr_full.flash[0x6000 : 0x6000 + stock_secs[0].payload_len]) == stock_secs[0].payload
        print(f"[PASS] Full flash simulation ({st1['written_sectors']} sectors, {st1['total_bytes']} B)")

        if patched_dat.is_file():
            patched_secs = parse_dat(patched_dat)
            inc_label = "patched .dat"
        else:
            mod = bytearray(stock_secs[0].payload)
            mod[0x100] ^= 0xFF
            patched_secs = [
                DatSection(
                    stock_secs[0].version,
                    stock_secs[0].base_addr,
                    stock_secs[0].payload_len,
                    stock_secs[0].pid,
                    stock_secs[0].beta,
                    stock_secs[0].rev,
                    stock_secs[0].reserved,
                    bytes(mod),
                )
            ]
            inc_label = "1-sector diff"
        tr_inc = MockBootloaderTransport({0x6000: stock_secs[0].payload})
        client_inc = BootloaderClient(tr_inc, sleep_fn=lambda _: None)
        st2 = client_inc.flash_sections(patched_secs)
        if patched_dat.is_file():
            assert tr_inc.finished and st2["written_sectors"] < 10 and st2["skipped_sectors"] > 40
        else:
            assert tr_inc.finished and st2["written_sectors"] == 1 and st2["skipped_sectors"] == exp_sectors - 1
        assert bytes(tr_inc.flash[0x6000 : 0x6000 + patched_secs[0].payload_len]) == patched_secs[0].payload
        print(
            f"[PASS] Incremental patch flash ({inc_label}: rewrote {st2['written_sectors']}/{exp_sectors} sectors, "
            f"skipped {st2['skipped_sectors']})"
        )
        stock_raw = stock_dat.read_bytes()
    class CorruptWriteTransport(MockBootloaderTransport):
        def write(self, data: bytes) -> None:
            super().write(data)
            opcode = struct.unpack_from("<H", data, 2)[0]
            if opcode == OP_WRITE:
                addr = struct.unpack_from("<I", data, 14)[0]
                self.flash[addr] ^= 0xFF

    tr_bad = CorruptWriteTransport()
    client_bad = BootloaderClient(tr_bad, sleep_fn=lambda _: None)
    try:
        client_bad.flash_sections(stock_secs)
        raise AssertionError("Expected post-write CRC failure")
    except OSError:
        assert not tr_bad.finished
    print("[PASS] Post-write CRC failure aborts before OP_FINISH")

    unsafe = DatSection(102, 0, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE))
    tr_unsafe = MockBootloaderTransport()
    try:
        BootloaderClient(tr_unsafe, sleep_fn=lambda _: None).flash_sections([unsafe])
        raise AssertionError("Expected bootloader-range rejection")
    except ValueError:
        assert not tr_unsafe.finished and not tr_unsafe.erased_addrs

    overlap = DatSection(102, 0x6000, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE))
    try:
        BootloaderClient(MockBootloaderTransport(), sleep_fn=lambda _: None).flash_sections([overlap, overlap])
        raise AssertionError("Expected overlapping-sector rejection")
    except ValueError:
        pass

    class WrongWriteAddressTransport(MockBootloaderTransport):
        def write(self, data: bytes) -> None:
            super().write(data)
            if struct.unpack_from("<H", data, 2)[0] == OP_WRITE:
                raw = bytearray(self.rx_queue[-1])
                struct.pack_into("<I", raw, 14, 0x1234)
                self.rx_queue[-1] = bytes(raw)

    try:
        BootloaderClient(WrongWriteAddressTransport(), sleep_fn=lambda _: None).write_chunk(0x6000, b"X", 1)
        raise AssertionError("Expected wrong-address WRITE ACK rejection")
    except TimeoutError:
        pass

    class ZeroAddressAckTransport(MockBootloaderTransport):
        def _reply(self, opcode: int, status: int = STATUS_OK, addr: int = 0, crc: int = 0, payload: bytes = b""):
            if opcode in (OP_WRITE, OP_ERASE):
                addr = 0
            super()._reply(opcode, status, addr, crc, payload)

    zero_ack = BootloaderClient(ZeroAddressAckTransport(), sleep_fn=lambda _: None)
    zero_ack.erase_sector(0x6000)
    zero_ack.write_chunk(0x6000, b"X", 1)

    class PermanentBusyTransport(MockBootloaderTransport):
        def write(self, data: bytes) -> None:
            if struct.unpack_from("<H", data, 2)[0] == OP_ERASE:
                self.rx_queue.clear()
                self._reply(OP_ERASE, STATUS_BUSY, struct.unpack_from("<I", data, 14)[0])
            else:
                super().write(data)

        def read(self, timeout_ms: int = 100) -> bytes:
            if not self.rx_queue:
                self._reply(OP_ERASE, STATUS_BUSY, 0x6000)
            return super().read(timeout_ms)

    try:
        BootloaderClient(PermanentBusyTransport(), sleep_fn=lambda _: None).erase_sector(0x6000)
        raise AssertionError("Expected permanent BUSY timeout")
    except TimeoutError:
        pass
    print("[PASS] Unsafe ranges, overlapping sectors, address/zero ACK and permanent BUSY checks")

    class EarlyRebootFinishTransport(MockBootloaderTransport):
        def read(self, timeout_ms: int = 100) -> bytes:
            if self.finished:
                raise OSError("Device disconnected on reboot")
            return super().read(timeout_ms)

    tr_reb = EarlyRebootFinishTransport()
    BootloaderClient(tr_reb, sleep_fn=lambda _: None).finish()
    assert tr_reb.finished

    class NoisyBusyRetryTransport(MockBootloaderTransport):
        def __init__(self):
            super().__init__(busy_polls=1)
            self.crc_err_once = True
            self.write_busy_once = True
            self.write_err_once = True

        def write(self, data: bytes) -> None:
            op = struct.unpack_from("<H", data, 2)[0]
            addr = struct.unpack_from("<I", data, 14)[0]
            self._reply(OP_INIT, STATUS_OK)
            if op == OP_CRC and self.crc_err_once:
                self.crc_err_once = False
                self._reply(OP_CRC, 0x0001, addr)
                return
            if op == OP_WRITE and self.write_busy_once:
                self.write_busy_once = False
                self._reply(OP_WRITE, STATUS_BUSY, addr)
                super().write(data)
                return
            if op == OP_WRITE and self.write_err_once:
                self.write_err_once = False
                self._reply(OP_WRITE, 0x0002, addr)
                return
            super().write(data)

    tr_noisy = NoisyBusyRetryTransport()
    c_noisy = BootloaderClient(tr_noisy, sleep_fn=lambda _: None)
    tiny = [DatSection(102, 0x6000, 128, 0x2066, 0, 79, 0, bytes(range(128)))]
    st_n = c_noisy.flash_sections(tiny)
    assert tr_noisy.finished and st_n["written_sectors"] == 1
    assert bytes(tr_noisy.flash[0x6000 : 0x6080]) == bytes(range(128))

    class DisconnectMidWriteTransport(MockBootloaderTransport):
        def __init__(self):
            super().__init__()
            self.writes = 0

        def write(self, data: bytes) -> None:
            if struct.unpack_from("<H", data, 2)[0] == OP_WRITE:
                self.writes += 1
                if self.writes == 2:
                    raise OSError("USB disconnected")
            super().write(data)

    tr_disc = DisconnectMidWriteTransport()
    try:
        BootloaderClient(tr_disc, sleep_fn=lambda _: None).flash_sections(tiny)
        raise AssertionError("Expected mid-write OSError")
    except OSError:
        assert not tr_disc.finished
    print("[PASS] Early-reboot finish, noisy/BUSY/retry ACKs, and mid-write disconnect")

    dev_a = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/a", "serial_number": "SER-AAA"}
    dev_b = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/b", "serial_number": "SER-BBB"}
    assert select_device([dev_a]) is dev_a
    assert select_device([dev_a, dev_b], "SER-BBB") is dev_b
    assert select_device([dev_a, dev_b], "dev/a") is dev_a
    for bad_args in (([], None), ([dev_a, dev_b], None), ([dev_a, dev_b], "   "), ([dev_a, dev_b], "SER-"), ([dev_a, dev_b], "NOPE")):
        try:
            select_device(*bad_args)
            raise AssertionError(f"Expected select_device error for {bad_args}")
        except RuntimeError:
            pass

    assert boot_selector_for(dev_a) == "SER-AAA"
    assert boot_selector_for({"path": b"dev/x", "serial_number": ""}) is None
    sleeps = []
    class DelayedWriteTransport(MockBootloaderTransport):
        def __init__(self):
            super().__init__()
            self.delay_once = True
        def read(self, timeout_ms: int = 100) -> bytes:
            if self.delay_once:
                self.delay_once = False
                return b""
            return super().read(timeout_ms)
    BootloaderClient(DelayedWriteTransport(), sleep_fn=sleeps.append).write_chunk(0x6000, b"X", 1)
    assert sleeps == [0.005]

    flaky_attempts = 0
    class FlakyTransport(MockBootloaderTransport):
        def __init__(self, dev_info, in_rid=None, out_rid=None):
            nonlocal flaky_attempts
            flaky_attempts += 1
            if flaky_attempts < 3:
                raise OSError("Device still enumerating")
            super().__init__()

    traced_pkts = []
    tr_retry = open_transport(
        dev_a,
        retries=5,
        retry_delay=0.0,
        trace=lambda d, p: traced_pkts.append((d, len(p))),
        transport_cls=FlakyTransport,
        sleep_fn=lambda _: None,
    )
    assert flaky_attempts == 3 and isinstance(tr_retry, TracingTransport)
    BootloaderClient(tr_retry, sleep_fn=lambda _: None).flash_sections(tiny, verify=False)
    assert any(d == "TX" for d, _ in traced_pkts) and any(d == "RX" for d, _ in traced_pkts)
    print("[PASS] Device selection, open_transport retries, TracingTransport, verify=False")

    import tempfile, types
    with tempfile.TemporaryDirectory() as td:
        bad_dat = Path(td) / "trailing.dat"
        valid_sec = struct.pack("<7I", 102, 0x6000, 16, 0x2066, 0, 79, 0) + b"\x00" * 16
        bad_dat.write_bytes(valid_sec + b"\x01\x02\x03")
        try:
            parse_dat(bad_dat)
            raise AssertionError("Expected trailing truncated header rejection")
        except ValueError as exc:
            assert "Trailing truncated header" in str(exc)

        for pad in (b"\x00" * 32, b"\xFF" * 32):
            pad_dat = Path(td) / "padded.dat"
            pad_dat.write_bytes(valid_sec + pad)
            assert len(parse_dat(pad_dat)) == 1

        for bad_tail in (
            struct.pack("<7I", 102, 0x6000, 0, 0x2066, 0, 79, 0),
            struct.pack("<7I", 102, 0x6000, 0xFFFFFFFF, 0x2066, 0, 79, 0),
            b"\x00" * 28 + b"\x01",
            b"\xFF" * 28 + b"\xFE",
        ):
            bad_pad = Path(td) / "bad_pad.dat"
            bad_pad.write_bytes(valid_sec + bad_tail)
            try:
                parse_dat(bad_pad)
                raise AssertionError("Expected non-padding rejection after zero/empty header")
            except ValueError as exc:
                assert "Unexpected non-padding data" in str(exc)

    fake_hid = types.ModuleType("hid")
    fake_devs = [
        {"vendor_id": 0x2DC8, "product_id": 0x2066, "usage_page": 0, "interface_number": 0, "path": b"gp/if0"},
        {"vendor_id": 0x2DC8, "product_id": 0x2066, "usage_page": 0, "interface_number": -1, "path": b"gp/ifm1"},
        {"vendor_id": 0x2DC8, "product_id": 0x2066, "usage_page": 0, "interface_number": None, "path": b"gp/ifnone"},
        {"vendor_id": 0x2DC8, "product_id": 0x2066, "usage_page": 0, "interface_number": 1, "path": b"gp/if1"},
        {"vendor_id": 0x2DC8, "product_id": 0x2069, "usage_page": 0, "interface_number": 0, "path": b"ad/if0"},
        {"vendor_id": 0x2DC8, "product_id": 0x2069, "usage_page": 0, "interface_number": 1, "path": b"ad/if1"},
        {"vendor_id": 0x2DC8, "product_id": 0x207D, "usage_page": 0, "interface_number": 0, "path": b"idle/if0"},
        {"vendor_id": 0x2DC8, "product_id": 0x2066, "usage_page": 0xFFA0, "interface_number": 1, "path": b"gp/ffa0"},
        {"vendor_id": 0x045E, "product_id": 0x0B22, "usage_page": 0, "interface_number": 0, "path": b"xb/if0"},
        {"vendor_id": 0x045E, "product_id": 0x0B22, "usage_page": 0, "interface_number": 1, "path": b"xb/if1"},
        {"vendor_id": 0x045E, "product_id": 0x0B22, "usage_page": 0xFFA0, "interface_number": 1, "path": b"xb/ffa0"},
        {"vendor_id": 0x045E, "product_id": 0x0B22, "usage_page": 0xFFA0, "interface_number": 1, "bus_type": 2, "path": b"xb/bt"},
    ]
    fake_hid.enumerate = lambda vid: [d for d in fake_devs if d["vendor_id"] == vid]
    old_hid = sys.modules.get("hid")
    sys.modules["hid"] = fake_hid
    try:
        found = enumerate_devices()
        paths = [d["path"] for d in found]
        assert paths == [b"gp/ffa0", b"xb/ffa0", b"gp/if1", b"ad/if1", b"idle/if0", b"xb/if1"], (
            f"Unexpected enumerate_devices: {paths}"
        )
    finally:
        if old_hid is None:
            sys.modules.pop("hid", None)
        else:
            sys.modules["hid"] = old_hid
    print("[PASS] parse_dat trailing header check & Linux usage_page=0 interface filtering")

    import core.flasher as flasher_mod
    old_enum = flasher_mod.enumerate_devices
    old_sleep = flasher_mod.time.sleep
    flasher_mod.time.sleep = lambda _: None
    try:
        boot_empty_new = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/boot-new", "serial_number": ""}
        boot_empty_old = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/boot-old", "serial_number": ""}
        boot_ser_match = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/boot-ser", "serial_number": "66732DE1EAF0"}
        boot_ser_other = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/boot-oth", "serial_number": "OTHER-SERIAL"}

        flasher_mod.enumerate_devices = lambda: [boot_empty_new]
        assert wait_for_bootloader(timeout_s=0.0, selector="66732DE1EAF0", allow_empty_serial=True, existing_paths=set()) is boot_empty_new
        try:
            wait_for_bootloader(timeout_s=0.0, selector="66732DE1EAF0")
            raise AssertionError("Expected strict selector rejection when allow_empty_serial=False")
        except RuntimeError:
            pass

        polls = [[boot_empty_old], [boot_empty_old, boot_empty_new]]
        flasher_mod.enumerate_devices = lambda: polls.pop(0) if len(polls) > 1 else polls[0]
        assert wait_for_bootloader(
            timeout_s=0.5, selector="66732DE1EAF0", allow_empty_serial=True, existing_paths={"dev/boot-old"}
        ) is boot_empty_new

        flasher_mod.enumerate_devices = lambda: [boot_empty_new, boot_ser_match]
        assert wait_for_bootloader(
            timeout_s=0.0, selector="66732DE1EAF0", allow_empty_serial=True, existing_paths=set()
        ) is boot_ser_match

        flasher_mod.enumerate_devices = lambda: [boot_empty_old, boot_empty_new]
        try:
            wait_for_bootloader(timeout_s=0.0, selector="66732DE1EAF0", allow_empty_serial=True, existing_paths=set())
            raise AssertionError("Expected ambiguity error for two new empty-serial bootloaders")
        except RuntimeError:
            pass

        flasher_mod.enumerate_devices = lambda: [boot_ser_other]
        try:
            wait_for_bootloader(timeout_s=0.0, selector="66732DE1EAF0", allow_empty_serial=True, existing_paths=set())
            raise AssertionError("Expected rejection of unrelated non-empty serial bootloader")
        except RuntimeError:
            pass

        boot_ad = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2068, "path": b"dev/boot-ad", "serial_number": "AD-BOOT"}
        flasher_mod.enumerate_devices = lambda: [boot_ser_match, boot_ad]
        assert wait_for_bootloader(timeout_s=0.0, boot_pids=(0x2065,)) is boot_ser_match
        assert wait_for_bootloader(timeout_s=0.0, boot_pids=(0x2068,)) is boot_ad
        flasher_mod.enumerate_devices = lambda: [boot_ser_match]
        assert wait_for_bootloader(timeout_s=0.0, boot_pids=(0x2068,)) is None

        # C1 in wait_for_bootloader: SER1 must NOT match SER10 or path substring
        boot_ser10 = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"dev/SER1_path", "serial_number": "SER10"}
        flasher_mod.enumerate_devices = lambda: [boot_ser10]
        try:
            wait_for_bootloader(timeout_s=0.0, selector="SER1", allow_empty_serial=True, existing_paths=set())
            raise AssertionError("Expected rejection of SER10 when bound to SER1")
        except RuntimeError:
            pass
    finally:
        flasher_mod.enumerate_devices = old_enum
        flasher_mod.time.sleep = old_sleep
    print("[PASS] wait_for_bootloader empty-serial fallback, pre-existing skip, and ambiguity guards")

    from core.flasher import (
        REBOOT_CONFIRMED,
        REBOOT_DISCONNECTED,
        build_flash_plan,
    )
    from r79_tool import decrypt_payload, encrypt_dat, fix_checksums, load_seed_table

    # H1: out_len 32 and 63 must fail before any ERASE
    for bad_out_len in (32, 63):
        tr_short = MockBootloaderTransport()
        tr_short.out_len = bad_out_len
        try:
            BootloaderClient(tr_short, sleep_fn=lambda _: None).flash_sections(tiny)
            raise AssertionError(f"Expected ValueError for out_len={bad_out_len}")
        except ValueError:
            assert tr_short.erased_addrs == [] and not tr_short.finished

    # H3 + L3: decrypted 0x6004/0x6006/0x6008 VID/PID mismatch, non-0x6000 base, mixed PIDs
    seed = load_seed_table()
    dec_gp = bytearray(decrypt_payload(stock_raw[28:], seed))
    for off, xor_val in ((4, 0x0001), (6, 0x0001), (8, 0x0001)):
        tampered = bytearray(dec_gp)
        v = struct.unpack_from("<H", tampered, off)[0] ^ xor_val
        struct.pack_into("<H", tampered, off, v)
        tampered_fixed = fix_checksums(bytes(tampered))
        reenc = encrypt_dat(stock_raw[:28], tampered_fixed, seed)
        try:
            build_flash_plan(reenc, seed=seed)
            raise AssertionError(f"Expected H3 app header rejection for offset {off}")
        except ValueError:
            pass

    non_app_hdr = bytearray(stock_raw[:28])
    struct.pack_into("<I", non_app_hdr, 4, 0x7000)
    try:
        build_flash_plan(bytes(non_app_hdr) + stock_raw[28:], seed=seed)
        raise AssertionError("Expected non-0x6000 section rejection")
    except ValueError:
        pass

    plan_ok = build_flash_plan(stock_raw, seed=seed)
    assert plan_ok.target_pid == 0x2066 and plan_ok.expected_boot_pids == (0x2065,)

    # M5: finish() distinguishes CONFIRMED, DISCONNECTED_UNCONFIRMED, explicit rejection, and timeout
    assert BootloaderClient(MockBootloaderTransport(), sleep_fn=lambda _: None).finish() == REBOOT_CONFIRMED
    assert BootloaderClient(EarlyRebootFinishTransport(), sleep_fn=lambda _: None).finish() == REBOOT_DISCONNECTED

    class RejectFinishTransport(MockBootloaderTransport):
        def write(self, data: bytes) -> None:
            if struct.unpack_from("<H", data, 2)[0] == OP_FINISH:
                self._reply(OP_FINISH, 0x0005)
            else:
                super().write(data)

    try:
        BootloaderClient(RejectFinishTransport(), sleep_fn=lambda _: None).finish()
        raise AssertionError("Expected OSError on OP_FINISH rejection")
    except OSError:
        pass

    # H4: exception inside on_progress callback must NOT abort flashing between ERASE and OP_FINISH
    tr_cb = MockBootloaderTransport(busy_polls=0)
    def bad_progress(done, total, stage):
        if stage.startswith("write"):
            raise RuntimeError("UI widget exploded")
    st_cb = BootloaderClient(tr_cb, sleep_fn=lambda _: None).flash_sections(tiny, on_progress=bad_progress)
    assert tr_cb.finished and st_cb["written_sectors"] == 1

    # HidApiTransport.drain() must enable non-blocking mode, read without timeout_ms, and always restore blocking mode
    from core.flasher import HidApiTransport

    class FakeHidDev:
        def __init__(self, frames, fail_on_read=False):
            self.frames = list(frames)
            self.fail_on_read = fail_on_read
            self.calls = []

        def set_nonblocking(self, flag):
            self.calls.append(("nb", flag))

        def read(self, length, *args):
            assert not args, f"drain() must not pass timeout_ms to hid.device.read: {args}"
            self.calls.append(("read", length))
            if self.fail_on_read:
                raise OSError("read error")
            return self.frames.pop(0) if self.frames else []

    tr_drain = HidApiTransport.__new__(HidApiTransport)
    tr_drain.in_len = 64
    tr_drain._dev = FakeHidDev([[1] * 64, [2] * 64, []])
    tr_drain.drain()
    assert tr_drain._dev.calls == [("nb", 1), ("read", 64), ("read", 64), ("read", 64), ("nb", 0)]

    tr_drain_err = HidApiTransport.__new__(HidApiTransport)
    tr_drain_err.in_len = 64
    tr_drain_err._dev = FakeHidDev([], fail_on_read=True)
    try:
        tr_drain_err.drain()
        raise AssertionError("Expected OSError from drain() read failure")
    except OSError:
        assert tr_drain_err._dev.calls == [("nb", 1), ("read", 64), ("nb", 0)]

    print("[PASS] H1/H3/M5/C1 flasher guards (out_len, app VID:PID, finish status, exact serial, drain)")

    print("\nALL FLASHER TESTS PASSED")


if __name__ == "__main__":
    run_tests()
