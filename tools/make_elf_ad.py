import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN_CANDIDATES = (ROOT / "firmware" / "3c_plus_ad.bin", Path("3c_plus_ad.bin"))
BIN_PATH = next((p for p in BIN_CANDIDATES if p.is_file()), BIN_CANDIDATES[0])
OUT_ELF = ROOT / "firmware" / "3c_plus_ad.elf" if BIN_PATH.parent == ROOT / "firmware" else Path("3c_plus_ad.elf")

FLASH_BASE = 0x00006000
RAM_BASE   = 0x20000000
HIGH_LEN   = 0x7D74
DATA_VA    = 0x20007D74
DATA_OFF   = 0x2ABAC
DATA_LEN   = 0x064C
BSS_END    = 0x2000D9D8
GP_VAL     = 0x20008A38

raw = BIN_PATH.read_bytes()
highcode = raw[0x0004 : 0x0004 + HIGH_LEN]
data_sec = raw[DATA_OFF : DATA_OFF + DATA_LEN]

shstr_names = [b"", b".flash", b".highcode", b".data", b".bss", b".shstrtab", b".strtab", b".symtab"]
shstrtab = bytearray()
sh_name_offs = []
for n in shstr_names:
    sh_name_offs.append(len(shstrtab))
    shstrtab.extend(n + b"\x00")

symbols = [
    ("__global_pointer$", GP_VAL,     0,   0x10, 4),
    ("_entry_jmp",        0x00006000, 4,   0x12, 1),
    ("_start",            0x0000DD78, 0,   0x12, 1),
    ("stage2_init",       0x20000150, 0,   0x12, 2),
    ("main",              0x200025DA, 0,   0x12, 2),
    ("usb_vendor_disp",   0x20003426, 0,   0x12, 2),
    ("usb_cfg_xinput",    0x0002FC0C, 80,  0x11, 1),
    ("usb_hid_desc_if1",  0x0002FC5C, 33,  0x11, 1),
    ("usb_cfg_idle",      0x0002FC8C, 41,  0x11, 1),
    ("usb_hid_desc_idle", 0x0002FCB8, 33,  0x11, 1),
    ("usb_dev_desc_207d", 0x0002FCDC, 18,  0x11, 1),
    ("usb_dev_desc_2069", 0x2000811C, 18,  0x11, 3),
]

strtab = bytearray(b"\x00")
symtab = bytearray(struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0))
for name, val, sz, info, shndx in symbols:
    no = len(strtab)
    strtab.extend(name.encode() + b"\x00")
    symtab.extend(struct.pack("<IIIBBH", no, val, sz, info, 0, shndx))

align4 = lambda n: (n + 3) & ~3
ehdr_sz, phnum = 52, 3
off_flash = 0x1000
off_high  = align4(off_flash + len(raw))
off_data  = align4(off_high + len(highcode))
off_shstr = align4(off_data + len(data_sec))
off_str   = align4(off_shstr + len(shstrtab))
off_sym   = align4(off_str + len(strtab))
off_shdr  = align4(off_sym + len(symtab))

ehdr = struct.pack(
    "<16sHHIIIIIHHHHHH",
    b"\x7fELF\x01\x01\x01" + b"\x00" * 9,
    2, 243, 1, 0x0000DD78, ehdr_sz, off_shdr, 1, ehdr_sz, 32, phnum, 40, 8, 5,
)
phdrs = (
    struct.pack("<IIIIIIII", 1, off_flash, FLASH_BASE, FLASH_BASE, len(raw), len(raw), 5, 4)
    + struct.pack("<IIIIIIII", 1, off_high, RAM_BASE, RAM_BASE, len(highcode), len(highcode), 7, 4)
    + struct.pack("<IIIIIIII", 1, off_data, DATA_VA, DATA_VA, DATA_LEN, BSS_END - DATA_VA, 6, 4)
)
shdrs = b"".join([
    struct.pack("<IIIIIIIIII", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[1], 1, 6, FLASH_BASE, off_flash, len(raw), 0, 0, 4, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[2], 1, 7, RAM_BASE, off_high, len(highcode), 0, 0, 4, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[3], 1, 3, DATA_VA, off_data, DATA_LEN, 0, 0, 4, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[4], 8, 3, DATA_VA + DATA_LEN, off_data + DATA_LEN, BSS_END - (DATA_VA + DATA_LEN), 0, 0, 4, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[5], 3, 0, 0, off_shstr, len(shstrtab), 0, 0, 1, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[6], 3, 0, 0, off_str, len(strtab), 0, 0, 1, 0),
    struct.pack("<IIIIIIIIII", sh_name_offs[7], 2, 0, 0, off_sym, len(symtab), 6, 1, 4, 16),
])

buf = bytearray(ehdr + phdrs)
for off, blob in (
    (off_flash, raw), (off_high, highcode), (off_data, data_sec),
    (off_shstr, shstrtab), (off_str, strtab), (off_sym, symtab), (off_shdr, shdrs),
):
    if len(buf) < off:
        buf.extend(b"\x00" * (off - len(buf)))
    buf.extend(blob)

OUT_ELF.parent.mkdir(parents=True, exist_ok=True)
OUT_ELF.write_bytes(buf)
print(f"Wrote {OUT_ELF} ({len(buf)} B)")