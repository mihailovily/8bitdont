# 8bitdont

Custom multi-profile BLE firmware patcher, HID flasher/configurator, and `r79` crypto tool for the **8BitDo Ultimate 3C+** (`v1.02`, WCH CH585).

Replaces the stock Android/DInput Bluetooth mode (`2DC8:2067`, 8-bit sticks, proprietary rumble) with native Xbox Wireless Controller BLE profiles: 16-bit TMR stick axes, 10-bit triggers with trigger-lock support, `View + Menu` Share combo, and 4-channel independent vibration (grips + Impulse Triggers).

> **Status:** Patches, `r79` encryption/decryption, checksums, HID descriptors, stock DInput parity, ABI preservation, and 10 ms rumble timelines are checked by simulator tests. Hardware testing is pending; acceptance of the extended 52-sector MultiV2 image by the real bootloader is not yet proven.

## Profiles

| Profile | Flag | VID:PID | Input Report | Windows | Steam Input (`P1-P4`) | iOS / macOS | Output Suffix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Xbox Series X\|S** | `0b13` | `045E:0B13` (v5.09) | 16 B | Native XInput | Standard Xbox | Native | `_XboxBLE.dat` |
| **Xbox Elite Series 2** | `0b22` | `045E:0B22` (v5.13) | 19 B | Native XInput | Independent `P1-P4` | Standard Xbox | `_XboxElite2.dat` |
| **MultiV2** | `v2` | Switchable DInput / `0B13` / `0B22` | 31 / 16 / 19 B | Profile-dependent | Profile-dependent | Profile-dependent | `_MultiV2.dat` |

### Features

- **16-bit TMR sticks over BLE:** Reads the full unsigned 16-bit stick axes directly from RAM (`0x20009AFC` / `0x20009AF8`) instead of the stock 8-bit downscaled values.
- **10-bit triggers + stoppers:** Keeps the stock Hall sensor linearization LUT (`0x0003729C`), scales 8-bit linearized trigger values to 10-bit (`0..1023`), and preserves the hardware trigger-lock microswitches.
- **Share button combo:** Pressing `View + Menu` together sets Consumer Record (`0x00B2`) and suppresses `View` and `Menu` while held.
- **Native 4-channel rumble:** Handles Xbox BLE Output Report ID `0x03` (8 bytes) via the stock CH585 4-channel engine (`set_rumble_4ch` at `0x0001531C` and `stop_rumble` at `0x0001517E`). Supports 4-bit motor enable masks, direct `0..100` strength for grips and Impulse Triggers, `duration`, `delay`, and `loop_count`, preserves 10 ms single-tick pulses (`dur = 1`), and collapses zero-delay loops (`xinputhid.sys` continuous rumble) into seamless chunks.
- **Smart paddles (`0b22`):** Exposes `R4` (`P1`), `PR` (`P2`), `L4` (`P3`), and `PL` (`P4`) with `profile = 0` so Steam Input reads them independently. When a paddle has an onboard hardware remap assigned (`0x2000DC1C..0x2000DC28`), the remap fires normally and its `P1-P4` bit is suppressed.
- **USB & 2.4G untouched:** Wired USB and 2.4G dongle modes keep stock firmware behavior.
- **Safe rollback:** The bootloader region (`0x0000..0x5FFF`) is never modified. Stock firmware can be restored in BOOT mode with `8BitDo_Update_Gamepad.exe`.
- **MultiV2 configuration:** Persistent `ConfigV1`, runtime USB commands, profile hotkeys, deadzones, Y inversion, paddle remaps, LED control, and per-channel rumble gain.

## Requirements

- **To patch firmware:** Python 3.10+ (standard library only). Precompiled patch blobs are stored in `patches/`.
- **To rebuild C patches from source (`csrc/`):** `riscv-none-elf-gcc` (e.g., xPack GNU RISC-V Embedded GCC).
- **To flash/configure:** the `hidapi` Python package and a compatible native HID backend.
- **Stock firmware:** `Ultimate_3C_Plus_r79_V1.02.dat` (not included in this repository). Place it in `firmware/` or the repository root.

## Usage

### Interactive TUI

```bash
python patch_xbox_ble.py
```

Press Enter to pick the default stock `.dat` file, then choose profile `1` (`045E:0B13`) or `2` (`045E:0B22`).

### CLI Mode

```bash
# Xbox Series X|S (045E:0B13)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b13

# Xbox Elite Series 2 (045E:0B22)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b22

# Switchable DInput / Xbox Series / Xbox Elite 2 + ConfigV1
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p v2
```

### Run Simulator & Oscillogram Tests

Executes the compiled RV32IMC machine code from both patched images in a local CH585 CPU/memory simulator: all 11 buttons, 16 D-Pad states, 16-bit sticks, trigger stoppers, `View + Menu` Share combo, `P1-P4` smart remap, full `hid_rpt_cb` epilogue to `ret`, and 10 ms `rumble_tick` (`0x000151A4`) oscillograms with PWM driver interception (`0x200051A8`).

```bash
python tests/test_patch_sim.py
python tests/test_patch_sim.py -q                 # assertions only
python tests/test_patch_sim.py --csv rumble.csv   # export tick-by-tick PWM samples
python tests/test_v2_sim.py -q                  # MultiV2 firmware integration
python tests/test_flasher.py                    # HID bootloader + failure paths
python tests/test_config_proto.py               # ConfigV1 <-> emulated firmware
```

### Rebuild C Patch Blobs (Optional)

```bash
python csrc/build.py

# Or specify the toolchain path explicitly:
python csrc/build.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_v2.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
```

### Standalone r79 Crypto Tool

```bash
# Decrypt stock gamepad/adapter images and verify checksums + round-trip
python r79_tool.py

# Recalculate checksums and re-encrypt a modified .bin back to .dat
python r79_tool.py pack Ultimate_3C_Plus_r79_V1.02.dat modified.bin
```

## Flashing & Rollback

1. **Verify stock rollback first:** Boot the controller into BOOT mode and confirm that `8BitDo_Update_Gamepad.exe` flashes the stock `Ultimate_3C_Plus_r79_V1.02.dat` cleanly.
2. **Flash the patched image:** Flash `Ultimate_3C_Plus_r79_V1.02_XboxBLE.dat` or `Ultimate_3C_Plus_r79_V1.02_XboxElite2.dat`.
3. **Re-pair Bluetooth:** Remove any existing Bluetooth pairing for the controller on your PC/phone/Mac and pair it again, so the OS reads the updated PnP ID and HID Report Map.
4. **Steam Input paddles (`0b22` on Windows):** Enable *Xbox Extended Feature Support Driver* in Steam (Settings -> Controller).

Cross-platform HID flashing and MultiV2 configuration:

```bash
python -m core.flasher list
python -m core.flasher flash firmware/Ultimate_3C_Plus_r79_V1.02_MultiV2.dat --auto-boot --backup-dir backups
python -m core.config_proto info
python -m core.config_proto export config.json
python -m core.config_proto apply config.json --reboot
```

`--backup-dir` copies the input `.dat`; it is not a readback of firmware already installed on the controller.

## Technical Notes

- **MCU:** WCH CH585 (QingKe V4C, RV32IMAC + Zbs/Zbb + WCH XW compressed byte/halfword extensions), application flash base `0x00006000`.
- **r79 cipher:** 512-byte blocks (128 x 32-bit LE words), intra-block chaining (`CHAIN_ROT = 18`), `MASK_ROT = 17`, `STEP = 0x59505805`, `block_base = b * 0x04204200 + (b >> 6)`, and a 256-entry mirrored 16-bit seed table (`r79_masks.json`, XOR `0xF9`, including the block-383 `b & 0x80` quirk).
- **Checksums:** Dual 32-bit additive byte sums: CS1 at `0x33228` (`sum(bin[:img_end])`) and CS2 at `len - 4` (`sum(bin[:-4])`).

### Patch layout (v1.02, compiled with `riscv-none-elf-gcc -march=rv32imc -Os`)

| File offset | RAM / flash address | Size | Purpose |
| --- | --- | --- | --- |
| `0x33080` | `0x20009774` | 7 B | BLE PnP ID (`045E:0B13` or `045E:0B22`) |
| `0x330AC` | `0x200097A0` | 1 B | GATT Output Report Ref ID (`0x05` -> `0x03`) |
| `0x0C6FC` | `0x000126FC` | 44 B slot | `hid_rpt_cb` entry hook (`csrc/hooks.S`) |
| `0x3322C` | `0x0003922C` | `438/464 B` (`0b13`), `426/464 B` (`0b22`) of the free flash tail | HID Report Map (232 B for `0b13`, 219 B for `0b22`) + `ble_rumble_handler` |
| `0x003802` | `0x200037FE` | `322/614 B` (`0b13`), `422/614 B` (`0b22`) of the `.highcode` slot | `build_input_report` |
| `0x0024AE`, `0x0024CE`, `0x00251E` | `0x200024AA`, `0x200024CA`, `0x2000251A` | 3 x 2 B | BLE dedup & notification lengths (17/16 B or 20/19 B) |

## Repository Structure

```text
.
├── patch_xbox_ble.py       # Interactive / CLI firmware patcher (reads patches/ble_blobs.json)
├── r79_tool.py             # r79 decrypt/encrypt & checksum utility
├── r79_masks.json          # Recovered 256-entry r79 mask table
├── core/                   # HID flasher, ConfigV1 protocol, CLI configurators
├── patches/                # Precompiled v1 and MultiV2 patch blobs
├── csrc/
│   ├── xbox_ble.c          # Input builder, HID Report Maps, 4-ch BLE rumble handler
│   ├── hooks.S             # Minimal entry trampoline for hid_rpt_cb (0x000126FC)
│   ├── link.ld             # CH585 v1.02 memory map & stock symbol addresses
│   ├── build.py            # Compiles C/ASM patches into patches/ble_blobs.json
│   ├── xbox_ble_v2.c       # MultiV2 profiles, ConfigV1, USB commands
│   └── build_v2.py         # Builds patches/ble_v2_blob.json
├── tests/
│   └── test_patch_sim.py   # RV32IMC simulator, oscillograms & verification suite
├── tools/
│   ├── make_elf.py         # Builds ELF with CH585 Flash/SRAM segments for IDA/Ghidra
│   └── find_paddles.py     # Scans firmware for paddle bits and remap slots
└── firmware/               # Local .dat / .bin / .elf files (gitignored)
```

## Credits & References

- [aeromodes/8cryptdo](https://github.com/aeromodes/8cryptdo): 8BitDo firmware container and cipher architecture reference
- [ClosetPie107/8bitdo-u2w-custom-firmware](https://github.com/ClosetPie107/8bitdo-u2w-custom-firmware): Xbox Series (`0B13`) and Elite Series 2 (`0B22`) BLE HID descriptor and report layout reference
- [libsdl-org/SDL](https://github.com/libsdl-org/SDL): `SDL_hidapi_xboxone.c` paddle and profile byte parsing reference

## Disclaimer

This project is provided for educational and personal use only. Flashing modified firmware carries inherent risk: always keep the stock firmware on hand and use at your own risk. No proprietary 8BitDo firmware files are included in this repository.
