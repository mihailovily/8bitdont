import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config_proto import ROUTE_LOCAL, VendorHidClient
from core.flasher import HidTransport
from patch_adapter import apply_adapter_dumper, find_adapter_dat
from r79_tool import decrypt_dat, load_seed_table
from tests.test_patch_sim import RV32Sim, SENTINEL, SP_INIT

AD_GP = 0x20008A38


class AdapterRV32Sim(RV32Sim):
    def reset_ram(self):
        self.ram[:] = b"\x00" * len(self.ram)
        self.ram[0:0x7D74] = self.flash[0x0004:0x7D78]
        self.ram[0x7D74:0x83C0] = self.flash[0x2ABAC:0x2B1F8]


class AdapterEnv:
    def __init__(self, fw: bytes):
        self.sim = AdapterRV32Sim(fw)
        self.dataflash = bytearray(b"\xFF" * 1024)
        self.df_read_ret = 0
        self.usb_rsps: list[tuple[int, bytes]] = []

    def _mock_df_read(self):
        # Mock validates dst alignment; real CH585 DataFlash off/n alignment rules remain a Gate B hardware check.
        assert self.sim.x[13] == 0
        off, dst, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (dst & 3) == 0, f"Unaligned adapter DataFlash read dst: 0x{dst:08X}"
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


if __name__ == "__main__":
    run_all()
