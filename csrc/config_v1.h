#ifndef CONFIG_V1_H
#define CONFIG_V1_H

#include <stdint.h>

#define CFG_MAGIC       0x4238u
#define CFG_VERSION     1u
#define CFG_DF_OFFSET   32u

enum {
    PROFILE_DINPUT = 0,
    PROFILE_0B13   = 1,
    PROFILE_0B22   = 2,
};

enum {
    CFG_FLAG_INV_LY      = 1u << 0,
    CFG_FLAG_INV_RY      = 1u << 1,
    CFG_FLAG_SHARE_STAR  = 1u << 2,
    CFG_FLAG_SAME_BDADDR = 1u << 3,
};

enum {
    RUMBLE_NATIVE_4CH        = 0,
    RUMBLE_MIRROR_TRIG       = 1,
    RUMBLE_OFF               = 2,
    RUMBLE_TRIG_ON_PRESS     = 3,
    RUMBLE_TRIG_PROPORTIONAL = 4,
};

enum {
    LED_PROFILE_BLINK = 0,
    LED_STOCK         = 1,
    LED_OFF           = 2,
};

typedef struct {
    uint16_t magic;
    uint8_t  version;
    uint8_t  size;
    uint8_t  ble_profile;
    uint8_t  flags;
    uint8_t  rumble_mode;
    uint8_t  led_mode;
    uint8_t  rumble_gain[4];
    uint8_t  deadzone[4];
    uint32_t paddles[4];
    uint16_t reserved;
    uint16_t crc16;
} ConfigV1;

_Static_assert(sizeof(ConfigV1) == 36, "ConfigV1 must be 36 bytes");

#endif