OUTPUT_ARCH(riscv)

MEMORY {
  HOOK_BOOT (rx)  : ORIGIN = 0x2000265C, LENGTH = 8
  HOOK_EP0  (rx)  : ORIGIN = 0x20002AE2, LENGTH = 20
  HOOK_USB  (rx)  : ORIGIN = 0x2000348A, LENGTH = 18
  HOOK_VAL  (rx)  : ORIGIN = 0x2000389C, LENGTH = 8
  HOOK_EP2  (rx)  : ORIGIN = 0x20003BC2, LENGTH = 20
  HOOK_IN   (rx)  : ORIGIN = 0x20003CDA, LENGTH = 10
  TAIL      (rx)  : ORIGIN = 0x00031200, LENGTH = 19964
  RAM_STATE (rwx) : ORIGIN = 0x20008140, LENGTH = 16
}

PROVIDE(stock_usb_init        = 0x0001069A);
PROVIDE(stock_df_read         = 0x000107A4);
PROVIDE(stock_df_erase        = 0x000107CC);
PROVIDE(stock_df_write        = 0x00010840);
PROVIDE(stock_send_vendor_rsp = 0x00010ADA);
PROVIDE(stock_tmos_start_task = 0x000112A6);
PROVIDE(stock_rf_enqueue      = 0x20000D44);
PROVIDE(stock_ep0_cont        = 0x20002AF6);
PROVIDE(stock_ep0_done        = 0x20002B6E);
PROVIDE(stock_usb_epilogue    = 0x2000345E);
PROVIDE(stock_input_cont      = 0x20003CE4);

SECTIONS {
  .hook_boot : { KEEP(*(.hook_boot)) } > HOOK_BOOT
  .hook_ep0  : { KEEP(*(.hook_ep0))  } > HOOK_EP0
  .hook_usb  : { KEEP(*(.hook_usb))  } > HOOK_USB
  .hook_val  : { KEEP(*(.hook_val))  } > HOOK_VAL
  .hook_ep2  : { KEEP(*(.hook_ep2))  } > HOOK_EP2
  .hook_in   : { KEEP(*(.hook_in))   } > HOOK_IN

  .tail_rodata : ALIGN(4) {
    KEEP(*(.tail_rodata))
    *(.tail_rodata.* .rodata .rodata.*)
  } > TAIL

  .tail_text : ALIGN(2) {
    KEEP(*(.tail_text))
    *(.tail_text.* .text .text.*)
  } > TAIL

  .ram_state : ALIGN(4) { KEEP(*(.ram_state)) } > RAM_STATE

  /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.eh_frame*) *(.note*) }
}
