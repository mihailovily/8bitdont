## Summary

-

## Checklist

- [ ] No proprietary `.dat`, `.bin`, `.elf`, or personal DataFlash/bootloader dumps are committed.
- [ ] Ran `poetry run python verify.py --ci --check-blobs --strict` (or full `verify.py -q --check-blobs --strict` with stock `.dat`).
- [ ] If touching `csrc/`: updated `patches/*.json`, included a memory budget record (Flash/RAM/DataFlash delta), and added failure-path simulator tests.
- [ ] If touching UI strings: updated `core/locales/en.json` and `core/locales/ru.json` (key and `{placeholder}` parity verified).
