/*
 * RGB565 → 8-bit grayscale conversion.
 *
 * Provides a SIMD-accelerated path for Cortex-M33 (ARMv8-M DSP extension)
 * and an equivalent scalar reference that compiles everywhere.
 *
 * Both paths use fixed-point luminance weights that fold the 5/6/5 → 8-bit
 * expansion into the coefficients, replacing the original divide-by-1000
 * with a single right-shift:
 *
 *   gray = (R5*2519 + G6*2433 + B5*960) >> 10
 *
 * Maximum: 31*2519 + 63*2433 + 31*960 = 261128 → 261128 >> 10 = 255  ✓
 */
#ifndef RGB565_TO_GRAY_H
#define RGB565_TO_GRAY_H

#include <stdint.h>

/**
 * Convert an RGB565 buffer to 8-bit grayscale (optimised path).
 *
 * On Cortex-M33 with __ARM_FEATURE_DSP this uses SMLAD + REV16 to
 * process two pixels per iteration.  Otherwise falls back to the
 * scalar implementation.
 *
 * @param src         Input RGB565 pixels (2 bytes per pixel, must be
 *                    4-byte aligned when the SIMD path is active)
 * @param dst         Output grayscale buffer (1 byte per pixel)
 * @param pixel_count Number of pixels to convert
 * @param msb_first   Non-zero if each 16-bit pixel is stored big-endian
 */
void rgb565_to_gray(const uint8_t *src, uint8_t *dst,
                    int pixel_count, int msb_first);

/**
 * Scalar reference implementation (always compiled, for testing).
 * Produces the same output as rgb565_to_gray() — any difference is a bug.
 */
void rgb565_to_gray_scalar(const uint8_t *src, uint8_t *dst,
                           int pixel_count, int msb_first);

#endif /* RGB565_TO_GRAY_H */
