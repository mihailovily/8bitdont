MEMORY {
    RUMBLE_ENTRY (rx) : ORIGIN = 0x000126FC, LENGTH = 44
    FLASH_TAIL   (rx) : ORIGIN = 0x0003922C, LENGTH = 464
    INPUT_SLOT   (rx) : ORIGIN = 0x200037FE, LENGTH = 614
}

PROVIDE(stock_rumble_fallback = 0x00012728);
PROVIDE(stock_rumble_epilogue = 0x0001276E);
PROVIDE(stock_stop_rumble     = 0x0001517E);
PROVIDE(stock_set_rumble_4ch  = 0x0001531C);

SECTIONS {
    .hook_rumble : {
        KEEP(*(.hook_rumble))
        . = ALIGN(2);
    } > RUMBLE_ENTRY

    .rmap : {
        KEEP(*(.rmap))
    } > FLASH_TAIL

    .tail_text : ALIGN(4) {
        KEEP(*(.tail_text .tail_text.*))
    } > FLASH_TAIL

    .input_slot 0x200037FE : SUBALIGN(2) {
        KEEP(*(.input_entry))
        *(.input_text .input_text.*)
        . = . + ((2 - (. & 3)) & 3);
        *(.input_rodata .input_rodata.*)
    } > INPUT_SLOT

    /DISCARD/ : {
        *(.comment)
        *(.riscv.attributes)
        *(.eh_frame*)
        *(.note*)
    }
}