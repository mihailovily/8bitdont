OUTPUT_ARCH(riscv)

MEMORY {
  HOOK_BOOT   (rx)  : ORIGIN = 0x2000265C, LENGTH = 8
  HOOK_MSOS   (rx)  : ORIGIN = 0x20002864, LENGTH = 20
  HOOK_EP0    (rx)  : ORIGIN = 0x20002AE2, LENGTH = 20
  HOOK_SETCFG (rx)  : ORIGIN = 0x20002C8C, LENGTH = 8
  HOOK_RESET  (rx)  : ORIGIN = 0x20002E2E, LENGTH = 8
  HOOK_USB    (rx)  : ORIGIN = 0x2000348A, LENGTH = 18
  HOOK_VAL    (rx)  : ORIGIN = 0x20003894, LENGTH = 20
  HOOK_LOOP   (rx)  : ORIGIN = 0x20003B84, LENGTH = 10
  HOOK_EP2    (rx)  : ORIGIN = 0x20003BA6, LENGTH = 8
  HOOK_IN     (rx)  : ORIGIN = 0x20003CDA, LENGTH = 10
  TAIL        (rx)  : ORIGIN = 0x00031200, LENGTH = 19964
  RAM_STATE   (rwx) : ORIGIN = 0x20008140, LENGTH = 16
}

PROVIDE(stock_usb_init        = 0x0001069A);
PROVIDE(stock_usb_clear_state = 0x00010736);
PROVIDE(stock_df_read         = 0x000107A4);
PROVIDE(stock_df_erase        = 0x000107CC);
PROVIDE(stock_df_write        = 0x00010840);
PROVIDE(stock_send_vendor_rsp = 0x00010ADA);
PROVIDE(stock_set_xinput_rdy  = 0x00010C0C);
PROVIDE(stock_tmos_start_task = 0x000112A6);
PROVIDE(stock_rf_enqueue      = 0x20000D44);
PROVIDE(stock_uptime_ms       = 0x200022F6);
PROVIDE(stock_rf_connected    = 0x2000247C);
PROVIDE(stock_msos_store      = 0x20002878);
PROVIDE(stock_msos_copy       = 0x2000287A);
PROVIDE(stock_ep0_cont        = 0x20002AF6);
PROVIDE(stock_ep0_done        = 0x20002B6E);
PROVIDE(stock_ep0_stall       = 0x20002BA0);
PROVIDE(stock_usb_epilogue    = 0x2000345E);
PROVIDE(stock_bridge_tail     = 0x200037BC);
PROVIDE(stock_usb_ep_send     = 0x200038C0);
PROVIDE(stock_input_cont      = 0x20003CE4);

SECTIONS {
  .hook_boot   : { KEEP(*(.hook_boot))   } > HOOK_BOOT
  .hook_msos   : { KEEP(*(.hook_msos))   } > HOOK_MSOS
  .hook_ep0    : { KEEP(*(.hook_ep0))    } > HOOK_EP0
  .hook_setcfg : { KEEP(*(.hook_setcfg)) } > HOOK_SETCFG
  .hook_reset  : { KEEP(*(.hook_reset))  } > HOOK_RESET
  .hook_usb    : { KEEP(*(.hook_usb))    } > HOOK_USB
  .hook_val    : { KEEP(*(.hook_val))    } > HOOK_VAL
  .hook_loop   : { KEEP(*(.hook_loop))   } > HOOK_LOOP
  .hook_ep2    : { KEEP(*(.hook_ep2))    } > HOOK_EP2
  .hook_in     : { KEEP(*(.hook_in))     } > HOOK_IN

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
