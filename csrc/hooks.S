.section .hook_rumble, "ax", %progbits
.global hook_rumble_entry
hook_rumble_entry:
    li      a5, 3
    bne     a0, a5, stock_rumble_fallback
    lhu     a1, 0(a4)
    li      a5, 6
    bltu    a1, a5, stock_rumble_epilogue
    mv      a0, s0
    jal     ra, ble_rumble_handler
    j       stock_rumble_epilogue