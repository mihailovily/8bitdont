import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, encrypt_dat, load_seed_table

DEFAULT_DAT = "Ultimate_3C_Plus_Adapter_r79_V1.02.dat"


def find_adapter_dat(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        return p if p.is_absolute() else (Path.cwd() / p)
    for cand in (ROOT / "firmware" / DEFAULT_DAT, ROOT / DEFAULT_DAT):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"{DEFAULT_DAT} not found in firmware/ or repo root")


def dump_hex(buf: bytes, start_va: int) -> None:
    for i in range(0, len(buf), 16):
        print(f"  {start_va + i:08X}: {buf[i : i + 16].hex(' ')}")


def decode_jal(va: int, ins: int) -> int | None:
    if (ins & 0x7F) != 0x6F:
        return None
    imm = (
        (((ins >> 31) & 1) << 20)
        | (((ins >> 12) & 0xFF) << 12)
        | (((ins >> 20) & 1) << 11)
        | (((ins >> 21) & 0x3FF) << 1)
    )
    if imm & (1 << 20):
        imm -= 1 << 21
    return (va + imm) & 0xFFFFFFFF


def main() -> None:
    dat_path = find_adapter_dat(sys.argv[1] if len(sys.argv) > 1 else None)
    seed = load_seed_table()
    orig = dat_path.read_bytes()
    hdr, dec = decrypt_dat(dat_path, seed)

    ver, base_addr, plen, pid, beta, rev, rsv = struct.unpack_from("<7I", hdr, 0)
    img_end = struct.unpack_from("<I", dec, 0x14)[0]
    cs1_file = struct.unpack_from("<I", dec, img_end)[0] if 0x18 <= img_end <= len(dec) - 8 else None
    cs1_calc = sum(dec[:img_end]) & 0xFFFFFFFF if cs1_file is not None else None
    cs2_file = struct.unpack_from("<I", dec, len(dec) - 4)[0]
    cs2_calc = sum(dec[:-4]) & 0xFFFFFFFF
    rt_ok = encrypt_dat(hdr, dec, seed) == orig

    ok = cs1_file is not None and cs1_file == cs1_calc and cs2_file == cs2_calc and rt_ok
    out_bin = (ROOT / "firmware" / "3c_plus_ad.bin") if (ROOT / "firmware").is_dir() else (ROOT / "3c_plus_ad.bin")
    if ok:
        out_bin.write_bytes(dec)

    print(f"=== Header & Integrity ({dat_path.name}) ===")
    print(f"  ver=v{ver/100:.2f} rev=r{rev} PID=0x{pid:04X} beta={beta} rsv=0x{rsv:X}")
    print(f"  base_addr=0x{base_addr:08X} payload={plen} B (0x{plen:X}, {plen/4096:.2f} sectors)")
    cs1_s = "None" if cs1_file is None else f"{cs1_file:08X}"
    cs1_c = "None" if cs1_calc is None else f"{cs1_calc:08X}"
    print(f"  img_end=0x{img_end:05X} | CS1={cs1_s}=={cs1_c} ({cs1_file is not None and cs1_file==cs1_calc})")
    print(f"  CS2={cs2_file:08X}=={cs2_calc:08X} ({cs2_file==cs2_calc}) | roundtrip={rt_ok}")
    tail = dec[img_end + 4 : len(dec) - 4]
    ff_cnt = sum(1 for b in tail if b == 0xFF)
    print(f"  tail [0x{img_end + 4:05X}..0x{len(dec) - 4:05X}): {len(tail)} B ({ff_cnt} B are 0xFF)")
    if ok:
        print(f"  saved -> {out_bin}")
    else:
        print("  NOT saved (integrity check failed)")

    print("\n=== Entry (offset 0x0000..0x0040) ===")
    dump_hex(dec[:0x40], base_addr)

    ins0 = struct.unpack_from("<I", dec, 0)[0]
    entry_va = decode_jal(base_addr, ins0)
    if entry_va is not None and base_addr <= entry_va < base_addr + len(dec):
        eoff = entry_va - base_addr
        print(f"\n=== RV32 _start @ VA 0x{entry_va:08X} (file 0x{eoff:05X}, 192B) ===")
        dump_hex(dec[eoff : eoff + 0xC0], entry_va)

    print("\n=== USB Device Descriptors ===")
    for i in range(len(dec) - 18):
        if dec[i] == 0x12 and dec[i + 1] == 0x01 and dec[i + 3] in (1, 2) and dec[i + 7] in (8, 16, 32, 64):
            vid, dpid, bcd = struct.unpack_from("<HHH", dec, i + 8)
            if vid in (0x2DC8, 0x045E, 0x054C, 0x057E, 0x1A86) or dpid in (0x2069, 0x2065, 0x2066, 0x028E):
                print(f"  file 0x{i:05X} (VA 0x{base_addr+i:08X}): VID:PID={vid:04X}:{dpid:04X} bcdDev=0x{bcd:04X}")
                print(f"    {dec[i : i + 18].hex(' ')}")

    print("\n=== USB Config Descriptors ===")
    for i in range(len(dec) - 18):
        if dec[i] == 0x09 and dec[i + 1] == 0x02:
            tlen = struct.unpack_from("<H", dec, i + 2)[0]
            nif, cfgv, attrs, maxp = dec[i + 4], dec[i + 5], dec[i + 7], dec[i + 8]
            if 18 <= tlen <= 256 and 1 <= nif <= 4 and cfgv == 1 and (attrs & 0x80) and 0 < maxp <= 250:
                if i + tlen <= len(dec) and dec[i + 9] == 0x09 and dec[i + 10] == 0x04:
                    print(f"  file 0x{i:05X} (VA 0x{base_addr+i:08X}): total={tlen}B ifaces={nif} maxPower={maxp*2}mA")
                    dump_hex(dec[i : i + tlen], base_addr + i)

    print("\n=== USB UTF-16LE String Descriptors ===")
    seen_u16 = set()
    for i in range(len(dec) - 6):
        blen, dtype = dec[i], dec[i + 1]
        if dtype == 0x03 and 6 <= blen <= 126 and (blen % 2 == 0) and i + blen <= len(dec):
            chunk = dec[i + 2 : i + blen]
            if all(0x20 <= chunk[j] <= 0x7E and chunk[j + 1] == 0 for j in range(0, len(chunk), 2)):
                s = chunk[::2].decode("ascii")
                if s not in seen_u16:
                    seen_u16.add(s)
                    print(f"  file 0x{i:05X}: {s!r}")

    print("\n=== Notable ASCII Strings (len >= 6) ===")
    seen = set()
    for m in re.finditer(rb"[A-Za-z0-9_./:+ -]{6,64}", dec):
        s = m.group().decode("ascii").strip()
        if len(s) >= 6 and sum(c.isalpha() for c in s) >= 4 and s not in seen:
            seen.add(s)
            print(f"  file 0x{m.start():05X}: {s!r}")
            if len(seen) >= 40:
                break


if __name__ == "__main__":
    main()