.option norvc

.section .hook_boot, "ax", @progbits
.globl hook_boot_entry
hook_boot_entry:
    lui   t0, %hi(ad_boot_init)
    jalr  ra, %lo(ad_boot_init)(t0)

.section .hook_msos, "ax", @progbits
.globl hook_msos_entry
hook_msos_entry:
    lui   t0, %hi(ad_msos_trampoline)
    jalr  x0, %lo(ad_msos_trampoline)(t0)

.section .hook_ep0, "ax", @progbits
.globl hook_ep0_entry
hook_ep0_entry:
    lui   t0, %hi(ad_ep0_trampoline)
    jalr  x0, %lo(ad_ep0_trampoline)(t0)

.section .hook_setcfg, "ax", @progbits
.globl hook_setcfg_entry
hook_setcfg_entry:
    lui   t0, %hi(ad_on_set_config)
    jalr  ra, %lo(ad_on_set_config)(t0)

.section .hook_reset, "ax", @progbits
.globl hook_reset_entry
hook_reset_entry:
    lui   t0, %hi(ad_on_usb_reset)
    jalr  x0, %lo(ad_on_usb_reset)(t0)

.section .hook_usb, "ax", @progbits
.globl hook_usb_entry
hook_usb_entry:
    mv    a0, s0
    lui   t0, %hi(ad_usb_cmd)
    jalr  ra, %lo(ad_usb_cmd)(t0)
    j     stock_usb_epilogue

.section .hook_val, "ax", @progbits
.globl hook_val_entry
hook_val_entry:
    lui   t0, %hi(ad_ep1_validate)
    jalr  x0, %lo(ad_ep1_validate)(t0)

.section .hook_loop, "ax", @progbits
.globl hook_loop_entry
hook_loop_entry:
    lui   t0, %hi(ad_loop_trampoline)
    jalr  x0, %lo(ad_loop_trampoline)(t0)

.section .hook_ep2, "ax", @progbits
.globl hook_ep2_entry
hook_ep2_entry:
    lui   t0, %hi(ad_ep2_out)
    jalr  x0, %lo(ad_ep2_out)(t0)

.section .hook_in, "ax", @progbits
.globl hook_in_entry
hook_in_entry:
    lui   t0, %hi(ad_input_dispatch)
    jalr  x0, %lo(ad_input_dispatch)(t0)

.option rvc
.section .tail_text, "ax", @progbits

.globl ad_msos_trampoline
ad_msos_trampoline:
    addi  sp, sp, -16
    sw    ra, 12(sp)
    sw    a0, 8(sp)
    sw    a3, 4(sp)
    sw    a4, 0(sp)
    mv    a0, a5
    mv    a1, a4
    jal   ra, ad_ep0_msos
    mv    a5, a0
    lw    ra, 12(sp)
    lw    a0, 8(sp)
    lw    a3, 4(sp)
    lw    a4, 0(sp)
    addi  sp, sp, 16
    beqz  a5, 1f
    li    t0, 1
    beq   a5, t0, 2f
    lhu   a4, 0(s2)
    lui   t0, %hi(stock_msos_store)
    jalr  x0, %lo(stock_msos_store)(t0)
2:
    lui   t0, %hi(stock_msos_copy)
    jalr  x0, %lo(stock_msos_copy)(t0)
1:
    lui   t0, %hi(stock_ep0_stall)
    jalr  x0, %lo(stock_ep0_stall)(t0)

.globl ad_ep0_trampoline
ad_ep0_trampoline:
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    beqz  t0, 1f
    addi  sp, sp, -16
    sw    ra, 12(sp)
    sw    a0, 8(sp)
    jal   ra, ad_ep0_get_desc
    mv    a5, a0
    lw    ra, 12(sp)
    lw    a0, 8(sp)
    addi  sp, sp, 16
    li    t0, -2
    beq   a5, t0, 1f
    addi  s0, gp, -1392
    bgez  a5, 2f
    li    s5, 255
    li    a5, 0
    j     3f
2:
    li    s5, 0
3:
    lui   t0, %hi(stock_ep0_done)
    jalr  x0, %lo(stock_ep0_done)(t0)
1:
    lbu   a5, 3(a0)
    lbu   s3, 2(a0)
    li    a4, 6
    slli  a5, a5, 8
    or    s3, a5, s3
    srli  a5, a5, 8
    addi  s0, gp, -1392
    lui   t0, %hi(stock_ep0_cont)
    jalr  x0, %lo(stock_ep0_cont)(t0)

.globl ad_loop_trampoline
ad_loop_trampoline:
    jal   ra, ad_gip_tick
    lw    ra, 12(sp)
    li    a0, 0
    addi  sp, sp, 16
    lui   t0, %hi(stock_bridge_tail)
    jalr  x0, %lo(stock_bridge_tail)(t0)

.globl ad_input_dispatch
ad_input_dispatch:
    lbu   t0, 0(a0)
    lbu   t1, 1(a0)
    slli  t1, t1, 8
    or    t0, t0, t1
    lbu   t1, 2(a0)
    slli  t1, t1, 16
    or    t0, t0, t1
    lbu   t1, 3(a0)
    slli  t1, t1, 24
    or    t0, t0, t1
    lui   t1, 0x2000E
    sw    t0, 0(t1)
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    beqz  t0, 1f
    li    t1, 1
    beq   t0, t1, 2f
    j     ad_gip_on_rf14
2:
    j     ad_build_0b22_report
1:
    addi  sp, sp, -64
    sw    s0, 56(sp)
    mv    s0, a1
    sw    s1, 52(sp)
    li    a2, 20
    lui   t0, %hi(stock_input_cont)
    jalr  x0, %lo(stock_input_cont)(t0)
