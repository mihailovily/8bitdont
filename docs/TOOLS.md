# Helper Scripts (`tools/`)

The `tools/` directory contains standalone Python utilities for firmware inspection, ELF generation, reverse engineering (RE), and Windows polling-rate stress testing for the **8BitDo Ultimate 3C+** gamepad and its **2.4G adapter** (WCH CH585, RV32IMAC).

> **Note:** No script in `tools/` or `tools/archive/` is imported by the core package (`r79_tool.py`, `patch_xbox_ble.py`, `patch_adapter.py`, `verify.py`, `core/*`, `csrc/*`, `tui.py`). They are not required for normal patching, flashing, or configuration.

---

## Layout & Dependency Map

```mermaid
flowchart LR
  subgraph IN["Local inputs"]
    gp_dat["firmware/Ultimate_3C_Plus_r79_V1.02.dat"]
    gp_bin["firmware/3c_plus_gp.bin"]
    gp_elf["firmware/3c_plus_gp.elf"]
    ad_dat["firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat"]
    ad_bin["firmware/3c_plus_ad.bin"]
    ad_elf["firmware/3c_plus_ad.elf"]
    bl_bin["backups/bootloader_stock.bin"]
    bl_ad_bin["backups/bootloader_ad_stock.bin"]
    df_bin["backups/dataflash_stock.bin"]
    objdump["riscv-none-elf-objdump"]
  end

  subgraph ROOT_CORE["Shared repo modules"]
    r79["r79_tool.py"]
    bld["csrc/build.py (find_gcc)"]
  end

  subgraph TOOLS["tools/ — active helpers (6)"]
    ia["inspect_adapter.py"]
    ib["inspect_boot.py"]
    me["make_elf.py"]
    ma["make_elf_ad.py"]
    daa["diag_ad_all.py"]
    xs["xinput_stress.py"]
  end

  subgraph ARCHIVE["tools/archive/ — one-off RE & diag scripts (23)"]
    dbr["diag_bt_rumble.py"]
    fp["find_paddles.py"]
    av["audit_v2_spots.py"]
    d4["diag_stage4.py"]
    dgp["diag_gp_input_rumble.py"]
    iab["inspect_ad_boot.py"]
    ca["check_ad_layout.py"]
    d5["diag_stage5.py"]
    dg1["diag_ad_gip.py"]
    dg2["diag_ad_gip2.py"]
    cp1["check_prereqs.py"]
    cp2["check_prereqs2.py"]
    cp3["check_prereqs3.py"]
    cp4["check_prereqs4.py"]
    aa["analyze_adapter.py"]
    rap["re_adapter_proto.py"]
    rar["re_adapter_rf.py"]
    rab["re_adapter_bridge.py"]
    rapk["re_adapter_packets.py"]
    rad["re_adapter_details.py"]
    rg["re_gp_24g.py"]
    r2v["re_24g_verify.py"]
    r2f["re_24g_finish.py"]
  end

  aa --> fp
  cp2 --> cp1
  cp3 --> cp2
  cp4 --> cp2
  rar --> rap
  rapk --> rab
  rad --> rab
  r2v --> rg
  r2f --> rab
  r2f --> rg

  ad_dat --> ia
  ia -. "creates" .-> ad_bin
  ad_bin --> ma
  ma -. "creates" .-> ad_elf
  gp_bin --> me
  ad_elf --> ca
  ad_bin --> ca
  gp_dat --> ca
  bl_bin --> ib
  bl_ad_bin --> iab
  bl_bin --> d4
  gp_dat --> d4
  gp_elf --> dgp
  df_bin --> dgp
  ad_elf --> d5
  ad_elf --> dg1
  ad_bin --> dg1
  ad_elf --> dg2
  ad_elf --> daa
  gp_dat --> fp
  gp_dat --> av
  gp_dat --> dbr
  r79 --> ia
  r79 --> fp
  r79 --> av
  r79 --> ca
  bld --> ca
  bld --> ib
  bld --> iab
  bld --> d5
  bld --> dgp
  bld --> dg1
  bld --> dg2
  bld --> daa
  bld --> dbr
  objdump --> ca
  objdump --> ib
  objdump --> iab
  objdump --> d5
  objdump --> dgp
  objdump --> dg1
  objdump --> dg2
  objdump --> daa
  objdump --> dbr
```

---

## Typical Workflow

```mermaid
flowchart TD
  A["Ultimate_3C_Plus_Adapter_r79_V1.02.dat"] --> B["tools/inspect_adapter.py"]
  B --> C["firmware/3c_plus_ad.bin"]
  C --> D["tools/make_elf_ad.py"]
  D --> E["firmware/3c_plus_ad.elf"]
  E --> F["tools/diag_ad_all.py"]

  G["Ultimate_3C_Plus_r79_V1.02.dat"] --> H["r79_tool.py"]
  H --> I["firmware/3c_plus_gp.bin"]
  I --> J["tools/make_elf.py"]
  J --> K["firmware/3c_plus_gp.elf (Ghidra / objdump)"]

  N["backups/bootloader_stock.bin"] --> O["tools/inspect_boot.py"]
```

---

## Active Scripts — `tools/` (6 files)

Run these commands from the repository root.

| Script | Input | Output / Effect | External deps | Purpose |
| --- | --- | --- | --- | --- |
| `inspect_adapter.py` | `firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat` (or `argv[1]`) | Prints header, CS1/CS2, USB descriptors, and strings; writes `firmware/3c_plus_ad.bin` on success | `r79_tool.py` | Decrypt, verify integrity, and inspect the 2.4G adapter image |
| `inspect_boot.py` | `backups/bootloader_stock.bin` (or `argv[1]`) | Prints to stdout (temp ELF removed) | `csrc/build.py`, `riscv-none-elf-objdump` | Disassembles bootloader `_start` (`0x24FC..0x25E0`) and scans key constants (`APP_BASE`, `BOOT_MAGIC`, size limits) |
| `make_elf.py` | `firmware/3c_plus_gp.bin` (or `./3c_plus_gp.bin`) | Writes `firmware/3c_plus_gp.elf` (or `./3c_plus_gp.elf`) and prints GATT tables | stdlib | Builds gamepad ELF with `.flash`, `.highcode`, `.data`, `.bss` segments and symbols for Ghidra/`objdump` |
| `make_elf_ad.py` | `firmware/3c_plus_ad.bin` (or `./3c_plus_ad.bin`) | Writes `firmware/3c_plus_ad.elf` (or `./3c_plus_ad.elf`) | stdlib | Builds 2.4G adapter ELF with CH585 segments and USB/entry symbols |
| `diag_ad_all.py` | `firmware/3c_plus_ad.elf` | Prints to stdout (with `c.jal` decoding) | `csrc/build.py`, `objdump` | Dumps adapter USB IRQ router (`207D` vs active), mode switch (`0x10758`), timer/USB Reset, full EP0, `uptime_ms` (`0x200022F6`), `rf_connected` (`0x2000247C`), and EP2 RX / `rf_enqueue` queues |
| `xinput_stress.py` | Live controller (XInput slot + optional WinRT WGI) | Polling-interval stats, error counts, and final trigger state to stdout | stdlib (`ctypes`, Windows only) | Stress-tests `XInputGetState` polling rate across 4 phases (no rumble, XInput 2-ch 50 Hz, WGI 4-ch 50 Hz, WGI 4-ch 100 Hz). Supports `--slot`, `--wgi-index`, `-r/--rate`, `-s/--seconds`, `--wgi-only`, `--vib-check`; checks `XInputGetState`/`XInputSetState` errors, aborts on disconnect, and warns when multiple XInput/WGI devices create measurement ambiguity |

### Usage Examples

```powershell
python r79_tool.py                                    # decrypts & exports 3c_plus_gp.bin and 3c_plus_ad.bin next to their .dat files
python tools/inspect_adapter.py
python tools/make_elf.py
python tools/make_elf_ad.py
python tools/diag_ad_all.py
python tools/inspect_boot.py backups/bootloader_stock.bin
python tools/xinput_stress.py --slot 0 --wgi-index 0
```

---

## Archived RE Scripts — `tools/archive/` (23 files)

Completed one-off reverse-engineering and diagnostic scripts with hardcoded addresses for specific investigation milestones. Retained for reproducibility; `ROOT` / `REPO_ROOT` paths and `tools.archive.*` imports are updated.

### A. Gamepad one-off diagnostics & RE (5)

| Script | Input / deps | Description |
| --- | --- | --- |
| `diag_bt_rumble.py` | GP `.dat`, `csrc/build.py`, `objdump` | Builds a temp GP ELF and disassembles `HidEmu_Init`, `stock_load_bd_addr`, `stock_xinput_rumble`, `set_rumble_4ch`, `cmd_0x58_rumble_test`, `hw_set_pwm` |
| `find_paddles.py` | `firmware/Ultimate_3C_Plus_r79_V1.02.dat`, `r79_masks.json`, `r79_tool.py` | Finds callers of `0x20003746`, `bseti` for paddle bits (21, 25, 26, 30), and remap slot refs (`0x2000DC1C..DC28`). Exports `dis32` and `sext` |
| `audit_v2_spots.py` | `firmware/Ultimate_3C_Plus_r79_V1.02.dat`, `r79_tool.py` | Dumps USB vendor dispatcher, `HidEmu_Init`, and XREFs to `adv/scan` and `INPUT_SLOT` for MultiV2 |
| `diag_stage4.py` | `backups/bootloader_stock.bin`, GP `.dat`, `r79_tool.py`, `csrc/build.py`, `objdump` | Disassembles `r79` in the bootloader, `is_snv_nonempty`, `DIS 0x2A29`, `boot_mode` (exports `build_fake_elf`) |
| `diag_gp_input_rumble.py` | `firmware/3c_plus_gp.elf`, `backups/dataflash_stock.bin`, `csrc/build.py`, `objdump` | Inspects central stick/trigger loop (`0x20004720..0x200048C0`), RF ch `2` rumble, `stock_xinput_rumble` / `rumble_tick` / `set_rumble_4ch`, `NV ID 31` (`0x200097D8`), and `p0[0..31]` |

### B. 2.4G adapter one-off diagnostics & audit (5)

| Script | Input / deps | Description |
| --- | --- | --- |
| `inspect_ad_boot.py` | `backups/bootloader_ad_stock.bin`, `csrc/build.py`, `objdump` | Disassembles adapter bootloader (`_start @ 0x1DF8`, Flash limit `0x70000`, `r79` params `0x2920..0x29A0`, BOOT checks `0x20000580..0x20000840`) |
| `check_ad_layout.py` | `firmware/3c_plus_ad.elf`, `3c_plus_ad.bin`, GP `.dat`, `r79_tool.py`, `csrc/build.py`, `objdump` | Verifies hooks, RAM layout, and external refs to dead BLE regions (`AD BLE_A`, `AD GAPRole/Bond`) |
| `diag_stage5.py` | `firmware/3c_plus_ad.elf`, `csrc/build.py`, `objdump` | Disassembles `rf14 -> XInput` builder (`0x20003CDA`), USB vendor dispatcher (`0x20003414`), EP0 (`0x20002A60`), TMOS task (`0x20000A00`), and `RAM_USB_TASK` (`0x200083CC`) |
| `diag_ad_gip.py` | `firmware/3c_plus_ad.elf`, `firmware/3c_plus_ad.bin`, `csrc/build.py`, `objdump` | Inspects `_start` (`sp`/`gp`/`.bss`), `stock_usb_init`, EP0 vendor reqs, EP1 IN TX pipeline, bridge `0x20003B40`, and MS OS 1.0 tables (`0x0002FD00..0x0002FE00`) |
| `diag_ad_gip2.py` | `firmware/3c_plus_ad.elf`, `csrc/build.py`, `objdump` | Inspects `stage2_init`, EP0 vendor entry (`0x20002800`), `SET_CFG`/`SET_IF`, `usb_ep_send` tail, and callers of `0x20003CDA`/`0x200038C0` |

### C. Prerequisite check chain `check_prereqs*` (4)

| Script | Imports | Input / deps | Description |
| --- | --- | --- | --- |
| `check_prereqs.py` | — | GP `.dat`, `3c_plus_ad.bin`, `r79_tool.py` | Minimal RV32 disassembler and `ad_slice`, `gp_slice`, `dis`, `sext` helpers |
| `check_prereqs2.py` | `tools.archive.check_prereqs` | GP `.dat`, `3c_plus_ad.bin` | Implements `find_calls`; searches callers of `0x00014D3A`, `usb_switch_mode`, `set_ep_ready`, event handlers, and `SYS_ResetExecute` candidates |
| `check_prereqs3.py` | `tools.archive.check_prereqs2` | `3c_plus_ad.elf`, GP `.dat`, `objdump` | Disassembles TMOS task `0x20000A02`, EP2/EP3 OUT ISRs, and callers of `0x00014DDA`/`0x00014DE6` |
| `check_prereqs4.py` | `tools.archive.check_prereqs2` | `3c_plus_ad.elf`, GP `.dat`, `objdump` | Reads `0x105E2`, `0x1062C`, `0x10BD0`, `0x20000E80`, USB reset ISR tail, and callers of `0x200036FC` |

### D. 2.4G adapter protocol & bridge analysis (6)

| Script | Imports | Input | Description |
| --- | --- | --- | --- |
| `analyze_adapter.py` | `tools.archive.find_paddles` (`dis32`, `sext`) | `firmware/3c_plus_ad.bin` | Initial `stage2_init` analysis, HID descriptor search (`0xFFA0`/`0xFF00`/Gamepad), and XREFs to USB descriptors and vendor commands `0x50`/`0x77` |
| `re_adapter_proto.py` | — | `firmware/3c_plus_ad.bin` | Standalone adapter disassembler (`va_to_off`, `dis32`, `dis16`, `dump`) for USB/vendor protocol RE |
| `re_adapter_rf.py` | `tools.archive.re_adapter_proto` | `firmware/3c_plus_ad.bin` | Inspects vendor command jump table `0x51..0x5B` (`0x0002F8C4`) and RF/USB init routines |
| `re_adapter_bridge.py` | — | `firmware/3c_plus_ad.bin` | Standalone adapter disassembler for RF ↔ USB bridge analysis |
| `re_adapter_packets.py` | `tools.archive.re_adapter_bridge` | `firmware/3c_plus_ad.bin` | Dumps RF RX/TX callbacks, RF TMOS task, EP2/EP3 OUT, EP1 XInput IN, and main bridge loop (`0x20003B78`) |
| `re_adapter_details.py` | `tools.archive.re_adapter_bridge` | `3c_plus_ad.bin`, GP `.dat`, `r79_tool.py` | Dumps XInput builder tail, RF type 34, LED/route=4, RF TX enqueue, and callers of `gp_usb_vendor_disp`/`gp_set_rumble_4ch` |

### E. Gamepad 2.4G analysis (3)

| Script | Imports | Input | Description |
| --- | --- | --- | --- |
| `re_gp_24g.py` | — | GP `.dat`, `r79_tool.py` | Standalone gamepad disassembler (`gp_off`, `dis32`, `dis16`, `dump`) |
| `re_24g_verify.py` | `tools.archive.re_gp_24g` | GP `.dat` | Dumps unified TX router (`0x20000B00`), RX handler through `0x00014DE6`, and paddle remap helper (`0x20005324`) |
| `re_24g_finish.py` | `tools.archive.re_adapter_bridge`, `tools.archive.re_gp_24g` | `3c_plus_ad.bin`, GP `.dat` | Dumps `send_vendor_rsp`, RF-19 → USB EP3, 14B packet builder, and rumble wrapper (`0x00015380..0x00015430`) + callers |

---

## Notes & Limitations

- **Import-time execution:** `inspect_boot.py`, `diag_ad_all.py`, and most scripts in `tools/archive/` (unlike `tools/inspect_adapter.py` and `tools/archive/diag_stage4.py`, which guard execution with `if __name__ == "__main__":`) read files and print output immediately on import. Run them directly from the repository root.
- **Custom `objdump`:** `inspect_boot.py`, `diag_ad_all.py`, `inspect_ad_boot.py`, `check_ad_layout.py`, `diag_stage4.py`, `diag_stage5.py`, `diag_gp_input_rumble.py`, `diag_ad_gip.py`, `diag_ad_gip2.py`, `diag_bt_rumble.py`, `check_prereqs3.py`, and `check_prereqs4.py` call `find_gcc()` from `csrc/build.py` and use the adjacent `riscv-none-elf-objdump`.
- **Scope boundary:** all scripts in `tools/archive/` contain hardcoded addresses for the stock `V1.02 / r79` images and are not intended for reuse in runtime code or automated tests.
