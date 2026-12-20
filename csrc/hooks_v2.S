.section .hook_boot, "ax", @progbits
.globl hook_boot_entry
hook_boot_entry:
    jal   ra, v2_boot_init
    c.nop

.section .hook_name, "ax", @progbits
.globl hook_name_entry
hook_name_entry:
    jal   ra, v2_hidemu_name_hook

.section .hook_rumble, "ax", @progbits
.globl hook_rumble_entry
hook_rumble_entry:
    li    a5, 3
    bne   a0, a5, 1f
    lhu   a1, 0(a4)
    li    a5, 6
    bltu  a1, a5, 2f
    mv    a0, s0
    jal   ra, ble_rumble_handler
2:
    lw    ra, 44(sp)
    addi  sp, sp, 48
    li    a0, 0
    ret
1:
    j     stock_rumble_fallback

.section .hook_usb, "ax", @progbits
.globl hook_usb_entry
hook_usb_entry:
    mv    a0, s0
    jal   ra, usb_custom_cmd
    j     stock_usb_epilogue
    
.section .input_entry, "ax", @progbits
.globl build_input_report
build_input_report:
    lui   t0, %hi(build_input_report_v2)
    jalr  x0, %lo(build_input_report_v2)(t0)