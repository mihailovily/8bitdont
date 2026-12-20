# Code Audit Notes (Pending Items)

This document tracks verified code-review findings that are **intentionally left unchanged** pending explicit fixes or hardware validation. It is referenced from [README.md](../README.md), [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), and [TESTING.md](TESTING.md).

> **Note:** Documentation discrepancies and automated test gaps from the same audit are tracked and resolved separately; this file lists only unresolved behavioral, robustness, and safety items.

## 1. Firmware (`csrc/`)

- **Non-atomic DataFlash page-0 write (`csrc/xbox_ble_v2.c`, `cfg_save`):** erases page 0 (`stock_df_erase(0, 256, 0)`) before writing the updated page (`stock_df_write(0, page, 256, 0)`). Power loss or write failure between erase and write wipes stock fields (`0..31`, including `BD_ADDR`) and `ConfigV1`. No dual-slot journal exists yet.
- **Boot paddle sync skips zeros (`csrc/xbox_ble_v2.c`, `sync_paddles_to_ram`):** writes only `g_v2.cfg.paddles[i] != 0` on boot, whereas `0xA2` and `0xA3` overwrite all four slots including zeros. If stock firmware preloads a non-zero remap into `RAM_REMAP_BASE` (`0x2000DC1C..0x2000DC28`), a persisted `0` will not clear it on boot.
- **Blocking flash write & retry loop in profile hotkey (`csrc/xbox_ble_v2.c`, `build_input_report_v2` / `v2_switch_profile_reboot`):** invokes `cfg_save()` directly inside the input report loop. If saving fails, `hotkey_ticks` resets to `0` and retries every 120 ticks while held (potential flash wear on persistent failure).
- **One-shot `LED_OFF` (`csrc/xbox_ble_v2.c`, `v2_hidemu_name_hook`):** calls `stock_led_gpio(7, 0)` only once during `HidEmu_Init`. Later stock events (pairing, connect, charging, low battery) turn LEDs back on.
- **2.4G RF timing for `0xA4` reboot (`csrc/xbox_ble_v2.c`, `usb_custom_cmd`):** busy-waits `120000` iterations before `SYS_ResetExecute()`, which may be too short for the `0xA4` reply to traverse the stock 2.4G RF tunnel.
- **Silent truncation of `len > 55` in `0xAE` (`csrc/xbox_ble_v2.c`, `csrc/dumper_0xae.c`):** clamps `n > 55` to `55` and returns `status = 0`; hosts catch this only via `len(rsp) < 5 + n`.
- **Unchecked reserved bits in `ConfigV1.flags` (`csrc/xbox_ble_v2.c`, `cfg_validate`):** allows bits `4..7` even though only bits `0..3` are defined.
- **Tight MultiV2 memory margins (`csrc/link_v2.ld`):** `TAIL` is `3504/3536 B` (32 B free), `RAM_STATE` is `40/40 B` (0 B free), and peak simulated stack reaches `416 B` (`page[256]` + `rsp[64]` + `ConfigV1 tmp`) without IRQ/BLE stack overhead.
- **Stock `rumble_tick` quirk (`delay > 0 && loop > 0`):** the first pulse is 1 tick shorter than subsequent loop iterations (`dur=2, delay=1, loop=1` produces 2 active ticks then 3 active ticks, matching stock behavior).

## 2. Host Tools (`core/`)

- **`parse_hid_report_caps` edge cases (`core/flasher.py`):** lacks bounds checks (`i + 1 + sz <= len(desc)`) and long-item (`0xFE`) handling; ignores `Usage Page`/`Collection` when multiple Report IDs exist; if a descriptor has no Report ID (`rid == 0`), `in_len` becomes `65` while `hidapi.read()` returns `64` bytes without a leading `0x00` byte.
- **Wrong-address `STATUS_OK` retry delay (`core/flasher.py`, `query_sector_crc` / `erase_sector` / `write_chunk`):** checks `if resp[0] not in (STATUS_OK, STATUS_BUSY): break`, so a `STATUS_OK` frame with a mismatched address stays in the inner polling loop until all reads time out.
- **Linux `usage_page == 0` matching (`core/flasher.py`, `enumerate_devices`):** accepts any HID interface with `usage_page == 0` on `RUNTIME_PIDS`, which on Linux `hidraw` can match non-vendor interfaces.
- **Minor `flasher.py` gaps:** `parse_dat()` silently ignores `< 28 B` trailing bytes after a valid section; `--auto-boot` only handles `0x2066` (not `0x2069` adapter with `--allow-any-pid`).
- **`reboot` does not verify `0xA4` reply and is allowed with `--adapter` (`core/config_proto.py`):** `reboot()` discards the read result and silently prints `"Reboot command sent."` even on firmware that does not implement `0xA4` (stock adapter / `ad_dumper`).
- **No per-chunk retries or overall deadline in `_exchange` (`core/config_proto.py`):** a single dropped RF packet aborts a 473-chunk `--via-24g` `dump-boot`, and noisy traffic can block up to `10 * 800 ms`.
- **Silent fallback on unknown JSON keys and unchecked `flags` bits (`core/config_proto.py`, `ConfigV1.from_dict`):** typos such as `"ble_prof"` or `"deadzones"` silently fall back to defaults; `flags` allows `0..255`.
- **Missing `Star` (`1 << 16`) in `PADDLE_BUTTON_BITS` (`core/config_proto.py`):** cannot map a paddle to `Star` by name via host helper/UI.

## 3. Patchers, Crypto & Build Scripts

- **Partial hook-slot signatures (`patch_xbox_ble.py`):** verifies only the first 2–4 bytes of some overwritten slots (`0x0C6FC`: 2/44 B, `0x003802`: 2/614 B, `0x0E590`: 4/18 B; `patch_adapter.py` checks all 18 bytes of `0x0348E:0x034A0`).
- **Header & checksum validation gaps (`patch_xbox_ble.py`, `patch_adapter.py`):** neither checks `ver == 102` or `addr == 0x6000` in the `.dat` header; `calc_checksums()` lacks `img_end` bounds checks (unlike `r79_tool.fix_checksums`).
- **Leftover output files on round-trip failure (`patch_xbox_ble.py`, `patch_adapter.py`):** `out_dat` and `out_bin` remain on disk if post-write decryption verification fails.
- **`assert` used for runtime/build checks (`patch_adapter.py`, `csrc/build*.py`):** stripped under `python -O`.
- **`r79_tool.py` minor issues:** `sys.argv[3].rsplit('.', 1)[0]` breaks extensionless paths in directories containing dots; `load_seed_table()` does not verify `len(seed) == 256`; `verify_and_export()` writes `.bin` to CWD before verifying checksums/round-trip.
- **`verify.py` minor issues:** `--v2-only --check-blobs` compares all 4 `BLOB_FILES` (including the 3 unbuilt ones); with `--keep-going`, blob comparison still runs if a build step failed; `ad_dat` only checks `ROOT / "firmware"` (not `ROOT`) and `test_adapter_sim.py` runs even under `--v2-only`.
- **`tools/make_elf.py`:** reads `'3c_plus_gp.bin'` from CWD rather than `ROOT / "firmware"`, and lists `ble_hid_report_map` size as `123` instead of `127`.

## 4. Browser WebHID Client (`flash.html`)

- **Immediate `disconnectHid()` after `0xA4` / `0x50`:** calls `dev.close()` right after `sendReport()` without waiting for ACK or delay, which can race/abort transfers (especially over 2.4G).
- **Partial connection state on `0xA1` failure (`connectHid`):** leaves `hidState.dev` open and `hidState.info` populated if `0xA1` or `parseBinaryConfig` throws.
- **Ambiguous offline status via 2.4G (`connectHid`):** if the gamepad is powered off or out of range behind `2DC8:2069`, timeouts on `0x1F` and `0xA0` report `"Сток / v1 (нет 0xA0)"`.
- **Validation & UI inconsistencies:** `validateConfigObject` ignores unknown JSON keys and allows `flags` in `0..255`; `features === 0x80` differs from `bool(features & 0x80)` in `core/config_proto.py`; unknown bits in `paddles[i]` are hidden in the combo grid; dragging sliders calls `syncUI()`, rebuilding paddle and hex-grid DOM on every `input` event.

## 5. Hardware & Simulator Boundaries

- **CH585 DataFlash alignment on real silicon:** `RV32Sim` and `AdapterEnv` verify `dst & 3 == 0` in mocks, but hardware behavior of `stock_df_read` (`0x000141C6` gamepad / `0x000107A4` → `0x2000030A` adapter) for unaligned `off` or non-4B-multiple `n` must be confirmed during Gate B.
- **IRQ / CSR / concurrency:** not modeled by `RV32Sim`.
