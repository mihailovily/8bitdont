# Project Roadmap

This roadmap tracks the `v1.0.0` baseline and planned `v1.1+` (`dev` branch) evolution. Pre-1.0 development history lives in [CHANGELOG.md](../CHANGELOG.md). Current implementation details live in [ARCHITECTURE.md](ARCHITECTURE.md), and verification procedures in [TESTING.md](TESTING.md).

## Baseline: `v1.0.0` (Released)

- **Gamepad MultiV2** (56 sectors, `0x38000` / `229 376 B`): switchable DInput / `045E:0B13` / `045E:0B22`, atomic A/B `PersistV2` (`0x400`/`0x500`), 3 isolated SNV bond pairs, unified `HOOK_RF14`, 5-mode 4-channel rumble, smart `P1–P4` paddles, `persist_io_err` disk resync, `restore_led_from_off()`, and `0xA0..0xA4` / `0xAE` over USB and 2.4G tunnel. Hardware-verified on Windows 11 and iOS (`0B13`).
- **2.4G Adapter v2.1** (48 sectors, `0x30000` / `196 608 B`): Mode 0 `2DC8:2069` XInput (`1000 Hz`), legacy Mode 1 `045E:0B22`, Mode 2 `045E:0B00` single-IF Xbox Elite Series 2 GIP (`38 B` `0x20` + `P1–P4`, 4-ch `0x09` rumble, `active_tail` `200 ms`, `500/250/125 Hz` via `ad-rate`), atomic A/B `AdPersistV2`, mode hotkey (`Menu + LB + RB + A/B/X`), and `0xAE` diagnostics. Hardware-verified on Windows 11.
- **Host, TUI & Packaging:** hardened `core/flasher.py`, `core/config_proto.py` (`HidApiTransport.drain()`, cancellable `0xAE` dumps), `core/device_manager.py`, localized `8bitdont` Textual TUI (`en`/`ru`), standalone wheel with bundled patchers/blobs/locales, and 20-step `verify.py -q --check-blobs --strict`.

---

## Planned: `v1.1+` (`dev` branch)

### 1. Adapter v2.2 — EP0 HID Class Hooks & New Modes

Implement the 3 verified active-ISR hooks in `firmware/3c_plus_ad.elf` (`HOOK_CLASS @ 0x20002A74`, `HOOK_EP0_OUT @ 0x2000293A`, `HOOK_EP0_IN @ 0x200028BA` — see [PROTOCOL.md](PROTOCOL.md#ep0-hid-class-hook-analysis-firmware3c_plus_adelf-read-only-re)):

1. **Mode 3 — DualSense / DualSense Edge (`054C:0CE6` / optional `054C:0DF2` via `AdConfigV1.flags` bit 1):** `1000 Hz`, composite `MI_00` HID + `MI_01` `0xFFA0`, Feature Reports `0x05` / `0x09` / `0x20`, `0x01` Input (Edge paddles on `0DF2`), `0x02` Output trigger mapping to LT/RT motors on RF ch `2`, hotkey `Menu + LB + RB + Y`.
2. **Mode 1 rework — Clean USB HID / DirectInput (`2DC8:206B`):** `1000 Hz`, composite `MI_00` (6 axes + Hat + 20 buttons with `P1–P4` = `16..19`) + `MI_01` `0xFFA0`, followed by optional full **USB HID PID (`0x0F`)** FFB/rumble.

### 2. Mode 2 Xbox Elite Series 2 GIP Protocol Refresh

- Evaluate upgrading `045E:0B00` emulation from FW `4.8` (`bcdDevice=0x0408`) to modern FW `5.13+` / `5.17+` extended `0x20` layout (including profile/paddle byte offsets per `SDL_hidapi_xboxone.c` and Xbox Accessories command compatibility).

### 3. Stock Onboard Hotkey Remap & Turbo / Auto-Turbo Integration

- *Documented in the official 8BitDo Ultimate 3C+ manual (`L4/R4/PL/PR + Button + Square`, `L4 + Square` clear, `Hold Button + Star ×1 / ×2`); requires firmware RE and hardware verification in `dev` (including coexistence with `CFG_FLAG_SHARE_STAR`).*

### 4. `0xAE` over 2.4G Tunnel Polish

- Hardware throughput and timeout tuning for reliable 24 KB bootloader dumps over RF (`HidApiTransport.drain()` and cancellation already shipped in `v1.0.0`).

### 5. Wireless BLE Config, Macros & Extended Remapping

- Evaluate BLE configuration via an isolated custom GATT service (safer than exposing Feature 48 inside `0x1812` under Windows `xinputhid.sys`).
- Store macros and extended remapping in verified empty DataFlash pages `0x600..0xC00` / `0xE00..0xF00` (`MacroStoreV1` A/B layout, keeping `ConfigV1` backward-compatible).

### 6. Platform & Ecosystem

- Live DInput battery reporting via stock helper (`0x20002FD4`) after ABI verification.
- Community **Linux** and **macOS** hardware verification matrix.
- Additional TUI locales under `core/locales/` (see [CONTRIBUTING.md](../CONTRIBUTING.md)).
- Optional PySide6 desktop frontend on top of `core/device_manager.py`.

## Memory Budget Record (required per firmware feature)

```text
Flash bytes added/reclaimed:
RAM bytes added/reclaimed:
DataFlash bytes and write frequency:
New hooks and ABI risk:
Bootloader size/range impact:
Regression tests:
```
