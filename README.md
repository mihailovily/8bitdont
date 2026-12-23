# 8bitdont

Custom multi-profile BLE firmware patcher, HID flasher/configurator, and `r79` crypto tool for the **8BitDo Ultimate 3C+** (`v1.02`, WCH CH585).

Adds native Xbox Wireless Controller BLE profiles with 16-bit TMR stick axes, 10-bit triggers with trigger-lock support, `View + Menu` Share combo, and 4-channel independent vibration. MultiV2 can also retain the stock DInput profile.

> **Status:** Gamepad **Gates A–C passed on physical hardware** (stock recovery, `dumper`/`0xAE`, `bootloader_stock.bin`/`dataflash_stock.bin`, 56-sector MultiV2 `0x38000` / `229 376 B`, Windows `HID\...&IG_00` `Status: OK / Prob: 0 / 0x00000000`, `XInput slot: 0`, 4-ch `hidapi`, Web Gamepad API `effects: ['dual-rumble', 'trigger-rumble']`, iOS `0B13` without warnings, isolated `Windows 0B22 ↔ iPhone 0B13 ↔ DInput`, `is_usb_conn()` USB LED fix, 5-mode rumble + `HOOK_RF14`, `0xAE` unaligned tail `0x7FFD`, `0xA4` reboot over 2.4G, `OP_FINISH` ACK, and hotkey hold rate). Adapter **Gates A–B, 48-sector flash (`0x30000`), A/B `AdPersistV2` (`0x400`), `0xA4` reboot, Mode 0 (`2DC8:2069`, 1000 Hz), legacy Mode 1 (`045E:0B22`), Mode 2 Native Xbox Elite 2 GIP (`045E:0B00`, `38 B` `0x20` + `P1–P4`, 4-ch `0x09` rumble, `active_tail`, selectable `500/250/125 Hz` via `ad-rate`), and `Menu + LB + RB + A/B/X` hotkey are also hardware-verified** (`bootloader_ad_stock.bin` / `dataflash_ad_stock.bin` dumped; Flash ceiling `0x6000..0x70000`, no HW BOOT button; composite `2DC8:206A` retired after `Wdf01000.sys` BSOD). Linux/macOS support is expected by HID/SDL compatibility (not yet hardware-tested). All 18 host/simulator checks pass (`python verify.py -q --check-blobs`). Remaining open item is **Adapter v2.2 (EP0 HID hooks, clean DInput `2DC8:206B` + PID `0x0F`, DualSense Mode 3 `054C:0CE6`/`0DF2`)** — see [AUDIT_NOTES.md](docs/AUDIT_NOTES.md).

## Documentation

- [Project context and current architecture](docs/PROJECT_CONTEXT.md) — memory layout, data flow, invariants, and verification status.
- [Protocol reference](docs/PROTOCOL.md) — bootloader, USB vendor commands, ConfigV1, DataFlash, BLE identity, and 2.4G adapter bridge.
- [Testing and hardware validation](docs/TESTING.md) — automated suites, reproducibility, hardware gates, and result template.
- [Roadmap](docs/ROADMAP.md) — planned firmware features, GUI, BLE Feature 48, macros, and 2.4G adapter research.
- [Code audit notes](docs/AUDIT_NOTES.md) — pending review items, hardware checks, and intentional boundaries.
- [Changelog](CHANGELOG.md) — resolved fixes moved out of `AUDIT_NOTES.md`.
- [Helper scripts (`tools/`)](docs/TOOLS.md) — dependency map and pipeline for reverse-engineering utilities.

## Profiles

| Profile                                         | Flag       | VID:PID                                  | Input Report           | Windows           | Steam Input (`P1-P4`) | iOS / macOS       | Output Suffix           |
| ----------------------------------------------- | ---------- | ---------------------------------------- | ---------------------- | ----------------- | ----------------------- | ----------------- | ----------------------- |
| **Xbox Series X\|S**                      | `0b13`   | `045E:0B13` (v5.23 in MultiV2, `Microsoft`, `FW Rev 5.23.6.0`, `Model 1914`) | 16 B                   | OK (`IG_00` verified) | Standard Xbox           | OK (no warnings)    | `_XboxBLE.dat`        |
| **Xbox Elite Series 2**                   | `0b22`   | `045E:0B22` (v5.13, `Microsoft`, `FW Rev 5.23.6.0`, `Model 1797` in MultiV2) | 19 B                   | OK (`IG_00` slot 0)   | Independent `P1-P4`   | OK (Standard Xbox)  | `_XboxElite2.dat`     |
| **MultiV2**                               | `v2`     | Switchable DInput / `0B13` / `0B22`  | 31 / 16 / 19 B         | Profile-dependent | Profile-dependent       | Profile-dependent | `_MultiV2.dat`        |
| **0xAE Service Dumper**                   | `dumper` | `2DC8:2066` (Stock BLE)                | Stock (31 B)           | Stock             | Stock                   | Stock             | `_Dumper0xAE.dat`     |
| **Adapter Dumper** (`patch_adapter.py`) | `dumper` | `2DC8:2069` (Stock XInput)             | Stock XInput           | Stock             | Stock                   | Stock             | `_Dumper0xAE.dat`     |
| **Adapter v2.1** (`patch_adapter.py`)   | `v2`     | Switchable `2DC8:2069` / `045E:0B22` / `045E:0B00` (single-IF GIP) | 20 B XInput / 20 B HID / 38 B GIP | Native XInput+WGI in Mode 2 (`500/250/125 Hz`) | `P1-P4` in `0B22`/`0B00` | Profile-dependent | `_Switchable0B22.dat` |

### Features

- **16-bit TMR sticks over BLE:** Reads the full unsigned 16-bit stick axes directly from RAM (`0x20009AFC` / `0x20009AF8`) instead of the stock 8-bit downscaled values.
- **10-bit triggers + stoppers:** Keeps the stock Hall sensor linearization LUT (`0x0003729C`), scales 8-bit linearized trigger values to 10-bit (`0..1023`), and preserves the hardware trigger-lock microswitches.
- **Share button combo:** Pressing `View + Menu` together sets Consumer Record (`0x00B2`) and suppresses `View` and `Menu` while held.
- **Native 4-channel rumble:** Handles Xbox BLE Output Report ID `0x03` (8 bytes) via the stock CH585 4-channel engine (`set_rumble_4ch` at `0x0001531C` and `stop_rumble` at `0x0001517E`). Supports 4-bit motor enable masks, direct `0..100` strength for grips and Impulse Triggers, `duration`, `delay`, and `loop_count`, preserves 10 ms single-tick pulses (`dur = 1`), and collapses zero-delay loops (`xinputhid.sys` continuous rumble) into seamless chunks.
- **Smart paddles (`0b22`):** Exposes `R4` (`P1`), `PR` (`P2`), `L4` (`P3`), and `PL` (`P4`) with `profile = 0` so Steam Input reads them independently. When a paddle has an onboard hardware remap assigned (`0x2000DC1C..0x2000DC28`), the remap fires normally and its `P1-P4` bit is suppressed.
- **USB & 2.4G scope:** BLE patches are designed to preserve stock wired and dongle behavior; hardware regression checks are still required.
- **Rollback design:** The bootloader region (`0x0000..0x5FFF`) is never modified. Verify stock recovery before experimenting with patched images.
- **MultiV2 configuration & 2.4G integration:** Atomic A/B `PersistV2` (`0x400`/`0x500`, page 0 untouched) with `ConfigV1` + per-profile `bd_addr[3][6]` and legacy migration, 3 isolated SNV bond pairs (`0x7E00/7D00`, `0x7C00/7B00`, `0x7A00/7900` via `HOOK_SNV`/`HOOK_BOND`/`HOOK_BOND_ERASE`/`HOOK_WIPE`), `v2_bond_post_pair` failure guard and clean first-pair `BD_ADDR` persistence, runtime USB commands (`0xA0..0xA4`, `0xAE` with bounds/wraparound guards), wireless 2.4G config tunnel (`--via-24g` via stock `2DC8:2069` adapter), unified 5-mode 4-channel rumble engine (`HOOK_RUMBLE` + `HOOK_RF_RMB` routing `[0x03, ...]` and `00 08` via `stock_set_rumble_4ch`, `HOOK_RCURVE @ 0x0001514E -> v2_rumble_curve_hook -> 0x00014FEC`), unified `deadzone` & `INV_LY`/`INV_RY` across BLE, 2.4G, and USB (`HOOK_RF14 @ 0x200047AC`, skips factory test mode `*s3`), disconnect guard (`HOOK_DISC @ 0x00012884`: `0x13` resumes ×4 then powers off, `0x15` instant off, all other reasons incl. `0x08` resume and reset `disc_streak`, clears `ble_connected`), `HOOK_BLE_CONN` (`0x00012982`), `HOOK_GATT`/`HOOK_RPTM` (18 attrs, Feature 48 `mode=0`) + `0x0F:0x97` `75 04 95 01` Report Map fix, BT-only white LED profile blink (`led_mode 0` → TMOS `0x2000` restores preset `4/16`; `led_mode 1` stock; `led_mode 2` force-off via `HOOK_LED`, immediate `0xA2`/`0xA3` recovery when leaving `LED_OFF`), immediate `stock_stop_rumble()` on `0xA2` `RUMBLE_OFF`/zero-gain, release-before-reboot profile hotkeys with gain-scaled tactile rumble (`v2_hotkey_tick` → TMOS `evt 0x2000`), DIS `0x2A29` (`"Microsoft"` via `HOOK_MFG` with `s1 = maxLen` clamp) / `0x2A26` / `0x2A24` spoofing, SRAM-resident paddle-remap helper (`v2_paddle_remap` + `.input_rodata` `pad_src`/`pad_slot`, chaining prevented via `orig_btns`), exact-center Y inversion (`0x8000 -> 0x8000`), and per-channel rumble gain.
- **Bootloader expansion headroom:** The dumped real bootloader (`0x0000..0x3458`, `LB + RB` hardware BOOT trigger) allows erasing/writing the full CH585 Code Flash `0x00006000..0x00070000` (106 sectors / 424 KB, `APP_FLASH_END = 0x70000` in `core/flasher.py`) and checks only `VID:PID` + `CS1` (`img_end`) at startup; MultiV2 now spans **56 sectors (`0x38000` / `229 376 B`)** using `6538/19920 B` (`32.82%`) in `TAIL`, leaving `13 382 B` free.
- **Stock-size `0xAE` dumpers:** Minimal images for both gamepad (`209 920 B`, BLE untouched) and 2.4G adapter (`176 640 B`, radio/USB untouched) to dump bootloaders and DataFlash with bounds/wraparound checks.
- **Switchable 2.4G Adapter v2.1 (`patch_adapter.py -p v2`):** Extended 48-sector (`0x30000` / `196 608 B`) adapter firmware switching between stock XInput (`2DC8:2069`, 1000 Hz), legacy USB HID Xbox Elite 2 (`045E:0B22`, 233 B Report Map with `0x0F:0x97` fix, `if1` `0xFFA0`, independent `P1-P4`, and 4-channel rumble clamped `<= 9 B` over RF ch `2`), and **Native single-interface USB Xbox Elite Series 2 GIP (`045E:0B00`, `bcdDevice=0x0408`, FW `4.8`, `FF/47/D0` + `XGIP10`, `32 B` cfg)** for native Windows XInput + WGI 4-channel Impulse Triggers + independent `P1-P4` (`38 B` extended `0x20` input report, `pkt[3]=0x22`, `pkt[18]=pads`). Uses `active_tail` (`200 ms`), dynamic `bInterval` (`2/4/8 ms` = `500/250/125 Hz` via `AdConfigV1.flags` bits `2..3` / `ad-rate` and `GipState.cfg_desc[32]`), `0x02`/`0x01`/`0x04` (198 B w/ PC USB Security Opt-Out GUID)/`0x05`/`0x07`/`0x20`/`0x09`, stop-rumble on `0x05 0x01/0x04`, `IDLE 207D`, and `cfg_epoch` changes, and `RAM_USB_MODE` (`0x20008294`) `IDLE 207D` guard (`0xFFA0` stays accessible when gamepad is off). Uses atomic A/B `AdPersistV2` (`0x400`/`0x500`, legacy migration from `32..39`), on-gamepad mode-switch hotkey (`Menu + LB + RB + A/B/X` exact mask `0x4623FFFF` for 800 ms, latched `hotkey_state = 4` after queuing reboot), `0xA0..0xA4`, and `0xAE` diagnostics (incl. `GIP->rx_log[8]` @ `0x2000E028`). *(Hardware-verified; composite `2DC8:206A` retired after `Wdf01000.sys` BSOD.)*
- **Browser WebHID helper (`flash.html`):** Single-file ConfigV1 editor, USB/2.4G-tunnel/local-adapter WebHID client (including Adapter v2 mode switching), and `0xAE` dumper (served over `localhost` in Chrome/Edge) while the PySide6 desktop app is planned.

## Requirements

- **To patch firmware:** Python 3.13+ (standard library only; `pyproject.toml` requires `>=3.13`). Precompiled patch blobs are stored in `patches/`.
- **To rebuild C patches from source (`csrc/`):** `riscv-none-elf-gcc` (e.g., xPack GNU RISC-V Embedded GCC).
- **To flash/configure:** the `hidapi` Python package and a compatible native HID backend.
- **To run the Textual TUI (`tui.py`):** `textual` (installed via `poetry install`, entry point `8bitdont = "tui:main"`).
- **Stock firmware:** `Ultimate_3C_Plus_r79_V1.02.dat` (not included in this repository). Place it in `firmware/` or the repository root.

## Usage

### Textual TUI (`tui.py`)

Full-screen terminal interface (`cfdisk`/`nmtui` style) backed by `core/device_manager.py` (shared layer for future PySide6 reuse):

```bash
poetry run 8bitdont
# or:
poetry run python tui.py
```

Controls: **`F1`–`F6`** (or **`1`–`6`** outside inputs/dropdowns) switch **Flash / Adapter / Gamepad / Service / Build / Help**, arrows/`Tab`/`Enter` navigate, **`F7`** refreshes `.dat` and HID devices, **`F9`** toggles the event log, and **`q`/`Ctrl+Q`** quits. Sliders (`Rumble Gain` / `Deadzone`) support mouse drag, `◀`/`▶` click, `←`/`→` (±5), `-`/`+` (±1), and `Home`/`End`; paddle slots follow physical layout (`L4`/`R4` top, `PL`/`PR` bottom) with **`[Комбо]`** multi-button modals, live `ConfigV1` CRC/flags/`На лету`/`Нужен ребут` metadata, **`[JSON / Hex]`** preview, `MAC (0x1F)`, and context tooltips.

### Interactive Patcher CLI (`patch_xbox_ble.py`)

```bash
python patch_xbox_ble.py
```

Press Enter to pick the default stock `.dat` file, then choose `1` (`045E:0B13`), `2` (`045E:0B22`), `3` (MultiV2), or `4` (Stock + `0xAE` Service Dumper).

### CLI Mode

```bash
# Xbox Series X|S (045E:0B13)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b13

# Xbox Elite Series 2 (045E:0B22)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b22

# Switchable DInput / Xbox Series / Xbox Elite 2 + ConfigV1
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p v2

# Stock-size 0xAE service dumper (209 920 B, BLE untouched)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p dumper

# 2.4G adapter stock-size 0xAE dumper (176 640 B) / 48-sector Adapter v2.1 (196 608 B)
python patch_adapter.py -i firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat -p dumper
python patch_adapter.py -i firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat -p v2
```

### Run Simulator & Oscillogram Tests

Executes the compiled RV32IMC machine code from both patched images in a local CH585 CPU/memory simulator: all 11 buttons, 16 D-Pad states, 16-bit sticks, trigger stoppers, `View + Menu` Share combo, `P1-P4` smart remap, full `hid_rpt_cb` epilogue to `ret`, and 10 ms `rumble_tick` (`0x000151A4`) oscillograms with PWM driver interception (`0x200051A8`).

```bash
python verify.py -q --check-blobs                 # full build, blob-parity, patch & test run (19 steps)
python tests/test_patch_sim.py
python tests/test_patch_sim.py -q                 # assertions only
python tests/test_patch_sim.py --csv rumble.csv   # export tick-by-tick PWM samples
python tests/test_v2_sim.py -q                  # MultiV2 firmware integration
python tests/test_flasher.py                    # HID bootloader + failure paths
python tests/test_config_proto.py               # ConfigV1, dumper & 2.4G tunnel integration
python tests/test_device_manager.py             # device_manager & headless Textual TUI Pilot tests
python tests/test_adapter_sim.py                # 2.4G adapter dumper, v2 & E2E GP<->AD simulator
node tests/test_flash_html.mjs                  # flash.html JS/WebHID logic tests
```

### Rebuild C Patch Blobs (Optional)

```bash
python csrc/build.py
python csrc/build_v2.py
python csrc/build_dumper.py
python csrc/build_ad_dumper.py
python csrc/build_ad_v2.py

# Or specify the toolchain path explicitly:
python csrc/build.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_v2.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_dumper.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_ad_dumper.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_ad_v2.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
```

### Standalone r79 Crypto Tool

```bash
# Decrypt stock gamepad/adapter images and verify checksums + round-trip
python r79_tool.py

# Recalculate checksums and re-encrypt a modified .bin back to .dat
python r79_tool.py pack Ultimate_3C_Plus_r79_V1.02.dat modified.bin
```

## Flashing & Rollback

Follow the gated procedure in [TESTING.md](docs/TESTING.md): prove stock recovery first, then a stock-size v1 image, and only then extended MultiV2. Remove stale Bluetooth pairings after changing profiles. For `0b22` paddles on Windows, enable *Xbox Extended Feature Support Driver* in Steam.

Cross-platform HID flashing and MultiV2 configuration:

```bash
python -m core.flasher list
python -m core.flasher flash firmware/Ultimate_3C_Plus_r79_V1.02_MultiV2.dat --auto-boot --backup-dir backups --trace flash.log
python -m core.config_proto info
python -m core.config_proto --via-24g info         # wireless via 2.4G adapter (2DC8:2069)
python -m core.config_proto --adapter info         # local 2.4G adapter info (dumper / Adapter v2.1; 2DC8:207D in Mode 2)
python -m core.config_proto --adapter ad-mode 0b22 --share-star --reboot
python -m core.config_proto --adapter ad-mode gip --reboot
python -m core.config_proto --adapter ad-rate 500 --reboot   # 500 / 250 / 125 Hz GIP bInterval
python -m core.config_proto export config.json
python -m core.config_proto apply config.json --reboot
python -m core.config_proto dump-df dataflash.bin
python -m core.config_proto dump-boot bootloader.bin
```

`core.flasher flash` also supports `--device <id>`, `--force`, and `--no-verify`. `--backup-dir` copies the input `.dat`; it is not a readback of firmware already installed on the controller.

### Browser WebHID Configurator (`flash.html`)

Serve the repository root over HTTP (WebHID requires `localhost` or HTTPS in Chrome/Edge rather than `file://`):

```bash
python -m http.server 8000
```

Then open [http://localhost:8000/flash.html](http://localhost:8000/flash.html). It supports ConfigV1 editing/validation, live USB `if1` (`2DC8:2066`), wireless 2.4G tunnel (`2DC8:2069`), local adapter mode (including Adapter v2.1 `XInput`/`045E:0B22`/`045E:0B00` switching and `0xAE` dumps with SHA-256), Poetry/system-python CLI cheat sheets, and software BOOT (`0x50`, local USB only). In Mode 2 (`045E:0B00`), power off the gamepad to expose `0xFFA0` on `2DC8:207D` (or use `--adapter ad-rate` via CLI).

## Technical Notes

- **MCU:** WCH CH585 (QingKe V4C, RV32IMAC + Zba/Zbb/Zbs + WCH XW compressed byte/halfword extensions), application flash base `0x00006000`.
- **r79 cipher:** 512-byte blocks (128 x 32-bit LE words), intra-block chaining (`CHAIN_ROT = 18`), `MASK_ROT = 17`, `STEP = 0x59505805`, `block_base = b * 0x04204200 + (b >> 6)`, and a 256-entry mirrored 16-bit seed table (`r79_masks.json`, XOR `0xF9`, including the block-383 `b & 0x80` quirk). Verified to match the hardware bootloader through at least 63 sectors.
- **Checksums:** Dual 32-bit additive byte sums: CS1 at `0x33228` (`sum(bin[:img_end])`) and CS2 at `len - 4` (`sum(bin[:-4])`).

For the current v1/MultiV2 memory maps, flash budget, and safety invariants, see [PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md).

## Repository Structure

```text
.
├── patch_xbox_ble.py       # Interactive / CLI firmware patcher (reads patches/*.json)
├── patch_adapter.py        # Stock-size 0xAE dumper & Adapter v2 patcher for 2.4G adapter
├── verify.py               # Unified build, --check-blobs parity, patch, and test runner
├── tui.py                  # Textual TUI (Flash / Adapter / Gamepad / Service / Build) on top of core/
├── flash.html              # Single-file WebHID configurator, dumper, Poetry toggle & CLI cheat sheets (RU)
├── r79_tool.py             # r79 decrypt/encrypt & checksum utility
├── r79_masks.json          # Recovered 256-entry r79 mask table
├── core/
│   ├── flasher.py          # HID bootloader client, tracing, device selection & safety checks
│   ├── config_proto.py     # ConfigV1/AdConfigV1 codec & USB / 2.4G-tunnel / adapter vendor client
│   └── device_manager.py   # Shared .dat scanner, smart_flash, HID lock & BuildController for UI frontends
├── patches/                # Precompiled v1, MultiV2, gamepad/adapter dumper & Adapter v2 blobs
│   ├── ble_blobs.json
│   ├── ble_v2_blob.json
│   ├── dumper_blob.json
│   ├── ad_dumper_blob.json
│   └── ad_v2_blob.json
├── docs/                   # Architecture, protocol, testing, roadmap, tools & audit notes
├── CHANGELOG.md            # History of resolved bugs and Stage 4 fixes
├── csrc/
│   ├── config_v1.h         # Shared ConfigV1 binary layout (36 B)
│   ├── xbox_ble.c          # v1 input builder, HID Report Maps, 4-ch BLE rumble handler
│   ├── hooks.S             # v1 entry trampoline for hid_rpt_cb (0x000126FC)
│   ├── link.ld             # v1 CH585 v1.02 memory map & stock symbol addresses
│   ├── build.py            # Compiles v1 C/ASM patches into patches/ble_blobs.json
│   ├── xbox_ble_v2.c       # MultiV2 profiles, ConfigV1, USB/RF rumble, paddle remap, 0xAE dumper
│   ├── hooks_v2.S          # MultiV2 LED/SNV/MFG/rumble/disc/conn/bond/name/GATT/rptm/boot/wipe/TMOS/USB/RF/rcurve/pad/input hooks
│   ├── link_v2.ld          # MultiV2 56-sector memory map, RAM_HELPER & RAM_STATE layout
│   ├── build_v2.py         # Builds patches/ble_v2_blob.json
│   ├── dumper_0xae.c       # Stock-size 0xAE service dumper (shared by GP & adapter)
│   ├── hooks_dumper.S      # Dumper USB if1 hook (0x00014590)
│   ├── link_dumper.ld      # Dumper linker script (stock 464 B tail)
│   ├── build_dumper.py     # Builds patches/dumper_blob.json
│   ├── hooks_ad_dumper.S   # Adapter dumper USB if1 hook (0x2000348A)
│   ├── link_ad_dumper.ld   # Adapter dumper linker script (348 B DEAD_BLE slot)
│   ├── build_ad_dumper.py  # Builds patches/ad_dumper_blob.json
│   ├── adapter_v2.c        # Adapter v2 switchable XInput / 045E:0B22 USB HID & AdConfigV1
│   ├── hooks_ad_v2.S       # Adapter v2 boot/EP0/USB/EP1/EP2/input hooks
│   ├── link_ad_v2.ld       # Adapter v2.1 48-sector linker script (10 hooks, TAIL, RAM_STATE)
│   └── build_ad_v2.py      # Builds patches/ad_v2_blob.json
├── tests/
│   ├── test_patch_sim.py   # v1 RV32IMC simulator, oscillograms & verification suite
│   ├── test_v2_sim.py      # MultiV2 simulator, DInput parity, RF rumble, DataFlash & ABI suite
│   ├── test_flasher.py     # HID bootloader flasher & failure-path tests
│   ├── test_config_proto.py# ConfigV1, dumper & 2.4G tunnel integration tests
│   ├── test_device_manager.py # device_manager unit tests & headless Textual TUI Pilot tests
│   ├── test_adapter_sim.py # Adapter dumper, Adapter v2 & E2E GP<->AD simulator suite
│   └── test_flash_html.mjs # Node.js tests for flash.html ConfigV1/AdConfigV1/WebHID logic
├── tools/                  # See docs/TOOLS.md for full map & diagram
│   ├── inspect_adapter.py  # Decrypts/verifies adapter .dat, dumps USB descriptors & saves 3c_plus_ad.bin
│   ├── inspect_boot.py     # Disassembles bootloader _start and scans key constants
│   ├── make_elf.py         # Builds gamepad ELF with CH585 Flash/SRAM segments
│   ├── make_elf_ad.py      # Builds 2.4G adapter ELF
│   ├── diag_ad_all.py      # Dumps adapter USB IRQ router, EP0 dispatch, mode switch & EP2 queue
│   ├── xinput_stress.py    # Windows XInput + WGI 4-ch vibration polling-rate stress tool
│   └── archive/            # Completed one-off RE/diagnostic scripts (23 files)
└── firmware/               # Local .dat / .bin / .elf files (gitignored)
```

## Credits & References

- [aeromodes/8cryptdo](https://github.com/aeromodes/8cryptdo): 8BitDo firmware container and cipher architecture reference
- [ClosetPie107/8bitdo-u2w-custom-firmware](https://github.com/ClosetPie107/8bitdo-u2w-custom-firmware): Xbox Series (`0B13`) and Elite Series 2 (`0B22`) BLE HID descriptor and report layout reference
- [libsdl-org/SDL](https://github.com/libsdl-org/SDL): `SDL_hidapi_xboxone.c` paddle and profile byte parsing reference

## Disclaimer

This project is provided for educational and personal use only. Flashing modified firmware carries inherent risk: always keep the stock firmware on hand and use at your own risk. No proprietary 8BitDo firmware files are included in this repository.
