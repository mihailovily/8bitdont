import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN_CANDIDATES = (ROOT / "firmware" / "3c_plus_gp.bin", Path("3c_plus_gp.bin"))
BIN_PATH = next((p for p in BIN_CANDIDATES if p.is_file()), BIN_CANDIDATES[0])
OUT_ELF = ROOT / "firmware" / "3c_plus_gp.elf" if BIN_PATH.parent == ROOT / "firmware" else Path("3c_plus_gp.elf")

FLASH_BASE = 0x00006000
RAM_BASE   = 0x20000000
DATA_VA    = 0x200092F8
DATA_OFF   = 0x32C04
DATA_LEN   = 0x0624
BSS_END    = 0x2000ED20
GP_VAL     = 0x20009F58

raw = BIN_PATH.read_bytes()
highcode = raw[0x0004 : 0x0004 + 0x92F8]
data_sec = raw[DATA_OFF : DATA_OFF + DATA_LEN]

def read_mem(va, size):
    if FLASH_BASE <= va < FLASH_BASE + len(raw):
        off = va - FLASH_BASE
        return raw[off : off + size]
    if RAM_BASE <= va < RAM_BASE + len(highcode):
        off = va - RAM_BASE
        return highcode[off : off + size]
    if DATA_VA <= va < DATA_VA + DATA_LEN:
        off = va - DATA_VA
        return data_sec[off : off + size]
    if DATA_VA + DATA_LEN <= va < BSS_END:
        return b'\x00' * size
    return None

def build_elf(out_path):
    shstr_names = [b'', b'.flash', b'.highcode', b'.data', b'.bss', b'.shstrtab', b'.strtab', b'.symtab']
    shstrtab = bytearray()
    sh_name_offs = []
    for n in shstr_names:
        sh_name_offs.append(len(shstrtab))
        shstrtab.extend(n + b'\x00')

    symbols = [
        ('__global_pointer$', GP_VAL, 0, 0x10, 4),
        ('_entry_jmp',        0x00006000, 4, 0x12, 1),
        ('_start',            0x0000F2FC, 0, 0x12, 1),
        ('stage2_init',       0x20000150, 0, 0x12, 2),
        ('main',              0x00013636, 0, 0x12, 1),
        ('gatt_batt_read_cb', 0x00011CE6, 0, 0x12, 1),
        ('gatt_batt_write_cb',0x00011D52, 0, 0x12, 1),
        ('gatt_dis_read_cb',  0x00011F58, 0, 0x12, 1),
        ('gatt_hid_read_cb',  0x0001233E, 0, 0x12, 1),
        ('gatt_hid_write_cb', 0x00012436, 0, 0x12, 1),
        ('ble_hid_report_map',0x00037850, 127, 0x11, 1),
        ('usb_dev_desc',      0x20009688, 18, 0x11, 3),
        ('ble_pnp_id',        0x20009774, 7,  0x11, 3),
        ('ble_adv_data',      0x200094A4, 0,  0x11, 3),
        ('ble_scan_rsp',      0x200094C4, 0,  0x11, 3),
    ]

    strtab = bytearray(b'\x00')
    symtab = bytearray(struct.pack('<IIIBBH', 0, 0, 0, 0, 0, 0))
    for name, val, sz, info, shndx in symbols:
        no = len(strtab)
        strtab.extend(name.encode() + b'\x00')
        symtab.extend(struct.pack('<IIIBBH', no, val, sz, info, 0, shndx))

    def align4(n):
        return (n + 3) & ~3

    ehdr_sz = 52
    phnum = 3
    off_flash = 0x1000
    off_high  = align4(off_flash + len(raw))
    off_data  = align4(off_high + len(highcode))
    off_shstr = align4(off_data + len(data_sec))
    off_str   = align4(off_shstr + len(shstrtab))
    off_sym   = align4(off_str + len(strtab))
    off_shdr  = align4(off_sym + len(symtab))

    ehdr = struct.pack('<16sHHIIIIIHHHHHH',
        b'\x7fELF\x01\x01\x01' + b'\x00' * 9,
        2, 243, 1, 0x0000F2FC, ehdr_sz, off_shdr, 1, ehdr_sz, 32, phnum, 40, 8, 5)

    phdrs = (
        struct.pack('<IIIIIIII', 1, off_flash, FLASH_BASE, FLASH_BASE, len(raw), len(raw), 5, 4) +
        struct.pack('<IIIIIIII', 1, off_high,  RAM_BASE,   RAM_BASE,   len(highcode), len(highcode), 7, 4) +
        struct.pack('<IIIIIIII', 1, off_data,  DATA_VA,    DATA_VA,    DATA_LEN, BSS_END - DATA_VA, 6, 4)
    )

    shdrs = b''.join([
        struct.pack('<IIIIIIIIII', 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[1], 1, 6, FLASH_BASE, off_flash, len(raw), 0, 0, 4, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[2], 1, 7, RAM_BASE,   off_high,  len(highcode), 0, 0, 4, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[3], 1, 3, DATA_VA,    off_data,  DATA_LEN, 0, 0, 4, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[4], 8, 3, DATA_VA + DATA_LEN, off_data + DATA_LEN, BSS_END - (DATA_VA + DATA_LEN), 0, 0, 4, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[5], 3, 0, 0, off_shstr, len(shstrtab), 0, 0, 1, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[6], 3, 0, 0, off_str,   len(strtab),   0, 0, 1, 0),
        struct.pack('<IIIIIIIIII', sh_name_offs[7], 2, 0, 0, off_sym,   len(symtab),   6, 1, 4, 16),
    ])

    buf = bytearray(ehdr + phdrs)
    def put(off, blob):
        if len(buf) < off:
            buf.extend(b'\x00' * (off - len(buf)))
        buf.extend(blob)

    put(off_flash, raw)
    put(off_high, highcode)
    put(off_data, data_sec)
    put(off_shstr, shstrtab)
    put(off_str, strtab)
    put(off_sym, symtab)
    put(off_shdr, shdrs)
    OUT_ELF.parent.mkdir(parents=True, exist_ok=True)
    OUT_ELF.write_bytes(buf)
    print(f'Wrote {out_path} ({len(buf)} bytes)')

build_elf(str(OUT_ELF))

uuid_names = {
    0x2800: 'PRIMARY_SVC', 0x2803: 'CHAR_DECL', 0x2902: 'CCCD', 0x2908: 'REPORT_REF',
    0x180A: 'DIS_SVC', 0x180F: 'BATT_SVC', 0x1812: 'HID_SVC',
    0x2A19: 'BATT_LEVEL', 0x2A50: 'PNP_ID', 0x2A29: 'MANUF_NAME', 0x2A24: 'MODEL_NUM',
    0x2A25: 'SERIAL_NUM', 0x2A26: 'FW_REV', 0x2A27: 'HW_REV', 0x2A28: 'SW_REV',
    0x2A4A: 'HID_INFO', 0x2A4B: 'REPORT_MAP', 0x2A4C: 'HID_CTRL_PT',
    0x2A4D: 'HID_REPORT', 0x2A4E: 'PROTO_MODE', 0x2A22: 'BOOT_KB_IN', 0x2A32: 'BOOT_KB_OUT',
}

def dump_gatt(title, start_va, count):
    print(f'\n=== {title} @ 0x{start_va:08x} ===')
    for idx in range(count):
        va = start_va + idx * 16
        entry = read_mem(va, 16)
        if not entry or len(entry) < 16:
            break
        ulen, uptr, perms, vptr = struct.unpack('<IIII', entry)
        if ulen not in (2, 16):
            print(f'  [{idx:2d}] STOP (ulen=0x{ulen:x})')
            break
        ub = read_mem(uptr, ulen)
        if ulen == 2 and ub:
            u16 = struct.unpack('<H', ub)[0]
            ustr = f'0x{u16:04X} ({uuid_names.get(u16, "?")})'
        else:
            ustr = ub.hex() if ub else '?'
        vb = read_mem(vptr, 12) if vptr else None
        vhex = vb.hex(' ') if vb else 'NULL'
        extra = ''
        if ulen == 2 and ub and struct.unpack('<H', ub)[0] == 0x2800 and vb:
            sv = struct.unpack('<H', vb[:2])[0]
            extra = f' -> SVC 0x{sv:04X} ({uuid_names.get(sv, "?")})'
        elif ulen == 2 and ub and struct.unpack('<H', ub)[0] == 0x2908 and vb:
            extra = f' -> ReportID={vb[0]} Type={vb[1]} (1=In,2=Out,3=Feat)'
        print(f'  [{idx:2d}] 0x{va:08x}: {ustr:22s} perm=0x{perms:02x} val=0x{vptr:08x} [{vhex}]{extra}')

dump_gatt('Battery Service', 0x20009304, 5)
dump_gatt('Device Info Service', 0x20009360, 17)
dump_gatt('HID Service', 0x200094E8, 28)
