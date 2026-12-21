import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from patch_xbox_ble import _write_chunks, calc_checksums
from r79_tool import decrypt_dat, encrypt_dat, fix_checksums, load_seed_table

ROOT = Path(__file__).resolve().parent
DEFAULT_AD_DAT = "Ultimate_3C_Plus_Adapter_r79_V1.02.dat"
AD_DUMPER_BLOB = ROOT / "patches" / "ad_dumper_blob.json"


def load_ad_dumper_blob(path: Path = AD_DUMPER_BLOB) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Missing adapter dumper blob: {path} (run python csrc/build_ad_dumper.py)")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "image_size": raw["image_size"],
        "chunks": [
            {
                "name": c["name"],
                "va": int(c["va"], 16),
                "file_off": int(c["file_off"], 16),
                "data": bytes.fromhex(c["data"]),
            }
            for c in raw["chunks"]
        ],
    }


def apply_adapter_dumper(orig_bin: bytes, blob_path: Path = AD_DUMPER_BLOB) -> bytes:
    blob = load_ad_dumper_blob(blob_path)
    if len(orig_bin) != blob["image_size"]:
        raise ValueError(f"Unexpected adapter image size: {len(orig_bin)} != {blob['image_size']}")
    checks = [
        ("Active mode == 2 (0x2B0B4)", orig_bin[0x2B0B4] == 0x02),
        ("Mode check (0x02632)",       orig_bin[0x02632:0x0263A] == bytes.fromhex("83c7418405476399")),
        ("USB epilogue (0x03462)",     orig_bin[0x03462:0x0346A] == bytes.fromhex("f6406644d6444649")),
        ("USB 0x77 slot (0x0348E)",    orig_bin[0x0348E:0x034A0] == bytes.fromhex("13077007e398e7fc01468145130570072daa")),
        ("df_read sig (0x0A7A4)",      orig_bin[0x0A7A4:0x0A7AC] == bytes.fromhex("aa872e8589eab286")),
        ("Dead HidEmu (0x0A97E)",      orig_bin[0x0A97E:0x0A982] == bytes.fromhex("01111705")),
        ("send_vendor_rsp (0x0AADA)",  orig_bin[0x0AADA:0x0AAE2] == bytes.fromhex("1d71a2cca6cacac8")),
    ]
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise ValueError("Adapter v1.02 signature mismatch: " + ", ".join(failed))

    buf = bytearray(orig_bin)
    _write_chunks(buf, blob["chunks"])
    return fix_checksums(bytes(buf))


def find_adapter_dat(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.is_file():
            raise FileNotFoundError(f"Adapter firmware not found: {p}")
        return p
    for cand in (ROOT / "firmware" / DEFAULT_AD_DAT, ROOT / DEFAULT_AD_DAT):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"{DEFAULT_AD_DAT} not found in firmware/ or repo root")


def main() -> None:
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ 2.4G Adapter Patcher")
    parser.add_argument("-i", "--input", help="Path to stock adapter .dat")
    parser.add_argument("-p", "--profile", choices=("dumper",), default="dumper")
    args = parser.parse_args()

    dat_path = find_adapter_dat(args.input)
    seed = load_seed_table()
    hdr, orig_bin = decrypt_dat(dat_path, seed)
    ver, addr, plen, pid, _, rev, _ = struct.unpack_from("<7I", hdr, 0)
    if pid != 0x2069 or rev != 79 or plen != 176640:
        raise ValueError(f"Expected 3C+ adapter firmware (PID=0x2069, r79, 176640B), got PID=0x{pid:04X}, r{rev}, {plen}B")

    _, cs1_s, cs1_c, cs2_s, cs2_c = calc_checksums(orig_bin)
    if cs1_s != cs1_c or cs2_s != cs2_c:
        raise ValueError("Corrupt input adapter checksums")

    patched = apply_adapter_dumper(orig_bin)
    _, pcs1_s, pcs1_c, pcs2_s, pcs2_c = calc_checksums(patched)
    if pcs1_s != pcs1_c or pcs2_s != pcs2_c:
        raise RuntimeError(
            f"Post-patch adapter checksum verification failed: "
            f"CS1 {pcs1_s:08X}!={pcs1_c:08X}, CS2 {pcs2_s:08X}!={pcs2_c:08X}"
        )

    out_dat = dat_path.with_name(f"{dat_path.stem}_Dumper0xAE.dat")
    out_bin = dat_path.with_name(f"{dat_path.stem}_Dumper0xAE.bin")
    enc = encrypt_dat(hdr, patched, seed)
    out_dat.write_bytes(enc)
    out_bin.write_bytes(patched)

    rt_hdr, rt_bin = decrypt_dat(out_dat, seed)
    if rt_hdr != hdr or rt_bin != patched:
        raise RuntimeError("Adapter round-trip mismatch")
    sha = hashlib.sha256(enc).hexdigest()[:16]
    print(f"[OK] {out_dat.name} ({len(enc)} B, sha256:{sha}...) | CS1={pcs1_s:08X} CS2={pcs2_s:08X}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
