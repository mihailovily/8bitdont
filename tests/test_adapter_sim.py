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
        self.df_read_fail_offs: set[int] = set()
        self.usb_rsps: list[tuple[int, bytes]] = []

    def _mock_df_read(self):
        # Mock validates dst alignment; real CH585 DataFlash off/n alignment rules remain a Gate B hardware check.
        assert self.sim.x[13] == 0
        off, dst, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (dst & 3) == 0, f"Unaligned adapter DataFlash read dst: 0x{dst:08X}"
        assert (off & 3) == 0 and (n & 3) == 0, f"Unaligned adapter DataFlash read off=0x{off:X} n={n}"
        if self.df_read_ret or off in self.df_read_fail_offs or off < 0 or off + n > len(self.dataflash):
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
        self.df_erase_calls = 0
        self.usb_init_calls = 0
        self.uptime_ms = 100
        self.rf_connected = 1
        self.xinput_rdy_calls = 0
        self.clear_state_calls = 0
        self.ep1_send_ok = 1
        self.ep1_tx: list[bytes] = []
        self.tmos_tasks: list[tuple[int, int, int]] = []
        self.rf_enqueued: list[tuple[int, int, bytes]] = []

    def _mock_usb_init(self):
        self.usb_init_calls += 1

    def _mock_usb_clear_state(self):
        self.clear_state_calls += 1
        self.sim.w32(0x20008524, 0)
        self.sim.w32(0x20008520, 0)
        self.sim.w32(0x2000851C, 0)
        self.sim.w32(0x20008514, 0)

    def _mock_set_xinput_rdy(self):
        self.xinput_rdy_calls += 1
        self.sim.w32(0x20008524, 3)
        self.sim.w32(0x20008520, 3)

    def _mock_uptime_ms(self):
        self.sim.x[10] = self.uptime_ms & 0xFFFFFFFF

    def _mock_rf_connected(self):
        self.sim.x[10] = 1 if self.rf_connected else 0

    def _mock_rf_enqueue(self):
        ptr, n, meta, ch = self.sim.x[10], self.sim.x[11], self.sim.x[12], self.sim.x[13]
        self.rf_enqueued.append((ch, meta, self.sim.read_bytes(ptr, n)))

    def _mock_usb_ep_send(self):
        ep, ptr, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert ep == 1, f"Unexpected EP TX: {ep}"
        pkt = self.sim.read_bytes(ptr, n)
        saved = list(self.sim.x)
        saved_pc_ra = self.sim.x[1]
        # Validate through real HOOK_VAL @ 0x20003894
        self.sim.x[1] = SENTINEL
        self.sim.x[10] = ep
        self.sim.x[11] = ptr
        self.sim.x[12] = n
        assert self.sim.run_until(0x20003894, {SENTINEL}, max_steps=5000) == SENTINEL
        valid = self.sim.x[10]
        self.sim.x = saved
        self.sim.x[1] = saved_pc_ra
        if not valid:
            self.sim.x[10] = 1
            return
        if self.ep1_send_ok:
            if self.sim.r32(0x20008514) == 0:
                self.sim.w32(0x20008514, self.uptime_ms)
            self.ep1_tx.append(pkt)
            self.sim.x[10] = 1
        else:
            self.sim.x[10] = 0

    def _mock_df_erase(self):
        assert self.sim.x[12] == 0
        self.df_erase_calls += 1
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
            0x00010736: self._mock_usb_clear_state,
            0x000107A4: self._mock_df_read,
            0x000107CC: self._mock_df_erase,
            0x00010840: self._mock_df_write,
            0x00010ADA: self._mock_vendor_rsp,
            0x00010C0C: self._mock_set_xinput_rdy,
            0x000112A6: self._mock_tmos_start,
            0x20000D44: self._mock_rf_enqueue,
            0x200022F6: self._mock_uptime_ms,
            0x2000247C: self._mock_rf_connected,
            0x200038C0: self._mock_usb_ep_send,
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
        self.sim.x[21] = 0x5A  # verify ad_ep0_trampoline explicitly sets s5=0 on success
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = setup_va
        hit = self.sim.run_until(0x20002AE2, {0x20002AF6, 0x20002B6E}, max_steps=20_000)
        assert self.sim.x[2] == SP_INIT
        assert self.sim.x[8] == AD_GP - 1392
        assert {r: self.sim.x[r] for r in saved_regs} == saved_vals
        return hit, self.sim.x[15], self.sim.x[21], self.sim.r32(0x200084C8)

    def ep0_msos(self, windex: int, wlen: int):
        self.sim.w16(0x200084CC, wlen)
        self.sim.w32(0x200084C8, 0xDEADBEEF)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = 0x20010600
        self.sim.x[13] = 0x200084C8
        self.sim.x[14] = wlen
        self.sim.x[15] = windex
        self.sim.x[18] = 0x200084CC
        hit = self.sim.run_until(0x20002864, {0x20002878, 0x2000287A, 0x20002BA0}, max_steps=20_000)
        assert self.sim.x[2] == SP_INIT
        return hit, self.sim.x[15], self.sim.x[14], self.sim.r16(0x200084CC)

    def call_set_config(self, cfg_val: int):
        self.sim.w32(0x20008294, 3)
        self.sim.w16(0x200084CC, cfg_val)
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        mocks = self._mocks()
        stops = {0x20002C94} | set(mocks)
        pc = 0x20002C8C
        for _ in range(20):
            hit = self.sim.run_until(pc, stops, max_steps=20_000)
            if hit == 0x20002C94:
                assert self.sim.x[2] == SP_INIT
                return
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("SET_CONFIG did not finish")

    def call_usb_reset(self):
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        mocks = self._mocks()
        stops = {SENTINEL} | set(mocks)
        pc = 0x20002E2E
        for _ in range(20):
            hit = self.sim.run_until(pc, stops, max_steps=20_000)
            if hit == SENTINEL:
                assert self.sim.x[2] == SP_INIT
                return
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("USB reset did not finish")

    def loop_tick(self):
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT - 16
        self.sim.x[3] = AD_GP
        self.sim.w32(SP_INIT - 4, SENTINEL)
        mocks = self._mocks()
        stops = {0x200037BC} | set(mocks)
        pc = 0x20003B84
        for _ in range(50):
            hit = self.sim.run_until(pc, stops, max_steps=50_000)
            if hit == 0x200037BC:
                assert self.sim.x[2] == SP_INIT and self.sim.x[1] == SENTINEL and self.sim.x[10] == 0
                return
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("HOOK_LOOP tick did not finish")

    def validate_ep1(self, pkt: bytes) -> int:
        va = 0x20010640
        self.sim.write_bytes(va, pkt)
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = 1
        self.sim.x[11] = va
        self.sim.x[12] = len(pkt)
        assert self.sim.run_until(0x20003894, {SENTINEL}, max_steps=5000) == SENTINEL
        return self.sim.x[10]

    def build_input(self, rf14: bytes, rf_offset: int = 0):
        rf_va, out_va = 0x20010680 + rf_offset, 0x200106C0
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

    def ep2_out(self, pkt: bytes, ep_flag: int = 1):
        va = 0x20010700
        self.sim.write_bytes(va, pkt)
        self.rf_enqueued.clear()
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = AD_GP
        self.sim.x[10] = va
        self.sim.x[11] = len(pkt)
        self.sim.x[12] = ep_flag
        self.sim.x[13] = pkt[0] if pkt else 0
        mocks = self._mocks()
        stops = {SENTINEL} | set(mocks)
        pc = 0x20003BA6
        for _ in range(20):
            hit = self.sim.run_until(pc, stops, max_steps=10_000)
            if hit == SENTINEL:
                assert self.sim.x[2] == SP_INIT
                if self.rf_enqueued:
                    ch, _, payload = self.rf_enqueued[-1]
                    return 0x20000D44, ch, payload
                return SENTINEL, None, b""
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("HOOK_EP2 did not finish")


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

    # Mode 0 (Stock XInput) falls through on EP0, MSOS, EP1 validator, EP2 OUT and input builder
    assert env.ep0_get_desc(1)[0] == 0x20002AF6
    assert env.ep0_msos(4, 40)[:2] == (0x20002878, 0x0002FD28)
    assert env.ep0_msos(4, 16)[:2] == (0x20002878, 0x0002FD50)
    assert env.ep0_msos(5, 40)[0] == 0x2000287A
    assert env.validate_ep1(bytes([0, 20]) + bytes(18)) == 1
    assert env.validate_ep1(bytes([1, 0]) + bytes(18)) == 0
    # EP3 (if1 Vendor HID, 64B, rid=0x02) must still validate as 1 via 0x200038A4
    ep3_va = 0x20010640
    env.sim.write_bytes(ep3_va, bytes([0x02]) + bytes(63))
    env.sim.x = [0] * 32
    env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, AD_GP
    env.sim.x[10], env.sim.x[11], env.sim.x[12] = 3, ep3_va, 64
    assert env.sim.run_until(0x2000388C, {SENTINEL}, max_steps=5000) == SENTINEL
    assert env.sim.x[10] == 1
    assert env.build_input(bytes(14))[0] == 0x20003CE4
    assert env.ep2_out(bytes([0x01, 0x03]))[0] == SENTINEL and env.xinput_rdy_calls == 1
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
    env.call_set_config(0)
    assert env.sim.r32(0x20008524) == 0 and env.sim.r32(0x20008520) == 0 and env.sim.r32(0x2000851C) == 0
    env.call_set_config(1)
    assert env.sim.r32(0x20008524) == 3 and env.sim.r32(0x20008520) == 3 and env.sim.r32(0x2000851C) == 3
    assert env.sim.r8(0x2000E005) == 0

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

    # Mode 2: Native USB Xbox GIP (045E:0B00 + XGIP10) + configurable bInterval + Hotkey + Edge Cases
    for bad_flags in (0x02, 0x0C, 0x0D, 0x10):
        bf_body = struct.pack("<H4B", 0x4441, 1, 8, 2, bad_flags)
        bf_pkt = bf_body + struct.pack("<H", crc16_modbus(bf_body))
        assert env.send_usb(0xA2, bf_pkt) == [(0xA2, b"\x01")]
        try:
            cli.set_adapter_mode(2, flags=bad_flags)
            raise AssertionError(f"Expected ValueError for bad adapter flags 0x{bad_flags:02X}")
        except ValueError:
            pass

    for flags, expected_bi in ((0x00, 2), (0x04, 4), (0x08, 8), (0x05, 4)):
        cli.set_adapter_mode(2, flags=flags)
        env.boot()
        assert cli.read_adapter_config() == (2, flags)
        hit, length, stall, ptr = env.ep0_get_desc(2)
        assert (hit, length, stall) == (0x20002B6E, 32, 0) and env.sim.r8(ptr + 31) == expected_bi

    cli.set_adapter_mode(2, flags=0x00)
    env.boot()
    cli.set_adapter_mode(2, flags=0x04)
    assert env.ep0_get_desc(2)[0] == 0x20002B6E and env.sim.r8(env.ep0_get_desc(2)[3] + 31) == 2

    cli.set_adapter_mode(2, flags=0)
    env.boot()
    assert cli.get_info().active_profile == 2
    assert env.sim.read_bytes(0x2000E000 + 24, 14) == bytes([0, 0, 0, 0, 0, 0x80, 0, 0x80, 0, 0x80, 0, 0x80, 0, 0])
    assert env.validate_ep1(bytes(20)) == 0
    assert env.validate_ep1(bytes([0x20, 0x00, 1, 0x22]) + bytes(34)) == 1

    # 1. GET_DESCRIPTOR for 045E:0B00, bDeviceClass=0xFF/0x47/0xD0, bcdDevice=0x0408, 32B cfg, 0xEE -> 0x2FD60, Microsoft / Controller
    hit, length, stall, ptr = env.ep0_get_desc(1)
    assert (hit, length, stall) == (0x20002B6E, 18, 0)
    assert env.sim.read_bytes(ptr + 4, 8) == bytes.fromhex("ff47d0405e04000b")
    assert env.sim.read_bytes(ptr + 12, 2) == bytes.fromhex("0804")
    hit, length, stall, ptr = env.ep0_get_desc(2)
    assert (hit, length, stall) == (0x20002B6E, 32, 0)
    assert env.sim.read_bytes(ptr + 31, 1) == b"\x02"  # EP 0x81 bInterval = 2 ms (USB SOF 500 Hz)
    assert env.ep0_get_desc(0x21, 0, 0)[:3] == (0x20002B6E, 0, 255)      # GIP is not HID
    assert env.ep0_get_desc(0x22, 0, 0)[:3] == (0x20002B6E, 0, 255)      # GIP is not HID
    hit, length, stall, ptr = env.ep0_get_desc(3, 0xEE)
    assert (hit, length, stall, ptr) == (0x20002B6E, 18, 0, 0x0002FD60)
    hit, length, stall, ptr = env.ep0_get_desc(3, 1)
    assert (hit, length, stall) == (0x20002B6E, 20, 0) and env.sim.read_bytes(ptr + 2, 18).decode("utf-16le") == "Microsoft"
    hit, length, stall, ptr = env.ep0_get_desc(3, 2)
    assert (hit, length, stall) == (0x20002B6E, 22, 0) and env.sim.read_bytes(ptr + 2, 20).decode("utf-16le") == "Controller"
    assert env.ep0_get_desc(3, 0)[0] == 0x20002AF6  # LangID fallback

    # 2. HOOK_MSOS: Mode 2 wIndex=4 -> XGIP10 (clamps wLength=255 -> 40), wIndex=5 -> STALL
    hit, ptr, clamped_a4, ep0_len = env.ep0_msos(4, 255)
    assert hit == 0x20002878 and clamped_a4 == 40 and ep0_len == 40
    assert env.sim.read_bytes(ptr + 18, 8) == b"XGIP10\x00\x00"
    assert env.ep0_msos(5, 40)[0] == 0x20002BA0

    # 3. SET_CONFIGURATION(0) stays OFF (no Announce); SET_CONFIGURATION(1) arms EP1/EP2 & sends 0x02 Announce
    env.ep1_tx.clear()
    env.call_set_config(0)
    assert env.sim.r32(0x20008524) == 0 and env.sim.r32(0x20008520) == 0 and env.sim.r8(0x2000E005) == 0
    env.uptime_ms = 200
    env.loop_tick()
    assert env.ep1_tx == [] and env.sim.r8(0x2000E007) == 0  # GIP_ST_OFF

    env.call_set_config(1)
    assert env.sim.r32(0x20008524) == 3 and env.sim.r32(0x20008520) == 3 and env.sim.r8(0x2000E005) == 1
    env.uptime_ms = 200
    env.loop_tick()
    assert env.ep1_tx == [] and env.sim.r32(0x20008514) == 0  # watchdog cleared while WAIT_HOST
    env.uptime_ms = 230
    env.loop_tick()
    assert len(env.ep1_tx) == 1 and len(env.ep1_tx[0]) == 32 and env.ep1_tx[0][:4] == bytes([0x02, 0x20, 1, 28])
    assert env.ep1_tx[0][12:20] == bytes([0x5E, 0x04, 0x00, 0x0B, 0x04, 0x00, 0x08, 0x00])
    assert env.sim.r32(0x20008514) == 0  # watchdog cleared right after Announce send
    env.uptime_ms = 235
    env.loop_tick()
    assert env.sim.r32(0x20008514) == 0  # watchdog cleared on subsequent tick

    # 3b. Host requests 0x04 Metadata -> 4 data chunks + 0-len terminator (198 B)
    env.ep1_tx.clear()
    env.ep2_out(bytes([0x04, 0x20, 1, 0x00]))
    for _ in range(5):
        env.loop_tick()
    assert [len(p) for p in env.ep1_tx] == [64, 63, 63, 30, 6]
    assert [p[1] for p in env.ep1_tx] == [0xE0, 0xA0, 0xA0, 0xA0, 0xB0]
    assert [p[3] for p in env.ep1_tx] == [58, 58, 58, 24, 0]
    assert env.ep1_tx[1][4] == 58 and env.ep1_tx[2][4] == 116
    assert env.ep1_tx[4][4:6] == bytes([0xC6, 0x01])
    assert len({p[2] for p in env.ep1_tx}) == 1
    meta_blob = env.ep1_tx[0][6:] + env.ep1_tx[1][5:] + env.ep1_tx[2][5:] + env.ep1_tx[3][6:]
    assert len(meta_blob) == 198 and meta_blob[:4] == bytes([0x10, 0x00, 0x01, 0x00])
    assert bytes.fromhex("77ce347ae27dc6458ca40042c08bd94a") in meta_blob
    assert bytes([0x17, 0x00, 0x20, 0x22]) in meta_blob
    assert meta_blob[0x26:0x2B] == bytes([0x01, 0x04, 0x00, 0x08, 0x00])

    # 4. Host sends 0x05 Power On & 0x0A LED -> two 13B 0x01 ACKs & GIP_ST_ACTIVE
    env.ep1_tx.clear()
    env.ep2_out(bytes([0x05, 0x30, 1, 1, 0x00]))
    env.ep2_out(bytes([0x0A, 0x30, 2, 3, 0x00, 0x01, 0x14]))
    assert env.sim.read_bytes(0x2000E028, 3) == bytes([0x04, 0x05, 0x0A])  # rx_log @ 0x2000E028
    env.uptime_ms = 240
    env.loop_tick()
    env.loop_tick()
    assert len(env.ep1_tx) == 2
    assert env.ep1_tx[0] == bytes([0x01, 0x20, 1, 0x09, 0x00, 0x05, 0x20, 0x01, 0, 0, 0, 0, 0])
    assert env.ep1_tx[1] == bytes([0x01, 0x20, 2, 0x09, 0x00, 0x0A, 0x20, 0x03, 0, 0, 0, 0, 0])
    assert env.sim.r8(0x2000E007) == 2  # GIP_ST_ACTIVE

    env.ep1_tx.clear()
    for seq_i in range(10, 16):
        env.ep2_out(bytes([0x0A, 0x30, seq_i, 3, 0x00, 0x01, 0x14]))
    for _ in range(6):
        env.loop_tick()
    assert [p[2] for p in env.ep1_tx] == list(range(10, 16))

    # 5. HOOK_IN with unaligned rf14 (+1B) under strict_align -> 6B 0x07 Guide & 38B 0x20 Input, zeroed stock out
    env.ep1_tx.clear()
    btns_test = (1 << 0) | (1 << 13) | (1 << 17)  # Menu + A + Guide/Home
    rf_gip = struct.pack("<IHHHHBB", btns_test, 0x8000, 0x0000, 0x4000, 0xFFFF, 0x80, 0xFF)
    env.sim.strict_align = True
    try:
        hit, rlen, stock_out = env.build_input(rf_gip, rf_offset=1)
    finally:
        env.sim.strict_align = False
    assert hit == SENTINEL and rlen == 20 and stock_out == bytes(20)
    assert env.sim.r32(0x2000E000) == btns_test
    env.uptime_ms = 245
    env.loop_tick()
    env.loop_tick()
    assert env.sim.r32(0x20008514) == 0  # watchdog cleared right after 0x20 Input send in GIP_ST_ACTIVE
    assert len(env.ep1_tx) == 2
    assert env.ep1_tx[0][:6] == bytes([0x07, 0x30, env.ep1_tx[0][2], 0x02, 1, 0x5B]) and len(env.ep1_tx[0]) == 6
    inp = env.ep1_tx[1]
    assert len(inp) == 38 and inp[0] == 0x20 and inp[3] == 0x22
    ob, lt10, rt10, lx, ly, rx, ry = struct.unpack_from("<HHHhhhh", inp, 4)
    assert ob == ((1 << 2) | (1 << 4))  # Menu + A
    assert (lt10, rt10) == (514, 1023)
    assert (lx, ly, rx, ry) == (0, 32767, -16384, -32767)
    assert inp[18:] == bytes(20)

    # 5a. Extended 38B 0x20 Input paddle bits: R4=bit30->P1, PR=bit25->P2, L4=bit21->P3, PL=bit26->P4
    for pad_bit, expected_pad in ((30, 0x01), (25, 0x02), (21, 0x04), (26, 0x08),
                                  ((1 << 30) | (1 << 25) | (1 << 21) | (1 << 26), 0x0F)):
        env.ep1_tx.clear()
        btns_pad = btns_test | (pad_bit if pad_bit > 31 else (1 << pad_bit))
        rf_pad = struct.pack("<IHHHHBB", btns_pad, 0x8000, 0x0000, 0x4000, 0xFFFF, 0x80, 0xFF)
        env.build_input(rf_pad)
        env.uptime_ms += 2
        env.loop_tick()
        assert len(env.ep1_tx) == 1
        pinp = env.ep1_tx[0]
        assert len(pinp) == 38 and pinp[0] == 0x20 and pinp[3] == 0x22
        assert pinp[18] == expected_pad and pinp[19] == 0 and pinp[20:] == bytes(18)

    # 5b. Continuous 200 ms active tail, then idle silence until next rf14
    env.ep1_tx.clear()
    env.uptime_ms = 300
    env.loop_tick()
    assert len(env.ep1_tx) == 1 and env.ep1_tx[0][0] == 0x20
    env.ep1_tx.clear()
    env.uptime_ms = 460
    env.loop_tick()
    assert env.ep1_tx == []
    env.build_input(rf_gip)
    env.uptime_ms = 461
    env.loop_tick()
    assert len(env.ep1_tx) == 1 and env.ep1_tx[0][0] == 0x20

    # 6. Host sends 0x09 rumble (valid + invalid buf[4] != 0 + short plen padded USB pkt) -> E2E through MultiV2 HOOK_RF_RMB
    assert env.ep2_out(bytes([0x09, 0x00, 3, 0x09, 0x01, 0x0F, 50, 40, 64, 32, 32, 0, 0]))[0] == SENTINEL
    hit, ch, gip_rf_short = env.ep2_out(bytes([0x09, 0x00, 4, 0x07, 0x00, 0x0F, 0x50, 0x40, 0x64, 0x32, 0x32, 0xAA, 0xBB]))
    assert hit == 0x20000D44 and ch == 2 and gip_rf_short == bytes([0x03, 0x0F, 0x50, 0x40, 0x64, 0x32, 0x32, 0x00, 0x00])
    hit, ch, gip_rf = env.ep2_out(bytes([0x09, 0x00, 3, 0x09, 0x00, 0x0F, 0x50, 0x40, 0x64, 0x32, 0x32, 0x00, 0x00]))
    assert hit == 0x20000D44 and ch == 2 and gip_rf == bytes([0x03, 0x0F, 0x50, 0x40, 0x64, 0x32, 0x32, 0x00, 0x00])
    gp_env.sim.w8(0x20009B2D, 1)
    gp_env.sim.write_bytes(0x200097D0, b"\x00" * 8)
    rf_buf = 0x20010540
    gp_env.sim.write_bytes(rf_buf, gip_rf)
    gp_env.sim.x = [0] * 32
    gp_env.sim.x[1], gp_env.sim.x[2], gp_env.sim.x[3] = SENTINEL, SP_INIT, 0x20009F58
    gp_env.sim.x[8], gp_env.sim.x[9] = rf_buf, 1
    gp_env.sim.x[10], gp_env.sim.x[11] = rf_buf, len(gip_rf)
    assert gp_env.sim.run_until(0x00014D6C, {0x00014D76, 0x00014DCE}, max_steps=20_000) == 0x00014DCE

    # 7. 0x05 0x04 Sleep: sends ACK + stop-rumble on RF ch 2, suppresses Announce & Input
    env.ep1_tx.clear()
    hit, ch, stop_rf = env.ep2_out(bytes([0x05, 0x30, 4, 1, 0x04]))
    assert hit == 0x20000D44 and ch == 2 and stop_rf == bytes([0x03, 0x0F, 0, 0, 0, 0, 0, 0, 0])
    assert env.sim.r8(0x2000E007) == 3  # GIP_ST_SLEEP
    env.uptime_ms = 1000
    env.loop_tick()  # ACK
    assert len(env.ep1_tx) == 1 and env.ep1_tx[0][0] == 0x01 and env.ep1_tx[0][5] == 0x05
    env.ep1_tx.clear()
    env.build_input(rf_gip)
    env.uptime_ms = 2000
    env.loop_tick()
    assert env.ep1_tx == []

    # 7b. 0x05 0x01 Sleep also stops rumble & enters GIP_ST_SLEEP
    env.ep2_out(bytes([0x05, 0x30, 5, 1, 0x00]))  # back to ACTIVE
    assert env.sim.r8(0x2000E007) == 2
    hit, ch, stop_rf1 = env.ep2_out(bytes([0x05, 0x30, 6, 1, 0x01]))
    assert hit == 0x20000D44 and ch == 2 and stop_rf1 == bytes([0x03, 0x0F, 0, 0, 0, 0, 0, 0, 0])
    assert env.sim.r8(0x2000E007) == 3

    # 7c. Switch to IDLE (207D, RAM_USB_MODE=5) resets GIP state and stops rumble without touching EP1 or rx_log
    env.ep2_out(bytes([0x05, 0x30, 7, 1, 0x00]))
    env.build_input(rf_gip)
    rx_log_before = env.sim.read_bytes(0x2000E028, 8)
    env.ep1_tx.clear()
    env.rf_enqueued.clear()
    env.sim.w32(0x20008294, 5)
    env.uptime_ms = 2500
    env.loop_tick()
    assert env.ep1_tx == [] and env.sim.r8(0x2000E007) == 0 and env.sim.r8(0x2000E005) == 0
    assert env.rf_enqueued == [(2, 1, bytes([0x03, 0x0F, 0, 0, 0, 0, 0, 0, 0]))]
    assert env.sim.read_bytes(0x2000E028, 8) == rx_log_before
    env.sim.w32(0x20008294, 3)

    # 8. Hotkey edge cases: same-mode X skips df_erase; df_erase failure latches state=3 without rumble/reboot
    env.tmos_tasks.clear()
    env.rf_enqueued.clear()
    env.df_erase_calls = 0
    hk_same = 0x0C01 | 0x0010  # Menu + LB + RB + X (already mode 2)
    env.sim.w32(0x2000E000, hk_same)
    env.uptime_ms = 3000
    env.loop_tick()
    env.uptime_ms = 4000
    env.loop_tick()
    assert env.df_erase_calls == 0 and env.tmos_tasks == [] and env.rf_enqueued == []

    hk_xinput = 0x0C01 | 0x2000  # Menu + LB + RB + A (mode 0)
    env.df_erase_ret = 1
    env.sim.w32(0x2000E000, hk_xinput)
    env.uptime_ms = 5000
    env.loop_tick()
    env.uptime_ms = 5850
    env.loop_tick()
    assert env.df_erase_calls == 1 and env.sim.r8(0x2000E00E) == 3  # latched failure
    assert env.rf_enqueued == [] and env.tmos_tasks == []
    # Holding >1200ms must NOT retry erase while buttons stay held
    env.uptime_ms = 8000
    env.loop_tick()
    env.uptime_ms = 9000
    env.loop_tick()
    assert env.df_erase_calls == 1 and env.sim.r8(0x2000E00E) == 3
    # Releasing clears latch to 0
    env.sim.w32(0x2000E000, 0)
    env.uptime_ms = 9100
    env.loop_tick()
    assert env.sim.r8(0x2000E00E) == 0 and env.tmos_tasks == []
    env.df_erase_ret = 0

    # Extra button (Y) must not trigger hotkey
    env.sim.w32(0x2000E000, hk_xinput | (1 << 5))
    env.uptime_ms = 9200
    env.loop_tick()
    env.uptime_ms = 10100
    env.loop_tick()
    assert env.sim.r8(0x2000E00E) == 0 and env.tmos_tasks == []

    # Successful hotkey Menu + LB + RB + A (800ms hold -> release) saves mode 0, vibrates, schedules TMOS evt 4
    env.sim.w32(0x2000E000, hk_xinput)
    env.uptime_ms = 10000
    env.loop_tick()
    env.uptime_ms = 10850
    env.loop_tick()
    assert cli.read_adapter_config() == (0, 0)
    assert len(env.rf_enqueued) == 1 and env.rf_enqueued[0] == (2, 1, bytes([0x03, 0x03, 0, 0, 60, 60, 8, 0, 0]))
    assert env.tmos_tasks == []
    env.sim.w32(0x2000E000, 0)
    env.uptime_ms = 10900
    env.loop_tick()
    assert env.tmos_tasks == [(7, 4, 80)]
    assert env.sim.r8(0x2000E00E) == 4

    # 9. HOOK_RESET drops GIP session back to GIP_ST_OFF and stops rumble in loop_tick (not ISR)
    env.call_set_config(1)
    env.ep2_out(bytes([0x05, 0x30, 8, 1, 0x00]))
    assert env.sim.r8(0x2000E007) == 2
    env.rf_enqueued.clear()
    env.call_usb_reset()
    assert env.rf_enqueued == []
    env.uptime_ms = 11000
    env.loop_tick()
    assert env.sim.r8(0x2000E005) == 0 and env.sim.r8(0x2000E007) == 0
    assert env.rf_enqueued == [(2, 1, bytes([0x03, 0x0F, 0, 0, 0, 0, 0, 0, 0]))]

    # H5 (adapter): transient read failure on slot A, slot B, both slots, and legacy slot 32
    for fail_mode in ("both", "A", "B"):
        env_h5 = AdapterV2Env(fw_ad)
        cli_h5 = VendorHidClient(SimAdapterTransport(env_h5), route=ROUTE_LOCAL)
        env_h5.boot()
        cli_h5.set_adapter_mode(1, flags=0)  # A: seq=1, mode=1
        cli_h5.set_adapter_mode(2, flags=0)  # B: seq=2, mode=2
        if fail_mode == "both":
            env_h5.df_read_ret = 1
        elif fail_mode == "A":
            env_h5.df_read_fail_offs = {0x400}
        else:
            env_h5.df_read_fail_offs = {0x500}
        env_h5.boot()
        erases_before = env_h5.df_erase_calls
        try:
            cli_h5.set_adapter_mode(1, flags=0)
            raise AssertionError(f"Expected H5 refusal while read fails ({fail_mode})")
        except OSError:
            assert env_h5.df_erase_calls == erases_before
        env_h5.df_read_ret = 0
        env_h5.df_read_fail_offs.clear()
        if fail_mode == "both":
            assert cli_h5.read_adapter_config() == (2, 0)
        cli_h5.set_adapter_mode(1, flags=0)
        assert cli_h5.read_adapter_config() == (1, 0)
        env_h5.boot()
        assert cli_h5.get_info().active_profile == 1 and cli_h5.read_adapter_config() == (1, 0)

    # H5 (adapter legacy slot 32 I/O failure): refuses save while unreadable, recovers flags on retry
    env_leg = AdapterV2Env(fw_ad)
    cli_leg = VendorHidClient(SimAdapterTransport(env_leg), route=ROUTE_LOCAL)
    leg_body = struct.pack("<H4B", 0x4441, 1, 8, 2, 0x04)  # Mode 2, 250 Hz
    env_leg.dataflash[32:40] = leg_body + struct.pack("<H", crc16_modbus(leg_body))
    env_leg.df_read_fail_offs = {32}
    env_leg.boot()
    assert env_leg.sim.r8(0x2000814A) == 1  # persist_io_err set
    try:
        cli_leg.set_adapter_mode(1, flags=0)
        raise AssertionError("Expected refusal while legacy slot 32 read fails")
    except OSError:
        assert env_leg.df_erase_calls == 0
    env_leg.df_read_fail_offs.clear()
    # Hotkey to mode 2 -> syncs legacy (already mode 2 + flags 0x04), no erase needed
    env_leg.sim.w32(0x2000E000, 0x0C01 | 0x0010)  # Menu + LB + RB + X (mode 2)
    env_leg.uptime_ms = 1000
    env_leg.loop_tick()
    env_leg.uptime_ms = 1850
    env_leg.loop_tick()
    assert env_leg.df_erase_calls == 0 and cli_leg.read_adapter_config() == (2, 0x04)

    # M2: GIP 0x05/0x04 immediately after SET_CONFIGURATION(1); stale 0x05/0x04 ignored after SET_CONFIGURATION(0)/USB_RESET
    env_m2 = AdapterV2Env(fw_ad)
    cli_m2 = VendorHidClient(SimAdapterTransport(env_m2), route=ROUTE_LOCAL)
    env_m2.boot()
    cli_m2.set_adapter_mode(2, flags=0)
    env_m2.boot()
    env_m2.call_set_config(1)
    env_m2.ep1_tx.clear()
    env_m2.ep2_out(bytes([0x05, 0x30, 1, 1, 0x00]))
    env_m2.ep2_out(bytes([0x04, 0x20, 2, 0x00]))
    assert env_m2.sim.r8(0x2000E007) == 2
    env_m2.uptime_ms = 200
    env_m2.loop_tick()
    assert env_m2.sim.r8(0x2000E007) == 2
    assert len(env_m2.ep1_tx) == 1 and env_m2.ep1_tx[0][0] == 0x01 and env_m2.ep1_tx[0][5] == 0x05
    for _ in range(5):
        env_m2.loop_tick()
    assert len(env_m2.ep1_tx) == 6 and env_m2.ep1_tx[-1][:2] == bytes([0x04, 0xB0])

    for drop_fn in (lambda: env_m2.call_set_config(0), env_m2.call_usb_reset):
        env_m2.call_set_config(1)
        env_m2.ep2_out(bytes([0x05, 0x30, 1, 1, 0x00]))
        drop_fn()
        env_m2.ep1_tx.clear()
        env_m2.ep2_out(bytes([0x05, 0x30, 2, 1, 0x00]))
        env_m2.ep2_out(bytes([0x04, 0x20, 3, 0x00]))
        assert env_m2.sim.r8(0x2000E007) == 0  # GIP_ST_OFF
        assert env_m2.sim.r8(0x2000E00C) == env_m2.sim.r8(0x2000E00D)  # no ACK queued
        assert env_m2.sim.r8(0x2000E050) == 0  # desc_active == 0
        env_m2.uptime_ms += 50
        env_m2.loop_tick()
        assert env_m2.ep1_tx == [] and env_m2.sim.r8(0x2000E007) == 0

    # M3: 0x09 rumble rejected in OFF, WAIT_HOST, and Sleep; works again after Wake
    rmb_pkt = bytes([0x09, 0x00, 4, 0x09, 0x00, 0x0F, 80, 80, 80, 80, 32, 0, 0])
    assert env_m2.sim.r8(0x2000E007) == 0  # OFF
    assert env_m2.ep2_out(rmb_pkt)[0] == SENTINEL
    env_m2.call_set_config(1)
    assert env_m2.ep2_out(rmb_pkt)[0] == SENTINEL  # WAIT_HOST
    assert env_m2.sim.r8(0x2000E007) == 1
    env_m2.ep2_out(bytes([0x05, 0x30, 5, 1, 0x00]))  # ACTIVE
    assert env_m2.ep2_out(rmb_pkt)[:2] == (0x20000D44, 2)
    assert env_m2.ep2_out(bytes([0x05, 0x30, 6, 1, 0x04]))[:2] == (0x20000D44, 2)  # SLEEP + stop
    assert env_m2.sim.r8(0x2000E007) == 3
    assert env_m2.ep2_out(rmb_pkt)[0] == SENTINEL  # rejected in SLEEP
    env_m2.ep2_out(bytes([0x05, 0x30, 7, 1, 0x00]))  # Wake -> ACTIVE
    assert env_m2.ep2_out(rmb_pkt)[:2] == (0x20000D44, 2)

    # M4: hotkey triggers reboot even when target mode is already saved (active=2, saved=0) without re-erasing flash
    cli_m2.set_adapter_mode(0, flags=0)
    assert cli_m2.get_info().active_profile == 2 and cli_m2.read_adapter_config() == (0, 0)
    env_m2.df_erase_calls = 0
    env_m2.rf_enqueued.clear()
    env_m2.tmos_tasks.clear()
    env_m2.sim.w32(0x2000E000, 0x0C01 | 0x2000)  # Menu + LB + RB + A (mode 0)
    env_m2.uptime_ms = 5000
    env_m2.loop_tick()
    env_m2.uptime_ms = 5850
    env_m2.loop_tick()
    assert env_m2.df_erase_calls == 0
    assert len(env_m2.rf_enqueued) == 1 and env_m2.rf_enqueued[0][2] == bytes([0x03, 0x03, 0, 0, 60, 60, 8, 0, 0])
    env_m2.sim.w32(0x2000E000, 0)
    env_m2.uptime_ms = 5900
    env_m2.loop_tick()
    assert env_m2.tmos_tasks == [(7, 4, 80)] and env_m2.sim.r8(0x2000E00E) == 4
    print("[PASS] Stage 2 adapter fixes (H5 A/B/both/legacy, M2 SET_CFG/RESET, M3 OFF/WAIT/Sleep rumble, M4 hotkey)")

    # Simulate flashing the 48-sector Adapter v2.1 .dat through BootloaderClient
    hdr_ad, _ = decrypt_dat(find_adapter_dat(None), load_seed_table())
    enc_ad = encrypt_dat(hdr_ad, fw_ad, load_seed_table())
    assert struct.unpack_from("<I", enc_ad, 8)[0] == 0x30000
    bl_tr = MockBootloaderTransport(busy_polls=0)
    bl_cli = BootloaderClient(bl_tr, sleep_fn=lambda _: None)
    sec = DatSection(102, 0x6000, len(fw_ad), 0x2069, 0, 79, 0, enc_ad[28:])
    stats = bl_cli.flash_sections([sec])
    assert stats["written_sectors"] == 48 and stats["total_bytes"] == 0x30000
    assert bl_tr.flash[0x6000 : 0x6000 + 0x30000] == enc_ad[28:] and bl_tr.finished
    print("[PASS] Adapter v2.1 (XInput/0B22/GIP 0B00 + XGIP10 + Hotkey + A/B 0x400/0x500 + 48-sector flash + E2E GP<->AD)")


if __name__ == "__main__":
    run_all()
