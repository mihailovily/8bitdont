#include <stdint.h>

extern uint8_t stock_df_read(uint32_t off, void *buf, uint32_t len, uint32_t flag);
extern void stock_send_vendor_rsp(uint32_t cmd, const void *data, uint32_t len);

__attribute__((section(".tail_text"), used))
void usb_dumper_cmd(const uint8_t *buf) {
    uint8_t cmd = buf[1];
    uint8_t rsp[68] __attribute__((aligned(4)));

    if (cmd == 0x77u) {
        stock_send_vendor_rsp(0x77u, (const void *)0, 0u);
        return;
    }

    if (cmd == 0xA0u) {
        rsp[0] = '8';
        rsp[1] = 'B';
        rsp[2] = 0u;
        rsp[3] = 0u;
        rsp[4] = 0u;
        rsp[5] = 0x80u;
        stock_send_vendor_rsp(0xA0u, rsp, 6u);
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
            const volatile uint8_t *src = (const volatile uint8_t *)addr;
            for (uint32_t i = 0; i < n; i++) {
                rsp[5u + i] = src[i];
            }
            rsp[4] = 0u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
        } else if (kind == 1u && addr < 0x8000u && n <= 0x8000u - addr) {
            if (n == 0u) {
                rsp[4] = 0u;
                stock_send_vendor_rsp(0xAEu, rsp, 5u);
            } else {
                uint32_t a0 = addr & ~3u;
                uint32_t lead = addr & 3u;
                uint32_t aligned_n = (lead + n + 3u) & ~3u;
                if (stock_df_read(a0, rsp + 8u, aligned_n, 0u) == 0u) {
                    for (uint32_t i = 0; i < n; i++) {
                        rsp[5u + i] = rsp[8u + lead + i];
                    }
                    rsp[4] = 0u;
                    stock_send_vendor_rsp(0xAEu, rsp, 5u + n);
                } else {
                    rsp[4] = 1u;
                    stock_send_vendor_rsp(0xAEu, rsp, 5u);
                }
            }
        } else {
            rsp[4] = 1u;
            stock_send_vendor_rsp(0xAEu, rsp, 5u);
        }
    }
}
