/*
 * RGB565 → 8-bit grayscale conversion.
 *
 * Standard luminance:  Y = 0.299·R + 0.587·G + 0.114·B   (R,G,B 0-255)
 *
 * For RGB565 channels (R5 0-31, G6 0-63, B5 0-31) we fold the
 * 5→8 / 6→8 bit expansion into the weights and replace the /1000
 * with a >>10:
 *
 *   gray = (R5·WR + G6·WG + B5·WB) >> 10
 *
 * Derivation:
 *   WR = round(299 · (255/31) · 1024/1000) = 2519
 *   WG = round(587 · (255/63) · 1024/1000) = 2433
 *   WB = round(114 · (255/31) · 1024/1000) =  960
 *
 * Max: 31·2519 + 63·2433 + 31·960 = 261128  →  >>10 = 255  ✓
 */

#include "rgb565_to_gray.h"

#define WR  2519u
#define WG  2433u
#define WB   960u
#define SHIFT 10

/* ── DSP helpers (Cortex-M33 SMLAD + REV16) ───────────────────── */

#if defined(__ARM_FEATURE_DSP)

/*
 * smlad  –  Signed Dual Multiply Accumulate.
 *   result = (lo16(a) × lo16(b)) + (hi16(a) × hi16(b)) + acc
 *
 * All our operands are small positive values that fit in signed-16
 * (max coefficient 2519 < 32767, max channel 63 < 32767).
 */
static inline uint32_t smlad(uint32_t a, uint32_t b, uint32_t acc)
{
    uint32_t r;
    __asm__("smlad %0, %1, %2, %3"
            : "=r"(r) : "r"(a), "r"(b), "r"(acc));
    return r;
}

/*
 * rev16  –  Reverse bytes within each halfword.
 *   {A,B,C,D} → {B,A,D,C}
 *
 * Byte-swaps two big-endian RGB565 pixels to little-endian in one cycle.
 */
static inline uint32_t rev16(uint32_t x)
{
    uint32_t r;
    __asm__("rev16 %0, %1" : "=r"(r) : "r"(x));
    return r;
}

/* Convert a single native-endian RGB565 value to grayscale. */
static inline uint8_t pixel_gray(uint16_t pix)
{
    uint32_t r5 = (pix >> 11) & 0x1Fu;
    uint32_t g6 = (pix >> 5)  & 0x3Fu;
    uint32_t b5 =  pix        & 0x1Fu;

    /* Pack {r5, g6} and {WR, WG} as dual-16 for SMLAD.
     * Accumulator seeded with b5·WB. */
    uint32_t rg = (r5 & 0xFFFFu) | (g6 << 16);
    uint32_t wt = (WR & 0xFFFFu) | (WG << 16);   /* constant — hoisted */
    return (uint8_t)(smlad(rg, wt, b5 * WB) >> SHIFT);
}

#else  /* scalar fallback for the inline helper */

static inline uint8_t pixel_gray(uint16_t pix)
{
    uint32_t r5 = (pix >> 11) & 0x1Fu;
    uint32_t g6 = (pix >> 5)  & 0x3Fu;
    uint32_t b5 =  pix        & 0x1Fu;
    return (uint8_t)((r5 * WR + g6 * WG + b5 * WB) >> SHIFT);
}

#endif /* __ARM_FEATURE_DSP */

/* ── Scalar reference (always compiled) ────────────────────────── */

void rgb565_to_gray_scalar(const uint8_t *src, uint8_t *dst,
                           int count, int msb_first)
{
    for (int i = 0; i < count; i++) {
        int idx = i * 2;
        uint16_t pix;
        if (msb_first)
            pix = ((uint16_t)src[idx] << 8) | src[idx + 1];
        else
            pix = (uint16_t)src[idx] | ((uint16_t)src[idx + 1] << 8);

        uint32_t r5 = (pix >> 11) & 0x1Fu;
        uint32_t g6 = (pix >> 5)  & 0x3Fu;
        uint32_t b5 =  pix        & 0x1Fu;
        dst[i] = (uint8_t)((r5 * WR + g6 * WG + b5 * WB) >> SHIFT);
    }
}

/* ── Optimised path ────────────────────────────────────────────── */

void rgb565_to_gray(const uint8_t *src, uint8_t *dst,
                    int count, int msb_first)
{
#if defined(__ARM_FEATURE_DSP)
    const uint32_t *s32 = (const uint32_t *)src;
    int i = 0;

    if (msb_first) {
        /* Two pixels per iteration, REV16 byte-swaps both at once.
         *
         * Memory (MSB-first):  [Hi0 Lo0 Hi1 Lo1]
         * LE 32-bit load:      Lo0|Hi0 in [15:0],  Lo1|Hi1 in [31:16]
         * After REV16:         pix0 in [15:0],  pix1 in [31:16]
         */
        for (; i + 1 < count; i += 2) {
            uint32_t pair = s32[i >> 1];
            pair = rev16(pair);
            dst[i]     = pixel_gray((uint16_t)pair);
            dst[i + 1] = pixel_gray((uint16_t)(pair >> 16));
        }
    } else {
        /* Native little-endian: pix0 in [15:0], pix1 in [31:16] */
        for (; i + 1 < count; i += 2) {
            uint32_t pair = s32[i >> 1];
            dst[i]     = pixel_gray((uint16_t)pair);
            dst[i + 1] = pixel_gray((uint16_t)(pair >> 16));
        }
    }

    /* Handle trailing odd pixel */
    if (i < count) {
        uint16_t pix = ((const uint16_t *)src)[i];
        if (msb_first)
            pix = (uint16_t)((pix >> 8) | (pix << 8));
        dst[i] = pixel_gray(pix);
    }
#else
    rgb565_to_gray_scalar(src, dst, count, msb_first);
#endif
}
