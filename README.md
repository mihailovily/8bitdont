# 8bitdont

Custom multi-profile BLE firmware patcher, HID flasher/configurator, and `r79` crypto tool for the **8BitDo Ultimate 3C+** (`v1.02`, WCH CH585).

Adds native Xbox Wireless Controller BLE profiles with 16-bit TMR stick axes, 10-bit triggers with trigger-lock support, `View + Menu` Share combo, and 4-channel independent vibration. MultiV2 can also retain the stock DInput profile.

> **Status:** Patches, `r79` encryption/decryption, checksums, HID descriptors, stock DInput parity, ABI preservation, and 10 ms rumble timelines are checked by simulator tests. Hardware testing is pending; acceptance of the extended 52-sector MultiV2 image by the real bootloader is not yet proven.

## Documentation

- [Project context and current architecture](docs/PROJECT_CONTEXT.md) — memory layout, data flow, invariants, and verification status.
- [Protocol reference](docs/PROTOCOL.md) — bootloader, USB vendor commands, ConfigV1, DataFlash, and BLE identity.
- [Testing and hardware validation](docs/TESTING.md) — automated suites, reproducibility, hardware gates, and result template.
- [Roadmap](docs/ROADMAP.md) — planned firmware features, GUI, BLE Feature 48, macros, and 2.4G adapter research.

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
- **USB & 2.4G scope:** BLE patches are designed to preserve stock wired and dongle behavior; hardware regression checks are still required.
- **Rollback design:** The bootloader region (`0x0000..0x5FFF`) is never modified. Verify stock recovery before experimenting with patched images.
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

Press Enter to pick the default stock `.dat` file, then choose `1` (`045E:0B13`), `2` (`045E:0B22`), or `3` (MultiV2).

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

Follow the gated procedure in [TESTING.md](docs/TESTING.md): prove stock recovery first, then a stock-size v1 image, and only then extended MultiV2. Remove stale Bluetooth pairings after changing profiles. For `0b22` paddles on Windows, enable *Xbox Extended Feature Support Driver* in Steam.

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

For the current v1/MultiV2 memory maps, flash budget, and safety invariants, see [PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md).

## Repository Structure

```text
.
├── patch_xbox_ble.py       # Interactive / CLI firmware patcher (reads patches/ble_blobs.json)
├── r79_tool.py             # r79 decrypt/encrypt & checksum utility
├── r79_masks.json          # Recovered 256-entry r79 mask table
├── core/                   # HID flasher, ConfigV1 protocol, CLI configurators
├── patches/                # Precompiled v1 and MultiV2 patch blobs
├── docs/                   # Architecture, protocol, testing, and roadmap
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
