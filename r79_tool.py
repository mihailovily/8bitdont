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
    masks = [int(x, 16) for x in json.loads(p.read_text(encoding="utf-8"))]
    return [m >> 16 for m in masks]

def block_mask(b, seed):
    e = (b + (b >> 8)) & 0xFF
    lo_idx = ((b & 0x80) | (e & 0x7F)) ^ 0xF9
    return (seed[e] << 16) | seed[lo_idx]

def decrypt_dat(dat_path, seed):
    raw = Path(dat_path).read_bytes()
    hdr, payload = raw[:28], raw[28:]
    out = bytearray()
    for b in range(len(payload) // 512):
        w = struct.unpack('<128I', payload[b*512:(b+1)*512])
        dc = dechain(w)
        M = block_mask(b, seed)
        p = [dc[i] ^ cnt(b, i) ^ rotr(M, 17 * i) for i in range(128)]
        out.extend(struct.pack('<128I', *p))
    return hdr, bytes(out)

def fix_checksums(bin_data):
    buf = bytearray(bin_data)
    img_end = struct.unpack('<I', buf[0x14:0x18])[0]
    cs1 = sum(buf[:img_end]) & 0xFFFFFFFF
    struct.pack_into('<I', buf, img_end, cs1)
    cs2 = sum(buf[:-4]) & 0xFFFFFFFF
    struct.pack_into('<I', buf, len(buf) - 4, cs2)
    return bytes(buf)

def encrypt_dat(hdr, bin_data, seed):
    out = bytearray(hdr)
    for b in range(len(bin_data) // 512):
        p = struct.unpack('<128I', bin_data[b*512:(b+1)*512])
        M = block_mask(b, seed)
        dc = [p[i] ^ cnt(b, i) ^ rotr(M, 17 * i) for i in range(128)]
        c = chain(dc)
        out.extend(struct.pack('<128I', *c))
    return bytes(out)

def verify_and_export():
    seed = load_seed_table()
    for name, dat, out_bin in [
        ('GP', 'Ultimate_3C_Plus_r79_V1.02.dat', '3c_plus_gp.bin'),
        ('AD', 'Ultimate_3C_Plus_Adapter_r79_V1.02.dat', '3c_plus_ad.bin'),
    ]:
        orig = open(dat, 'rb').read()
        hdr, dec = decrypt_dat(dat, seed)
        open(out_bin, 'wb').write(dec)

        img_end = struct.unpack('<I', dec[0x14:0x18])[0]
        cs1_file = struct.unpack('<I', dec[img_end:img_end+4])[0]
        cs1_calc = sum(dec[:img_end]) & 0xFFFFFFFF
        cs2_file = struct.unpack('<I', dec[-4:])[0]
        cs2_calc = sum(dec[:-4]) & 0xFFFFFFFF

        reenc = encrypt_dat(hdr, dec, seed)
        rt_ok = (reenc == orig)
        print(f'{name}: img_end=0x{img_end:05x} | cs1={cs1_file:08x}=={cs1_calc:08x} ({cs1_file==cs1_calc}) | cs2={cs2_file:08x}=={cs2_calc:08x} ({cs2_file==cs2_calc}) | roundtrip={rt_ok}')

if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == 'pack':
        seed = load_seed_table()
        hdr = open(sys.argv[2], 'rb').read()[:28]
        patched = fix_checksums(open(sys.argv[3], 'rb').read())
        out_path = sys.argv[3].rsplit('.', 1)[0] + '_patched.dat'
        open(out_path, 'wb').write(encrypt_dat(hdr, patched, seed))
        print('Packed:', out_path)
    else:
        verify_and_export()