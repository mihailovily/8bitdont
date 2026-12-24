#include <stdint.h>

extern void     stock_usb_init(void);
extern void     stock_usb_clear_state(void);
extern uint8_t  stock_df_read(uint32_t off, void *buf, uint32_t len, uint32_t flag);
extern uint8_t  stock_df_erase(uint32_t off, uint32_t len, uint32_t flag);
extern uint8_t  stock_df_write(uint32_t off, const void *buf, uint32_t len, uint32_t flag);
extern void     stock_send_vendor_rsp(uint32_t cmd, const void *data, uint32_t len);
extern void     stock_set_xinput_rdy(void);
extern void     stock_tmos_start_task(uint32_t task_id, uint32_t event, uint32_t delay);
extern void     stock_rf_enqueue(const void *buf, uint32_t len, uint32_t meta, uint32_t ch);
extern uint32_t stock_uptime_ms(void);
extern uint32_t stock_rf_connected(void);
extern uint32_t stock_usb_ep_send(uint32_t ep, const void *buf, uint32_t len, uint32_t flag);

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
#define AD_MODE_GIP        2u

#define GIP_ST_OFF         0u
#define GIP_ST_WAIT_HOST   1u
#define GIP_ST_ACTIVE      2u
#define GIP_ST_SLEEP       3u

#define RAM_USB_TASK       ((volatile uint8_t  *)0x200083CCu)
#define RAM_USB_MODE       ((volatile uint32_t *)0x20008294u)
#define RAM_EP0_DESC       ((volatile uint32_t *)0x200084C8u)
#define RAM_EP0_LEN        ((volatile uint16_t *)0x200084CCu)
#define RAM_EP1_WD         ((volatile uint32_t *)0x20008514u)
#define RAM_EP3_READY      ((volatile uint32_t *)0x2000851Cu)
#define RAM_EP2_READY      ((volatile uint32_t *)0x20008520u)
#define RAM_EP1_READY      ((volatile uint32_t *)0x20008524u)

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
    uint8_t    persist_io_err;
    uint8_t    active_flags;
    uint32_t   persist_seq;
} AdState;

_Static_assert(sizeof(AdState) == 16, "AdState must be 16 bytes");
_Static_assert(__builtin_offsetof(AdState, active_mode) == 8, "active_mode offset");

typedef struct {
    uint8_t cmd;
    uint8_t flags;
    uint8_t seq;
    uint8_t len;
} GipAckItem;

typedef struct {
    uint32_t         last_btns;
    volatile uint8_t cfg_epoch;
    volatile uint8_t configured;
    uint8_t          seen_epoch;
    volatile uint8_t state;
    uint8_t          seq;
    volatile uint8_t rf_seq;
    uint8_t          sent_seq;
    volatile uint8_t prev_guide;
    volatile uint8_t ack_head;
    uint8_t          ack_tail;
    uint8_t          hotkey_state;
    uint8_t          hotkey_target;
    uint32_t         last_ann_ms;
    uint32_t         hotkey_ms;
    volatile uint8_t rf14[14];
    volatile uint8_t rx_log_idx;
    uint8_t          guide_sent;
    volatile uint8_t rx_log[8];
    GipAckItem       acks[8];
    volatile uint8_t desc_active;
    volatile uint8_t desc_seq;
    uint16_t         desc_off;
    uint32_t         last_in_ms;
    uint8_t          active_tail;
    uint8_t          cfg_pad[3];
    uint8_t          cfg_desc[32];
} GipState;

_Static_assert(__builtin_offsetof(GipState, last_btns) == 0, "last_btns offset");
_Static_assert(__builtin_offsetof(GipState, rx_log) == 0x28u, "rx_log offset");
_Static_assert((__builtin_offsetof(GipState, cfg_desc) & 3u) == 0u, "cfg_desc alignment");
_Static_assert(sizeof(GipState) <= 128u, "GipState size");

/* 0x2000D9D8 is the unused _sbrk heap base (ptr @ 0x20008238; malloc/_sbrk_r
 * at 0x2EE50..0x2F7E0 have no callers in stock firmware); sp starts at 0x20020000. */
#define GIP ((GipState *)0x2000E000u)

__attribute__((section(".ram_state"), used))
AdState g_ad = {
    .cfg            = { AD_CFG_MAGIC, AD_CFG_VER, sizeof(AdConfigV1), AD_MODE_XINPUT, 0u, 0u },
    .active_mode    = AD_MODE_XINPUT,
    .active_slot    = 1u,
    .persist_io_err = 0u,
    .active_flags   = 0u,
    .persist_seq    = 0u,
};

/* Mode 1: USB HID Xbox Elite Series 2 (045E:0B22) */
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

/* Mode 2: Native USB Xbox GIP (045E:0B00 + XGIP10) */
__attribute__((section(".tail_rodata"), used))
const uint8_t usb_dev_desc_gip[18] = {
    0x12, 0x01, 0x00, 0x02, 0xFF, 0x47, 0xD0, 0x40,
    0x5E, 0x04, 0x00, 0x0B, 0x08, 0x04, 0x01, 0x02,
    0x03, 0x01,
};

__attribute__((section(".tail_rodata"), used))
const uint8_t usb_cfg_gip[32] = {
    0x09, 0x02, 0x20, 0x00, 0x01, 0x01, 0x00, 0xA0, 0xFA,
    0x09, 0x04, 0x00, 0x00, 0x02, 0xFF, 0x47, 0xD0, 0x00,
    0x07, 0x05, 0x02, 0x03, 0x40, 0x00, 0x04,
    0x07, 0x05, 0x81, 0x03, 0x40, 0x00, 0x02,
};

__attribute__((section(".tail_rodata"), used))
const uint8_t msos_compat_xgip10[40] = {
    0x28, 0x00, 0x00, 0x00, 0x00, 0x01, 0x04, 0x00,
    0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x01, 'X',  'G',  'I',  'P',  '1',  '0',
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
};

__attribute__((section(".tail_rodata")))
static const uint8_t gip_announce_payload[28] = {
    0x7E, 0xED, 0x5A, 0x3C, 0x8B, 0x01, 0x00, 0x00,
    0x5E, 0x04, 0x00, 0x0B,
    0x04, 0x00, 0x08, 0x00, 0xBC, 0x08, 0x00, 0x00,
    0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
};

__attribute__((section(".tail_rodata")))
static const uint8_t gip_metadata[198] = {
    0x10, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xC6, 0x00,
    0x87, 0x00, 0x16, 0x00, 0x1B, 0x00, 0x1C, 0x00, 0x23, 0x00, 0x29, 0x00, 0x46, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x04, 0x00, 0x08, 0x00, 0x00, 0x06, 0x01, 0x02, 0x03,
    0x04, 0x06, 0x07, 0x05, 0x01, 0x04, 0x05, 0x06, 0x0A, 0x01, 0x1A, 0x00, 0x57, 0x69, 0x6E, 0x64,
    0x6F, 0x77, 0x73, 0x2E, 0x58, 0x62, 0x6F, 0x78, 0x2E, 0x49, 0x6E, 0x70, 0x75, 0x74, 0x2E, 0x47,
    0x61, 0x6D, 0x65, 0x70, 0x61, 0x64, 0x04, 0x56, 0xFF, 0x76, 0x97, 0xFD, 0x9B, 0x81, 0x45, 0xAD,
    0x45, 0xB6, 0x45, 0xBB, 0xA5, 0x26, 0xD6,
    0x2C, 0x40, 0x2E, 0x08, 0xDF, 0x07, 0xE1, 0x45, 0xA5, 0xAB, 0xA3, 0x12, 0x7A, 0xF1, 0x97, 0xB5,
    0xE7, 0x1F, 0xF3, 0xB8, 0x86, 0x73, 0xE9, 0x40, 0xA9, 0xF8, 0x2F, 0x21, 0x26, 0x3A, 0xCF, 0xB7,
    0x77, 0xCE, 0x34, 0x7A, 0xE2, 0x7D, 0xC6, 0x45, 0x8C, 0xA4, 0x00, 0x42, 0xC0, 0x8B, 0xD9, 0x4A,
    0x02,
    0x17, 0x00, 0x20, 0x22, 0x00, 0x01, 0x00, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x17, 0x00, 0x09, 0x09, 0x00, 0x01, 0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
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
static const uint8_t str_prod_gip[22] = {
    22, 3, 'C',0,'o',0,'n',0,'t',0,'r',0,'o',0,'l',0,'l',0,'e',0,'r',0,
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
static const uint8_t gip_btn_src[14] = {
    0, 3, 13, 12, 4, 5, 9, 8, 7, 6, 10, 11, 1, 2,
};

__attribute__((section(".tail_rodata")))
static const uint8_t gip_btn_dst[14] = {
    2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
};

__attribute__((section(".tail_rodata")))
static const uint8_t pad_src[4] = { 30, 25, 21, 26 };

__attribute__((section(".tail_rodata")))
static const uint8_t gip_stop_rumble_pkt[9] = { 0x03u, 0x0Fu, 0u, 0u, 0u, 0u, 0u, 0u, 0u };

__attribute__((section(".tail_text"), noinline))
static void ad_copy(volatile uint8_t *dst, const volatile uint8_t *src, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) dst[i] = src[i];
}

__attribute__((section(".tail_text"), noinline))
static void ad_zero(volatile uint8_t *dst, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) dst[i] = 0u;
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
    if (c->usb_mode > AD_MODE_GIP) return 0;
    if ((c->flags & ~0x0Du) != 0u || (c->flags & 0x0Cu) == 0x0Cu) return 0;
    return c->crc16 == CALL_AD_CRC16(c, sizeof(AdConfigV1) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static int ad_persist_validate(const AdPersistV2 *p) {
    if (p->magic != AD_PERSIST_MAGIC || p->seq == 0u || p->seq == 0xFFFFFFFFu || p->reserved != 0u) return 0;
    if (!ad_cfg_validate(&p->cfg)) return 0;
    return p->crc16 == CALL_AD_CRC16(p, sizeof(AdPersistV2) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static uint8_t ad_persist_read_state(AdConfigV1 *out_cfg, uint32_t *out_seq, uint8_t *out_slot) {
    AdPersistV2 sa __attribute__((aligned(4)));
    AdPersistV2 sb __attribute__((aligned(4)));
    uint8_t ra = stock_df_read(AD_PERSIST_SLOT_A, &sa, sizeof(AdPersistV2), 0u);
    uint8_t rb = stock_df_read(AD_PERSIST_SLOT_B, &sb, sizeof(AdPersistV2), 0u);
    int va = (ra == 0u) && ad_persist_validate(&sa);
    int vb = (rb == 0u) && ad_persist_validate(&sb);

    if (va && (!vb || (int32_t)(sa.seq - sb.seq) >= 0)) {
        ad_copy((volatile uint8_t *)out_cfg, (const uint8_t *)&sa.cfg, sizeof(AdConfigV1));
        *out_seq  = sa.seq;
        *out_slot = 0u;
        return (ra != 0u || rb != 0u) ? 1u : 0u;
    }
    if (vb) {
        ad_copy((volatile uint8_t *)out_cfg, (const uint8_t *)&sb.cfg, sizeof(AdConfigV1));
        *out_seq  = sb.seq;
        *out_slot = 1u;
        return (ra != 0u || rb != 0u) ? 1u : 0u;
    }

    *out_seq  = 0u;
    *out_slot = 1u;
    if (ra != 0u || rb != 0u) {
        ad_cfg_defaults(out_cfg);
        return 1u;
    }

    AdConfigV1 legacy __attribute__((aligned(4)));
    if (stock_df_read(AD_DF_LEGACY_OFF, &legacy, sizeof(AdConfigV1), 0u) != 0u) {
        ad_cfg_defaults(out_cfg);
        return 1u;
    }
    if (ad_cfg_validate(&legacy)) {
        ad_copy((volatile uint8_t *)out_cfg, (const uint8_t *)&legacy, sizeof(AdConfigV1));
    } else {
        ad_cfg_defaults(out_cfg);
    }
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t ad_persist_sync_from_disk(void) {
    if (!g_ad.persist_io_err) return 0u;
    AdConfigV1 cfg __attribute__((aligned(4)));
    uint32_t seq;
    uint8_t slot;
    if (ad_persist_read_state(&cfg, &seq, &slot) != 0u) return 1u;
    ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&cfg, sizeof(AdConfigV1));
    g_ad.persist_seq    = seq;
    g_ad.active_slot    = slot;
    g_ad.persist_io_err = 0u;
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t ad_cfg_save(AdConfigV1 *c) {
    if (ad_persist_sync_from_disk() != 0u) return 1u;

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
    uint32_t seq;
    uint8_t slot;
    g_ad.persist_io_err = ad_persist_read_state(&g_ad.cfg, &seq, &slot);
    g_ad.persist_seq    = seq;
    g_ad.active_slot    = slot;
}

__attribute__((section(".tail_text"), used))
void ad_boot_init(void) {
    ad_zero((volatile uint8_t *)GIP, sizeof(GipState));
    GIP->rf14[5]  = 0x80u;
    GIP->rf14[7]  = 0x80u;
    GIP->rf14[9]  = 0x80u;
    GIP->rf14[11] = 0x80u;
    ad_persist_load();
    g_ad.active_mode  = g_ad.cfg.usb_mode;
    g_ad.active_flags = g_ad.cfg.flags;
    stock_usb_init();
}

__attribute__((section(".tail_text"), used))
void ad_on_set_config(void) {
    stock_usb_clear_state();
    if (g_ad.active_mode == AD_MODE_GIP && *RAM_EP0_LEN != 0u) {
        *RAM_EP1_READY = 3u;
        *RAM_EP2_READY = 3u;
        GIP->configured = 1u;
    } else {
        if (g_ad.active_mode == AD_MODE_HID0B22 && *RAM_EP0_LEN != 0u) {
            *RAM_EP1_READY = 3u;
            *RAM_EP2_READY = 3u;
            *RAM_EP3_READY = 3u;
        }
        GIP->configured = 0u;
    }
    GIP->cfg_epoch++;
}

__attribute__((section(".tail_text"), used))
void ad_on_usb_reset(void) {
    GIP->configured = 0u;
    GIP->cfg_epoch++;
    stock_usb_clear_state();
}

__attribute__((section(".tail_text"), used))
uint32_t ad_ep0_msos(uint32_t wIndex, uint32_t wLength) {
    if (g_ad.active_mode == AD_MODE_XINPUT) {
        if (wIndex != 4u) return 1u;
        if (wLength == 16u) return 0x0002FD50u;
        if (wLength == 40u) return 0x0002FD28u;
        return 1u;
    }
    if (g_ad.active_mode == AD_MODE_GIP && wIndex == 4u) {
        if (wLength > 40u) *RAM_EP0_LEN = 40u;
        return (uint32_t)msos_compat_xgip10;
    }
    return 0u;
}

__attribute__((section(".tail_text"), used))
int32_t ad_ep0_get_desc(const uint8_t *setup) {
    uint8_t dtype = setup[3];
    uint8_t idx   = setup[2];
    uint8_t widx  = setup[4];
    uint8_t widxh = setup[5];

    if (g_ad.active_mode == AD_MODE_GIP) {
        if (dtype == 1u) { *RAM_EP0_DESC = (uint32_t)usb_dev_desc_gip; return 18; }
        if (dtype == 2u) {
            ad_copy((uint8_t *)GIP->cfg_desc, usb_cfg_gip, 32u);
            uint8_t r = (g_ad.active_flags >> 2) & 3u;
            GIP->cfg_desc[31] = (r <= 2u) ? (uint8_t)(2u << r) : 2u;
            *RAM_EP0_DESC = (uint32_t)GIP->cfg_desc;
            return 32;
        }
        if (dtype == 3u) {
            if (idx == 0xEEu) { *RAM_EP0_DESC = 0x0002FD60u; return 18; }
            if (idx == 1u) { *RAM_EP0_DESC = (uint32_t)str_mfg_ms; return 20; }
            if (idx == 2u) { *RAM_EP0_DESC = (uint32_t)str_prod_gip; return 22; }
            return -2;
        }
        return -1;
    }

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
uint32_t ad_ep1_validate(uint32_t ep, const uint8_t *buf, uint32_t len) {
    (void)ep;
    uint8_t mode = g_ad.active_mode;
    if (mode == AD_MODE_GIP) {
        return (len >= 4u && len <= 64u && buf[0] != 0u) ? 1u : 0u;
    }
    if (len != 20u) return 0u;
    if (mode == AD_MODE_HID0B22) {
        return (buf[0] == 1u) ? 1u : 0u;
    }
    return (buf[0] == 0u && buf[1] == 20u) ? 1u : 0u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t gip_peek_seq(void) {
    uint8_t s = (uint8_t)(GIP->seq + 1u);
    return (s == 0u) ? 1u : s;
}

__attribute__((section(".tail_text"), noinline))
static void gip_push_ack(uint8_t cmd, uint8_t flags, uint8_t seq, uint8_t plen) {
    uint8_t next = (uint8_t)((GIP->ack_head + 1u) & 7u);
    if (next == GIP->ack_tail) return;
    GipAckItem *it = &GIP->acks[GIP->ack_head];
    it->cmd   = cmd;
    it->flags = flags;
    it->seq   = seq;
    it->len   = plen;
    GIP->ack_head = next;
}

__attribute__((section(".tail_text"), noinline))
static void gip_sync_epoch(uint32_t now) {
    if (GIP->seen_epoch == GIP->cfg_epoch) return;
    if (GIP->state == GIP_ST_ACTIVE && stock_rf_connected()) {
        stock_rf_enqueue(gip_stop_rumble_pkt, 9u, 1u, 2u);
    }
    uint8_t ep  = GIP->cfg_epoch;
    uint8_t cfg = GIP->configured;
    GIP->ack_head    = 0u;
    GIP->ack_tail    = 0u;
    GIP->seq         = 0u;
    GIP->sent_seq    = GIP->rf_seq;
    GIP->guide_sent  = GIP->prev_guide;
    GIP->desc_active = 0u;
    GIP->active_tail = 0u;
    GIP->state       = cfg ? GIP_ST_WAIT_HOST : GIP_ST_OFF;
    GIP->last_ann_ms = now - 470u;
    GIP->last_in_ms  = now;
    GIP->seen_epoch  = ep;
}

__attribute__((section(".tail_text"), used))
void ad_ep2_out(const uint8_t *buf, uint32_t len, uint32_t ep_flag) {
    if (ep_flag != 1u || len == 0u) return;
    uint8_t mode = g_ad.active_mode;

    if (mode == AD_MODE_XINPUT) {
        if (len >= 2u && buf[0] == 1u && buf[1] == 3u) {
            stock_set_xinput_rdy();
        } else if (len >= 2u && buf[0] == 0u && buf[1] == 8u) {
            stock_rf_enqueue(buf, len & 0xFFu, 1u, 2u);
        }
        return;
    }
    if (mode == AD_MODE_HID0B22) {
        if (buf[0] == 3u && len >= 7u) {
            uint32_t rlen = (len > 9u) ? 9u : len;
            stock_rf_enqueue(buf, rlen, 1u, 2u);
        }
        return;
    }

    /* Mode 2: Native USB Xbox GIP OUT */
    if (GIP->seen_epoch != GIP->cfg_epoch) {
        gip_sync_epoch(stock_uptime_ms());
    }
    if (!GIP->configured || *RAM_USB_MODE != 3u) return;
    if (len < 4u) return;
    uint8_t cmd   = buf[0];
    uint8_t flags = buf[1];
    uint8_t seq   = buf[2];
    uint8_t plen  = buf[3];

    GIP->rx_log[GIP->rx_log_idx++ & 7u] = cmd;

    if (flags & 0x10u) {
        gip_push_ack(cmd, flags, seq, plen);
    }

    if (cmd == 0x04u && plen == 0u) {
        GIP->desc_off    = 0u;
        GIP->desc_seq    = gip_peek_seq();
        GIP->seq         = GIP->desc_seq;
        GIP->desc_active = 1u;
    } else if (cmd == 0x05u) {
        if (len >= 5u && buf[4] == 0x00u) {
            GIP->state    = GIP_ST_ACTIVE;
            GIP->sent_seq = (uint8_t)(GIP->rf_seq - 1u);
        } else if (len >= 5u && (buf[4] == 0x01u || buf[4] == 0x04u)) {
            GIP->state       = GIP_ST_SLEEP;
            GIP->sent_seq    = GIP->rf_seq;
            GIP->guide_sent  = GIP->prev_guide;
            GIP->active_tail = 0u;
            stock_rf_enqueue(gip_stop_rumble_pkt, 9u, 1u, 2u);
        }
    } else if (cmd == 0x09u && GIP->state == GIP_ST_ACTIVE && len >= 11u && plen >= 7u && buf[4] == 0x00u) {
        uint32_t avail = 4u + (uint32_t)plen;
        if (avail > len) avail = len;
        uint8_t rf[9];
        rf[0] = 0x03u;
        for (uint32_t i = 0; i < 8u; i++) {
            rf[1u + i] = (5u + i < avail) ? buf[5u + i] : 0u;
        }
        stock_rf_enqueue(rf, 9u, 1u, 2u);
    }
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

__attribute__((section(".tail_text"), used))
uint32_t ad_gip_on_rf14(const uint8_t *rf14, uint8_t *out) {
    ad_copy(GIP->rf14, rf14, 14u);
    GIP->prev_guide = (rf14[2] >> 1) & 1u;
    GIP->rf_seq++;
    ad_zero(out, 20u);
    return 20u;
}

__attribute__((section(".tail_text"), noinline))
static void ad_hotkey_tick(uint32_t now) {
    if (!stock_rf_connected()) {
        GIP->last_btns    = 0u;
        GIP->hotkey_state = 0u;
        return;
    }
    uint32_t btns = GIP->last_btns;
    if (GIP->hotkey_state == 4u) {
        return;
    }
    if (GIP->hotkey_state == 2u) {
        if ((btns & 0x3C11u) == 0u || (uint32_t)(now - GIP->hotkey_ms) >= 1200u) {
            GIP->hotkey_state = 4u;
            stock_tmos_start_task(*RAM_USB_TASK, 4u, 80u);
        }
        return;
    }
    if (GIP->hotkey_state == 3u) {
        if ((btns & 0x3C11u) == 0u) {
            GIP->hotkey_state = 0u;
        }
        return;
    }

    uint32_t hb = btns & 0x4623FFFFu;
    uint8_t tgt = 0xFFu;
    if (hb == 0x2C01u) tgt = AD_MODE_XINPUT;
    else if (hb == 0x1C01u) tgt = AD_MODE_HID0B22;
    else if (hb == 0x0C11u) tgt = AD_MODE_GIP;

    if (tgt <= AD_MODE_GIP && tgt != g_ad.active_mode) {
        if (GIP->hotkey_state == 0u || GIP->hotkey_target != tgt) {
            GIP->hotkey_state  = 1u;
            GIP->hotkey_target = tgt;
            GIP->hotkey_ms     = now;
        } else if ((uint32_t)(now - GIP->hotkey_ms) >= 800u) {
            GIP->hotkey_ms = now;
            if (ad_persist_sync_from_disk() != 0u) {
                GIP->hotkey_state = 3u;
                return;
            }
            if (tgt != g_ad.cfg.usb_mode) {
                AdConfigV1 tmp __attribute__((aligned(4)));
                ad_copy((volatile uint8_t *)&tmp, (const uint8_t *)&g_ad.cfg, sizeof(AdConfigV1));
                tmp.usb_mode = tgt;
                if (ad_cfg_save(&tmp) != 0u) {
                    GIP->hotkey_state = 3u;
                    return;
                }
                ad_copy((volatile uint8_t *)&g_ad.cfg, (const uint8_t *)&tmp, sizeof(AdConfigV1));
            }
            static const uint8_t pulse[9] = { 0x03u, 0x03u, 0u, 0u, 60u, 60u, 8u, 0u, 0u };
            stock_rf_enqueue(pulse, 9u, 1u, 2u);
            GIP->hotkey_state = 2u;
        }
        return;
    }
    GIP->hotkey_state = 0u;
}

__attribute__((section(".tail_text"), noinline))
static void gip_build_input(uint8_t *pkt, const uint8_t *rf14) {
    uint32_t btns = (uint32_t)rf14[0]
                  | ((uint32_t)rf14[1] << 8)
                  | ((uint32_t)rf14[2] << 16)
                  | ((uint32_t)rf14[3] << 24);
    uint32_t ob = 0u;
    for (uint32_t i = 0; i < 14u; i++) {
        if ((btns >> gip_btn_src[i]) & 1u) ob |= (1u << gip_btn_dst[i]);
    }
    uint32_t lt = rf14[12];
    uint32_t rt = rf14[13];
    if ((btns & 0x4000u) && lt == 0u) lt = 255u;
    if ((btns & 0x8000u) && rt == 0u) rt = 255u;
    uint32_t lt10 = (lt << 2) | (lt >> 6);
    uint32_t rt10 = (rt << 2) | (rt >> 6);

    uint32_t lx_u = (uint32_t)rf14[4]  | ((uint32_t)rf14[5]  << 8);
    uint32_t ly_u = (uint32_t)rf14[6]  | ((uint32_t)rf14[7]  << 8);
    uint32_t rx_u = (uint32_t)rf14[8]  | ((uint32_t)rf14[9]  << 8);
    uint32_t ry_u = (uint32_t)rf14[10] | ((uint32_t)rf14[11] << 8);

    int32_t lx = (int16_t)(lx_u ^ 0x8000u);
    int32_t ly = 0x8000 - (int32_t)ly_u;
    if (ly > 32767) ly = 32767;
    int32_t rx = (int16_t)(rx_u ^ 0x8000u);
    int32_t ry = 0x8000 - (int32_t)ry_u;
    if (ry > 32767) ry = 32767;

    pkt[0]  = 0x20u;
    pkt[1]  = 0x00u;
    pkt[2]  = gip_peek_seq();
    pkt[3]  = 0x22u;
    pkt[4]  = (uint8_t)ob;
    pkt[5]  = (uint8_t)(ob >> 8);
    pkt[6]  = (uint8_t)lt10;
    pkt[7]  = (uint8_t)(lt10 >> 8);
    pkt[8]  = (uint8_t)rt10;
    pkt[9]  = (uint8_t)(rt10 >> 8);
    pkt[10] = (uint8_t)lx;
    pkt[11] = (uint8_t)((uint32_t)lx >> 8);
    pkt[12] = (uint8_t)ly;
    pkt[13] = (uint8_t)((uint32_t)ly >> 8);
    pkt[14] = (uint8_t)rx;
    pkt[15] = (uint8_t)((uint32_t)rx >> 8);
    pkt[16] = (uint8_t)ry;
    pkt[17] = (uint8_t)((uint32_t)ry >> 8);
    ad_zero(pkt + 18u, 20u);
    uint8_t pads = 0u;
    for (uint32_t i = 0; i < 4u; i++) {
        if ((btns >> pad_src[i]) & 1u) pads |= (uint8_t)(1u << i);
    }
    pkt[18] = pads;
    pkt[19] = 0u;
}

__attribute__((section(".tail_text"), used))
void ad_gip_tick(void) {
    uint32_t now = stock_uptime_ms();
    ad_hotkey_tick(now);

    if (g_ad.active_mode != AD_MODE_GIP) return;

    if (*RAM_USB_MODE != 3u) {
        if (GIP->state != GIP_ST_OFF || GIP->configured) {
            if (GIP->state == GIP_ST_ACTIVE && stock_rf_connected()) {
                stock_rf_enqueue(gip_stop_rumble_pkt, 9u, 1u, 2u);
            }
            GIP->state       = GIP_ST_OFF;
            GIP->configured  = 0u;
            GIP->ack_head    = 0u;
            GIP->ack_tail    = 0u;
            GIP->sent_seq    = GIP->rf_seq;
            GIP->guide_sent  = GIP->prev_guide;
            GIP->desc_active = 0u;
            GIP->active_tail = 0u;
        }
        return;
    }

    gip_sync_epoch(now);

    if (GIP->state == GIP_ST_OFF) return;

    uint8_t pkt[64];

    if (GIP->ack_tail != GIP->ack_head) {
        const GipAckItem *it = &GIP->acks[GIP->ack_tail];
        ad_zero(pkt, 13u);
        pkt[0] = 0x01u;
        pkt[1] = 0x20u;
        pkt[2] = it->seq;
        pkt[3] = 0x09u;
        pkt[5] = it->cmd;
        pkt[6] = it->flags & 0x20u;
        pkt[7] = it->len;
        if (stock_usb_ep_send(1u, pkt, 13u, 1u)) {
            GIP->ack_tail = (uint8_t)((GIP->ack_tail + 1u) & 7u);
        }
    } else if (GIP->desc_active) {
        uint16_t off = GIP->desc_off;
        uint16_t rem = (uint16_t)(sizeof(gip_metadata) - off);
        uint8_t chunk = (rem > 58u) ? 58u : (uint8_t)rem;
        uint8_t is_first = (off == 0u);
        uint8_t is_end   = (rem == 0u);
        uint32_t hdr_len;
        pkt[0] = 0x04u;
        pkt[1] = 0xA0u | (is_first ? 0x40u : 0u) | (is_end ? 0x10u : 0u);
        pkt[2] = GIP->desc_seq;
        pkt[3] = chunk;
        if (is_first) {
            pkt[4] = (uint8_t)((sizeof(gip_metadata) & 0x7Fu) | 0x80u);
            pkt[5] = (uint8_t)(sizeof(gip_metadata) >> 7);
            hdr_len = 6u;
        } else if (off < 128u) {
            pkt[4] = (uint8_t)off;
            hdr_len = 5u;
        } else {
            pkt[4] = (uint8_t)((off & 0x7Fu) | 0x80u);
            pkt[5] = (uint8_t)(off >> 7);
            hdr_len = 6u;
        }
        if (chunk != 0u) {
            ad_copy(pkt + hdr_len, gip_metadata + off, chunk);
        }
        if (stock_usb_ep_send(1u, pkt, hdr_len + chunk, 1u)) {
            if (is_end) {
                GIP->desc_active = 0u;
            } else {
                GIP->desc_off = (uint16_t)(off + chunk);
            }
            GIP->last_ann_ms = now;
        }
    } else if (GIP->state == GIP_ST_WAIT_HOST) {
        if ((uint32_t)(now - GIP->last_ann_ms) >= 500u) {
            pkt[0] = 0x02u;
            pkt[1] = 0x20u;
            pkt[2] = gip_peek_seq();
            pkt[3] = 28u;
            ad_copy(pkt + 4u, gip_announce_payload, 28u);
            if (stock_usb_ep_send(1u, pkt, 32u, 1u)) {
                GIP->seq = pkt[2];
                GIP->last_ann_ms = now;
            }
        }
    } else if (GIP->state == GIP_ST_ACTIVE) {
        uint8_t g = GIP->prev_guide;
        if (g != GIP->guide_sent) {
            pkt[0] = 0x07u;
            pkt[1] = 0x30u;
            pkt[2] = gip_peek_seq();
            pkt[3] = 0x02u;
            pkt[4] = g;
            pkt[5] = 0x5Bu;
            if (stock_usb_ep_send(1u, pkt, 6u, 1u)) {
                GIP->seq        = pkt[2];
                GIP->guide_sent = g;
            }
        } else {
            if (GIP->sent_seq != GIP->rf_seq) {
                GIP->last_in_ms  = now;
                GIP->active_tail = 1u;
            }
            if (GIP->active_tail) {
                if (GIP->sent_seq == GIP->rf_seq && (uint32_t)(now - GIP->last_in_ms) >= 200u) {
                    GIP->active_tail = 0u;
                } else {
                    uint8_t s;
                    uint8_t snap[14];
                    do {
                        s = GIP->rf_seq;
                        ad_copy(snap, GIP->rf14, 14u);
                    } while (s != GIP->rf_seq);
                    gip_build_input(pkt, snap);
                    if (stock_usb_ep_send(1u, pkt, 38u, 1u)) {
                        GIP->seq      = pkt[2];
                        GIP->sent_seq = s;
                    }
                }
            }
        }
    }

    *RAM_EP1_WD = 0u;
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
        (void)ad_persist_sync_from_disk();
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
