# Contributing to 8bitdont

Thanks for contributing! Please keep changes focused, verifiable, and safe for real hardware.

## No Proprietary Binaries

Never commit:

- stock `.dat` firmware images (gamepad or adapter);
- decrypted `.bin` or `.elf` firmware images;
- personal DataFlash or bootloader dumps (`backups/`).

Place local firmware files in `firmware/` (gitignored).

## Development Setup

```bash
poetry install
```

To rebuild the C/ASM firmware blobs under `csrc/`, install **xPack GNU RISC-V Embedded GCC** (`riscv-none-elf-gcc`) and pass `--gcc <path>` if it is not on `PATH`.

## Verification Before Opening a PR

Run the full strict verification pipeline (20 steps, including source-to-blob parity and headless Textual Pilot tests):

```bash
poetry run python verify.py -q --check-blobs --strict
```

If you do not have stock `.dat` files available locally, note which checks were skipped in your PR description.

## Adding a TUI Translation

1. Copy `core/locales/en.json` to `core/locales/<code>.json` and translate all values while keeping `{placeholder}` names intact.
2. Add `<code>` to `SUPPORTED_LANGS` in `core/i18n.py`.
3. Run `poetry run python tests/test_release_checks.py` — it automatically verifies key parity and `{placeholder}` parity against `en.json`.

## Firmware PR Rules (`csrc/`)

Any change touching `csrc/` or `patches/*.json` should include:

1. A memory budget record:
   ```text
   Flash bytes added/reclaimed:
   RAM bytes added/reclaimed:
   DataFlash bytes and write frequency:
   New hooks and ABI risk:
   Bootloader size/range impact:
   Regression tests:
   ```
2. Updated precompiled blobs (`patches/*.json`) matching freshly compiled source (`verify.py --check-blobs`).
3. Simulator regression tests in `tests/` covering **failure paths** (e.g., DataFlash erase/write errors, invalid inputs, disconnect/reset paths), not just happy paths.
