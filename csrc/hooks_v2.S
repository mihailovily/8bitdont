.section .hook_led, "ax", @progbits
.globl hook_led_entry
hook_led_entry:
    j     v2_led_gpio_hook

.section .hook_snv, "ax", @progbits
.globl hook_snv_entry
hook_snv_entry:
    j     v2_snv_select_hook

.section .hook_mfg, "ax", @progbits
.globl hook_mfg_entry
hook_mfg_entry:
    j     v2_dis_mfg_hook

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

.section .hook_disc, "ax", @progbits
.globl hook_disc_entry
hook_disc_entry:
    j     v2_disc_hook

.section .hook_ble_conn, "ax", @progbits
.globl hook_ble_conn_entry
hook_ble_conn_entry:
    jal   ra, v2_ble_conn_hook

.section .hook_bond, "ax", @progbits
.globl hook_bond_entry
hook_bond_entry:
    jal   ra, v2_bond_post_pair

.section .hook_name, "ax", @progbits
.globl hook_name_entry
hook_name_entry:
    jal   ra, v2_hidemu_name_hook

.section .hook_gatt, "ax", @progbits
.globl hook_gatt_entry
hook_gatt_entry:
    j     v2_gatt_count_hook

.section .hook_rptm, "ax", @progbits
.globl hook_rptm_entry
hook_rptm_entry:
    j     v2_rpt_mode_hook

.section .hook_boot, "ax", @progbits
.globl hook_boot_entry
hook_boot_entry:
    jal   ra, v2_boot_init
    c.nop

.section .hook_wipe, "ax", @progbits
.globl hook_wipe_entry
hook_wipe_entry:
    jal   ra, v2_factory_wipe_hook

.section .hook_bond_erase, "ax", @progbits
.globl hook_bond_erase_entry
hook_bond_erase_entry:
    j     v2_erase_inactive_snv
    c.nop

.section .hook_tmos, "ax", @progbits
.globl hook_tmos_entry
hook_tmos_entry:
    j     v2_tmos_hook

.section .hook_usb, "ax", @progbits
.globl hook_usb_entry
hook_usb_entry:
    mv    a0, s0
    jal   ra, usb_custom_cmd
    j     stock_usb_epilogue

.section .hook_cmd58, "ax", @progbits
.globl hook_cmd58_entry
hook_cmd58_entry:
    jal   ra, v2_cmd58_rumble_hook

.section .hook_rf_rumble, "ax", @progbits
.globl hook_rf_rumble_entry
hook_rf_rumble_entry:
    j     v2_rf_rumble_trampoline

.section .hook_rcurve, "ax", @progbits
.globl hook_rcurve_entry
hook_rcurve_entry:
    j     v2_rumble_curve_hook

.section .hook_rf14, "ax", @progbits
.globl hook_rf14_entry
hook_rf14_entry:
    lui   t0, %hi(v2_rf14_trampoline)
    jalr  ra, %lo(v2_rf14_trampoline)(t0)

.section .hook_pad, "ax", @progbits
.globl hook_pad_entry
hook_pad_entry:
    j     v2_paddle_remap

.section .input_entry, "ax", @progbits
.globl build_input_report
build_input_report:
    lui   t0, %hi(build_input_report_v2)
    jalr  x0, %lo(build_input_report_v2)(t0)

.section .tail_text, "ax", @progbits
.globl v2_rf_rumble_trampoline
v2_rf_rumble_trampoline:
    jal   ra, v2_rf_rumble_hook
    j     stock_rf_rumble_epilogue

.globl v2_rf14_trampoline
v2_rf14_trampoline:
    addi  a0, sp, 44
    lbu   a1, 0(s3)
    addi  sp, sp, -16
    sw    ra, 12(sp)
    jal   ra, v2_rf14_transform
    lw    ra, 12(sp)
    addi  sp, sp, 16
    j     stock_tx_queue_full

.globl v2_led_gpio_hook
v2_led_gpio_hook:
    lui   a5, %hi(g_v2)
    addi  a5, a5, %lo(g_v2)
    lbu   a5, 15(a5)
    li    a4, 2
    bne   a5, a4, 1f
    li    a1, 0
1:
    andi  a5, a0, 1
    j     stock_led_gpio_cont

.globl v2_snv_select_hook
v2_snv_select_hook:
    jal   ra, v2_select_snv_page
    sw    a0, 12(sp)
    j     stock_ble_init_cont

.globl v2_dis_mfg_hook
v2_dis_mfg_hook:
    lui   a5, %hi(g_v2)
    addi  a5, a5, %lo(g_v2)
    lbu   a5, 64(a5)
    beqz  a5, 2f
    li    a5, 8
    li    a0, 7
    bltu  a5, s0, 3f
    li    a2, 9
    sub   a2, a2, s0
    bltu  a2, s1, 1f
    mv    a2, s1
1:
    lui   a1, %hi(xbox_mfg_name)
    addi  a1, a1, %lo(xbox_mfg_name)
    sh    a2, 0(s3)
    j     stock_dis_copy
2:
    li    a5, 5
    li    a0, 7
    j     stock_dis_mfg_cont
3:
    j     stock_dis_err_ret

.globl v2_disc_hook
v2_disc_hook:
    addi  sp, sp, -16
    sw    a4, 0(sp)
    sw    a5, 4(sp)
    lui   a4, %hi(g_v2)
    addi  a4, a4, %lo(g_v2)
    sb    zero, 69(a4)
    li    a5, 21
    beq   s0, a5, 1f
    li    a5, 19
    bne   s0, a5, 3f
    lbu   a5, 68(a4)
    addi  a5, a5, 1
    sb    a5, 68(a4)
    li    a4, 5
    bltu  a5, a4, 2f
    lui   a4, %hi(g_v2)
    addi  a4, a4, %lo(g_v2)
1:
    sb    zero, 68(a4)
    lw    a4, 0(sp)
    lw    a5, 4(sp)
    addi  sp, sp, 16
    j     stock_disc_poweroff
3:
    sb    zero, 68(a4)
2:
    lw    a4, 0(sp)
    lw    a5, 4(sp)
    addi  sp, sp, 16
    j     stock_disc_resume

.globl v2_ble_conn_hook
v2_ble_conn_hook:
    lui   a5, %hi(g_v2)
    addi  a5, a5, %lo(g_v2)
    sb    zero, 68(a5)
    li    a4, 1
    sb    a4, 69(a5)
    lbu   a4, 70(a5)
    li    a3, 1
    bne   a4, a3, 1f
    sb    zero, 70(a5)
1:
    j     stock_led_preset

.globl v2_gatt_count_hook
v2_gatt_count_hook:
    lui   a5, %hi(g_v2)
    addi  a5, a5, %lo(g_v2)
    lbu   a5, 64(a5)
    li    a1, 26
    beqz  a5, 1f
    li    a1, 18
1:
    li    a2, 16
    j     stock_gatt_reg_cont

.globl v2_rpt_mode_hook
v2_rpt_mode_hook:
    lui   a4, %hi(g_v2)
    addi  a4, a4, %lo(g_v2)
    lbu   a4, 64(a4)
    bnez  a4, 1f
    sb    a5, 38(s0)
    j     stock_rptm_cont
1:
    sb    zero, 38(s0)
    j     stock_rptm_cont

.globl v2_tmos_hook
v2_tmos_hook:
    lui   a0, 0x2
    and   a0, a0, a1
    beqz  a0, 1f
    mv    a0, s0
    jal   ra, v2_on_tmos_2000
    j     stock_tmos_epilogue
1:
    lui   a0, 0x4
    and   a0, a0, a1
    beqz  a0, 2f
    j     stock_tmos_boot
2:
    j     stock_tmos_epilogue
