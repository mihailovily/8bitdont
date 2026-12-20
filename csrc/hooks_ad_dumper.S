.section .hook_usb, "ax", @progbits
.globl hook_usb_entry
hook_usb_entry:
    mv    a0, s0
    lui   t0, %hi(usb_dumper_cmd)
    jalr  ra, %lo(usb_dumper_cmd)(t0)
    j     stock_usb_epilogue
