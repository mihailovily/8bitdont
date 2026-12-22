#include <stdint.h>

extern void stock_usb_init(void);
extern uint8_t stock_df_read(uint32_t off, void *buf, uint32_t len, uint32_t flag);
extern uint8_t stock_df_erase(uint32_t off, uint32_t len, uint32_t flag);
extern uint8_t stock_df_write(uint32_t off, const void *buf, uint32_t len, uint32_t flag);
extern void stock_send_vendor_rsp(uint32_t cmd, const void *data, uint32_t len);
extern void stock_tmos_start_task(uint32_t task_id, uint32_t event, uint32_t delay);

typedef uint16_t (*crc16_fn_t)(const void *, uint32_t);
#define CALL_AD_CRC16(buf, len) (((crc16_fn_t)0x20000F7Cu)((buf), (len)))

#define AD_CFG_MAGIC       0x4441u
#define AD_CFG_VER         1u
#define AD_DF_LEGACY_OFF   32u
#define AD_PERSIST_MAGIC   0x32504441u
#define AD_PERSIST_SLOT_A  0x0400u
#define AD_PERSIST_SLOT_B  0x0500u
#define AD_MODE_XINPUT     0u
#define AD_MODE_HID0B22    1u

#define RAM_USB_TASK    ((volatile uint8_t *)0x200083CCu)
#define RAM_EP0_DESC    ((volatile uint32_t *)0x200084C8u)
#define RAM_EP1_READY   ((volatile uint32_t *)0x20008524u)
#define RAM_EP2_READY   ((volatile uint32_t *)0x20008520u)
#define RAM_EP3_READY   ((volatile uint32_t *)0x2000851Cu)

typedef struct {
    uint16_t magic;
    uint8_t  version;
    uint8_t  size;
    uint8_t  usb_mode;
    uint8_t  flags;
    uint16_t crc16;
} AdConfigV1;

_Static_assert(sizeof(AdConfigV1) == 8, "AdConfigV1 must be 8 bytes");

typedef struct {
    uint32_t   magic;
    uint32_t   seq;
    AdConfigV1 cfg;
    uint16_t   reserved;
    uint16_t   crc16;
} AdPersistV2;

_Static_assert(sizeof(AdPersistV2) == 20, "AdPersistV2 must be 20 bytes");

typedef struct {
    AdConfigV1 cfg;
    uint8_t    active_mode;
    uint8_t    active_slot;
    uint8_t    hotkey_ticks;
    uint8_t    pad;
    uint32_t   persist_seq;
} AdState;

_Static_assert(sizeof(AdState) == 16, "AdState must be 16 bytes");
_Static_assert(__builtin_offsetof(AdState, active_mode) == 8, "active_mode offset");

__attribute__((section(".ram_state"), used))
AdState g_ad = {
    .cfg          = { AD_CFG_MAGIC, AD_CFG_VER, sizeof(AdConfigV1), AD_MODE_XINPUT, 0u, 0u },
    .active_mode  = AD_MODE_XINPUT,
    .active_slot  = 1u,
    .hotkey_ticks = 0u,
    .pad          = 0u,
    .persist_seq  = 0u,
};

__attribute__((section(".tail_rodata"), used))
const uint8_t usb_dev_desc_0b22[18] = {
    0x12, 0x01, 0x00, 0x02, 0x00, 0x00, 0x00, 0x40,
    0x5E, 0x04, 0x22, 0x0B, 0x13, 0x05, 0x01, 0x02,
    0x03, 0x01,
};

__attribute__((section(".tail_rodata"), used))
const uint8_t usb_cfg_0b22[73] = {
    0x09, 0x02, 0x49, 0x00, 0x02, 0x01, 0x00, 0xA0, 0xF0,
    0x09, 0x04, 0x00, 0x00, 0x02, 0x03, 0x00, 0x00, 0x00,
    0x09, 0x21, 0x11, 0x01, 0x00, 0x01, 0x22, 0xE9, 0x00,
    0x07, 0x05, 0x81, 0x03, 0x20, 0x00, 0x01,
    0x07, 0x05, 0x02, 0x03, 0x20, 0x00, 0x02,
    0x09, 0x04, 0x01, 0x00, 0x02, 0x03, 0x00, 0x00, 0x00,
    0x09, 0x21, 0x11, 0x01, 0x00, 0x01, 0x22, 0x21, 0x00,
    0x07, 0x05, 0x83, 0x03, 0x40, 0x00, 0x01,
    0x07, 0x05, 0x03, 0x03, 0x40, 0x00, 0x01,
};

__attribute__((section(".tail_rodata"), used))
const uint8_t hid_report_map_0b22[233] = {
    0x05, 0x01, 0x09, 0x05, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x01, 0xA1, 0x00,
    0x09, 0x30, 0x09, 0x31, 0x15, 0x00, 0x27, 0xFF, 0xFF, 0x00, 0x00, 0x95,
    0x02, 0x75, 0x10, 0x81, 0x02, 0xC0, 0x09, 0x01, 0xA1, 0x00, 0x09, 0x32,
    0x09, 0x35, 0x81, 0x02, 0xC0, 0x05, 0x02, 0x09, 0xC5, 0x26, 0xFF, 0x03,
    0x95, 0x01, 0x75, 0x0A, 0x81, 0x02, 0x25, 0x00, 0x75, 0x06, 0x81, 0x03,
    0x09, 0xC4, 0x26, 0xFF, 0x03, 0x75, 0x0A, 0x81, 0x02, 0x25, 0x00, 0x75,
    0x06, 0x81, 0x03, 0x05, 0x01, 0x09, 0x39, 0x15, 0x01, 0x25, 0x08, 0x35,
    0x00, 0x46, 0x3B, 0x01, 0x66, 0x14, 0x00, 0x75, 0x04, 0x81, 0x42, 0x15,
    0x00, 0x25, 0x00, 0x45, 0x00, 0x65, 0x00, 0x81, 0x03, 0x05, 0x09, 0x19,
    0x01, 0x29, 0x0F, 0x25, 0x01, 0x75, 0x01, 0x95, 0x0F, 0x81, 0x02, 0x95,
    0x01, 0x81, 0x03, 0x05, 0x0C, 0x0A, 0xB2, 0x00, 0x81, 0x02, 0x75, 0x07,
    0x81, 0x03, 0x09, 0x01, 0xA1, 0x01, 0x0A, 0x85, 0x00, 0x26, 0xFF, 0x00,
    0x75, 0x08, 0x81, 0x02, 0x0A, 0x99, 0x00, 0x75, 0x04, 0x81, 0x02, 0x81,
    0x03, 0x0A, 0x81, 0x00, 0x81, 0x02, 0x81, 0x03, 0xC0,
    0x05, 0x0F, 0x09, 0x21, 0x85, 0x03, 0xA1, 0x02,
    0x09, 0x97, 0x15, 0x00, 0x25, 0x01, 0x75, 0x04, 0x95, 0x01, 0x91, 0x02,
    0x15, 0x00, 0x25, 0x00, 0x75, 0x04, 0x95, 0x01, 0x91, 0x03,
    0x09, 0x70, 0x25, 0x64, 0x75, 0x08, 0x95, 0x04, 0x91, 0x02,
    0x09, 0x50, 0x66, 0x01, 0x10, 0x55, 0x0E, 0x26, 0xFF, 0x00, 0x95, 0x01, 0x91, 0x02,
    0x09, 0xA7, 0x91, 0x02, 0x65, 0x00, 0x55, 0x00, 0x09, 0x7C, 0x91, 0x02,
    0xC0, 0xC0,
};

__attribute__((section(".tail_rodata")))
static const uint8_t str_mfg_ms[20] = {
    20, 3, 'M',0,'i',0,'c',0,'r',0,'o',0,'s',0,'o',0,'f',0,'t',0,
};

__attribute__((section(".tail_rodata")))
static const uint8_t str_prod_xbox[50] = {
    50, 3,
    'X',0,'b',0,'o',0,'x',0,' ',0,'W',0,'i',0,'r',0,'e',0,'l',0,'e',0,'s',0,'s',0,
    ' ',0,'C',0,'o',0,'n',0,'t',0,'r',0,'o',0,'l',0,'l',0,'e',0,'r',0,
};

__attribute__((section(".tail_rodata")))
static const uint8_t hat_lut[16] = {
    0, 3, 7, 0, 5, 4, 6, 0, 1, 2, 8, 0, 0, 0, 0, 0,
};

__attribute__((section(".tail_rodata")))
static const uint8_t btn_src[11] = {
    13, 12, 4, 5, 10, 11, 3, 0, 17, 1, 2,
};

__attribute__((section(".tail_rodata")))
static const uint8_t btn_dst[11] = {
    0, 1, 3, 4, 6, 7, 10, 11, 12, 13, 14,
};

__attribute__((section(".tail_rodata")))
static const uint8_t pad_src[4] = { 30, 25, 21, 26 };

__attribute__((section(".tail_text"), noinline))
static void ad_copy(volatile uint8_t *dst, const uint8_t *src, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) dst[i] = src[i];
}

__attribute__((section(".tail_text"), noinline))
static void ad_cfg_defaults(AdConfigV1 *c) {
    c->magic    = AD_CFG_MAGIC;
    c->version  = AD_CFG_VER;
    c->size     = sizeof(AdConfigV1);
    c->usb_mode = AD_MODE_XINPUT;
    c->flags    = 0u;
    c->crc16    = CALL_AD_CRC16(c, sizeof(AdConfigV1) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static int ad_cfg_validate(const AdConfigV1 *c) {
    if (c->magic != AD_CFG_MAGIC || c->version != AD_CFG_VER || c->size != sizeof(AdConfigV1)) return 0;
    if (c->usb_mode > AD_MODE_HID0B22 || c->flags > 1u) return 0;
    return c->crc16 == CALL_AD_CRC16(c, sizeof(AdConfigV1) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static int ad_persist_validate(const AdPersistV2 *p) {
    if (p->magic != AD_PERSIST_MAGIC || p->seq == 0u || p->seq == 0xFFFFFFFFu || p->reserved != 0u) return 0;
    if (!ad_cfg_validate(&p->cfg)) return 0;
    return p->crc16 == CALL_AD_CRC16(p, sizeof(AdPersistV2) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static uint8_t ad_cfg_save(AdConfigV1 *c) {
    uint8_t next_slot = (g_ad.active_slot == 0u) ? 1u : 0u;
    uint32_t off = next_slot ? AD_PERSIST_SLOT_B : AD_PERSIST_SLOT_A;
    uint32_t next_seq = g_ad.persist_seq + 1u;
    if (next_seq == 0u || next_seq == 0xFFFFFFFFu) next_seq = 1u;

    c->magic   = AD_CFG_MAGIC;
    c->version = AD_CFG_VER;
    c->size    = sizeof(AdConfigV1);
    c->crc16   = CALL_AD_CRC16(c, sizeof(AdConfigV1) - 2u);

    AdPersistV2 p __attribute__((aligned(4)));
    p.magic    = AD_PERSIST_MAGIC;
    p.seq      = next_seq;
    ad_copy((volatile uint8_t *)&p.cfg, (const uint8_t *)c, sizeof(AdConfigV1));
    p.reserved = 0u;
    p.crc16    = CALL_AD_CRC16(&p, sizeof(AdPersistV2) - 2u);

    if (stock_df_erase(off, 256u, 0u)) return 1u;
    if (stock_df_write(off, &p, sizeof(AdPersistV2), 0u)) return 1u;
    g_ad.persist_seq = next_seq;
    g_ad.active_slot = next_slot;
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static void ad_persist_load(void) {
    AdPersistV2 sa __attribute__((aligned(4)));
    AdPersistV2 sb __attribute__((aligned(4)));
    int va = (stock_df_read(AD_PERSIST_SLOT_A, &sa, sizeof(AdPersistV2), 0u) == 0u) && ad_persist_validate(&sa);
    int vb = (stock_df_read(AD_PERSIST_SLOT_B, &sb, sizeof(AdPersistV2), 0u) == 0u) && ad_persist_validate(&sb);

    if (va && (!vb || (int32_t)(sa.seq - sb.seq) >= 0)) {
        ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&sa.cfg, sizeof(AdConfigV1));
        g_ad.persist_seq = sa.seq;
        g_ad.active_slot = 0u;
        return;
    }
    if (vb) {
        ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&sb.cfg, sizeof(AdConfigV1));
        g_ad.persist_seq = sb.seq;
        g_ad.active_slot = 1u;
        return;
    }

    AdConfigV1 legacy __attribute__((aligned(4)));
    if (stock_df_read(AD_DF_LEGACY_OFF, &legacy, sizeof(AdConfigV1), 0u) == 0u && ad_cfg_validate(&legacy)) {
        ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&legacy, sizeof(AdConfigV1));
    } else {
        ad_cfg_defaults(&g_ad.cfg);
    }
    g_ad.persist_seq = 0u;
    g_ad.active_slot = 1u;
}

__attribute__((section(".tail_text"), used))
void ad_boot_init(void) {
    ad_persist_load();
    g_ad.active_mode  = g_ad.cfg.usb_mode;
    g_ad.hotkey_ticks = 0u;
    stock_usb_init();
}

__attribute__((section(".tail_text"), used))
int32_t ad_ep0_get_desc(const uint8_t *setup) {
    uint8_t dtype = setup[3];
    uint8_t idx   = setup[2];
    uint8_t widx  = setup[4];
    uint8_t widxh = setup[5];

    if (dtype == 1u) { *RAM_EP0_DESC = (uint32_t)usb_dev_desc_0b22; return 18; }
    if (dtype == 2u) { *RAM_EP0_DESC = (uint32_t)usb_cfg_0b22; return 73; }
    if (dtype == 3u) {
        if (idx == 0xEEu) return -1;
        if (idx == 1u) { *RAM_EP0_DESC = (uint32_t)str_mfg_ms; return 20; }
        if (idx == 2u) { *RAM_EP0_DESC = (uint32_t)str_prod_xbox; return 50; }
        return -2;
    }
    if (widxh != 0u) return -1;
    if (dtype == 0x21u) {
        if (widx == 0u) { *RAM_EP0_DESC = (uint32_t)(usb_cfg_0b22 + 18u); return 9; }
        if (widx == 1u) { *RAM_EP0_DESC = (uint32_t)(usb_cfg_0b22 + 50u); return 9; }
        return -1;
    }
    if (dtype == 0x22u) {
        if (widx == 0u) {
            *RAM_EP0_DESC = (uint32_t)hid_report_map_0b22;
            *RAM_EP1_READY = 3u;
            *RAM_EP2_READY = 3u;
            return 233;
        }
        if (widx == 1u) {
            *RAM_EP0_DESC = 0x0002FC5Cu;
            *RAM_EP3_READY = 3u;
            return 33;
        }
        return -1;
    }
    return -1;
}

__attribute__((section(".tail_text"), used))
uint32_t ad_build_0b22_report(const uint8_t *rf14, uint8_t *out) {
    uint32_t btns = (uint32_t)rf14[0]
                  | ((uint32_t)rf14[1] << 8)
                  | ((uint32_t)rf14[2] << 16)
                  | ((uint32_t)rf14[3] << 24);
    out[0] = 1u;
    ad_copy(out + 1u, rf14 + 4u, 8u);

    uint32_t lt = rf14[12];
    uint32_t rt = rf14[13];
    if ((btns & 0x4000u) && lt == 0u) lt = 255u;
    if ((btns & 0x8000u) && rt == 0u) rt = 255u;
    uint32_t lt10 = (lt << 2) | (lt >> 6);
    uint32_t rt10 = (rt << 2) | (rt >> 6);
    out[9]  = (uint8_t)lt10;
    out[10] = (uint8_t)(lt10 >> 8);
    out[11] = (uint8_t)rt10;
    out[12] = (uint8_t)(rt10 >> 8);
    out[13] = hat_lut[(btns >> 6) & 0xFu];

    uint32_t ob = 0u;
    for (uint32_t i = 0; i < 11u; i++) {
        if ((btns >> btn_src[i]) & 1u) ob |= (1u << btn_dst[i]);
    }
    uint8_t share = 0u;
    if (g_ad.cfg.flags & 1u) {
        if (btns & (1u << 16)) share = 1u;
    } else if ((btns & 0x09u) == 0x09u) {
        share = 1u;
        ob ^= 0x0C00u;
    }
    out[14] = (uint8_t)ob;
    out[15] = (uint8_t)(ob >> 8);
    out[16] = share;
    out[17] = 0u;
    out[18] = 0u;

    uint8_t pads = 0u;
    for (uint32_t i = 0; i < 4u; i++) {
        if ((btns >> pad_src[i]) & 1u) pads |= (uint8_t)(1u << i);
    }
    out[19] = pads;
    return 20u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t ad_df_read_aligned(uint32_t addr, uint8_t *dst, uint32_t n) {
    if (addr >= 0x8000u || n > 0x8000u - addr) return 1u;
    if (n == 0u) return 0u;
    uint8_t tmp[60] __attribute__((aligned(4)));
    uint32_t a0 = addr & ~3u;
    uint32_t lead = addr & 3u;
    uint32_t aligned_n = (lead + n + 3u) & ~3u;
    if (stock_df_read(a0, tmp, aligned_n, 0u)) return 1u;
    ad_copy(dst, tmp + lead, n);
    return 0u;
}

__attribute__((section(".tail_text"), used))
void ad_usb_cmd(const uint8_t *buf) {
    uint8_t cmd = buf[1];
    uint8_t rsp[64] __attribute__((aligned(4)));

    if (cmd == 0x77u) {
        stock_send_vendor_rsp(0x77u, (const void *)0, 0u);
        return;
    }
    if (cmd == 0xA0u) {
        rsp[0] = '8';
        rsp[1] = 'B';
        rsp[2] = AD_CFG_VER;
        rsp[3] = g_ad.active_mode;
        rsp[4] = sizeof(AdConfigV1);
        rsp[5] = 0x02u;
        stock_send_vendor_rsp(0xA0u, rsp, 6u);
        return;
    }
    if (cmd == 0xA1u) {
        ad_copy(rsp, (const uint8_t *)&g_ad.cfg, sizeof(AdConfigV1));
        uint16_t crc = CALL_AD_CRC16(rsp, sizeof(AdConfigV1) - 2u);
        rsp[6] = (uint8_t)crc;
        rsp[7] = (uint8_t)(crc >> 8);
        stock_send_vendor_rsp(0xA1u, rsp, sizeof(AdConfigV1));
        return;
    }
    if (cmd == 0xA2u) {
        AdConfigV1 tmp __attribute__((aligned(4)));
        ad_copy((volatile uint8_t *)&tmp, buf + 2u, sizeof(AdConfigV1));
        if (!ad_cfg_validate(&tmp)) {
            rsp[0] = 1u;
        } else if (ad_cfg_save(&tmp)) {
            rsp[0] = 2u;
        } else {
            ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&tmp, sizeof(AdConfigV1));
            rsp[0] = 0u;
        }
        stock_send_vendor_rsp(0xA2u, rsp, 1u);
        return;
    }
    if (cmd == 0xA3u) {
        AdConfigV1 tmp __attribute__((aligned(4)));
        ad_cfg_defaults(&tmp);
        if (ad_cfg_save(&tmp)) {
            rsp[0] = 2u;
        } else {
            ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&tmp, sizeof(AdConfigV1));
            rsp[0] = 0u;
        }
        stock_send_vendor_rsp(0xA3u, rsp, 1u);
        return;
    }
    if (cmd == 0xA4u) {
        rsp[0] = 0u;
        stock_send_vendor_rsp(0xA4u, rsp, 1u);
        stock_tmos_start_task(*RAM_USB_TASK, 4u, 80u);
        return;
    }
    if (cmd == 0xAEu) {
        uint32_t addr = (uint32_t)buf[2]
                      | ((uint32_t)buf[3] << 8)
                      | ((uint32_t)buf[4] << 16)
                      | ((uint32_t)buf[5] << 24);
        uint32_t n = buf[6];
        uint8_t kind = buf[7];
        if (n > 55u) n = 55u;
        rsp[0] = buf[2];
        rsp[1] = buf[3];
        rsp[2] = buf[4];
        rsp[3] = buf[5];
        if (kind == 0u && (n == 0u || addr <= 0xFFFFFFFFu - (n - 1u))) {
            ad_copy(rsp + 5u, (const uint8_t *)addr, n);
            rsp[4] = 0u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
        } else if (kind == 1u && ad_df_read_aligned(addr, rsp + 5u, n) == 0u) {
            rsp[4] = 0u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
        } else {
            rsp[4] = 1u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u);
        }
    }
}
