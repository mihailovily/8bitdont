import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config_proto import ROUTE_LOCAL, VendorHidClient
from core.flasher import BootloaderClient, DatSection, HidTransport, crc16_modbus
from patch_adapter import apply_adapter_dumper, apply_adapter_v2, find_adapter_dat
from patch_xbox_ble import apply_v2_patch
from r79_tool import decrypt_dat, encrypt_dat, load_seed_table
from tests.test_flasher import MockBootloaderTransport
from tests.test_patch_sim import RV32Sim, SENTINEL, SP_INIT, assert_xbox_hid_semantics, find_stock_dat
from tests.test_v2_sim import V2Env

AD_GP = 0x20008A38


class AdapterRV32Sim(RV32Sim):
    def reset_ram(self):
        self.ram[:] = b"\x00" * len(self.ram)
        self.ram[0:0x7D74] = self.flash[0x0004:0x7D78]
        self.ram[0x7D74:0x83C0] = self.flash[0x2ABAC:0x2B1F8]


class AdapterEnv:
    def __init__(self, fw: bytes):
        self.sim = AdapterRV32Sim(fw)
        self.dataflash = bytearray(b"\xFF" * 0x8000)
        self.df_read_ret = 0
        self.usb_rsps: list[tuple[int, bytes]] = []

    def _mock_df_read(self):
        # Mock validates dst alignment; real CH585 DataFlash off/n alignment rules remain a Gate B hardware check.
        assert self.sim.x[13] == 0
        off, dst, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (dst & 3) == 0, f"Unaligned adapter DataFlash read dst: 0x{dst:08X}"
        assert (off & 3) == 0 and (n & 3) == 0, f"Unaligned adapter DataFlash read off=0x{off:X} n={n}"
        if self.df_read_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_read_ret or 1
            return
        self.sim.write_bytes(dst, bytes(self.dataflash[off : off + n]))
        self.sim.x[10] = 0

    def _mock_vendor_rsp(self):
        cmd, ptr, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        self.usb_rsps.append((cmd, self.sim.read_bytes(ptr, n) if (ptr and n) else b""))

    def send_usb(self, cmd: int, payload: bytes = b"") -> list[tuple[int, bytes]]:
        self.usb_rsps.clear()
        buf_va = 0x20010800
        self.sim.write_bytes(buf_va, (bytes([0x00, cmd]) + payload).ljust(63, b"\x00"))
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.w32(SP_INIT + 92, SENTINEL)
        for r, off in ((8, 88), (9, 84), (18, 80)):
            self.sim.w32(SP_INIT + off, saved_vals[r])
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[8] = buf_va
        mocks = {0x000107A4: self._mock_df_read, 0x00010ADA: self._mock_vendor_rsp}
        stops = {SENTINEL} | set(mocks)
        pc = 0x2000348A
        for _ in range(100):
            hit = self.sim.run_until(pc, stops, max_steps=100_000)
            if hit == SENTINEL:
                assert self.sim.x[2] == SP_INIT + 96, "Adapter USB epilogue SP mismatch"
                assert {r: self.sim.x[r] for r in saved_regs} == saved_vals, "Adapter ABI clobber"
                return list(self.usb_rsps)
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("Too many mock calls in adapter USB test")


class SimAdapterTransport(HidTransport):
    def __init__(self, env: AdapterEnv):
        super().__init__(in_rid=0x02, out_rid=0x81, in_len=64, out_len=64)
        self.env = env
        self._queue: list[bytes] = []

    def write(self, data: bytes) -> None:
        assert len(data) == 64 and data[0] == self.out_rid and data[1] == ROUTE_LOCAL
        for rcmd, rdata in self.env.send_usb(data[2], data[3:]):
            self._queue.append((bytes([self.in_rid, 0x00, rcmd]) + rdata).ljust(64, b"\x00"))

    def read(self, timeout_ms: int = 100) -> bytes:
        return self._queue.pop(0) if self._queue else b""


def run_all():
    ad_dat = find_adapter_dat(None)
    _, orig_bin = decrypt_dat(ad_dat, load_seed_table())
    fw = apply_adapter_dumper(orig_bin)
    assert len(fw) == len(orig_bin) == 176640
    # XInput builder & USB descriptors untouched
    assert fw[0x29C0C:0x29CFC] == orig_bin[0x29C0C:0x29CFC]
    assert fw[0x03CDE:0x03E9E] == orig_bin[0x03CDE:0x03E9E]

    env = AdapterEnv(fw)
    env.dataflash[0:32] = bytes(range(32))
    env.dataflash[0x100:0x180] = bytes((i * 5) & 0xFF for i in range(0x80))
    cli = VendorHidClient(SimAdapterTransport(env), route=ROUTE_LOCAL)

    assert cli.ping() is True
    info = cli.get_info()
    assert info.is_dumper and (info.version, info.cfg_size, info.features) == (0, 0, 0x80)
    assert cli.dump_dataflash(0x180) == bytes(env.dataflash[:0x180])
    assert cli.read_memory(0x0002FC0C, 80, kind=0) == orig_bin[0x29C0C:0x29C0C + 80]

    # Unaligned DataFlash offsets, non-4B-multiple lengths, zero length, and >55 clamp in wrapper
    for off, n in ((1, 7), (3, 13), (0, 1), (0, 5), (0, 55), (0, 0)):
        r = env.send_usb(0xAE, struct.pack("<IBB", off, n, 1))
        assert r == [(0xAE, struct.pack("<IB", off, 0) + bytes(env.dataflash[off : off + n]))], (
            f"Adapter 0xAE mismatch for off={off}, n={n}: {r}"
        )
    assert env.send_usb(0xAE, struct.pack("<IBB", 0x0002FC0C, 0, 0)) == [(0xAE, struct.pack("<IB", 0x0002FC0C, 0))]
    r_clamp = env.send_usb(0xAE, struct.pack("<IBB", 0, 200, 1))
    assert len(r_clamp) == 1 and r_clamp[0][0] == 0xAE and r_clamp[0][1][4] == 0
    assert r_clamp[0][1][5:] == bytes(env.dataflash[:55])

    # Strict alignment check for the adapter dumper machine code itself
    env.sim.strict_align = True
    try:
        assert env.send_usb(0xAE, struct.pack("<IBB", 0x0002FC0C, 19, 0)) == [
            (0xAE, struct.pack("<IB", 0x0002FC0C, 0) + orig_bin[0x29C0C:0x29C0C + 19])
        ]
        assert env.send_usb(0xAE, struct.pack("<IBB", 2, 11, 1)) == [
            (0xAE, struct.pack("<IB", 2, 0) + bytes(env.dataflash[2:13]))
        ]
    finally:
        env.sim.strict_align = False

    env.df_read_ret = 1
    try:
        cli.dump_dataflash(16)
        raise AssertionError("Expected DataFlash read failure")
    except OSError:
        pass
    finally:
        env.df_read_ret = 0

    assert env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 2)) == [(0xAE, bytes(4) + b"\x01")]
    print("[PASS] Adapter stock-size 0xAE dumper (176640 B, ping/info/DataFlash/Flash/align/clamp/ABI/kind=2)")
    run_v2_tests(orig_bin)


class AdapterV2Env(AdapterEnv):
    def __init__(self, fw: bytes):
        super().__init__(fw)
        self.df_erase_ret = 0
        self.df_write_ret = 0
        self.usb_init_calls = 0
        self.tmos_tasks: list[tuple[int, int, int]] = []
        self.rf_enqueued: list[tuple[int, int, bytes]] = []

    def _mock_usb_init(self):
        self.usb_init_calls += 1

    def _mock_df_erase(self):
        assert self.sim.x[12] == 0
        off, n = self.sim.x[10], self.sim.x[11]
        if self.df_erase_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_erase_ret or 1
            return
        self.dataflash[off : off + n] = b"\xFF" * n
        self.sim.x[10] = 0

    def _mock_df_write(self):
        assert self.sim.x[13] == 0
        off, src, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (src & 3) == 0, f"Unaligned adapter DataFlash write src: 0x{src:08X}"
        if self.df_write_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_write_ret or 1
            return
        self.dataflash[off : off + n] = self.sim.read_bytes(src, n)
        self.sim.x[10] = 0

    def _mock_tmos_start(self):
        self.tmos_tasks.append((self.sim.x[10], self.sim.x[11], self.sim.x[12]))
        self.sim.x[10] = 0

    def _mocks(self):
        return {
            0x0001069A: self._mock_usb_init,
            0x000107A4: self._mock_df_read,
            0x000107CC: self._mock_df_erase,
            0x00010840: self._mock_df_write,
            0x00010ADA: self._mock_vendor_rsp,
            0x000112A6: self._mock_tmos_start,
        }

    def boot(self):
        self.sim.reset_ram()
        self.sim.w8(0x200083CC, 0x07)
        self.usb_init_calls = 0
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        mocks = self._mocks()
        stops = {0x20002664} | set(mocks)
        pc = 0x2000265C
        for _ in range(100):
            hit = self.sim.run_until(pc, stops, max_steps=100_000)
            if hit == 0x20002664:
                assert self.sim.x[2] == SP_INIT and {r: self.sim.x[r] for r in saved_regs} == saved_vals
                assert self.usb_init_calls == 1
                return
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("Adapter boot did not finish")

    def send_usb(self, cmd: int, payload: bytes = b"") -> list[tuple[int, bytes]]:
        self.usb_rsps.clear()
        buf_va = 0x20010800
        self.sim.write_bytes(buf_va, (bytes([0x00, cmd]) + payload).ljust(63, b"\x00"))
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.w32(SP_INIT + 92, SENTINEL)
        for r, off in ((8, 88), (9, 84), (18, 80)):
            self.sim.w32(SP_INIT + off, saved_vals[r])
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[8] = buf_va
        mocks = self._mocks()
        stops = {SENTINEL} | set(mocks)
        pc = 0x2000348A
        for _ in range(100):
            hit = self.sim.run_until(pc, stops, max_steps=100_000)
            if hit == SENTINEL:
                assert self.sim.x[2] == SP_INIT + 96
                assert {r: self.sim.x[r] for r in saved_regs} == saved_vals
                return list(self.usb_rsps)
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("Too many mock calls in adapter v2 USB test")

    def ep0_get_desc(self, dtype: int, idx: int = 0, widx: int = 0):
        setup_va = 0x20010600
        setup = struct.pack("<BBHHH", 0x80, 6, (dtype << 8) | idx, widx, 255)
        self.sim.write_bytes(setup_va, setup)
        saved_regs = (9, 18, 20, *range(22, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = setup_va
        hit = self.sim.run_until(0x20002AE2, {0x20002AF6, 0x20002B6E}, max_steps=20_000)
        assert self.sim.x[2] == SP_INIT
        assert self.sim.x[8] == AD_GP - 1392
        assert {r: self.sim.x[r] for r in saved_regs} == saved_vals
        return hit, self.sim.x[15], self.sim.x[21], self.sim.r32(0x200084C8)

    def validate_ep1(self, pkt: bytes) -> int:
        va = 0x20010640
        self.sim.write_bytes(va, pkt)
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[11] = va
        assert self.sim.run_until(0x2000389C, {SENTINEL}, max_steps=5000) == SENTINEL
        return self.sim.x[10]

    def build_input(self, rf14: bytes):
        rf_va, out_va = 0x20010680, 0x200106C0
        self.sim.write_bytes(rf_va, rf14)
        self.sim.write_bytes(out_va, b"\xAA" * 20)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = rf_va
        self.sim.x[11] = out_va
        hit = self.sim.run_until(0x20003CDA, {SENTINEL, 0x20003CE4}, max_steps=20_000)
        if hit == SENTINEL:
            assert self.sim.x[2] == SP_INIT and {r: self.sim.x[r] for r in saved_regs} == saved_vals
            return hit, self.sim.x[10], self.sim.read_bytes(out_va, 20)
        return hit, self.sim.x[12], b""

    def ep2_out(self, pkt: bytes):
        va = 0x20010700
        self.sim.write_bytes(va, pkt)
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = va
        self.sim.x[11] = len(pkt)
        self.sim.x[12] = 1
        self.sim.x[13] = pkt[0] if pkt else 0
        hit = self.sim.run_until(0x20003BC2, {SENTINEL, 0x20000D44}, max_steps=10_000)
        if hit == 0x20000D44:
            return hit, self.sim.x[13], self.sim.read_bytes(self.sim.x[10], self.sim.x[11])
        return hit, None, b""


def run_v2_tests(orig_ad_bin: bytes):
    fw_ad = apply_adapter_v2(orig_ad_bin)
    assert len(fw_ad) == 0x30000
    env = AdapterV2Env(fw_ad)
    env.dataflash[0:32] = bytes(range(32))
    env.boot()

    cli = VendorHidClient(SimAdapterTransport(env), route=ROUTE_LOCAL)
    assert cli.ping() is True
    info = cli.get_info()
    assert info.is_adapter_v2 and not info.is_dumper and info.active_profile == 0
    assert cli.read_adapter_config() == (0, 0)

    # Mode 0 (Stock XInput) falls through on EP0, EP1 validator, EP2 OUT and input builder
    assert env.ep0_get_desc(1)[0] == 0x20002AF6
    assert env.validate_ep1(bytes([0, 20]) + bytes(18)) == 1
    assert env.validate_ep1(bytes([1, 0]) + bytes(18)) == 0
    assert env.build_input(bytes(14))[0] == 0x20003CE4
    assert env.ep2_out(bytes([0x00, 0x08, 0, 128, 64, 0, 0, 0]))[:2] == (0x20000D44, 2)
    assert env.ep2_out(bytes([0x00]))[0] == SENTINEL
    assert env.ep2_out(bytes([0x03, 0x0F, 50, 50, 50, 50, 5, 0, 0]))[0] == SENTINEL

    # Switch to Mode 1 (045E:0B22) + Share on Star, schedule delayed TMOS reboot (evt 4)
    stock_p0 = bytes(env.dataflash[0:256])
    cli.set_adapter_mode(1, flags=1)
    assert bytes(env.dataflash[0:256]) == stock_p0
    assert struct.unpack_from("<II", env.dataflash, 0x400) == (0x32504441, 1)
    cli.set_adapter_mode(1, flags=1)
    assert struct.unpack_from("<II", env.dataflash, 0x500) == (0x32504441, 2)
    env.dataflash[0x500 + 8] ^= 0xFF
    env.boot()
    assert env.sim.r32(0x2000814C) == 1 and cli.read_adapter_config() == (1, 1)
    env.dataflash[0x500 + 8] ^= 0xFF

    env_mig = AdapterV2Env(fw_ad)
    leg = struct.pack("<H4B", 0x4441, 1, 8, 1, 1)
    leg += struct.pack("<H", crc16_modbus(leg))
    env_mig.dataflash[32:40] = leg
    env_mig.boot()
    assert env_mig.sim.r8(0x20008148) == 1

    assert env.send_usb(0xA4) == [(0xA4, b"\x00")]
    assert env.tmos_tasks == [(7, 4, 80)]

    # Reject bad flags (> 1) with valid CRC, and bad CRC with valid flags, before touching DataFlash
    bad_flags = struct.pack("<H4B", 0x4441, 1, 8, 1, 2)
    bad_flags += struct.pack("<H", crc16_modbus(bad_flags))
    assert env.send_usb(0xA2, bad_flags) == [(0xA2, b"\x01")]
    bad_crc_body = struct.pack("<H4B", 0x4441, 1, 8, 1, 1)
    bad_crc = bad_crc_body + struct.pack("<H", crc16_modbus(bad_crc_body) ^ 0xFFFF)
    assert env.send_usb(0xA2, bad_crc) == [(0xA2, b"\x01")]

    # Reboot into Mode 1 (045E:0B22)
    env.boot()
    assert cli.get_info().active_profile == 1
    hit, length, stall, ptr = env.ep0_get_desc(1)
    assert (hit, length, stall) == (0x20002B6E, 18, 0)
    assert env.sim.read_bytes(ptr + 8, 4) == bytes.fromhex("5e04220b")
    hit, length, stall, ptr = env.ep0_get_desc(2)
    assert (hit, length, stall) == (0x20002B6E, 73, 0) and env.sim.r8(ptr + 8) == 0xF0
    assert env.ep0_get_desc(3, 0xEE)[:3] == (0x20002B6E, 0, 255)  # MS OS string STALL
    assert env.ep0_get_desc(3, 0)[0] == 0x20002AF6                # LangID fallback
    assert env.ep0_get_desc(0x21, 0, 0x0100)[:3] == (0x20002B6E, 0, 255)  # wIndex high byte != 0 -> STALL
    hit, length, stall, ptr = env.ep0_get_desc(0x22, 0, 0)
    assert (hit, length, stall) == (0x20002B6E, 233, 0)
    assert env.sim.r32(0x20008524) == 3 and env.sim.r32(0x20008520) == 3
    assert_xbox_hid_semantics(env.sim.read_bytes(ptr, 233), "0b22")

    assert env.validate_ep1(bytes([1]) + bytes(19)) == 1
    assert env.validate_ep1(bytes([0, 20]) + bytes(18)) == 0

    # Cross-firmware E2E: MultiV2 v2_paddle_remap -> 14B RF -> Adapter v2 20B 0B22 report (no A+P2 duplicate!)
    _, orig_gp = decrypt_dat(find_stock_dat(), load_seed_table())
    fw_gp, _ = apply_v2_patch(orig_gp)
    gp_env = V2Env(fw_gp)
    gp_env.boot()
    gp_env.sim.w32(0x2000DC1C, 1 << 13)  # PR -> A
    gp_env.sim.w32(0x2000DC28, 0)        # R4 unmapped -> P1
    pbtns_va = 0x20010500
    gp_env.sim.w32(pbtns_va, (1 << 25) | (1 << 30) | (1 << 16))  # PR + R4 + Star
    gp_env._run(0x200036FC, args=(pbtns_va,))
    final_btns = gp_env.sim.r32(pbtns_va) | gp_env.sim.x[10]
    rf14 = struct.pack("<IHHHHBB", final_btns, 0x1234, 0x5678, 0x9ABC, 0xDEF0, 0x80, 0xFF)
    hit, rlen, rpt = env.build_input(rf14)
    assert hit == SENTINEL and rlen == 20
    assert struct.unpack("<BHHHHHHBHB", rpt[:17]) == (1, 0x1234, 0x5678, 0x9ABC, 0xDEF0, 514, 1023, 0, 1, 1)
    assert rpt[17:20] == b"\x00\x00\x01"  # only P1 (R4), P2 (PR) suppressed!

    # Cross-firmware E2E: Adapter v2 EP2 OUT [0x03, ...] -> RF ch 2 -> MultiV2 HOOK_RF_RMB -> 4-ch PWM
    usb_rumble = bytes([0x03, 0x0F, 30, 40, 80, 90, 10, 0, 0])
    hit, ch, rf_payload = env.ep2_out(usb_rumble)
    assert hit == 0x20000D44 and ch == 2 and rf_payload == usb_rumble
    hit32, ch32, rf32 = env.ep2_out(usb_rumble.ljust(32, b"\x00"))
    assert hit32 == 0x20000D44 and ch32 == 2 and rf32 == usb_rumble
    assert env.ep2_out(bytes([0x00, 0x08, 0, 100, 100, 0, 0, 0]))[0] == SENTINEL

    gp_env.sim.w8(0x20009B2D, 1)
    gp_env.sim.write_bytes(0x200097D0, b"\x00" * 8)
    rf_buf = 0x20010540
    gp_env.sim.write_bytes(rf_buf, rf_payload)
    gp_env.sim.x = [0] * 32
    gp_env.sim.x[1], gp_env.sim.x[2], gp_env.sim.x[3] = SENTINEL, SP_INIT, 0x20009F58
    gp_env.sim.x[8], gp_env.sim.x[9] = rf_buf, 1
    gp_env.sim.x[10], gp_env.sim.x[11] = rf_buf, len(rf_payload)
    assert gp_env.sim.run_until(0x00014D6C, {0x00014D76, 0x00014DCE}, max_steps=20_000) == 0x00014DCE
    pwm = [0, 0, 0, 0]
    ticks = []
    for _ in range(7):
        gp_env.sim.x = [0] * 32
        gp_env.sim.x[1], gp_env.sim.x[2], gp_env.sim.x[3] = SENTINEL, SP_INIT, 0x20009F58
        pc = 0x000151A4
        for _ in range(16):
            hit = gp_env.sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                break
            pwm[gp_env.sim.x[10]] = gp_env.sim.x[11]
            pc = gp_env.sim.x[1]
        ticks.append(tuple(pwm))
    assert ticks[0] == (100, 100, 80, 80), f"E2E 2.4G kick PWM mismatch: {ticks[0]}"
    assert ticks[6] == (88, 94, 32, 36), f"E2E 2.4G curved PWM mismatch: {ticks[6]}"

    # Preserve RAM config on DataFlash write failure (atomic A/B slot)
    env.df_write_ret = 1
    try:
        cli.set_adapter_mode(0, flags=0)
        raise AssertionError("Expected DataFlash error")
    except OSError:
        pass
    finally:
        env.df_write_ret = 0
    assert cli.read_adapter_config() == (1, 1)

    # Factory reset 0xA3 restores XInput mode
    cli.reset_config()
    assert cli.read_adapter_config() == (0, 0)

    # Simulate flashing the 48-sector Adapter v2 .dat through BootloaderClient
    hdr_ad, _ = decrypt_dat(find_adapter_dat(None), load_seed_table())
    enc_ad = encrypt_dat(hdr_ad, fw_ad, load_seed_table())
    assert struct.unpack_from("<I", enc_ad, 8)[0] == 0x30000
    bl_tr = MockBootloaderTransport(busy_polls=0)
    bl_cli = BootloaderClient(bl_tr, sleep_fn=lambda _: None)
    sec = DatSection(102, 0x6000, len(fw_ad), 0x2069, 0, 79, 0, enc_ad[28:])
    stats = bl_cli.flash_sections([sec])
    assert stats["written_sectors"] == 48 and stats["total_bytes"] == 0x30000
    assert bl_tr.flash[0x6000 : 0x6000 + 0x30000] == enc_ad[28:] and bl_tr.finished
    print("[PASS] Adapter v2 Switchable XInput/0B22 + A/B 0x400/0x500 + 48-sector flash + E2E GP<->AD paddles & 4-ch RF rumble")


if __name__ == "__main__":
    run_all()
