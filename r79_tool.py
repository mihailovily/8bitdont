import struct, json, sys
from pathlib import Path

DEFAULT_MASKS = Path(__file__).resolve().parent / "r79_masks.json"


def rotr(x, r):
    r &= 31
    x &= 0xFFFFFFFF
    return ((x >> r) | (x << (32 - r))) & 0xFFFFFFFF if r else x

def dechain(w):
    return [w[i] if i == 0 else w[i] ^ rotr(w[i - 1], 18) for i in range(128)]

def chain(dc):
    c = [dc[0]]
    for i in range(1, 128):
        c.append(dc[i] ^ rotr(c[i - 1], 18))
    return c

def cnt(b, p):
    return ((b * 0x04204200 + (b >> 6)) + p * 0x59505805) & 0xFFFFFFFF

def load_seed_table(path=None):
    p = Path(path) if path is not None else DEFAULT_MASKS
    raw_masks = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw_masks, list) or len(raw_masks) != 256:
        got = len(raw_masks) if isinstance(raw_masks, list) else type(raw_masks).__name__
        raise ValueError(f"r79 mask table must contain 256 entries, got {got}")
    masks = []
    for idx, x in enumerate(raw_masks):
        if not isinstance(x, str):
            raise ValueError(f"r79 mask entry {idx} must be a hex string, got {type(x).__name__}")
        val = int(x, 16)
        if not (0 <= val <= 0xFFFFFFFF):
            raise ValueError(f"r79 mask entry {idx} out of u32 range: {x!r}")
        masks.append(val)
    return [m >> 16 for m in masks]

def block_mask(b, seed):
    e = (b + (b >> 8)) & 0xFF
    lo_idx = ((b & 0x80) | (e & 0x7F)) ^ 0xF9
    return (seed[e] << 16) | seed[lo_idx]

def decrypt_payload(payload: bytes, seed) -> bytes:
    if len(payload) == 0 or len(payload) % 512:
        raise ValueError(f"r79 payload must be a non-empty multiple of 512 bytes, got {len(payload)}")
    out = bytearray()
    for b in range(len(payload) // 512):
        w = struct.unpack('<128I', payload[b*512:(b+1)*512])
        dc = dechain(w)
        M = block_mask(b, seed)
        p = [dc[i] ^ cnt(b, i) ^ rotr(M, 17 * i) for i in range(128)]
        out.extend(struct.pack('<128I', *p))
    return bytes(out)

def decrypt_dat(dat_path, seed):
    raw = Path(dat_path).read_bytes()
    if len(raw) < 28:
        raise ValueError("Truncated r79 header")
    hdr, payload = raw[:28], raw[28:]
    payload_len = struct.unpack_from('<I', hdr, 8)[0]
    if payload_len != len(payload):
        raise ValueError(f"r79 payload length mismatch: header={payload_len}, actual={len(payload)}")
    return hdr, decrypt_payload(payload, seed)

def fix_checksums(bin_data):
    if len(bin_data) < 0x20:
        raise ValueError("Firmware image too short")
    buf = bytearray(bin_data)
    img_end = struct.unpack('<I', buf[0x14:0x18])[0]
    if not (0x18 <= img_end <= len(buf) - 8):
        raise ValueError(f"Invalid image checksum offset: 0x{img_end:x}")
    cs1 = sum(buf[:img_end]) & 0xFFFFFFFF
    struct.pack_into('<I', buf, img_end, cs1)
    cs2 = sum(buf[:-4]) & 0xFFFFFFFF
    struct.pack_into('<I', buf, len(buf) - 4, cs2)
    return bytes(buf)

def encrypt_dat(hdr, bin_data, seed):
    if len(hdr) != 28:
        raise ValueError(f"r79 header must be 28 bytes, got {len(hdr)}")
    if len(bin_data) == 0 or len(bin_data) % 512:
        raise ValueError(f"Firmware image must be a non-empty multiple of 512 bytes, got {len(bin_data)}")
    out = bytearray(hdr)
    struct.pack_into('<I', out, 8, len(bin_data))
    for b in range(len(bin_data) // 512):
        p = struct.unpack('<128I', bin_data[b*512:(b+1)*512])
        M = block_mask(b, seed)
        dc = [p[i] ^ cnt(b, i) ^ rotr(M, 17 * i) for i in range(128)]
        c = chain(dc)
        out.extend(struct.pack('<128I', *c))
    return bytes(out)

def _find_input_dat(name: str) -> Path:
    cwd_path = Path(name)
    if cwd_path.is_file():
        return cwd_path
    fw_path = Path(__file__).resolve().parent / "firmware" / name
    if fw_path.is_file():
        return fw_path
    return cwd_path


def verify_and_export():
    seed = load_seed_table()
    all_ok = True
    for name, dat, out_bin in [
        ('GP', 'Ultimate_3C_Plus_r79_V1.02.dat', '3c_plus_gp.bin'),
        ('AD', 'Ultimate_3C_Plus_Adapter_r79_V1.02.dat', '3c_plus_ad.bin'),
    ]:
        dat_path = _find_input_dat(dat)
        orig = dat_path.read_bytes()
        hdr, dec = decrypt_dat(dat_path, seed)

        img_end = struct.unpack('<I', dec[0x14:0x18])[0]
        cs1_file = struct.unpack('<I', dec[img_end:img_end+4])[0]
        cs1_calc = sum(dec[:img_end]) & 0xFFFFFFFF
        cs2_file = struct.unpack('<I', dec[-4:])[0]
        cs2_calc = sum(dec[:-4]) & 0xFFFFFFFF

        reenc = encrypt_dat(hdr, dec, seed)
        rt_ok = (reenc == orig)
        ok = cs1_file == cs1_calc and cs2_file == cs2_calc and rt_ok
        if ok:
            dat_path.with_name(out_bin).write_bytes(dec)
        all_ok &= ok
        print(f'{name}: img_end=0x{img_end:05x} | cs1={cs1_file:08x}=={cs1_calc:08x} ({cs1_file==cs1_calc}) | cs2={cs2_file:08x}=={cs2_calc:08x} ({cs2_file==cs2_calc}) | roundtrip={rt_ok}')
    if not all_ok:
        raise RuntimeError('Firmware checksum or round-trip verification failed')

if __name__ == '__main__':
    if len(sys.argv) == 1:
        verify_and_export()
    elif len(sys.argv) == 4 and sys.argv[1] == 'pack':
        seed = load_seed_table()
        hdr = Path(sys.argv[2]).read_bytes()[:28]
        in_bin = Path(sys.argv[3])
        patched = fix_checksums(in_bin.read_bytes())
        out_path = in_bin.with_name(f"{in_bin.stem}_patched.dat")
        enc = encrypt_dat(hdr, patched, seed)
        out_path.write_bytes(enc)
        try:
            rt_hdr, rt_bin = decrypt_dat(out_path, seed)
            if rt_hdr != enc[:28] or rt_bin != patched:
                raise RuntimeError("Packed .dat round-trip mismatch")
        except Exception:
            out_path.unlink(missing_ok=True)
            raise
        print('Packed:', out_path)
    else:
        print(f"Usage: {sys.argv[0]} [pack <orig.dat> <patched.bin>]", file=sys.stderr)
        sys.exit(2)
