import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config_proto import (
    AD_FLAG_GIP_RATE_MASK,
    AD_FLAG_GIP_RATE_SHIFT,
    AD_FLAG_VALID_MASK,
    ConfigV1,
    FLAG_INV_LY,
    FLAG_SAME_BDADDR,
    FLAG_SHARE_STAR,
    GIP_RATE_HZ,
    HZ_TO_GIP_RATE,
    LED_OFF,
    PADDLE_BUTTON_BITS,
    PROFILE_0B13,
    PROFILE_0B22,
    ROUTE_24G_TUNNEL,
    RUMBLE_MIRROR_TRIG,
    RUMBLE_TRIG_ON_PRESS,
    RUMBLE_TRIG_PROPORTIONAL,
    VendorHidClient,
    validate_adapter_flags,
)
from core.flasher import (
    REBOOT_CONFIRMED,
    REBOOT_DISCONNECTED,
    HidTransport,
    crc16_modbus,
)


def run_unit_tests():
    cfg_default = ConfigV1()
    bad_reserved = bytearray(cfg_default.to_bytes())
    bad_reserved[32:34] = (1).to_bytes(2, "little")
    bad_reserved[34:36] = crc16_modbus(bad_reserved[:34]).to_bytes(2, "little")
    try:
        ConfigV1.from_bytes(bytes(bad_reserved))
        raise AssertionError("Expected nonzero ConfigV1 reserved rejection")
    except ValueError as exc:
        assert "reserved=1" in str(exc)

    class EmptyTransport(HidTransport):
        def __init__(self):
            super().__init__()
            self.reads = 0

        def write(self, data: bytes) -> None:
            pass

        def read(self, timeout_ms: int = 100) -> bytes:
            self.reads += 1
            return b""

    empty = EmptyTransport()
    assert VendorHidClient(empty).ping() is False
    assert empty.reads == 1

    custom = ConfigV1(
        ble_profile=PROFILE_0B13,
        flags=FLAG_INV_LY | FLAG_SHARE_STAR | FLAG_SAME_BDADDR,
        rumble_mode=RUMBLE_MIRROR_TRIG,
        led_mode=LED_OFF,
        rumble_gain=(80, 90, 60, 70),
        deadzone=(8, 12, 5, 10),
        paddles=(PADDLE_BUTTON_BITS["A"], PADDLE_BUTTON_BITS["B"], 0, 0),
    )

    with tempfile.TemporaryDirectory() as td:
        jp = Path(td) / "cfg.json"
        custom.save_json(jp)
        assert ConfigV1.load_json(jp) == custom

    class StaticTransport(HidTransport):
        def __init__(self, response: bytes):
            super().__init__()
            self.response = response

        def write(self, data: bytes) -> None:
            pass

        def read(self, timeout_ms: int = 100) -> bytes:
            return self.response

    short_header = bytes([0x02, 0x00, 0xAE]) + (0x1234).to_bytes(4, "little")
    short_payload = short_header + b"\x00"
    for short_read in (short_header, short_payload):
        try:
            VendorHidClient(StaticTransport(short_read)).read_memory(0x1234, 1)
            raise AssertionError("Expected short 0xAE response rejection")
        except OSError:
            pass
    try:
        VendorHidClient(EmptyTransport()).read_memory(0, 1, kind=99)
        raise AssertionError("Expected invalid memory kind rejection")
    except ValueError:
        pass

    class QueuedTransport(HidTransport):
        def __init__(self, frames: list[bytes]):
            super().__init__()
            self.frames = list(frames)

        def write(self, data: bytes) -> None:
            pass

        def read(self, timeout_ms: int = 100) -> bytes:
            return self.frames.pop(0) if self.frames else b""

    bd = bytes([0x10, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    noisy_tr = QueuedTransport([
        bytes([0x02, 0x00, 0x77]).ljust(64, b"\x00"),
        (bytes([0x02, 0x00, 0x20]) + bd).ljust(64, b"\x00"),
    ])
    assert VendorHidClient(noisy_tr).read_bd_addr() == bd

    for bad_info in (bytes([0x02, 0x00, 0xA0, 0x00, 0x00]), (bytes([0x02, 0x00, 0xA0]) + b"XX1234").ljust(64, b"\x00")):
        try:
            VendorHidClient(StaticTransport(bad_info)).get_info()
            raise AssertionError("Expected invalid 0xA0 info rejection")
        except (OSError, ValueError):
            pass

    # Per-chunk 0xAE retries (timeout -> wrong echo_addr -> valid), fatal status=1 fails immediately
    class FlakyReadMemTransport(HidTransport):
        def __init__(self, steps: list[bytes]):
            super().__init__()
            self.steps = list(steps)
            self.writes = 0

        def write(self, data: bytes) -> None:
            self.writes += 1

        def read(self, timeout_ms: int = 100) -> bytes:
            return self.steps.pop(0) if self.steps else b""

    want_data = bytes(range(16))
    wrong_addr_rsp = (bytes([0x02, 0x00, 0xAE]) + (0x1004).to_bytes(4, "little") + b"\x00" + want_data).ljust(64, b"\x00")
    ok_mem_rsp = (bytes([0x02, 0x00, 0xAE]) + (0x1000).to_bytes(4, "little") + b"\x00" + want_data).ljust(64, b"\x00")
    flaky_tr = FlakyReadMemTransport([b"", wrong_addr_rsp, ok_mem_rsp])
    assert VendorHidClient(flaky_tr).read_memory(0x1000, 16) == want_data
    assert flaky_tr.writes == 3

    fatal_rsp = (bytes([0x02, 0x00, 0xAE]) + (0x1000).to_bytes(4, "little") + b"\x01").ljust(64, b"\x00")
    fatal_tr = FlakyReadMemTransport([fatal_rsp, ok_mem_rsp])
    try:
        VendorHidClient(fatal_tr).read_memory(0x1000, 16)
        raise AssertionError("Expected immediate OSError on 0xAE status=1")
    except OSError:
        assert fatal_tr.writes == 1

    # reboot() ACK 0x00 (with route bit7), disconnect unconfirmed, rejection 0x01, and timeout
    class DisconnectOnReadTransport(HidTransport):
        def write(self, data: bytes) -> None:
            pass

        def read(self, timeout_ms: int = 100) -> bytes:
            raise OSError("USB device vanished")

    assert VendorHidClient(StaticTransport(bytes([0x02, 0x80, 0xA4, 0x00]).ljust(64, b"\x00"))).reboot() == REBOOT_CONFIRMED
    assert VendorHidClient(DisconnectOnReadTransport()).reboot() == REBOOT_DISCONNECTED

    # drain() called before write() in both _exchange() and reboot(), and cancel_event stops read_memory()
    class DrainOrderTransport(HidTransport):
        def __init__(self, reply: bytes):
            super().__init__()
            self.reply = reply
            self.events: list[str] = []

        def drain(self) -> None:
            self.events.append("drain")

        def write(self, data: bytes) -> None:
            self.events.append("write")

        def read(self, timeout_ms: int = 100) -> bytes:
            self.events.append("read")
            return self.reply

    drain_ping = DrainOrderTransport(bytes([0x02, 0x00, 0x77]).ljust(64, b"\x00"))
    assert VendorHidClient(drain_ping).ping() is True
    assert drain_ping.events == ["drain", "write", "read"]

    drain_reb = DrainOrderTransport(bytes([0x02, 0x00, 0xA4, 0x00]).ljust(64, b"\x00"))
    assert VendorHidClient(drain_reb).reboot() == REBOOT_CONFIRMED
    assert drain_reb.events == ["drain", "write", "read"]

    cancel_ev = threading.Event()
    cancel_ev.set()
    cancel_tr = DrainOrderTransport(ok_mem_rsp)
    try:
        VendorHidClient(cancel_tr).read_memory(0x1000, 16, cancel_event=cancel_ev)
        raise AssertionError("Expected InterruptedError when cancel_event is set")
    except InterruptedError:
        assert cancel_tr.events == []
    try:
        VendorHidClient(StaticTransport(bytes([0x02, 0x00, 0xA4, 0x01]).ljust(64, b"\x00"))).reboot()
        raise AssertionError("Expected OSError when device rejects reboot (status=1)")
    except OSError:
        pass
    try:
        VendorHidClient(StaticTransport(b"")).reboot()
        raise AssertionError("Expected TimeoutError when reboot is not acknowledged")
    except TimeoutError:
        pass

    for rm in (RUMBLE_TRIG_ON_PRESS, RUMBLE_TRIG_PROPORTIONAL):
        cfg_rm = ConfigV1(rumble_mode=rm)
        assert ConfigV1.from_bytes(cfg_rm.to_bytes()) == cfg_rm
        assert ConfigV1.from_dict(cfg_rm.to_dict()) == cfg_rm
    for bad_dict in (
        [],
        {"ble_profile": True},
        {"ble_prof": 1},
        {"flags": 0x10},
        {"flags": 1.5},
        {"rumble_mode": 5},
        {"rumble_gain": "1234"},
        {"deadzone": [0, False, 0, 0]},
    ):
        try:
            ConfigV1.from_dict(bad_dict)
            raise AssertionError(f"Expected ValueError for {bad_dict!r}")
        except ValueError:
            pass
    try:
        ConfigV1(ble_profile=True).validate()
        raise AssertionError("Expected ValueError for bool ble_profile in validate()")
    except ValueError:
        pass
    try:
        VendorHidClient(EmptyTransport(), route=ROUTE_24G_TUNNEL).enter_bootloader()
        raise AssertionError("Expected 2.4G enter_bootloader guard")
    except RuntimeError:
        pass

    assert (AD_FLAG_GIP_RATE_SHIFT, AD_FLAG_GIP_RATE_MASK, AD_FLAG_VALID_MASK) == (2, 0x0C, 0x0D)
    assert GIP_RATE_HZ == {0: 500, 1: 250, 2: 125} and HZ_TO_GIP_RATE == {500: 0, 250: 1, 125: 2}
    for ok_f in (0x00, 0x01, 0x04, 0x05, 0x08, 0x09):
        validate_adapter_flags(ok_f)
    for bad_f in (0x02, 0x0C, 0x0D, 0x10, -1, True):
        try:
            validate_adapter_flags(bad_f)
            raise AssertionError(f"Expected ValueError for adapter flags {bad_f!r}")
        except ValueError:
            pass
    for bad_f in (0x02, 0x0C, 0x0D, 0x10):
        body = (0x4441).to_bytes(2, "little") + bytes([1, 8, 2, bad_f])
        rsp = bytes([0x02, 0x00, 0xA1]) + body + crc16_modbus(body).to_bytes(2, "little")
        try:
            VendorHidClient(StaticTransport(rsp.ljust(64, b"\x00"))).read_adapter_config()
            raise AssertionError(f"Expected read_adapter_config ValueError for flags 0x{bad_f:02X}")
        except ValueError:
            pass

    print("[PASS] ConfigV1 / AdConfigV1 / transport unit tests")


def run_sim_tests():
    from patch_xbox_ble import apply_patches, apply_v2_patch
    from r79_tool import decrypt_dat, load_seed_table
    from tests.test_patch_sim import find_stock_dat
    from tests.test_v2_sim import V2Env

    class SimVendorTransport(HidTransport):
        def __init__(self, env: V2Env):
            super().__init__(in_rid=0x02, out_rid=0x81, in_len=64, out_len=64)
            self.env = env
            self._queue: list[bytes] = []

        def write(self, data: bytes) -> None:
            assert len(data) == 64 and data[0] == self.out_rid and data[1] == 0x00
            cmd = data[2]
            payload = data[3:]
            rsps = self.env.send_usb(cmd, payload, max_steps=1_000_000)
            for rcmd, rdata in rsps:
                pkt = bytes([self.in_rid, 0x00, rcmd]) + rdata
                self._queue.append(pkt.ljust(self.in_len, b"\x00"))

        def read(self, timeout_ms: int = 100) -> bytes:
            return self._queue.pop(0) if self._queue else b""

    stock_dat = find_stock_dat()
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    _, orig_bin = decrypt_dat(str(stock_dat), seed)
    fw, _ = apply_v2_patch(orig_bin)

    env = V2Env(fw)
    env.dataflash[0:32] = bytes(range(32))
    env.dataflash[0x200:0x280] = bytes((i * 7) & 0xFF for i in range(0x80))
    env.boot()

    cli = VendorHidClient(SimVendorTransport(env))

    assert cli.ping() is True
    info = cli.get_info()
    assert (info.version, info.active_profile, info.cfg_size) == (1, PROFILE_0B22, 36)

    cfg0 = cli.read_config()
    assert cfg0 == ConfigV1()

    custom = ConfigV1(
        ble_profile=PROFILE_0B13,
        flags=FLAG_INV_LY | FLAG_SHARE_STAR | FLAG_SAME_BDADDR,
        rumble_mode=RUMBLE_MIRROR_TRIG,
        led_mode=LED_OFF,
        rumble_gain=(80, 90, 60, 70),
        deadzone=(8, 12, 5, 10),
        paddles=(PADDLE_BUTTON_BITS["A"], PADDLE_BUTTON_BITS["B"], 0, 0),
    )

    p0_before = bytes(env.dataflash[0:256])
    cli.write_config(custom)
    assert cli.read_config() == custom

    env.boot()
    assert cli.get_info().active_profile == PROFILE_0B13
    assert cli.read_config() == custom
    assert env.dataflash[0:256] == p0_before
    assert len(env.dataflash) == 0x8000

    # Multi-chunk 0xAE dump (> 55 bytes) across both Flash and DataFlash
    df_dump = cli.dump_dataflash(0x280)
    assert df_dump[:32] == bytes(range(32))
    assert df_dump[0x200:0x280] == bytes((i * 7) & 0xFF for i in range(0x80))

    flash_dump = cli.read_memory(0x0003783C, 120, kind=0)
    assert flash_dump[:19] == b"8BitDo Ultimate 3C+"

    env.df_read_ret = 1
    try:
        cli.dump_dataflash(16)
        raise AssertionError("Expected explicit 0xAE status rejection in a 64-byte HID report")
    except OSError:
        pass
    finally:
        env.df_read_ret = 0

    baseline_cfg = cli.read_config()
    baseline_remaps = tuple(env.sim.r32(0x2000DC1C + 4 * i) for i in range(4))
    assert baseline_cfg == custom and baseline_remaps == custom.paddles

    for operation in ("write", "reset"):
        for failure in ("erase", "write"):
            attr = f"df_{failure}_ret"
            setattr(env, attr, 1)
            try:
                if operation == "write":
                    cli.write_config(ConfigV1())
                else:
                    cli.reset_config()
                raise AssertionError(f"Expected {operation} {failure}-failure rejection")
            except OSError:
                pass
            finally:
                setattr(env, attr, 0)
            assert cli.read_config() == baseline_cfg
            assert tuple(env.sim.r32(0x2000DC1C + 4 * i) for i in range(4)) == baseline_remaps

    cli.reset_config()
    assert cli.read_config() == ConfigV1()
    assert tuple(env.sim.r32(0x2000DC1C + 4 * i) for i in range(4)) == (0, 0, 0, 0)

    env.tmos_tasks.clear()
    cli.reboot()
    assert env.tmos_tasks == [(5, 0x2000, 80)]

    # Stock-size service dumper: only the USB hook/tail changes; stock BLE stays intact.
    fw_dumper, dumper_meta = apply_patches(orig_bin, "dumper")
    assert len(fw_dumper) == len(orig_bin) == 209920
    assert dumper_meta["format"] == 3 and dumper_meta["image_size"] == 209920
    assert fw_dumper[0x33080:0x330C0] == orig_bin[0x33080:0x330C0]
    assert fw_dumper[0x32E90:0x32E98] == orig_bin[0x32E90:0x32E98]
    assert fw_dumper[0x003802:0x003A68] == orig_bin[0x003802:0x003A68]

    env_dumper = V2Env(fw_dumper)
    env_dumper.dataflash[0:32] = bytes(range(32))
    env_dumper.dataflash[0x200:0x280] = bytes((i * 7) & 0xFF for i in range(0x80))
    cli_dumper = VendorHidClient(SimVendorTransport(env_dumper))
    assert cli_dumper.ping() is True
    info_dumper = cli_dumper.get_info()
    assert (info_dumper.version, info_dumper.active_profile, info_dumper.cfg_size, info_dumper.features) == (0, 0, 0, 0x80)
    assert cli_dumper.dump_dataflash(0x280) == bytes(env_dumper.dataflash[:0x280])
    assert cli_dumper.read_memory(0x0003783C, 120, kind=0) == orig_bin[0x3183C:0x3183C + 120]
    try:
        cli_dumper.read_memory(0, 16, kind=2)
        raise AssertionError("Expected service dumper kind=2 rejection")
    except ValueError:
        pass
    assert env_dumper.send_usb(0xAE, (0).to_bytes(4, "little") + bytes([16, 2])) == [(0xAE, bytes(4) + b"\x01")]
    print("[PASS] Stock-size 0xAE service dumper (ping/info/DataFlash/Flash/kind=2, stock BLE intact)")

    class Sim24GTunnelTransport(SimVendorTransport):
        def write(self, data: bytes) -> None:
            assert len(data) == 64 and data[0] == self.out_rid and data[1] == ROUTE_24G_TUNNEL
            stripped = bytes([data[0], data[1] & 0x1F]) + data[2:]
            super().write(stripped)

    env.dataflash[0:32] = bytes(range(32))
    cli_24g = VendorHidClient(Sim24GTunnelTransport(env), route=ROUTE_24G_TUNNEL)
    assert cli_24g.ping() is True
    assert cli_24g.get_info().active_profile == PROFILE_0B13
    assert cli_24g.read_config() == ConfigV1()
    assert cli_24g.dump_dataflash(64)[:32] == bytes(range(32))
    env.tmos_tasks.clear()
    cli_24g.reboot()
    assert env.tmos_tasks == [(5, 0x2000, 80)]
    print("[PASS] 2.4G wireless tunnel (route=0x80 -> 0x00) ping/info/read/dump")

    assert info.is_dumper is False and info_dumper.is_dumper is True


def run_all():
    run_unit_tests()
    if os.environ.get("EIGHTBITDONT_CI") == "1":
        print("[SKIP] ConfigV1 <-> MultiV2 simulator tests (EIGHTBITDONT_CI=1)")
        print("\nALL CONFIG_PROTO UNIT TESTS PASSED")
        return
    run_sim_tests()
    print("ALL CONFIG_PROTO <-> V2 FIRMWARE INTEGRATION TESTS PASSED")


if __name__ == "__main__":
    run_all()
