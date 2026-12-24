#include <stdint.h>
#include "config_v1.h"

extern void stock_led_gpio(uint32_t mask, uint32_t on);
extern void stock_led_preset(uint32_t mask, uint32_t mode);
extern void stock_led_blink(uint32_t mask, uint32_t count, uint32_t duty, uint32_t period);
extern uint32_t stock_is_snv_nonempty(uint32_t addr);
extern uint32_t stock_is_pairing(void);
extern void stock_save_nv27(const uint8_t *addr);
extern void stock_load_bd_addr(uint8_t *dst);
extern void stock_soft_reset(void);
extern void stock_factory_wipe(void);
extern uint8_t stock_df_read(uint32_t off, void *buf, uint32_t len, uint32_t flag);
extern uint8_t stock_df_erase(uint32_t off, uint32_t len, uint32_t flag);
extern uint8_t stock_df_write(uint32_t off, const void *buf, uint32_t len, uint32_t flag);
extern void stock_send_vendor_rsp(uint32_t cmd, const void *data, uint32_t len);
extern void stock_rumble_curve(uint32_t strength, uint32_t ch);
extern void stock_pwm_set(uint32_t ch, uint32_t duty);
extern void stock_stop_rumble(void);
extern void stock_set_rumble_4ch(
    uint32_t left, uint32_t right, uint32_t lt, uint32_t rt,
    uint32_t dur_ms, uint32_t delay_ms, uint32_t loop_count
);
extern uint32_t stock_ggs_set_param(uint32_t param, uint32_t len, const void *val);
extern uint32_t stock_gaprole_set_param(uint32_t param, uint32_t len, const void *val);
extern void stock_tmos_start_task(uint32_t task_id, uint32_t event, uint32_t delay);

typedef uint16_t (*crc16_fn_t)(const void *, uint32_t);
#define CALL_CRC16(buf, len) (((crc16_fn_t)0x20000D1Au)((buf), (len)))

#define RAM_BOOT_MODE   ((volatile uint8_t *)0x200097BFu)
#define RAM_BD_ADDR     ((volatile uint8_t *)0x200097C0u)
#define RAM_TMOS_TASK   ((volatile uint8_t *)0x200097C7u)
#define RAM_ACTIVE_SNV  ((volatile uint32_t *)0x20009928u)
#define RAM_PAIR_MAGIC  ((volatile uint32_t *)0x20009A2Cu)
#define RAM_PNP_ID      ((volatile uint8_t *)0x20009774u)
#define RAM_DIS_FW      ((volatile uint8_t *)0x20009470u)
#define RAM_DIS_MODEL   ((volatile uint8_t *)0x2000985Cu)
#define RAM_OUT_REF     ((volatile uint8_t *)0x200097A0u)
#define RAM_RMAP_PTR    ((volatile uint32_t *)0x20009584u)
#define RAM_RMAP_LEN    ((volatile uint16_t *)0x200097B0u)
#define RAM_REMAP_BASE  ((volatile uint32_t *)0x2000DC1Cu)

static inline uint32_t is_usb_conn(void) {
    return (*(const volatile uint32_t *)0x20009B28u == 3u) ||
           (*(const volatile uint32_t *)0x20009B1Cu == 3u);
}

#define HK_LEN_DEDUP1   ((volatile uint16_t *)0x200024AAu)
#define HK_LEN_DEDUP2   ((volatile uint16_t *)0x200024CAu)
#define HK_LEN_NOTIFY   ((volatile uint16_t *)0x2000251Au)

#define PERSIST_MAGIC   0x32503842u
#define PERSIST_SLOT_A  0x0400u
#define PERSIST_SLOT_B  0x0500u
#define DF_TOTAL_SIZE   0x8000u

typedef struct {
    uint32_t magic;
    uint32_t seq;
    ConfigV1 cfg;
    uint8_t  bd_addr[3][6];
    uint16_t crc16;
} PersistV2;

_Static_assert(sizeof(PersistV2) == 64, "PersistV2 must be 64 bytes");

typedef struct {
    PersistV2 persist;
    uint8_t   active_profile;
    uint8_t   active_slot;
    uint8_t   hotkey_ticks;
    uint8_t   hotkey_target;
    uint8_t   disc_streak;
    uint8_t   ble_connected;
    uint8_t   tmos_action;
    uint8_t   rumble_mirrored;
    uint8_t   persist_io_err;
    uint8_t   _pad[3];
} V2State;

_Static_assert(sizeof(V2State) == 76, "V2State must be 76 bytes");
_Static_assert(__builtin_offsetof(V2State, persist.cfg) == 8, "cfg offset");
_Static_assert(__builtin_offsetof(V2State, persist.cfg.led_mode) == 15, "led_mode offset");
_Static_assert(__builtin_offsetof(V2State, active_profile) == 64, "active_profile offset");
_Static_assert(__builtin_offsetof(V2State, disc_streak) == 68, "disc_streak offset");
_Static_assert(__builtin_offsetof(V2State, ble_connected) == 69, "ble_connected offset");
_Static_assert(__builtin_offsetof(V2State, tmos_action) == 70, "tmos_action offset");

__attribute__((section(".ram_state"), used))
V2State g_v2 = {
    .persist = {
        .magic = PERSIST_MAGIC,
        .seq   = 0u,
        .cfg = {
            .magic       = CFG_MAGIC,
            .version     = CFG_VERSION,
            .size        = sizeof(ConfigV1),
            .ble_profile = PROFILE_0B22,
            .flags       = 0u,
            .rumble_mode = RUMBLE_NATIVE_4CH,
            .led_mode    = LED_PROFILE_BLINK,
            .rumble_gain = { 100u, 100u, 100u, 100u },
            .deadzone    = { 0u, 0u, 0u, 0u },
            .paddles     = { 0u, 0u, 0u, 0u },
            .reserved    = 0u,
            .crc16       = 0u,
        },
        .bd_addr = { { 0 }, { 0 }, { 0 } },
        .crc16   = 0u,
    },
    .active_profile = PROFILE_0B22,
    .active_slot    = 1u,
    .hotkey_ticks   = 0u,
    .hotkey_target  = 0xFFu,
    .disc_streak    = 0u,
    .ble_connected  = 0u,
    .tmos_action    = 0u,
    .rumble_mirrored = 0u,
    .persist_io_err = 0u,
    ._pad           = { 0u, 0u, 0u },
};

__attribute__((section(".rmap_0b22"), used))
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

__attribute__((section(".tail_rodata"), used))
const uint8_t hid_report_map_0b13[202] = {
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
    0x81, 0x03,
    0x05, 0x0F, 0x09, 0x21, 0x85, 0x03, 0xA1, 0x02,
    0x09, 0x97, 0x15, 0x00, 0x25, 0x01, 0x75, 0x04, 0x95, 0x01, 0x91, 0x02,
    0x15, 0x00, 0x25, 0x00, 0x75, 0x04, 0x95, 0x01, 0x91, 0x03,
    0x09, 0x70, 0x25, 0x64, 0x75, 0x08, 0x95, 0x04, 0x91, 0x02,
    0x09, 0x50, 0x66, 0x01, 0x10, 0x55, 0x0E, 0x26, 0xFF, 0x00, 0x95, 0x01, 0x91, 0x02,
    0x09, 0xA7, 0x91, 0x02, 0x65, 0x00, 0x55, 0x00, 0x09, 0x7C, 0x91, 0x02,
    0xC0, 0xC0,
};

__attribute__((section(".tail_rodata")))
static const uint8_t pnp_0b22[7] = { 0x02, 0x5E, 0x04, 0x22, 0x0B, 0x13, 0x05 };

__attribute__((section(".tail_rodata")))
static const uint8_t xbox_fw_rev[9] = "5.23.6.0";

__attribute__((section(".tail_rodata"), used))
const uint8_t xbox_mfg_name[9] = { 'M','i','c','r','o','s','o','f','t' };

__attribute__((section(".tail_rodata")))
static const uint8_t xbox_adv_data[28] = {
    0x02, 0x01, 0x06,
    0x03, 0x19, 0xC4, 0x03,
    0x05, 0x02, 0x12, 0x18, 0x0F, 0x18,
    0x0E, 0x08, 'X','b','o','x',' ','W','i','r','e','l','e','s','s',
};

__attribute__((section(".tail_rodata")))
static const uint8_t xbox_scan_rsp[26] = {
    0x19, 0x09,
    'X','b','o','x',' ','W','i','r','e','l','e','s','s',' ',
    'C','o','n','t','r','o','l','l','e','r',
};

__attribute__((section(".tail_text"), noinline))
static void byte_copy(volatile uint8_t *dst, const uint8_t *src, uint32_t n) {
    for (uint32_t i = 0; i < n; i++) {
        dst[i] = src[i];
    }
}

__attribute__((section(".tail_text")))
static uint16_t encode_c_li_a2(uint32_t imm) {
    return (uint16_t)(0x4601u | ((imm & 0x1Fu) << 2));
}

__attribute__((section(".tail_text"), noinline))
static void cfg_set_defaults(ConfigV1 *c) {
    c->magic       = CFG_MAGIC;
    c->version     = CFG_VERSION;
    c->size        = sizeof(ConfigV1);
    c->ble_profile = PROFILE_0B22;
    c->flags       = 0u;
    c->rumble_mode = RUMBLE_NATIVE_4CH;
    c->led_mode    = LED_PROFILE_BLINK;
    for (uint32_t i = 0; i < 4u; i++) {
        c->rumble_gain[i] = 100u;
        c->deadzone[i]    = 0u;
        c->paddles[i]     = 0u;
    }
    c->reserved = 0u;
    c->crc16    = CALL_CRC16(c, sizeof(ConfigV1) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static int cfg_validate(const ConfigV1 *c) {
    if (c->magic != CFG_MAGIC || c->version != CFG_VERSION || c->size != sizeof(ConfigV1) || c->reserved != 0u) {
        return 0;
    }
    if (c->ble_profile > PROFILE_0B22 || c->flags > 0x0Fu ||
        c->rumble_mode > RUMBLE_TRIG_PROPORTIONAL || c->led_mode > LED_OFF) {
        return 0;
    }
    for (uint32_t i = 0; i < 4u; i++) {
        if (c->rumble_gain[i] > 100u || c->deadzone[i] > 50u) {
            return 0;
        }
    }
    return c->crc16 == CALL_CRC16(c, sizeof(ConfigV1) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static int persist_validate(const PersistV2 *p) {
    if (p->magic != PERSIST_MAGIC || p->seq == 0u || p->seq == 0xFFFFFFFFu) {
        return 0;
    }
    if (!cfg_validate(&p->cfg)) {
        return 0;
    }
    return p->crc16 == CALL_CRC16(p, sizeof(PersistV2) - 2u);
}

__attribute__((section(".tail_text"), noinline))
static void sync_paddles_to_ram(void) {
    byte_copy((volatile uint8_t *)RAM_REMAP_BASE, (const uint8_t *)g_v2.persist.cfg.paddles, sizeof(g_v2.persist.cfg.paddles));
}

__attribute__((section(".tail_text"), noinline))
static uint8_t persist_read_state(PersistV2 *out, uint8_t *out_slot) {
    PersistV2 sa __attribute__((aligned(4)));
    PersistV2 sb __attribute__((aligned(4)));
    uint8_t ra = stock_df_read(PERSIST_SLOT_A, &sa, sizeof(PersistV2), 0u);
    uint8_t rb = stock_df_read(PERSIST_SLOT_B, &sb, sizeof(PersistV2), 0u);
    int va = (ra == 0u) && persist_validate(&sa);
    int vb = (rb == 0u) && persist_validate(&sb);

    if (va && (!vb || (int32_t)(sa.seq - sb.seq) >= 0)) {
        byte_copy((volatile uint8_t *)out, (const uint8_t *)&sa, sizeof(PersistV2));
        *out_slot = 0u;
        return (ra != 0u || rb != 0u) ? 1u : 0u;
    }
    if (vb) {
        byte_copy((volatile uint8_t *)out, (const uint8_t *)&sb, sizeof(PersistV2));
        *out_slot = 1u;
        return (ra != 0u || rb != 0u) ? 1u : 0u;
    }

    for (uint32_t i = 0; i < sizeof(out->bd_addr); i++) {
        ((uint8_t *)out->bd_addr)[i] = 0u;
    }
    out->magic = PERSIST_MAGIC;
    out->seq   = 0u;
    *out_slot  = 1u;
    if (ra != 0u || rb != 0u) {
        cfg_set_defaults(&out->cfg);
        return 1u;
    }

    ConfigV1 legacy __attribute__((aligned(4)));
    if (stock_df_read(CFG_DF_OFFSET, &legacy, sizeof(ConfigV1), 0u) != 0u) {
        cfg_set_defaults(&out->cfg);
        return 1u;
    }
    if (cfg_validate(&legacy)) {
        byte_copy((volatile uint8_t *)&out->cfg, (const uint8_t *)&legacy, sizeof(ConfigV1));
    } else {
        cfg_set_defaults(&out->cfg);
    }
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t persist_sync_from_disk(void) {
    if (!g_v2.persist_io_err) return 0u;
    PersistV2 disk __attribute__((aligned(4)));
    uint8_t slot;
    if (persist_read_state(&disk, &slot) != 0u) {
        return 1u;
    }
    byte_copy((volatile uint8_t *)&g_v2.persist, (const uint8_t *)&disk, sizeof(PersistV2));
    g_v2.active_slot    = slot;
    g_v2.persist_io_err = 0u;
    sync_paddles_to_ram();
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static uint8_t persist_save(PersistV2 *p) {
    uint8_t next_slot = (g_v2.active_slot == 0u) ? 1u : 0u;
    uint32_t off = next_slot ? PERSIST_SLOT_B : PERSIST_SLOT_A;
    uint32_t next_seq = g_v2.persist.seq + 1u;
    if (next_seq == 0u || next_seq == 0xFFFFFFFFu) {
        next_seq = 1u;
    }

    p->magic       = PERSIST_MAGIC;
    p->seq         = next_seq;
    p->cfg.magic   = CFG_MAGIC;
    p->cfg.version = CFG_VERSION;
    p->cfg.size    = sizeof(ConfigV1);
    p->cfg.crc16   = CALL_CRC16(&p->cfg, sizeof(ConfigV1) - 2u);
    p->crc16       = CALL_CRC16(p, sizeof(PersistV2) - 2u);

    if (stock_df_erase(off, 256u, 0u)) {
        return 1u;
    }
    if (stock_df_write(off, p, sizeof(PersistV2), 0u)) {
        return 1u;
    }
    byte_copy((volatile uint8_t *)&g_v2.persist, (const uint8_t *)p, sizeof(PersistV2));
    g_v2.active_slot = next_slot;
    return 0u;
}

__attribute__((section(".tail_text"), noinline))
static void persist_load(void) {
    uint8_t slot;
    g_v2.persist_io_err = persist_read_state(&g_v2.persist, &slot);
    g_v2.active_slot    = slot;
}

__attribute__((section(".tail_text"), noinline))
static int bd_addr_is_valid(const uint8_t *a) {
    return (a[5] == 0xE4u && a[4] == 0x17u && a[3] == 0xD8u);
}

__attribute__((section(".tail_text"), used))
void v2_boot_init(void) {
    stock_load_bd_addr((uint8_t *)RAM_BD_ADDR);
    persist_load();
    sync_paddles_to_ram();

    uint8_t prof = g_v2.persist.cfg.ble_profile;
    g_v2.active_profile = prof;
    g_v2.disc_streak    = 0u;
    g_v2.ble_connected  = 0u;
    g_v2.tmos_action    = 0u;
    g_v2.rumble_mirrored = 0u;

    if (!(g_v2.persist.cfg.flags & CFG_FLAG_SAME_BDADDR)) {
        if (bd_addr_is_valid(g_v2.persist.bd_addr[prof])) {
            byte_copy(RAM_BD_ADDR, g_v2.persist.bd_addr[prof], 6u);
            if (*RAM_PAIR_MAGIC == 0x87654321u) {
                RAM_BD_ADDR[0] = (uint8_t)((RAM_BD_ADDR[0] & 0xC0u) | ((RAM_BD_ADDR[0] + 1u) & 0x3Fu));
            }
        } else {
            RAM_BD_ADDR[0] = (uint8_t)((RAM_BD_ADDR[0] & 0x3Fu) | (uint8_t)(prof << 6));
        }
    }

    if (prof == PROFILE_DINPUT) {
        return;
    }

    *RAM_OUT_REF = 0x03u;
    uint32_t is_13 = (prof == PROFILE_0B13);
    byte_copy(RAM_PNP_ID, pnp_0b22, 7u);
    byte_copy(RAM_DIS_FW, xbox_fw_rev, sizeof(xbox_fw_rev));
    *(volatile uint32_t *)RAM_DIS_MODEL = is_13 ? 0x34313931u : 0x37393731u;
    if (is_13) {
        RAM_PNP_ID[3] = 0x13u;
        RAM_PNP_ID[5] = 0x23u;
        *RAM_RMAP_PTR = (uint32_t)hid_report_map_0b13;
        *RAM_RMAP_LEN = sizeof(hid_report_map_0b13);
    } else {
        *RAM_RMAP_PTR = (uint32_t)hid_report_map_0b22;
        *RAM_RMAP_LEN = sizeof(hid_report_map_0b22);
    }
    uint32_t nlen = is_13 ? 16u : 19u;
    uint16_t dlen = encode_c_li_a2(nlen + 1u);
    *HK_LEN_DEDUP1 = dlen;
    *HK_LEN_DEDUP2 = dlen;
    *HK_LEN_NOTIFY = encode_c_li_a2(nlen);
}

__attribute__((section(".tail_text"), used))
void v2_factory_wipe_hook(void) {
    stock_factory_wipe();
    for (uint32_t addr = 0x7900u; addr <= 0x7C00u; addr += 0x100u) {
        stock_df_erase(addr, 256u, 0u);
    }
}

__attribute__((section(".tail_text"), used))
uint32_t v2_select_snv_page(void) {
    uint32_t page_a = 0x7E00u - (uint32_t)g_v2.active_profile * 0x200u;
    uint32_t page_b = page_a - 0x100u;
    if (*RAM_BOOT_MODE != 1u) {
        return page_a;
    }
    if (stock_is_pairing()) {
        if (stock_is_snv_nonempty(page_a)) {
            stock_df_erase(page_b, 256u, 0u);
            return page_b;
        }
        return page_a;
    }
    if (stock_is_snv_nonempty(page_a)) {
        return page_a;
    }
    if (stock_is_snv_nonempty(page_b)) {
        return page_b;
    }
    *RAM_PAIR_MAGIC = 0x12345678u;
    return page_a;
}

__attribute__((section(".tail_text"), used))
void v2_erase_inactive_snv(void) {
    uint32_t page_a = 0x7E00u - (uint32_t)g_v2.active_profile * 0x200u;
    uint32_t page_b = page_a - 0x100u;
    uint32_t other = (*RAM_ACTIVE_SNV == page_a) ? page_b : page_a;
    uint32_t hdr[4] __attribute__((aligned(4)));
    if (stock_df_read(other, hdr, sizeof(hdr), 0u) != 0u) {
        return;
    }
    if ((hdr[0] & hdr[1] & hdr[2] & hdr[3]) != 0xFFFFFFFFu) {
        stock_df_erase(other, 256u, 0u);
    }
}

__attribute__((section(".tail_text"), used))
uint32_t v2_bond_post_pair(const uint8_t *cur_addr, const uint8_t *nv27_addr) {
    if (g_v2.persist.cfg.flags & CFG_FLAG_SAME_BDADDR) {
        uint32_t diff = 0u;
        for (uint32_t i = 0; i < 6u; i++) {
            diff |= (uint32_t)(cur_addr[i] ^ nv27_addr[i]);
        }
        if (diff != 0u) {
            stock_save_nv27(cur_addr);
            v2_erase_inactive_snv();
        }
        return 0u;
    }

    if (persist_sync_from_disk() != 0u) {
        return 0u;
    }
    uint8_t prof = g_v2.active_profile;
    uint32_t diff = 0u;
    for (uint32_t i = 0; i < 6u; i++) {
        diff |= (uint32_t)(cur_addr[i] ^ g_v2.persist.bd_addr[prof][i]);
    }
    if (diff != 0u) {
        PersistV2 tmp __attribute__((aligned(4)));
        byte_copy((volatile uint8_t *)&tmp, (const uint8_t *)&g_v2.persist, sizeof(PersistV2));
        byte_copy(tmp.bd_addr[prof], cur_addr, 6u);
        if (persist_save(&tmp) != 0u) {
            return 0u;
        }
    }
    v2_erase_inactive_snv();
    return 0u;
}

__attribute__((section(".tail_text"), used))
void v2_hidemu_name_hook(uint32_t param, uint32_t len, const void *val) {
    if (g_v2.active_profile == PROFILE_DINPUT) {
        stock_ggs_set_param(param, len, val);
    } else {
        stock_gaprole_set_param(0x0306u, sizeof(xbox_adv_data), xbox_adv_data);
        stock_gaprole_set_param(0x0307u, sizeof(xbox_scan_rsp), xbox_scan_rsp);
        stock_ggs_set_param(0u, 24u, xbox_scan_rsp + 2u);
    }

    if (g_v2.persist.cfg.led_mode == LED_OFF) {
        stock_led_gpio(7u, 0u);
    } else if (*RAM_BOOT_MODE == 1u && !is_usb_conn() && g_v2.persist.cfg.led_mode == LED_PROFILE_BLINK) {
        uint32_t cnt = (uint32_t)g_v2.active_profile + 1u;
        stock_led_blink(1u, cnt, 50u, 320u);
        if (g_v2.tmos_action != 2u) {
            g_v2.tmos_action = 1u;
            stock_tmos_start_task(*RAM_TMOS_TASK, 0x2000u, cnt * 320u + 400u);
        }
    }
}

__attribute__((section(".tail_text"), used))
uint32_t v2_on_tmos_2000(uint32_t events) {
    uint8_t act = g_v2.tmos_action;
    g_v2.tmos_action = 0u;
    if (act == 2u) {
        stock_soft_reset();
    } else if (act == 1u && g_v2.persist.cfg.led_mode == LED_PROFILE_BLINK) {
        if (is_usb_conn()) {
            stock_led_preset(1u, 1u);
        } else if (!g_v2.ble_connected && *RAM_BOOT_MODE == 1u) {
            stock_led_preset(1u, stock_is_pairing() ? 16u : 4u);
        }
    }
    return events ^ 0x2000u;
}

__attribute__((section(".tail_text"), noinline))
static void v2_hotkey_tick(uint32_t btns) {
    if (*RAM_BOOT_MODE != 1u || is_usb_conn()) {
        return;
    }
    V2State *st = &g_v2;
    uint8_t ht = st->hotkey_ticks;
    if (ht == 0xFEu) {
        if ((btns & 0x3C11u) == 0u) {
            st->hotkey_ticks = 0xFDu;
            st->tmos_action  = 2u;
            stock_tmos_start_task(*RAM_TMOS_TASK, 0x2000u, 160u);
        }
        return;
    }
    if (ht == 0xFDu) {
        return;
    }
    uint32_t hb = btns & 0x4623FFFFu;
    uint8_t tgt = 0xFFu;
    if (hb == 0x2C01u) tgt = PROFILE_DINPUT;
    else if (hb == 0x1C01u) tgt = PROFILE_0B13;
    else if (hb == 0x0C11u) tgt = PROFILE_0B22;
    if (tgt == 0xFFu || tgt == st->active_profile) {
        st->hotkey_ticks = 0u;
        return;
    }
    if (st->hotkey_target != tgt) {
        st->hotkey_target = tgt;
        st->hotkey_ticks = 1u;
        return;
    }
    if (ht != 0xFFu && ++st->hotkey_ticks >= 120u) {
        if (persist_sync_from_disk() != 0u) {
            st->hotkey_ticks = 0xFFu;
            return;
        }
        if (tgt != st->persist.cfg.ble_profile) {
            PersistV2 tmp __attribute__((aligned(4)));
            byte_copy((volatile uint8_t *)&tmp, (const uint8_t *)&st->persist, sizeof(PersistV2));
            tmp.cfg.ble_profile = tgt;
            if (persist_save(&tmp)) {
                st->hotkey_ticks = 0xFFu;
                return;
            }
        }
        if (st->persist.cfg.rumble_mode != RUMBLE_OFF) {
            uint32_t gl = (60u * st->persist.cfg.rumble_gain[0]) / 100u;
            uint32_t gr = (60u * st->persist.cfg.rumble_gain[1]) / 100u;
            if ((gl | gr) != 0u) {
                st->rumble_mirrored = 0u;
                *(volatile uint8_t *)0x20009B3Cu = 0u;
                stock_set_rumble_4ch(gl, gr, 0u, 0u, 80u, 0u, 0u);
            }
        }
        st->hotkey_ticks = 0xFEu;
    }
}

static uint32_t apply_stick_dz(uint32_t v, uint8_t dz_pct, uint8_t invert);
static uint32_t apply_trig_dz(uint32_t v, uint8_t dz_pct);

__attribute__((section(".tail_text"), used))
void ble_rumble_handler(const uint8_t *data, uint16_t len, uint32_t report_id) {
    uint32_t l = 0u, r = 0u, lt = 0u, rt = 0u;
    uint32_t dur_ms, delay_ms = 0u, loop_cnt = 0u;
    uint8_t rmode = g_v2.persist.cfg.rumble_mode;

    if (report_id == 5u) {
        if (len < 2u) return;
        if (rmode == RUMBLE_OFF) {
            g_v2.rumble_mirrored = 0u;
            stock_stop_rumble();
            return;
        }
        l = ((uint32_t)data[0] * 100u + 127u) / 255u;
        r = ((uint32_t)data[1] * 100u + 127u) / 255u;
        dur_ms = 10000u;
    } else {
        if (len < 6u) return;
        uint32_t dur = data[5];
        if (dur == 0u || rmode == RUMBLE_OFF) {
            g_v2.rumble_mirrored = 0u;
            stock_stop_rumble();
            return;
        }
        uint32_t mask = data[0];
        uint32_t ch[4];
        for (uint32_t i = 0; i < 4u; i++) {
            uint32_t raw = (mask & (1u << i)) ? data[4u - i] : 0u;
            if (raw > 100u) raw = 100u;
            ch[i] = raw;
        }
        r  = ch[0];
        l  = ch[1];
        rt = ch[2];
        lt = ch[3];

        delay_ms = (len >= 7u) ? (uint32_t)data[6] * 10u : 0u;
        loop_cnt = (len >= 8u) ? (uint32_t)data[7] : 0u;

        if (delay_ms == 0u && loop_cnt > 0u) {
            uint32_t total = dur * (loop_cnt + 1u);
            if (total <= 3200u) {
                dur_ms = (total + 1u) * 10u;
                loop_cnt = 0u;
            } else {
                loop_cnt = (total - 1u) / 3200u;
                dur_ms = (total / (loop_cnt + 1u)) * 10u;
            }
        } else {
            if (loop_cnt == 0u) dur++;
            dur_ms = dur * 10u;
        }
    }

    uint8_t mirrored = 0u;
    if ((lt | rt) == 0u && (l | r) != 0u &&
        (rmode == RUMBLE_MIRROR_TRIG || rmode == RUMBLE_TRIG_ON_PRESS || rmode == RUMBLE_TRIG_PROPORTIONAL)) {
        uint32_t m = (l > r) ? l : r;
        lt = m;
        rt = m;
        mirrored = 1u;
    }

    l  = (l  * g_v2.persist.cfg.rumble_gain[0]) / 100u;
    r  = (r  * g_v2.persist.cfg.rumble_gain[1]) / 100u;
    lt = (lt * g_v2.persist.cfg.rumble_gain[2]) / 100u;
    rt = (rt * g_v2.persist.cfg.rumble_gain[3]) / 100u;

    if ((l | r | lt | rt) == 0u) {
        g_v2.rumble_mirrored = 0u;
        stock_stop_rumble();
        return;
    }

    g_v2.rumble_mirrored = mirrored;
    *(volatile uint8_t *)0x20009B3Cu = 0u;
    stock_set_rumble_4ch(l, r, lt, rt, dur_ms, delay_ms, loop_cnt);
}

__attribute__((section(".tail_text"), used))
void v2_rumble_curve_hook(uint32_t strength, uint32_t ch) {
    if (ch >= 2u && strength > 0u && g_v2.rumble_mirrored) {
        uint8_t rm = g_v2.persist.cfg.rumble_mode;
        if (rm == RUMBLE_NATIVE_4CH || rm == RUMBLE_OFF) {
            strength = 0u;
        } else if (rm == RUMBLE_TRIG_ON_PRESS || rm == RUMBLE_TRIG_PROPORTIONAL) {
            uint32_t btns = *(const volatile uint32_t *)0x20009B04u;
            uint32_t trig = (ch == 2u)
                ? ((btns & 0x4000u) ? 255u : *(const volatile uint8_t *)0x20009AF4u)
                : ((btns & 0x8000u) ? 255u : *(const volatile uint8_t *)0x20009AF5u);
            trig = apply_trig_dz(trig, g_v2.persist.cfg.deadzone[ch]);
            if (trig == 0u) {
                strength = 0u;
            } else if (rm == RUMBLE_TRIG_PROPORTIONAL) {
                strength = (strength * trig + 127u) / 255u;
                if (strength > 0u && *(const volatile uint8_t *)(0x20009B38u + ch) == 0u) {
                    volatile uint8_t *cnt = (volatile uint8_t *)(0x20009B34u + ch);
                    volatile uint8_t *cache = (volatile uint8_t *)(0x200097D4u + ch);
                    uint8_t k = (uint8_t)(*cnt + 1u);
                    *cnt = k;
                    if (k > 5u) {
                        *(volatile uint8_t *)(0x20009B38u + ch) = 1u;
                    }
                    *(volatile uint8_t *)(0x20009B30u + ch) = 0u;
                    uint8_t pwm = (uint8_t)(45u + (strength * 35u) / 100u);
                    if (*cache != pwm) {
                        *cache = pwm;
                        stock_pwm_set(ch, pwm);
                    }
                    return;
                }
            }
        }
    }
    stock_rumble_curve(strength, ch);
}

__attribute__((section(".tail_text"), used))
void v2_cmd58_rumble_hook(
    uint32_t left, uint32_t right, uint32_t lt, uint32_t rt,
    uint32_t dur_ms, uint32_t delay_ms, uint32_t loop_count
) {
    g_v2.rumble_mirrored = 0u;
    stock_set_rumble_4ch(left, right, lt, rt, dur_ms, delay_ms, loop_count);
}

__attribute__((section(".tail_text"), used))
void v2_rf_rumble_hook(const uint8_t *buf, uint32_t len) {
    if (len == 0u) {
        return;
    }
    if (buf[0] == 0x03u) {
        ble_rumble_handler(buf + 1u, (uint16_t)(len - 1u), 3u);
    } else if (len >= 5u && buf[0] == 0x00u && buf[1] == 0x08u) {
        ble_rumble_handler(buf + 3u, 2u, 5u);
    }
}

__attribute__((section(".tail_text"), noinline))
static uint8_t df_read_aligned(uint32_t addr, uint8_t *rsp_data, uint32_t n) {
    if (addr >= DF_TOTAL_SIZE || n > DF_TOTAL_SIZE - addr) {
        return 1u;
    }
    if (n != 0u) {
        uint8_t tmp[60] __attribute__((aligned(4)));
        uint32_t lead = addr & 3u;
        if (stock_df_read(addr & ~3u, tmp, (lead + n + 3u) & ~3u, 0u)) {
            return 1u;
        }
        byte_copy(rsp_data, tmp + lead, n);
    }
    return 0u;
}

__attribute__((section(".tail_text"), used))
void usb_custom_cmd(const uint8_t *buf) {
    uint8_t cmd = buf[1];
    uint8_t rsp[64] __attribute__((aligned(4)));

    if (cmd == 0x77u) {
        stock_send_vendor_rsp(0x77u, (const void *)0, 0u);
        return;
    }

    if (cmd == 0xA0u) {
        rsp[0] = '8';
        rsp[1] = 'B';
        rsp[2] = CFG_VERSION;
        rsp[3] = g_v2.active_profile;
        rsp[4] = sizeof(ConfigV1);
        rsp[5] = 0x01u;
        stock_send_vendor_rsp(0xA0u, rsp, 6u);
        return;
    }

    if (cmd == 0xA1u) {
        byte_copy(rsp, (const uint8_t *)&g_v2.persist.cfg, sizeof(ConfigV1));
        uint16_t crc = CALL_CRC16(rsp, sizeof(ConfigV1) - 2u);
        rsp[34] = (uint8_t)crc;
        rsp[35] = (uint8_t)(crc >> 8);
        stock_send_vendor_rsp(0xA1u, rsp, sizeof(ConfigV1));
        return;
    }

    if (cmd == 0xA2u) {
        uint8_t prev_led = g_v2.persist.cfg.led_mode;
        ConfigV1 new_cfg __attribute__((aligned(4)));
        byte_copy((volatile uint8_t *)&new_cfg, buf + 2u, sizeof(ConfigV1));
        if (!cfg_validate(&new_cfg)) {
            rsp[0] = 1u;
        } else if (persist_sync_from_disk() != 0u) {
            rsp[0] = 2u;
        } else {
            PersistV2 tmp __attribute__((aligned(4)));
            byte_copy((volatile uint8_t *)&tmp, (const uint8_t *)&g_v2.persist, sizeof(PersistV2));
            byte_copy((volatile uint8_t *)&tmp.cfg, (const uint8_t *)&new_cfg, sizeof(ConfigV1));
            if (persist_save(&tmp)) {
                rsp[0] = 2u;
            } else {
                sync_paddles_to_ram();
                if (g_v2.persist.cfg.led_mode == LED_OFF) {
                    stock_led_gpio(7u, 0u);
                } else if (prev_led == LED_OFF) {
                    if (is_usb_conn()) {
                        stock_led_preset(1u, 1u);
                    } else if (*RAM_BOOT_MODE == 1u) {
                        stock_led_preset(1u, g_v2.ble_connected ? 1u : (stock_is_pairing() ? 16u : 4u));
                    }
                }
                if (g_v2.persist.cfg.rumble_mode == RUMBLE_OFF ||
                    (g_v2.persist.cfg.rumble_gain[0] | g_v2.persist.cfg.rumble_gain[1] |
                     g_v2.persist.cfg.rumble_gain[2] | g_v2.persist.cfg.rumble_gain[3]) == 0u) {
                    g_v2.rumble_mirrored = 0u;
                    stock_stop_rumble();
                }
                rsp[0] = 0u;
            }
        }
        stock_send_vendor_rsp(0xA2u, rsp, 1u);
        return;
    }

    if (cmd == 0xA3u) {
        uint8_t prev_led = g_v2.persist.cfg.led_mode;
        if (persist_sync_from_disk() != 0u) {
            rsp[0] = 2u;
        } else {
            PersistV2 tmp __attribute__((aligned(4)));
            byte_copy((volatile uint8_t *)&tmp, (const uint8_t *)&g_v2.persist, sizeof(PersistV2));
            cfg_set_defaults(&tmp.cfg);
            if (persist_save(&tmp)) {
                rsp[0] = 2u;
            } else {
                sync_paddles_to_ram();
                if (prev_led == LED_OFF) {
                    if (is_usb_conn()) {
                        stock_led_preset(1u, 1u);
                    } else if (*RAM_BOOT_MODE == 1u) {
                        stock_led_preset(1u, g_v2.ble_connected ? 1u : (stock_is_pairing() ? 16u : 4u));
                    }
                }
                rsp[0] = 0u;
            }
        }
        stock_send_vendor_rsp(0xA3u, rsp, 1u);
        return;
    }

    if (cmd == 0xA4u) {
        rsp[0] = 0u;
        stock_send_vendor_rsp(0xA4u, rsp, 1u);
        g_v2.tmos_action = 2u;
        stock_tmos_start_task(*RAM_TMOS_TASK, 0x2000u, 80u);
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
            byte_copy(rsp + 5u, (const uint8_t *)addr, n);
            rsp[4] = 0u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
        } else if (kind == 1u && df_read_aligned(addr, rsp + 5u, n) == 0u) {
            rsp[4] = 0u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
        } else {
            rsp[4] = 1u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u);
        }
    }
}

__attribute__((section(".tail_rodata")))
static const uint8_t hat_lut[16] = {
    0xF0, 0x23, 0x67, 0x20, 0x45, 0x34, 0x56, 0x30,
    0x01, 0x12, 0x78, 0x10, 0x00, 0x10, 0x50, 0x10
};

__attribute__((section(".tail_rodata")))
static const uint8_t btn_src[11] = {
    13, 12, 4, 5, 10, 11, 3, 0, 17, 1, 2
};

__attribute__((section(".tail_rodata")))
static const uint8_t btn_dst[11] = {
    0, 1, 3, 4, 6, 7, 10, 11, 12, 13, 14
};

__attribute__((section(".input_rodata")))
static const uint8_t pad_src[4] = { 30, 25, 21, 26 };

__attribute__((section(".input_rodata")))
static const uint8_t pad_slot[4] = { 3, 0, 2, 1 };

__attribute__((section(".ram_helper"), used))
uint32_t v2_paddle_remap(uint32_t *pbtns) {
    uint32_t raw = *pbtns;
    uint32_t out = 0u;
    for (uint32_t i = 0; i < 4u; i++) {
        uint32_t bit = 1u << pad_src[i];
        if (raw & bit) {
            uint32_t m = RAM_REMAP_BASE[pad_slot[i]];
            if (m != 0u) {
                out |= m;
                raw &= ~bit;
            }
        }
    }
    *pbtns = raw;
    return out;
}

__attribute__((section(".tail_rodata")))
static const uint8_t dinput_pad_bit[4] = { 17, 2, 16, 5 };

__attribute__((section(".tail_text"), noinline))
static uint32_t apply_stick_dz(uint32_t v, uint8_t dz_pct, uint8_t invert) {
    if (invert) {
        v = (v == 0u) ? 65535u : (65536u - v);
    }
    if (dz_pct == 0u) {
        return v;
    }
    int32_t s = (int32_t)v - 32768;
    int32_t th = ((int32_t)dz_pct * 32768) / 100;
    int32_t a = (s < 0) ? -s : s;
    if (a <= th) {
        return 32768u;
    }
    int32_t scaled = ((a - th) * 32767) / (32767 - th);
    int32_t lim = (s < 0) ? 32768 : 32767;
    if (scaled > lim) scaled = lim;
    return (uint32_t)(32768 + ((s < 0) ? -scaled : scaled));
}

__attribute__((section(".tail_text"), noinline))
static uint32_t apply_trig_dz(uint32_t v, uint8_t dz_pct) {
    if (dz_pct == 0u) {
        return v;
    }
    uint32_t th = ((uint32_t)dz_pct * 255u) / 100u;
    if (v <= th) {
        return 0u;
    }
    uint32_t scaled = ((v - th) * 255u) / (255u - th);
    return (scaled > 255u) ? 255u : scaled;
}

__attribute__((section(".tail_text"), aligned(2), used))
void build_input_report_v2(uint32_t btns, uint32_t sticks_8b, uint32_t trig_8b) {
    v2_hotkey_tick(btns);

    const volatile uint32_t *remap = RAM_REMAP_BASE;
    uint32_t orig_btns = btns;
    uint8_t paddles = 0u;
    for (uint32_t i = 0; i < 4u; i++) {
        if ((orig_btns >> pad_src[i]) & 1u) {
            uint32_t m = remap[pad_slot[i]];
            if (m != 0u) {
                btns |= m;
            } else {
                paddles |= (uint8_t)(1u << i);
            }
        }
    }

    volatile uint8_t *buf = (volatile uint8_t *)0x2000DC2Cu;
    buf[0] = 1u;

    uint32_t lt = trig_8b & 0xFFu;
    uint32_t rt = (trig_8b >> 8) & 0xFFu;
    uint32_t trig_btns = (g_v2.active_profile == PROFILE_DINPUT) ? orig_btns : btns;
    if ((trig_btns & 0x4000u) && lt == 0u) lt = 255u;
    if ((trig_btns & 0x8000u) && rt == 0u) rt = 255u;
    lt = apply_trig_dz(lt, g_v2.persist.cfg.deadzone[2]);
    rt = apply_trig_dz(rt, g_v2.persist.cfg.deadzone[3]);

    uint8_t hats = hat_lut[(btns >> 6) & 0xFu];
    uint8_t hat = hats & 0x0Fu;

    uint32_t out_btns = 0u;
    for (uint32_t i = 0; i < 11u; i++) {
        if ((btns >> btn_src[i]) & 1u) {
            out_btns |= 1u << btn_dst[i];
        }
    }

    if (g_v2.active_profile == PROFILE_DINPUT) {
        buf[1] = hats >> 4;
        for (uint32_t i = 0; i < 4u; i++) {
            uint32_t raw8 = (sticks_8b >> (i * 8u)) & 0xFFu;
            uint8_t inv = (i & 1u) ? (uint8_t)(g_v2.persist.cfg.flags & (1u << (i >> 1))) : 0u;
            uint32_t v16 = (raw8 == 0xFFu) ? 0xFFFFu : (raw8 << 8);
            buf[2u + i] = (uint8_t)(apply_stick_dz(v16, g_v2.persist.cfg.deadzone[i >> 1], inv) >> 8);
        }
        buf[6] = (uint8_t)rt;
        buf[7] = (uint8_t)lt;
        if (lt > 4u) out_btns |= (1u << 8);
        if (rt > 4u) out_btns |= (1u << 9);
        for (uint32_t i = 0; i < 4u; i++) {
            if (paddles & (1u << i)) {
                out_btns |= (1u << dinput_pad_bit[i]);
            }
        }
        buf[8]  = (uint8_t)out_btns;
        buf[9]  = (uint8_t)(out_btns >> 8);
        buf[10] = (uint8_t)(out_btns >> 16);
        for (uint32_t i = 11u; i < 31u; i++) {
            buf[i] = 0u;
        }
        buf[14] = 0xE3u;
        return;
    }

    uint32_t lstick = *(const volatile uint32_t *)0x20009AFCu;
    uint32_t rstick = *(const volatile uint32_t *)0x20009AF8u;
    uint32_t lx16 = apply_stick_dz(lstick & 0xFFFFu, g_v2.persist.cfg.deadzone[0], 0u);
    uint32_t ly16 = apply_stick_dz(lstick >> 16, g_v2.persist.cfg.deadzone[0], g_v2.persist.cfg.flags & CFG_FLAG_INV_LY);
    uint32_t rx16 = apply_stick_dz(rstick & 0xFFFFu, g_v2.persist.cfg.deadzone[1], 0u);
    uint32_t ry16 = apply_stick_dz(rstick >> 16, g_v2.persist.cfg.deadzone[1], g_v2.persist.cfg.flags & CFG_FLAG_INV_RY);

    buf[1] = (uint8_t)lx16;
    buf[2] = (uint8_t)(lx16 >> 8);
    buf[3] = (uint8_t)ly16;
    buf[4] = (uint8_t)(ly16 >> 8);
    buf[5] = (uint8_t)rx16;
    buf[6] = (uint8_t)(rx16 >> 8);
    buf[7] = (uint8_t)ry16;
    buf[8] = (uint8_t)(ry16 >> 8);

    uint32_t lt10 = (lt << 2) | (lt >> 6);
    uint32_t rt10 = (rt << 2) | (rt >> 6);
    buf[9]  = (uint8_t)lt10;
    buf[10] = (uint8_t)(lt10 >> 8);
    buf[11] = (uint8_t)rt10;
    buf[12] = (uint8_t)(rt10 >> 8);
    buf[13] = hat;

    uint8_t share = 0u;
    if (g_v2.persist.cfg.flags & CFG_FLAG_SHARE_STAR) {
        if (btns & (1u << 16)) share = 1u;
    } else if ((btns & 0x09u) == 0x09u) {
        share = 1u;
        out_btns ^= 0x0C00u;
    }

    buf[14] = (uint8_t)out_btns;
    buf[15] = (uint8_t)(out_btns >> 8);
    buf[16] = share;

    if (g_v2.active_profile == PROFILE_0B22) {
        buf[17] = 0u;
        buf[18] = 0u;
        buf[19] = paddles;
    }
}

__attribute__((section(".tail_text"), used))
void v2_rf14_transform(uint8_t *rf14, uint32_t test_mode) {
    if (test_mode != 0u) {
        return;
    }
    const ConfigV1 *c = &g_v2.persist.cfg;
    uint8_t flags = c->flags;
    uint8_t dz0 = c->deadzone[0];
    uint8_t dz1 = c->deadzone[1];
    uint8_t dz2 = c->deadzone[2];
    uint8_t dz3 = c->deadzone[3];
    if (((flags & (CFG_FLAG_INV_LY | CFG_FLAG_INV_RY)) | dz0 | dz1 | dz2 | dz3) == 0u) {
        return;
    }
    uint32_t lx = (uint32_t)rf14[4]  | ((uint32_t)rf14[5]  << 8);
    uint32_t ly = (uint32_t)rf14[6]  | ((uint32_t)rf14[7]  << 8);
    uint32_t rx = (uint32_t)rf14[8]  | ((uint32_t)rf14[9]  << 8);
    uint32_t ry = (uint32_t)rf14[10] | ((uint32_t)rf14[11] << 8);
    lx = apply_stick_dz(lx, dz0, 0u);
    ly = apply_stick_dz(ly, dz0, flags & CFG_FLAG_INV_LY);
    rx = apply_stick_dz(rx, dz1, 0u);
    ry = apply_stick_dz(ry, dz1, flags & CFG_FLAG_INV_RY);
    rf14[4]  = (uint8_t)lx;
    rf14[5]  = (uint8_t)(lx >> 8);
    rf14[6]  = (uint8_t)ly;
    rf14[7]  = (uint8_t)(ly >> 8);
    rf14[8]  = (uint8_t)rx;
    rf14[9]  = (uint8_t)(rx >> 8);
    rf14[10] = (uint8_t)ry;
    rf14[11] = (uint8_t)(ry >> 8);
    rf14[12] = (uint8_t)apply_trig_dz(rf14[12], dz2);
    rf14[13] = (uint8_t)apply_trig_dz(rf14[13], dz3);
}
