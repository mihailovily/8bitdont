OUTPUT_ARCH(riscv)

MEMORY {
  HOOK_LED        (rx)  : ORIGIN = 0x00010334, LENGTH = 4
  HOOK_SNV        (rx)  : ORIGIN = 0x00010954, LENGTH = 4
  HOOK_MFG        (rx)  : ORIGIN = 0x000120A2, LENGTH = 4
  HOOK_RUMBLE     (rx)  : ORIGIN = 0x000126FC, LENGTH = 44
  HOOK_DISC       (rx)  : ORIGIN = 0x00012884, LENGTH = 8
  HOOK_BLE_CONN   (rx)  : ORIGIN = 0x00012982, LENGTH = 4
  HOOK_BOND       (rx)  : ORIGIN = 0x000129CC, LENGTH = 4
  HOOK_NAME       (rx)  : ORIGIN = 0x00012A72, LENGTH = 4
  HOOK_GATT       (rx)  : ORIGIN = 0x00012B34, LENGTH = 4
  HOOK_RPTM       (rx)  : ORIGIN = 0x00012B98, LENGTH = 4
  HOOK_BOOT       (rx)  : ORIGIN = 0x00013666, LENGTH = 6
  HOOK_WIPE       (rx)  : ORIGIN = 0x00013692, LENGTH = 4
  HOOK_BOND_ERASE (rx)  : ORIGIN = 0x00013956, LENGTH = 6
  HOOK_TMOS       (rx)  : ORIGIN = 0x00013C14, LENGTH = 8
  HOOK_USB        (rx)  : ORIGIN = 0x00014590, LENGTH = 18
  HOOK_CMD58      (rx)  : ORIGIN = 0x00014674, LENGTH = 4
  HOOK_RF_RMB     (rx)  : ORIGIN = 0x00014D6C, LENGTH = 10
  HOOK_RCURVE     (rx)  : ORIGIN = 0x0001514E, LENGTH = 4
  TAIL            (rx)  : ORIGIN = 0x0003922C, LENGTH = 19920
  HOOK_PAD        (rwx) : ORIGIN = 0x200036FC, LENGTH = 4
  INPUT_SLOT      (rwx) : ORIGIN = 0x200037FE, LENGTH = 10
  RAM_HELPER      (rwx) : ORIGIN = 0x20003808, LENGTH = 120
  RAM_STATE       (rwx) : ORIGIN = 0x20003880, LENGTH = 484
  HOOK_RF14       (rwx) : ORIGIN = 0x200047AC, LENGTH = 8
}

PROVIDE(stock_led_gpio           = 0x00010334);
PROVIDE(stock_led_gpio_cont      = 0x00010338);
PROVIDE(stock_led_preset         = 0x000103D6);
PROVIDE(stock_led_blink          = 0x00010514);
PROVIDE(stock_is_snv_nonempty    = 0x0001086A);
PROVIDE(stock_ble_init_cont      = 0x000109AA);
PROVIDE(stock_tx_queue_full      = 0x00010BE8);
PROVIDE(stock_dis_copy           = 0x00011FD8);
PROVIDE(stock_dis_err_ret        = 0x00011FE6);
PROVIDE(stock_dis_mfg_cont       = 0x000120A6);
PROVIDE(stock_rumble_fallback    = 0x00012728);
PROVIDE(stock_rumble_epilogue    = 0x0001276E);
PROVIDE(stock_disc_poweroff      = 0x0001288C);
PROVIDE(stock_disc_resume        = 0x000128A6);
PROVIDE(stock_is_pairing         = 0x00012A00);
PROVIDE(stock_gatt_reg_cont      = 0x00012B38);
PROVIDE(stock_rptm_cont          = 0x00012B9C);
PROVIDE(stock_save_nv27          = 0x0001385A);
PROVIDE(stock_load_bd_addr       = 0x00013864);
PROVIDE(stock_soft_reset         = 0x000139D8);
PROVIDE(stock_factory_wipe       = 0x00014C3E);
PROVIDE(stock_tmos_epilogue      = 0x00013AE2);
PROVIDE(stock_tmos_boot          = 0x00013C1C);
PROVIDE(stock_df_read            = 0x000141C6);
PROVIDE(stock_df_erase           = 0x000141EE);
PROVIDE(stock_df_write           = 0x00014294);
PROVIDE(stock_send_vendor_rsp    = 0x000144B8);
PROVIDE(stock_usb_epilogue       = 0x00014562);
PROVIDE(stock_rf_rumble_xinput   = 0x00014D76);
PROVIDE(stock_rf_rumble_epilogue = 0x00014DCE);
PROVIDE(stock_rumble_curve       = 0x00014FEC);
PROVIDE(stock_stop_rumble        = 0x0001517E);
PROVIDE(stock_set_rumble_4ch     = 0x0001531C);
PROVIDE(stock_tmos_start_task    = 0x00015BAC);
PROVIDE(stock_pwm_set            = 0x200051A8);
PROVIDE(stock_ggs_set_param      = 0x0001A3D4);
PROVIDE(stock_gaprole_set_param  = 0x000322D4);

SECTIONS {
  .hook_led        : { KEEP(*(.hook_led))        } > HOOK_LED
  .hook_snv        : { KEEP(*(.hook_snv))        } > HOOK_SNV
  .hook_mfg        : { KEEP(*(.hook_mfg))        } > HOOK_MFG
  .hook_rumble     : { KEEP(*(.hook_rumble))     } > HOOK_RUMBLE
  .hook_disc       : { KEEP(*(.hook_disc))       } > HOOK_DISC
  .hook_ble_conn   : { KEEP(*(.hook_ble_conn))   } > HOOK_BLE_CONN
  .hook_bond       : { KEEP(*(.hook_bond))       } > HOOK_BOND
  .hook_name       : { KEEP(*(.hook_name))       } > HOOK_NAME
  .hook_gatt       : { KEEP(*(.hook_gatt))       } > HOOK_GATT
  .hook_rptm       : { KEEP(*(.hook_rptm))       } > HOOK_RPTM
  .hook_boot       : { KEEP(*(.hook_boot))       } > HOOK_BOOT
  .hook_wipe       : { KEEP(*(.hook_wipe))       } > HOOK_WIPE
  .hook_bond_erase : { KEEP(*(.hook_bond_erase)) } > HOOK_BOND_ERASE
  .hook_tmos       : { KEEP(*(.hook_tmos))       } > HOOK_TMOS
  .hook_usb        : { KEEP(*(.hook_usb))        } > HOOK_USB
  .hook_cmd58      : { KEEP(*(.hook_cmd58))      } > HOOK_CMD58
  .hook_rf_rumble  : { KEEP(*(.hook_rf_rumble))  } > HOOK_RF_RMB
  .hook_rcurve     : { KEEP(*(.hook_rcurve))     } > HOOK_RCURVE

  .tail_rodata : ALIGN(4) {
    KEEP(*(.rmap_0b22))
    *(.tail_rodata .tail_rodata.* .rodata .rodata.*)
  } > TAIL

  .tail_text : ALIGN(2) {
    KEEP(*(.tail_text))
    *(.tail_text.*)
    *(.text .text.*)
  } > TAIL

  .hook_pad   : { KEEP(*(.hook_pad)) } > HOOK_PAD
  .input_slot : { KEEP(*(.input_entry)) *(.input_text .input_text.*) } > INPUT_SLOT
  .ram_helper : ALIGN(2) { *(.ram_helper .ram_helper.*) } > RAM_HELPER
  .ram_state  : ALIGN(4) { KEEP(*(.ram_state)) *(.input_rodata) } > RAM_STATE
  .hook_rf14  : { KEEP(*(.hook_rf14)) } > HOOK_RF14

  /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.eh_frame*) *(.note*) }
}
