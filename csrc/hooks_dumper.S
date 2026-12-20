.section .hook_usb, "ax", @progbits
.globl hook_usb_entry
hook_usb_entry:
    mv    a0, s0
    jal   ra, usb_dumper_cmd
    j     stock_usb_epilogue
