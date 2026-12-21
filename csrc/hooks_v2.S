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
    beq   a0, a5, 3f
    li    a5, 5
    bne   a0, a5, 1f
3:
    mv    a2, a0
    lhu   a1, 0(a4)
    mv    a0, s0
    jal   ra, ble_rumble_handler
    j     stock_rumble_epilogue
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

.section .hook_rf_rumble, "ax", @progbits
.globl hook_rf_rumble_entry
hook_rf_rumble_entry:
    j     v2_rf_rumble_trampoline

.section .tail_text, "ax", @progbits
.globl v2_rf_rumble_trampoline
v2_rf_rumble_trampoline:
    jal   ra, v2_rf_rumble_hook
    bnez  a0, 1f
    mv    a0, s0
    j     stock_rf_rumble_xinput
1:
    j     stock_rf_rumble_epilogue

.section .hook_pad, "ax", @progbits
.globl hook_pad_entry
hook_pad_entry:
    j     v2_paddle_remap
