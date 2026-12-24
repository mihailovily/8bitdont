<h1 align="center">
8bitdont
</h1>

<p align="center">
  <b>Open-source firmware patcher, HID flasher, and configurator for the 8BitDo Ultimate 3C+</b><br>
  Native Xbox BLE profiles (Series X|S &amp; Elite Series 2), switchable 2.4G adapter modes including Xbox Elite 2 GIP, 16-bit TMR sticks, 10-bit triggers, independent paddles, and 4-channel vibration — managed live via TUI or CLI.
</p>

---

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows_11_%7C_iOS_%7C_Linux%2FmacOS_untested-0070D1?style=flat-square" alt="Platform">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0--or--later-2ea44f?style=flat-square" alt="License"></a>
  <img src="https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square" alt="Python">
  <img src="https://img.shields.io/badge/MCU-WCH_CH585-orange?style=flat-square" alt="MCU">
</p>

<p align="center">
  <a href="docs/ARCHITECTURE.md"><img src="https://img.shields.io/badge/Docs-Architecture-0070D1?style=flat-square" alt="Documentation"></a>
  <a href="https://github.com/mihailovily/8bitdont/releases/latest"><img src="https://img.shields.io/badge/Release-v1.0.0-blue?style=flat-square" alt="Release v1.0.0"></a>
  <a href="#donate"><img src="https://img.shields.io/badge/Donate-USDT-26A17B?style=flat-square&logo=tether&logoColor=white" alt="Donate USDT"></a>
</p>

---

## Overview

**8bitdont** is an open-source ecosystem for the **8BitDo Ultimate 3C+** gamepad and its **2.4G USB adapter** (`v1.02 / r79`, WCH CH585, RV32IMAC). It decrypts and patches stock firmware images, flashes them safely through the native HID bootloader (without modifying the bootloader region), and provides a full-screen Textual TUI (`8bitdont`) and CLI utilities for live runtime configuration and diagnostics over USB or wirelessly through the 2.4G adapter.

No proprietary 8BitDo firmware binaries are included in this repository — users supply their own stock `.dat` files.

## Supported Hardware & Profiles

| Target | Profile flag | VID:PID | Input report | Windows 11 | iOS | Linux / macOS<sup>1</sup> | Output suffix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gamepad — **Xbox Series X\|S** | `0b13` | `045E:0B13` | 16 B | ✅ | ✅ | Untested | `_XboxBLE.dat` |
| Gamepad — **Xbox Elite Series 2** | `0b22` | `045E:0B22` | 19 B | ✅<sup>2</sup> | Standard Xbox | Untested | `_XboxElite2.dat` |
| Gamepad — **MultiV2** (switchable) | `v2` | DInput / `0B13` / `0B22` | 31 / 16 / 19 B | ✅ | ✅ (`0B13`) | Untested | `_MultiV2.dat` |
| Gamepad — **0xAE Dumper** | `dumper` | `2DC8:2066` (stock BLE) | 31 B | ✅ | Stock | Untested | `_Dumper0xAE.dat` |
| Adapter — **0xAE Dumper** | `dumper` | `2DC8:2069` (stock XInput) | 20 B | ✅ | — | Untested | `_Dumper0xAE.dat` |
| Adapter — **v2.1** (switchable) | `v2` | `2DC8:2069` / `045E:0B22` / `045E:0B00` | 20 / 20 / 38 B | ✅<sup>3</sup> | — | Untested | `_Switchable0B22.dat` |

<sup><i>1. Expected to work via standard HID/SDL drivers, but not yet verified on physical Linux or macOS hardware — community reports welcome.</i></sup><br>
<sup><i>2. For independent <code>P1–P4</code> paddles on Windows over BLE <code>0B22</code>, enable <b>Xbox Extended Feature Support Driver</b> in Steam.</i></sup><br>
<sup><i>3. Mode 0 (<code>2DC8:2069</code>, 1000 Hz XInput) and Mode 2 (<code>045E:0B00</code>, native single-interface Elite Series 2 GIP with <code>P1–P4</code>, 4-ch rumble, and <code>500/250/125 Hz</code> via <code>ad-rate</code>) are hardware-verified on Windows 11. Mode 1 (<code>045E:0B22</code>) enumerates as generic USB HID.</i></sup>

## Features

### Gamepad Firmware (MultiV2 — 56 sectors)

- **Switchable BLE profiles** — stock DInput, Xbox Series X|S (`045E:0B13`, Model `1914`), and Xbox Elite Series 2 (`045E:0B22`, Model `1797`) with proper DIS/PnP identity so hosts pair cleanly (including iOS `0B13` without firmware-update warnings).
- **16-bit TMR sticks & 10-bit triggers** — reads full 16-bit unsigned stick axes over BLE, keeps stock Hall-trigger linearization and physical trigger-lock microswitches, and applies unified deadzones and Y-axis inversion across BLE, 2.4G, and USB.
- **Smart independent paddles (`P1–P4`)** — exposes `R4` (`P1`), `PR` (`P2`), `L4` (`P3`), and `PL` (`P4`) to Steam Input and WGI; automatically suppresses a raw paddle bit when an onboard hardware remap is assigned to it.
- **Share combo & Star remap** — `View + Menu` triggers Consumer Record (`Share`), or remap the dedicated `Star` button directly.
- **5-mode 4-channel vibration engine** — `native 4ch`, `mirror max(L,R) to triggers`, `off`, `trigger on press`, and `proportional triggers`, with per-channel gain (`0..100%`) across Xbox BLE, DInput, and 2.4G/USB XInput.
- **Atomic configuration & isolated pairings** — A/B DataFlash persistence leaves stock page 0 and factory calibration untouched; three isolated BLE bonding slot pairs keep Windows, iOS, and DInput pairings separate across profile switches.
- **LED controls & instant recovery** — profile-blink (Bluetooth only), stock, and force-off modes with immediate LED recovery when leaving `LED_OFF` (including USB and 2.4G) and immediate motor stop on `RUMBLE_OFF`/zero-gain.
- **On-controller profile hotkeys** — switch profiles on Bluetooth with a gain-scaled tactile pulse and automatic release-before-reboot guard.

### 2.4G Adapter Firmware (v2.1 — 48 sectors)

- **Three boot-selectable USB modes** — Mode 0 Stock XInput (`2DC8:2069`, 1000 Hz), Mode 1 legacy USB HID (`045E:0B22`), and Mode 2 **native single-interface Xbox Elite Series 2 GIP (`045E:0B00`)** with native Windows XInput + WGI 4-channel Impulse Triggers and independent `P1–P4` paddles.
- **Selectable GIP polling rate (`ad-rate`)** — `500 Hz` (default), `250 Hz`, or `125 Hz` with a `200 ms` `active_tail` window to avoid Windows `xboxgip.sys` burst drops.
- **Wireless mode-switch hotkey** — switch adapter modes directly from the controller (`Menu + LB + RB + A/B/X`), saved atomically to A/B DataFlash.
- **Safe power & sleep transitions** — stops rumble on GIP Sleep/Off, `IDLE 207D`, and configuration transitions; restricts `0x09` rumble to `GIP_ST_ACTIVE`.

### Textual TUI (`8bitdont`) & CLI Tools

- **6-tab terminal interface** (`Flash`, `Adapter`, `Gamepad`, `Service`, `Build`, `Help`) with sliders, physical paddle layout & combo modals, live CRC/reboot badges, JSON/Hex previews, context tooltips, and event log toggle.
- **Localized UI** — English by default (`en`) and Russian localization (`8bitdont --lang ru` or `EIGHTBITDONT_LANG=ru`).
- **5 standalone console scripts** bundled with precompiled patch blobs, `r79_masks.json`, and locale catalogs:

| Command | Purpose |
| --- | --- |
| `8bitdont` | Full-screen Textual TUI |
| `8bitdont-flash` | HID bootloader flasher with SHA-256 pinning and CRC verification |
| `8bitdont-cfg` | Runtime `ConfigV1` / `AdConfigV1` configurator & `0xAE` dumper (USB, `--via-24g`, `--adapter`) |
| `8bitdont-patch-gp` | Gamepad firmware patcher (`0b13`, `0b22`, `v2`, `dumper`) |
| `8bitdont-patch-ad` | 2.4G adapter firmware patcher (`dumper`, `v2`) |

### Safety, Flashing & Recovery

- **Bootloader untouched** — never modifies or erases the CH585 bootloader region; enforces strict application address bounds.
- **Immutable flash plans** — SHA-256 pinning, decrypted application header `VID:PID` verification, strict bootloader serial matching (`BootBinding`), pre-erase HID report length checks, unified monotonic deadlines, and incremental CRC-verified writes.
- **Deferred quit protection** — prevents accidental exit during critical flash writes in the TUI.
- **Wireless config & cancellable dumps** — configure MultiV2 and run cancellable DataFlash/bootloader dumps (`0xAE`) over USB or transparently through the 2.4G adapter (`--via-24g`), with non-blocking transport drain before requests.
- **Atomic patching** — patchers verify checksums and encrypted round-trips before writing, roll back on replace errors, and support `-o/--output-dir`.

### Legacy WebHID Helper

- `legacy/flash.html` is **deprecated/legacy** — it has been replaced by the `8bitdont` Textual TUI and is frozen (retained for reference with Node.js codec tests in `tests/test_flash_html.mjs`).

## Hotkeys

| Context | Combo | Hold time | Action |
| --- | --- | --- | --- |
| Gamepad (Bluetooth only, not on USB) | `Menu + LB + RB + A` | `1.5 s` | Switch to DInput (`0`), vibrate & reboot after release |
| Gamepad (Bluetooth only, not on USB) | `Menu + LB + RB + B` | `1.5 s` | Switch to Xbox Series `0B13` (`1`), vibrate & reboot after release |
| Gamepad (Bluetooth only, not on USB) | `Menu + LB + RB + X` | `1.5 s` | Switch to Xbox Elite 2 `0B22` (`2`), vibrate & reboot after release |
| 2.4G Adapter v2.1 (wireless) | `Menu + LB + RB + A` | `0.8 s` | Switch to Mode 0 XInput (`2DC8:2069`), pulse & reboot after release |
| 2.4G Adapter v2.1 (wireless) | `Menu + LB + RB + B` | `0.8 s` | Switch to Mode 1 legacy HID (`045E:0B22`), pulse & reboot after release |
| 2.4G Adapter v2.1 (wireless) | `Menu + LB + RB + X` | `0.8 s` | Switch to Mode 2 Elite 2 GIP (`045E:0B00`), pulse & reboot after release |

Releasing the hotkey buttons before reboot prevents the gamepad bootloader from trapping held `LB + RB`.

## Getting Started

### Prerequisites

- **Python `3.13+`** (with `hidapi` and `textual`, installed automatically via wheel or `poetry install`).
- **Stock firmware `.dat` files** (not included in this repository):
  - `Ultimate_3C_Plus_r79_V1.02.dat` (gamepad)
  - `Ultimate_3C_Plus_Adapter_r79_V1.02.dat` (2.4G adapter)
- **Optional — rebuilding C/ASM patches (`csrc/`):** `riscv-none-elf-gcc` (e.g., xPack GNU RISC-V Embedded GCC).
- **Optional — legacy JS tests:** Node.js (`tests/test_flash_html.mjs`).

### Installation

#### From GitHub Releases (recommended for end users)

1. Download `8bitdont-1.0.0-py3-none-any.whl` from the [releases page](https://github.com/mihailovily/8bitdont/releases/latest).
2. Install with `pipx` or `pip`:

```bash
pipx install 8bitdont-1.0.0-py3-none-any.whl
# or:
pip install 8bitdont-1.0.0-py3-none-any.whl
```

#### From Source (Poetry)

```bash
poetry install
```

### Patching & Running

Place the stock `.dat` files in `firmware/` (or your current directory), then patch them using the installed console scripts:

```bash
8bitdont-patch-gp -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p v2
8bitdont-patch-ad -i firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat -p v2
```

Use `-o <dir>` to write patched `.dat` / `.bin` pairs into a separate directory without modifying files next to the stock image.

Launch the TUI:

```bash
8bitdont             # English UI (default)
8bitdont --lang ru   # Russian localization (or set EIGHTBITDONT_LANG=ru)
```

Common CLI examples:

```bash
8bitdont-flash list
8bitdont-flash flash firmware/Ultimate_3C_Plus_r79_V1.02_MultiV2.dat --auto-boot --backup-dir backups
8bitdont-cfg info
8bitdont-cfg --via-24g info
8bitdont-cfg --adapter ad-mode gip --reboot
8bitdont-cfg --adapter ad-rate 500 --reboot
8bitdont-cfg export config.json
8bitdont-cfg apply config.json --reboot
8bitdont-cfg dump-df dataflash.bin
8bitdont-cfg dump-boot bootloader.bin
```

> `--backup-dir` copies the **input `.dat` file** before rebooting; it is not a readback of firmware already installed on the controller.

### Safe Flashing & Rollback

Always verify stock recovery before flashing extended images, and keep your stock `.dat` files on hand.

- **Gamepad BOOT mode (`2DC8:2065`):** enter via `8bitdont-flash --auto-boot` (sends software `cmd 0x50`) or hold **`LB + RB`** while powering on / resetting the controller.
- **2.4G adapter BOOT mode (`2DC8:2068`):** the adapter has **no hardware BOOT button**. In Mode 2 (`045E:0B00`), power off the gamepad so the adapter enters **IDLE mode (`2DC8:207D`)**, which exposes the `0xFFA0` vendor interface — then run `8bitdont-flash --auto-boot` (or send `cmd 0x50`) to enter BOOT (`2DC8:2068`).

### Building & Verifying from Source

```bash
poetry run python verify.py -q --check-blobs --strict
poetry build
```

All 20 checks (5 GCC builds, source-to-blob parity, 6 firmware patches, and 8 automated test suites including headless Textual Pilot and locale parity) must pass before release. See [docs/TESTING.md](docs/TESTING.md) for details.

## Troubleshooting

- **Stale Bluetooth behavior after switching profiles:** remove the old pairing (*Forget This Device*) on Windows, iOS, or your host OS and re-pair.
- **No `P1–P4` paddles on Windows over BLE `0B22`:** enable *Xbox Extended Feature Support Driver* in Steam settings.
- **Cannot reach the 2.4G adapter in Mode 2 (`045E:0B00`):** power off the gamepad so the adapter drops back to IDLE (`2DC8:207D`), which exposes `0xFFA0` for `8bitdont-cfg --adapter` and `8bitdont-flash --auto-boot`.
- **Gamepad enters BOOT mode right after switching profile via hotkey:** make sure to release `LB + RB` before the controller finishes rebooting.
- **Wrong firmware / cross-flash error:** `8bitdont` binds `.dat` files and bootloader serials strictly — gamepad firmware (`2DC8:2066`) only flashes to `2DC8:2065`, and adapter firmware (`2DC8:2069`) only flashes to `2DC8:2068`.
- **Flasher cannot detect device on Linux/macOS:** ensure `hidapi` has backend permissions for the HID node; note that Linux/macOS remain untested on real hardware.

## Documentation & Repository Structure

- [Architecture & Memory Map](docs/ARCHITECTURE.md) — system layout, Flash/RAM budgets, invariants, accepted boundaries, and verification matrix.
- [Protocol Reference](docs/PROTOCOL.md) — bootloader HID protocol, vendor commands, `ConfigV1`/`AdConfigV1`, DataFlash, BLE identity, 2.4G bridge, and EP0 RE notes.
- [Testing & Hardware Validation](docs/TESTING.md) — automated suites, reproducibility, wheel checks, and hardware validation gates.
- [Roadmap](docs/ROADMAP.md) — `v1.0.0` baseline and planned `v1.1+` (`dev` branch) work.
- [Helper Scripts (`tools/`)](docs/TOOLS.md) — reverse-engineering, ELF generation, and stress-test utilities.
- [Changelog](CHANGELOG.md) — `v1.0.0` public release notes.
- [Contributing](CONTRIBUTING.md) — dev setup, PR rules, and adding TUI translations.

```text
.
├── core/                   # flasher, config_proto, device_manager, i18n & locales/{en,ru}.json
├── csrc/                   # freestanding C/ASM patches, linker scripts & blob builders
├── patches/                # precompiled v1, MultiV2, dumpers & Adapter v2.1 blobs
├── tests/                  # 8 automated suites (RV32 simulators, protocol, TUI, release checks, legacy JS)
├── tools/                  # RE/ELF/stress utilities (archive/ holds completed one-off scripts)
├── docs/                   # ARCHITECTURE, PROTOCOL, TESTING, ROADMAP, TOOLS
├── legacy/
│   └── flash.html          # Deprecated/legacy WebHID helper (replaced by 8bitdont TUI; frozen)
├── tui.py                  # Textual TUI entry point (8bitdont)
├── patch_xbox_ble.py       # Gamepad patcher (8bitdont-patch-gp)
├── patch_adapter.py        # Adapter patcher (8bitdont-patch-ad)
├── r79_tool.py             # Standalone r79 decrypt/encrypt & checksum tool
├── r79_masks.json          # Recovered 256-entry r79 mask table
├── verify.py               # Unified 20-step build, blob-parity, patch & test runner
├── CHANGELOG.md
├── CONTRIBUTING.md
└── pyproject.toml
```

## Credits & References

### Libraries & Toolchains

- [hidapi](https://github.com/trezor/cython-hidapi) — cross-platform HID transport
- [Textual](https://github.com/Textualize/textual) — full-screen Python terminal UI framework
- [xPack GNU RISC-V Embedded GCC](https://github.com/xpack-dev-tools/riscv-none-elf-gcc-xpack) — toolchain for rebuilding `csrc/` patches

### Research

- [aeromodes/8cryptdo](https://github.com/aeromodes/8cryptdo) — 8BitDo firmware container and cipher architecture reference
- [ClosetPie107/8bitdo-u2w-custom-firmware](https://github.com/ClosetPie107/8bitdo-u2w-custom-firmware) — Xbox Series (`0B13`) and Elite Series 2 (`0B22`) BLE HID descriptor and report layout reference
- [libsdl-org/SDL](https://github.com/libsdl-org/SDL) — `SDL_hidapi_xboxone.c` paddle and profile byte parsing reference

## Donate

If this project saved you time or unlocked hardware features you wanted, optional crypto donations are appreciated (always verify the exact network before sending):

| Asset | Network | Address |
| --- | --- | --- |
| **USDT** | **BEP20 (BNB Smart Chain)** | `0xeb58666845403699296bb82c58e0ce90763c52f3` |
| **USDT** | **ERC20 (Ethereum)** | `0xeb58666845403699296bb82c58e0ce90763c52f3` |
| **USDT** | **TRC20 (TRON)** | `TR2LjKbToUBfXDtgNUXVtsGfCud8ZYSfpV` |

## Disclaimer & Legal Notice

> **Non-Affiliation:** This project is an independent open-source effort and is **not affiliated with, authorized by, or endorsed by 8BitDo, Microsoft Corporation, Sony Interactive Entertainment, or WCH (Jiangsu Qin Heng Co., Ltd.)**.
>
> **Trademarks:** "8BitDo", "Ultimate 3C+", "Xbox", "Xbox Wireless Controller", "Xbox Elite Series 2", "PlayStation", "DualSense", and all other product names and trademarks mentioned in this repository belong to their respective owners and are used solely for identification and interoperability purposes.
>
> **No Warranty & Assumption of Risk:** Flashing modified firmware writes to non-volatile device memory and carries inherent risk, including temporary or permanent hardware failure ("bricking"), data loss, voided warranty, or host compatibility issues. This software and all accompanying patches and documentation are provided **"AS IS"**, without warranty of any kind, express or implied, including but not limited to merchantability, fitness for a particular purpose, and non-infringement. To the maximum extent permitted by applicable law, the author and contributors shall not be liable for any damages arising from the use or misuse of this software. Always keep stock firmware images on hand and use this project **at your own risk**.
>
> **No Proprietary Binaries:** This project is intended for educational, research, repair, and personal interoperability purposes only. **No proprietary 8BitDo firmware images, decrypted vendor binaries, or personal device dumps** are included in or distributed by this repository.

## Contributing

Pull requests and hardware test reports (especially for Linux and macOS) are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, verification steps, translation instructions, and firmware PR rules.

## License

Released under the [GNU General Public License v3.0 or later (`GPL-3.0-or-later`)](LICENSE).
