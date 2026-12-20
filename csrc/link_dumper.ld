OUTPUT_ARCH(riscv)

MEMORY {
  HOOK_USB   (rx) : ORIGIN = 0x00014590, LENGTH = 18
  FLASH_TAIL (rx) : ORIGIN = 0x0003922C, LENGTH = 464
}

PROVIDE(stock_df_read         = 0x000141C6);
PROVIDE(stock_send_vendor_rsp = 0x000144B8);
PROVIDE(stock_usb_epilogue    = 0x00014562);

SECTIONS {
  .hook_usb : {
    KEEP(*(.hook_usb))
  } > HOOK_USB

  .tail_text : ALIGN(2) {
    KEEP(*(.tail_text))
    *(.tail_text.*)
    *(.text .text.*)
    *(.rodata .rodata.*)
  } > FLASH_TAIL

  /DISCARD/ : {
    *(.comment)
    *(.riscv.attributes)
    *(.eh_frame*)
    *(.note*)
  }
}
