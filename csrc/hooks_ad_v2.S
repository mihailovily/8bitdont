.section .hook_boot, "ax", @progbits
.globl hook_boot_entry
hook_boot_entry:
    lui   t0, %hi(ad_boot_init)
    jalr  ra, %lo(ad_boot_init)(t0)

.section .hook_ep0, "ax", @progbits
.globl hook_ep0_entry
hook_ep0_entry:
    lui   t0, %hi(ad_ep0_dispatch)
    jalr  x0, %lo(ad_ep0_dispatch)(t0)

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
    lui   t0, %hi(ad_validate_ep1)
    jalr  x0, %lo(ad_validate_ep1)(t0)

.section .hook_ep2, "ax", @progbits
.globl hook_ep2_entry
hook_ep2_entry:
    lui   t0, %hi(ad_ep2_rumble_hook)
    jalr  x0, %lo(ad_ep2_rumble_hook)(t0)

.section .hook_in, "ax", @progbits
.globl hook_in_entry
hook_in_entry:
    lui   t0, %hi(ad_input_dispatch)
    jalr  x0, %lo(ad_input_dispatch)(t0)

.section .tail_text, "ax", @progbits
.globl ad_ep0_dispatch
ad_ep0_dispatch:
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    beqz  t0, 2f
    addi  sp, sp, -16
    sw    a0, 0(sp)
    jal   ra, ad_ep0_get_desc
    lw    t1, 0(sp)
    addi  sp, sp, 16
    li    t0, -2
    beq   a0, t0, 1f
    addi  s0, gp, -1392
    bltz  a0, 3f
    mv    a5, a0
    li    s5, 0
    lui   t0, %hi(stock_ep0_done)
    jalr  x0, %lo(stock_ep0_done)(t0)
3:
    li    s5, 255
    li    a5, 0
    lui   t0, %hi(stock_ep0_done)
    jalr  x0, %lo(stock_ep0_done)(t0)
1:
    mv    a0, t1
2:
    lbu   a5, 3(a0)
    lbu   s3, 2(a0)
    li    a4, 6
    slli  a5, a5, 8
    or    s3, a5, s3
    srli  a5, a5, 8
    addi  s0, gp, -1392
    lui   t0, %hi(stock_ep0_cont)
    jalr  x0, %lo(stock_ep0_cont)(t0)

.globl ad_validate_ep1
ad_validate_ep1:
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    bnez  t0, 1f
    lbu   a5, 0(a1)
    bnez  a5, 2f
    lbu   a0, 1(a1)
    addi  a0, a0, -20
    seqz  a0, a0
    ret
1:
    lbu   a0, 0(a1)
    addi  a0, a0, -1
    seqz  a0, a0
    ret
2:
    li    a0, 0
    ret

.globl ad_ep2_rumble_hook
ad_ep2_rumble_hook:
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    bnez  t0, 1f
    bnez  a3, 2f
    li    a5, 2
    bltu  a1, a5, 2f
    lbu   a4, 1(a0)
    li    a5, 8
    bne   a4, a5, 2f
    j     3f
1:
    li    a5, 3
    bne   a3, a5, 2f
    li    a5, 7
    bltu  a1, a5, 2f
    li    a5, 9
    bleu  a1, a5, 3f
    mv    a1, a5
3:
    li    a3, 2
    andi  a1, a1, 255
    lui   t0, %hi(stock_rf_enqueue)
    jalr  x0, %lo(stock_rf_enqueue)(t0)
2:
    ret

.globl ad_input_dispatch
ad_input_dispatch:
    lui   t0, %hi(g_ad)
    lbu   t0, %lo(g_ad + 8)(t0)
    beqz  t0, 1f
    j     ad_build_0b22_report
1:
    addi  sp, sp, -64
    sw    s0, 56(sp)
    mv    s0, a1
    sw    s1, 52(sp)
    li    a2, 20
    lui   t0, %hi(stock_input_cont)
    jalr  x0, %lo(stock_input_cont)(t0)
