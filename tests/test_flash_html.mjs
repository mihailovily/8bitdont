import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const htmlPath = path.resolve(__dirname, "..", "legacy", "flash.html");
const html = fs.readFileSync(htmlPath, "utf8");
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert(scriptMatch, "Could not locate inline <script> in flash.html");

function makeElement(id = "") {
  const classes = new Set();
  const children = [];
  const el = {
    id,
    value: "",
    textContent: "",
    children,
    checked: false,
    disabled: false,
    title: "",
    dataset: {},
    style: {},
    className: "",
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle: (c, force) => {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c);
          else classes.add(c);
        } else if (force) {
          classes.add(c);
        } else {
          classes.delete(c);
        }
      },
      contains: (c) => classes.has(c),
    },
    addEventListener: () => {},
    removeEventListener: () => {},
    appendChild: (child) => {
      children.push(child);
      return child;
    },
    querySelector: () => makeElement(),
    querySelectorAll: () => [],
    closest: () => makeElement(),
    setAttribute: () => {},
    select: () => {},
    click: () => {},
  };
  let _html = "";
  Object.defineProperty(el, "innerHTML", {
    get: () => _html,
    set: (v) => {
      _html = String(v);
      if (_html === "") children.length = 0;
    },
  });
  return el;
}

const elements = new Map();
function getEl(id) {
  if (!elements.has(id)) elements.set(id, makeElement(id));
  return elements.get(id);
}

const context = {
  document: {
    getElementById: getEl,
    querySelectorAll: () => [],
    createElement: (tag) => makeElement(tag),
    body: makeElement("body"),
    execCommand: () => true,
  },
  window: { isSecureContext: true },
  navigator: {
    hid: {
      addEventListener: () => {},
      requestDevice: async () => [],
    },
    clipboard: { writeText: async () => {} },
  },
  crypto: webcrypto,
  performance: { now: () => Date.now() },
  setTimeout,
  clearTimeout,
  confirm: () => true,
  URL: { createObjectURL: () => "blob:mock", revokeObjectURL: () => {} },
  Blob,
  Uint8Array,
  DataView,
  ArrayBuffer,
  console,
};

vm.createContext(context);
vm.runInContext(
  scriptMatch[1] +
    `\nthis.__exports = {
      crc16Modbus,
      validateConfigObject,
      buildBinaryConfig,
      parseBinaryConfig,
      detectHidReports,
      isDumperInfo,
      isAdapterV2Info,
      AD_MODE_NAMES,
      buildAdConfig,
      parseAdConfig,
      hidSend,
      hidExchange,
      hidReboot,
      hidReadMemory,
      onInputReport,
      updateHidUi,
      syncUI,
      hidState,
      state,
      PADDLE_BUTTONS,
      DEFAULT_CFG,
    };`,
  context,
  { filename: "flash.html" },
);

const {
  crc16Modbus,
  validateConfigObject,
  buildBinaryConfig,
  parseBinaryConfig,
  detectHidReports,
  isDumperInfo,
  isAdapterV2Info,
  AD_MODE_NAMES,
  buildAdConfig,
  parseAdConfig,
  hidSend,
  hidExchange,
  hidReboot,
  hidReadMemory,
  onInputReport,
  updateHidUi,
  syncUI,
  hidState,
  state,
  PADDLE_BUTTONS,
  DEFAULT_CFG,
} = context.__exports;

function bytesToHex(bytes) {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function hexToBytes(hex) {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

// 1. CRC-16/MODBUS standard check vector
assert.equal(crc16Modbus(Buffer.from("123456789", "ascii")), 0x4b37);

// 2. Exact bit-for-bit parity with Python core.config_proto.ConfigV1.to_bytes()
const DEF_HEX = "38420124020000006464646400000000000000000000000000000000000000000000e5b4";
const CUSTOM_CFG = {
  ble_profile: 1,
  flags: 1 | 4 | 8,
  rumble_mode: 1,
  led_mode: 2,
  rumble_gain: [0, 50, 75, 100],
  deadzone: [0, 12, 25, 50],
  paddles: [0x80002000, 0x00001000, 0x40000000, 0],
};
const CUSTOM_HEX = "38420124010d010200324b64000c193200200080001000000000004000000000000057ce";

assert.equal(bytesToHex(buildBinaryConfig(DEFAULT_CFG).buf), DEF_HEX);
assert.equal(bytesToHex(buildBinaryConfig(CUSTOM_CFG).buf), CUSTOM_HEX);
assert.deepEqual(
  JSON.parse(JSON.stringify(parseBinaryConfig(hexToBytes(DEF_HEX)))),
  JSON.parse(JSON.stringify(DEFAULT_CFG)),
);
assert.deepEqual(JSON.parse(JSON.stringify(parseBinaryConfig(hexToBytes(CUSTOM_HEX)))), CUSTOM_CFG);

// 3. Invalid binary ConfigV1 rejection
assert.throws(() => parseBinaryConfig(new Uint8Array(10)), /Короткий ConfigV1/);
const badMagic = hexToBytes(DEF_HEX);
badMagic[0] ^= 0xff;
assert.throws(() => parseBinaryConfig(badMagic), /Невалидный заголовок/);
const badReserved = hexToBytes(DEF_HEX);
badReserved[32] = 1;
const rsvCrc = crc16Modbus(badReserved.subarray(0, 34));
badReserved[34] = rsvCrc & 0xff;
badReserved[35] = rsvCrc >>> 8;
assert.throws(() => parseBinaryConfig(badReserved), /Невалидный заголовок/);
const badCrc = hexToBytes(DEF_HEX);
badCrc[35] ^= 0xff;
assert.throws(() => parseBinaryConfig(badCrc), /Ошибка CRC/);

// 4. validateConfigObject validation rules
for (const badObj of [
  null,
  [],
  { ble_profile: 3 },
  { ble_profile: true },
  { ble_profile: null },
  { flags: -1 },
  { flags: 16 },
  { flags: 256 },
  { unknown_key: 1 },
  { rumble_mode: 1.5 },
  { rumble_mode: 5 },
  { led_mode: 3 },
  { rumble_gain: [100, 100, 100] },
  { rumble_gain: [0, 101, 0, 0] },
  { deadzone: [0, 51, 0, 0] },
  { paddles: [0, -1, 0, 0] },
  { paddles: [0, 0x100000000, 0, 0] },
]) {
  assert.throws(() => validateConfigObject(badObj));
}

assert.equal(validateConfigObject({ rumble_mode: 3 }).rumble_mode, 3);
assert.equal(validateConfigObject({ rumble_mode: 4 }).rumble_mode, 4);

// 5. detectHidReports on vendor usagePage 0xFFA0 (prefers 0x02 IN / 0x81 OUT)
detectHidReports({
  collections: [
    { usagePage: 0x0001, inputReports: [{ reportId: 0x01 }], outputReports: [] },
    {
      usagePage: 0xffa0,
      inputReports: [{ reportId: 0x05 }, { reportId: 0x02 }],
      outputReports: [
        { reportId: 0x06, items: [{ reportSize: 8, reportCount: 63 }] },
        { reportId: 0x81, items: [{ reportSize: 8, reportCount: 63 }] },
      ],
    },
  ],
});
assert.equal(hidState.inRid, 0x02);
assert.equal(hidState.outRid, 0x81);
assert.equal(hidState.outPayloadLen, 63);

// 6. hidExchange: ignores unrelated frames, accepts route bit 0x80 mask, times out cleanly
function emitInput(reportId, bytes) {
  const arr = Uint8Array.from(bytes);
  onInputReport({ reportId, data: new DataView(arr.buffer, arr.byteOffset, arr.byteLength) });
}

hidState.dev = {
  opened: true,
  productName: "Mock 3C+",
  sendReport: async (rid, data) => {
    assert.equal(rid, 0x81);
    const cmd = data[1];
    if (cmd === 0x77) {
      emitInput(0x01, [0x00, 0x77]); // wrong reportId
      emitInput(0x02, [0x01, 0x77]); // wrong route
      emitInput(0x02, [0x00, 0x20]); // wrong cmd
      emitInput(0x02, [0x80, 0x77, 0xaa, 0xbb]); // valid with bit7 set
    }
  },
};
hidState.route = 0x00;
hidState.is24g = false;
const pingRsp = await hidExchange(0x77, new Uint8Array(0), 0x77, 150);
assert.deepEqual(Array.from(pingRsp), [0xaa, 0xbb]);

await assert.rejects(() => hidExchange(0x55, new Uint8Array(0), 0x55, 60), /Таймаут/);

// 7. hidReadMemory: multi-chunk > 52 B, error/mismatch/short/abort checks
const memory = Uint8Array.from({ length: 120 }, (_, i) => (i * 13 + 7) & 0xff);
let nextBehavior = "ok";
hidState.dev = {
  opened: true,
  productName: "Mock 3C+",
  sendReport: async (rid, data) => {
    assert.equal(rid, 0x81);
    assert.equal(data[0], 0x80); // verify 2.4G tunnel route byte
    assert.equal(data[1], 0xae);
    const dv = new DataView(data.buffer, data.byteOffset + 2, 6);
    const addr = dv.getUint32(0, true);
    const n = data[6];
    const rsp = new Uint8Array(63);
    rsp[0] = 0x00;
    rsp[1] = 0xae;
    const rdv = new DataView(rsp.buffer);
    if (nextBehavior === "mismatch") {
      rdv.setUint32(2, addr + 4, true);
      rsp[6] = 0;
      emitInput(0x02, rsp);
    } else if (nextBehavior === "status_err") {
      rdv.setUint32(2, addr, true);
      rsp[6] = 1;
      emitInput(0x02, rsp);
    } else if (nextBehavior === "short") {
      emitInput(0x02, [0x00, 0xae, addr & 0xff, (addr >>> 8) & 0xff, (addr >>> 16) & 0xff, (addr >>> 24) & 0xff, 0]);
    } else {
      rdv.setUint32(2, addr, true);
      rsp[6] = 0;
      rsp.set(memory.subarray(addr, addr + n), 7);
      emitInput(0x02, rsp);
    }
  },
};
hidState.route = 0x80;
hidState.is24g = true;
hidState.info = { version: 1, active_profile: 2, cfg_size: 36, features: 1 };
hidState.isDumper = false;
hidState.busy = false;
updateHidUi();
assert.equal(getEl("btn-hid-enter-boot").disabled, true, "0x50 BOOT must be disabled over 2.4G");
assert.equal(getEl("btn-hid-dump-df").disabled, false);

const dumped = await hidReadMemory(0, 120, 1);
assert.equal(bytesToHex(dumped), bytesToHex(memory));

nextBehavior = "mismatch";
await assert.rejects(() => hidReadMemory(0, 16, 1), /Рассинхрон адреса/);
nextBehavior = "status_err";
let fatalSendCalls = 0;
const origSend = hidState.dev.sendReport;
hidState.dev.sendReport = async (rid, data) => {
  fatalSendCalls++;
  return origSend(rid, data);
};
await assert.rejects(() => hidReadMemory(0, 16, 1), /Ошибка чтения 0xAE/);
assert.equal(fatalSendCalls, 1, "status=1 must fail immediately without retries");
hidState.dev.sendReport = origSend;
nextBehavior = "short";
await assert.rejects(() => hidReadMemory(0, 16, 1), /Усечённый чанк/);
nextBehavior = "ok";

// 7b. hidReadMemory retries transient errors and succeeds on 3rd attempt
let retrySendCalls = 0;
hidState.dev.sendReport = async (rid, data) => {
  retrySendCalls++;
  const dv = new DataView(data.buffer, data.byteOffset + 2, 6);
  const addr = dv.getUint32(0, true);
  const n = data[6];
  if (retrySendCalls === 1) {
    return; // timeout
  }
  const rsp = new Uint8Array(63);
  rsp[0] = 0x00;
  rsp[1] = 0xae;
  const rdv = new DataView(rsp.buffer);
  if (retrySendCalls === 2) {
    rdv.setUint32(2, addr + 4, true); // wrong echoAddr
    rsp[6] = 0;
    emitInput(0x02, rsp);
    return;
  }
  rdv.setUint32(2, addr, true);
  rsp[6] = 0;
  rsp.set(memory.subarray(addr, addr + n), 7);
  emitInput(0x02, rsp);
};
const retriedChunk = await hidReadMemory(0, 16, 1);
assert.equal(bytesToHex(retriedChunk), bytesToHex(memory.subarray(0, 16)));
assert.equal(retrySendCalls, 3);

// 7c. hidReboot ACK, error status, and timeout
hidState.dev.sendReport = async (rid, data) => {
  assert.equal(rid, 0x81);
  assert.equal(data[1], 0xa4);
  emitInput(0x02, [0x80, 0xa4, 0x00]);
};
await hidReboot();

hidState.dev.sendReport = async () => {
  emitInput(0x02, [0x00, 0xa4, 0x01]);
};
await assert.rejects(() => hidReboot(), /отклонило ребут/);

hidState.dev.sendReport = async () => {};
await assert.rejects(() => hidReboot(), /Таймаут/);

hidState.dev.sendReport = async () => {
  hidState.dev.opened = false;
};
await hidReboot();
hidState.dev.opened = true;

hidState.dev.sendReport = async () => {
  hidState.dumpAbort = true;
  const rsp = new Uint8Array(63);
  rsp[1] = 0xae;
  emitInput(0x02, rsp);
};
await assert.rejects(() => hidReadMemory(0, 120, 1), /отменён/);

// 8. hidSend rejects oversized payloads
await assert.rejects(() => hidSend(0xa2, new Uint8Array(62)), /Слишком длинный payload/);

// 9. Star bit, isDumperInfo bitmask check, and hex-grid DOM node reuse
const starEntry = PADDLE_BUTTONS.find((b) => b.name === "Star");
assert.ok(starEntry && starEntry.bit === 16 && starEntry.mask === (1 << 16));
assert.equal(isDumperInfo({ version: 0, features: 0x80 }), true);
assert.equal(isDumperInfo({ version: 0, features: 0x81 }), true);
assert.equal(isDumperInfo({ version: 1, features: 0x80 }), false);
assert.equal(isDumperInfo({ version: 0, features: 0x01 }), false);
assert.equal(isAdapterV2Info({ cfg_size: 8, features: 0x02 }), true);
assert.equal(isAdapterV2Info({ cfg_size: 36, features: 0x02 }), false);
assert.equal(isAdapterV2Info({ cfg_size: 8, features: 0x01 }), false);

const adRaw = buildAdConfig(1, 1);
assert.equal(adRaw.length, 8);
assert.equal(bytesToHex(adRaw), "414401080101bf6b");
assert.deepEqual(JSON.parse(JSON.stringify(parseAdConfig(adRaw))), { usb_mode: 1, flags: 1 });
const adGip = buildAdConfig(2, 0);
assert.equal(adGip.length, 8);
assert.deepEqual(JSON.parse(JSON.stringify(parseAdConfig(adGip))), { usb_mode: 2, flags: 0 });
for (const f of [0x04, 0x05, 0x08]) {
  assert.deepEqual(JSON.parse(JSON.stringify(parseAdConfig(buildAdConfig(2, f)))), { usb_mode: 2, flags: f });
}
for (const badF of [0x02, 0x0C, 0x0D, 0x10]) {
  assert.throws(() => buildAdConfig(2, badF));
}
assert.equal(AD_MODE_NAMES[2], "Native USB Xbox Elite 2 GIP (045E:0B00)");
assert.throws(() => buildAdConfig(3, 0));
assert.throws(() => buildAdConfig(0, 2));
const badAdCrc = adRaw.slice();
badAdCrc[7] ^= 0xff;
assert.throws(() => parseAdConfig(badAdCrc), /Ошибка CRC/);

syncUI();
const hexGridEl = getEl("hex-grid");
assert.equal(hexGridEl.children.length, 36);
const firstCell = hexGridEl.children[0];
const oldPaddlesHtml = getEl("paddles-list").children.length;
syncUI({ skipPaddles: true });
assert.equal(hexGridEl.children[0], firstCell, "hex-grid should reuse existing DOM cells");
assert.equal(getEl("paddles-list").children.length, oldPaddlesHtml);

console.log("[PASS] flash.html JS/WebHID logic (CRC, ConfigV1 parity, validation, HID framing, 0xAE, 2.4G guards, UI helpers)");
