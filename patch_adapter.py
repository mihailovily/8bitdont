import argparse
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

from patch_xbox_ble import _write_chunks, calc_checksums, publish_verified_pair
from r79_tool import decrypt_dat, encrypt_dat, fix_checksums, load_seed_table

ROOT = Path(__file__).resolve().parent
DEFAULT_AD_DAT = "Ultimate_3C_Plus_Adapter_r79_V1.02.dat"
AD_DUMPER_BLOB = ROOT / "patches" / "ad_dumper_blob.json"
AD_V2_BLOB = ROOT / "patches" / "ad_v2_blob.json"


def load_ad_dumper_blob(
    path: Path = AD_DUMPER_BLOB,
    build_hint: str = "csrc/build_ad_dumper.py",
    expected_format: int = 3,
) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Missing adapter blob: {path} (run python {build_hint})")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("target") != "3c_plus_ad_r79_v1.02" or raw.get("format") != expected_format:
        raise ValueError(
            f"Unexpected adapter blob metadata in {path}: "
            f"target={raw.get('target')!r}, format={raw.get('format')!r} (expected format={expected_format})"
        )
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
    target_size = blob["image_size"]
    if target_size > len(buf):
        buf[len(orig_bin) - 4 : len(orig_bin)] = b"\xFF" * 4
        buf.extend(b"\xFF" * (target_size - len(buf)))
    _write_chunks(buf, blob["chunks"])
    return fix_checksums(bytes(buf))


def apply_adapter_v2(orig_bin: bytes, blob_path: Path = AD_V2_BLOB) -> bytes:
    blob = load_ad_dumper_blob(blob_path, build_hint="csrc/build_ad_v2.py", expected_format=2)
    if len(orig_bin) != 176640:
        raise ValueError(f"Unexpected stock adapter image size: {len(orig_bin)} != 176640")
    checks = [
        ("Active mode == 2 (0x2B0B4)", orig_bin[0x2B0B4] == 0x02),
        ("Mode check (0x02632)",       orig_bin[0x02632:0x0263A] == bytes.fromhex("83c7418405476399")),
        ("HOOK_BOOT (0x02660)",        orig_bin[0x02660:0x02668] == bytes.fromhex("97e000e0e780e003")),
        ("HOOK_MSOS (0x02868)",        orig_bin[0x02868:0x0287C] == bytes.fromhex("1146639ac700c1476313f71e97d702e09387074e")),
        ("HOOK_EP0 (0x02AE6)",         orig_bin[0x02AE6:0x02AFA] == bytes.fromhex("3c31834925001947a207b3e93701a183138401a9")),
        ("HOOK_SETCFG (0x02C90)",      orig_bin[0x02C90:0x02C98] == bytes.fromhex("97e000e0e780a0aa")),
        ("HOOK_RESET (0x02E32)",       orig_bin[0x02E32:0x02E3A] == bytes.fromhex("17e300e067008390")),
        ("USB epilogue (0x03462)",     orig_bin[0x03462:0x0346A] == bytes.fromhex("f6406644d6444649")),
        ("HOOK_USB (0x0348E)",         orig_bin[0x0348E:0x034A0] == bytes.fromhex("13077007e398e7fc01468145130570072daa")),
        ("HOOK_VAL (0x03898)",         orig_bin[0x03898:0x038AC] == bytes.fromhex("d14701456318f6009c2189e78831311513351500")),
        ("HOOK_LOOP (0x03B88)",        orig_bin[0x03B88:0x03B92] == bytes.fromhex("b240014541016ff03fc3")),
        ("HOOK_EP2 (0x03BAA)",         orig_bin[0x03BAA:0x03BB2] == bytes.fromhex("85466317d6021421")),
        ("HOOK_IN (0x03CDE)",          orig_bin[0x03CDE:0x03CE8] == bytes.fromhex("397122dc2e8426da5146")),
        ("df_read sig (0x0A7A4)",      orig_bin[0x0A7A4:0x0A7AC] == bytes.fromhex("aa872e8589eab286")),
        ("send_vendor_rsp (0x0AADA)",  orig_bin[0x0AADA:0x0AAE2] == bytes.fromhex("1d71a2cca6cacac8")),
    ]
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise ValueError("Adapter v1.02 v2-signature mismatch: " + ", ".join(failed))

    buf = bytearray(orig_bin)
    target_size = blob["image_size"]
    if target_size > len(buf):
        buf[len(orig_bin) - 4 : len(orig_bin)] = b"\xFF" * 4
        buf.extend(b"\xFF" * (target_size - len(buf)))
    _write_chunks(buf, blob["chunks"])
    return fix_checksums(bytes(buf))


def find_adapter_dat(explicit: str | None = None) -> Path:
    val = explicit or os.environ.get("EIGHTBITDONT_AD_DAT")
    if val:
        p = Path(val)
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.is_file():
            raise FileNotFoundError(f"Adapter firmware not found: {p}")
        return p
    for cand in (ROOT / "firmware" / DEFAULT_AD_DAT, ROOT / DEFAULT_AD_DAT):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"{DEFAULT_AD_DAT} not found in firmware/ or repo root")


def patch_adapter_file(
    dat_path: Path,
    profile: str = "v2",
    output_dir: Path | None = None,
) -> Path:
    raw_in = dat_path.read_bytes()
    if len(raw_in) < 28:
        raise ValueError("Truncated adapter .dat header")
    ver, addr, plen, pid, _, rev, _ = struct.unpack_from("<7I", raw_in, 0)
    if (ver, addr, pid, rev, plen) != (102, 0x6000, 0x2069, 79, 176640):
        raise ValueError(
            f"Expected 3C+ adapter v1.02 (addr=0x6000, PID=0x2069, r79, 176640B), "
            f"got v{ver/100:.2f} addr=0x{addr:X} PID=0x{pid:04X} r{rev} {plen}B"
        )
    seed = load_seed_table()
    hdr, orig_bin = decrypt_dat(dat_path, seed)

    _, cs1_s, cs1_c, cs2_s, cs2_c = calc_checksums(orig_bin)
    if cs1_s != cs1_c or cs2_s != cs2_c:
        raise ValueError("Corrupt input adapter checksums")

    if profile == "v2":
        patched = apply_adapter_v2(orig_bin)
        suffix = "_Switchable0B22"
    else:
        patched = apply_adapter_dumper(orig_bin)
        suffix = "_Dumper0xAE"
    _, pcs1_s, pcs1_c, pcs2_s, pcs2_c = calc_checksums(patched)
    if pcs1_s != pcs1_c or pcs2_s != pcs2_c:
        raise RuntimeError(
            f"Post-patch adapter checksum verification failed: "
            f"CS1 {pcs1_s:08X}!={pcs1_c:08X}, CS2 {pcs2_s:08X}!={pcs2_c:08X}"
        )

    out_hdr = bytearray(hdr)
    if len(patched) != len(orig_bin):
        struct.pack_into("<I", out_hdr, 8, len(patched))
    out_hdr = bytes(out_hdr)

    dest_dir = output_dir if output_dir is not None else dat_path.parent
    out_dat = dest_dir / f"{dat_path.stem}{suffix}.dat"
    out_bin = dest_dir / f"{dat_path.stem}{suffix}.bin"
    enc = encrypt_dat(out_hdr, patched, seed)

    def _verify_pair(tmp_dat: Path, tmp_bin: Path) -> None:
        rt_hdr, rt_bin = decrypt_dat(tmp_dat, seed)
        if rt_hdr != out_hdr or rt_bin != patched:
            raise RuntimeError("Adapter round-trip mismatch")
        _, r1s, r1c, r2s, r2c = calc_checksums(rt_bin)
        if r1s != r1c or r2s != r2c:
            raise RuntimeError("Adapter post-write checksum mismatch")
        if tmp_bin.read_bytes() != patched:
            raise RuntimeError("Adapter .bin verification mismatch")

    publish_verified_pair(out_dat, enc, out_bin, patched, _verify_pair)
    sha = hashlib.sha256(enc).hexdigest()[:16]
    print(f"[OK] {out_dat.name} ({len(enc)} B, sha256:{sha}...) | CS1={pcs1_s:08X} CS2={pcs2_s:08X}")
    return out_dat


def main() -> None:
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ 2.4G Adapter Patcher")
    parser.add_argument("-i", "--input", help="Path to stock adapter .dat")
    parser.add_argument("-p", "--profile", choices=("dumper", "v2"), default="v2")
    parser.add_argument("-o", "--output-dir", type=Path, help="Directory to write patched .dat/.bin outputs")
    args = parser.parse_args()

    dat_path = find_adapter_dat(args.input)
    patch_adapter_file(dat_path, profile=args.profile, output_dir=args.output_dir)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
