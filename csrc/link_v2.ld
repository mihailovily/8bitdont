OUTPUT_ARCH(riscv)

MEMORY {
  HOOK_LED    (rx)  : ORIGIN = 0x00010334, LENGTH = 4
  HOOK_TMOS   (rx)  : ORIGIN = 0x00013C14, LENGTH = 8
  HOOK_BOOT   (rx)  : ORIGIN = 0x00013666, LENGTH = 6
  HOOK_NAME   (rx)  : ORIGIN = 0x00012A72, LENGTH = 4
  HOOK_RUMBLE (rx)  : ORIGIN = 0x000126FC, LENGTH = 44
  HOOK_USB    (rx)  : ORIGIN = 0x00014590, LENGTH = 18
  HOOK_RF_RMB (rx)  : ORIGIN = 0x00014D6C, LENGTH = 10
  HOOK_RCURVE (rx)  : ORIGIN = 0x0001514E, LENGTH = 4
  HOOK_DISC   (rx)  : ORIGIN = 0x00012884, LENGTH = 8
  TAIL        (rx)  : ORIGIN = 0x0003922C, LENGTH = 3536
  RAM_STATE   (rwx) : ORIGIN = 0x20003A3C, LENGTH = 40
  HOOK_PAD    (rwx) : ORIGIN = 0x200036FC, LENGTH = 4
  INPUT_SLOT  (rwx) : ORIGIN = 0x200037FE, LENGTH = 10
  RAM_HELPER  (rwx) : ORIGIN = 0x200038D0, LENGTH = 364
}

PROVIDE(stock_led_gpio          = 0x00010334);
PROVIDE(stock_led_gpio_cont     = 0x00010338);
PROVIDE(stock_led_blink         = 0x00010514);
PROVIDE(stock_rumble_fallback   = 0x00012728);
PROVIDE(stock_rumble_epilogue   = 0x0001276E);
PROVIDE(stock_disc_resume       = 0x000128A6);
PROVIDE(stock_load_bd_addr      = 0x00013864);
PROVIDE(stock_soft_reset        = 0x000139D8);
PROVIDE(stock_tmos_epilogue     = 0x00013AE2);
PROVIDE(stock_tmos_boot         = 0x00013C1C);
PROVIDE(stock_df_read           = 0x000141C6);
PROVIDE(stock_df_erase          = 0x000141EE);
PROVIDE(stock_df_write          = 0x00014294);
PROVIDE(stock_send_vendor_rsp   = 0x000144B8);
PROVIDE(stock_usb_epilogue      = 0x00014562);
PROVIDE(stock_rf_rumble_xinput   = 0x00014D76);
PROVIDE(stock_rf_rumble_epilogue = 0x00014DCE);
PROVIDE(stock_rumble_curve      = 0x00014FEC);
PROVIDE(stock_stop_rumble       = 0x0001517E);
PROVIDE(stock_set_rumble_4ch    = 0x0001531C);
PROVIDE(stock_tmos_start_task   = 0x00015BAC);
PROVIDE(stock_ggs_set_param     = 0x0001A3D4);
PROVIDE(stock_gaprole_set_param = 0x000322D4);

SECTIONS {
  .hook_led  : { KEEP(*(.hook_led))  } > HOOK_LED
  .hook_tmos : { KEEP(*(.hook_tmos)) } > HOOK_TMOS

  .hook_boot : {
    KEEP(*(.hook_boot))
  } > HOOK_BOOT

  .hook_name : {
    KEEP(*(.hook_name))
  } > HOOK_NAME

  .hook_rumble : {
    KEEP(*(.hook_rumble))
  } > HOOK_RUMBLE

  .hook_usb : {
    KEEP(*(.hook_usb))
  } > HOOK_USB

  .hook_rf_rumble : { KEEP(*(.hook_rf_rumble)) } > HOOK_RF_RMB

  .hook_rcurve : { KEEP(*(.hook_rcurve)) } > HOOK_RCURVE

  .hook_disc : { KEEP(*(.hook_disc)) } > HOOK_DISC

  .tail_rodata : ALIGN(4) {
    KEEP(*(.rmap_0b22))
    *(.tail_rodata .tail_rodata.* .rodata .rodata.*)
  } > TAIL

  .tail_text : ALIGN(2) {
    KEEP(*(.tail_text))
    *(.tail_text.*)
    *(.text .text.*)
  } > TAIL

  .ram_state : ALIGN(4) {
    KEEP(*(.ram_state))
    *(.input_rodata)
  } > RAM_STATE

  .input_slot : {
    KEEP(*(.input_entry))
    *(.input_text .input_text.*)
  } > INPUT_SLOT

  .hook_pad : { KEEP(*(.hook_pad)) } > HOOK_PAD

  .ram_helper : ALIGN(2) { *(.ram_helper .ram_helper.*) } > RAM_HELPER

  /DISCARD/ : {
    *(.comment)
    *(.riscv.attributes)
    *(.eh_frame*)
    *(.note*)
  }
}
