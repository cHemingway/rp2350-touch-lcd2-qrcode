/*
 * QEMU Cortex-M33 test for RGB565 → grayscale conversion.
 *
 * Validates the SIMD-accelerated rgb565_to_gray() against the scalar
 * reference implementation, checks edge cases, and (on ARM) benchmarks
 * both paths with DWT cycle counts.
 *
 * ARM build:  output via MPS2-AN505 UART0 (no semihosting).
 * Native:     standard C I/O.
 */

#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "rgb565_to_gray.h"

/* ------------------------------------------------------------------ */
/*  Platform abstraction  (mirrors test_quirc.c)                      */
/* ------------------------------------------------------------------ */

#ifdef NATIVE_BUILD
#include <stdio.h>
static void test_exit(int code) { exit(code); }
#define out_puts(s)     fputs(s, stdout)
#define out_putint(n)   printf("%d", (n))
#define out_putuint(n)  printf("%u", (unsigned)(n))
#define out_nl()        putchar('\n')

#else /* bare-metal */
#include "uart.h"
#include "dwt.h"

static void test_exit(int code)
{
    (void)code;
    for (;;) __asm__ volatile ("wfi");
}

#define out_puts(s)     uart_puts(s)
#define out_putint(n)   uart_putint(n)
#define out_nl()        uart_nl()

static inline void uart_putuint(unsigned n)
{
    char buf[12];
    int i = 0;
    if (n == 0) { uart_putc('0'); return; }
    while (n > 0) { buf[i++] = '0' + (n % 10); n /= 10; }
    while (i-- > 0) uart_putc(buf[i]);
}
#define out_putuint(n) uart_putuint((unsigned)(n))

/* ---- Minimal newlib stubs ---- */
#include <sys/stat.h>
#include <errno.h>
extern char _end;
void *_sbrk(int incr)
{
    static char *heap = 0;
    char *prev;
    if (heap == 0) heap = &_end;
    prev = heap;
    heap += incr;
    return prev;
}
int  _write(int fd, char *p, int len) { (void)fd; for (int i=0;i<len;i++) uart_putc(p[i]); return len; }
int  _read(int fd, char *p, int len)  { (void)fd; (void)p; (void)len; return 0; }
void _exit(int s)                     { (void)s; for (;;) __asm__("wfi"); }
int  _close(int fd)                   { (void)fd; return -1; }
int  _isatty(int fd)                  { (void)fd; return 1;  }
int  _fstat(int fd, struct stat *st)  { (void)fd; st->st_mode = S_IFCHR; return 0; }
int  _lseek(int fd, int p, int d)     { (void)fd; (void)p; (void)d; return 0; }
int  _kill(int pid, int sig)          { (void)pid; (void)sig; errno = EINVAL; return -1; }
int  _getpid(void)                    { return 1; }
#endif /* NATIVE_BUILD */

/* ------------------------------------------------------------------ */
/*  Helpers                                                           */
/* ------------------------------------------------------------------ */

static inline uint16_t make_rgb565(uint8_t r5, uint8_t g6, uint8_t b5)
{
    return (uint16_t)((r5 << 11) | (g6 << 5) | b5);
}

static void write_pixel_msb(uint8_t *dst, uint16_t pix)
{
    dst[0] = (uint8_t)(pix >> 8);
    dst[1] = (uint8_t)(pix & 0xFF);
}

static void write_pixel_lsb(uint8_t *dst, uint16_t pix)
{
    dst[0] = (uint8_t)(pix & 0xFF);
    dst[1] = (uint8_t)(pix >> 8);
}

static int test_failures = 0;

#define ASSERT_EQ(name, got, expected) do { \
    if ((int)(got) != (int)(expected)) { \
        out_puts("  FAIL "); out_puts(name); \
        out_puts(": got "); out_putint((int)(got)); \
        out_puts(" expected "); out_putint((int)(expected)); \
        out_nl(); \
        test_failures++; \
    } \
} while (0)

#define ASSERT_NEAR(name, got, expected, tol) do { \
    int _diff = (int)(got) - (int)(expected); \
    if (_diff < 0) _diff = -_diff; \
    if (_diff > (tol)) { \
        out_puts("  FAIL "); out_puts(name); \
        out_puts(": got "); out_putint((int)(got)); \
        out_puts(" expected "); out_putint((int)(expected)); \
        out_puts(" tol "); out_putint(tol); \
        out_nl(); \
        test_failures++; \
    } \
} while (0)

/* ------------------------------------------------------------------ */
/*  Tests                                                             */
/* ------------------------------------------------------------------ */

int main(void)
{
#ifndef NATIVE_BUILD
    uart_init();
    dwt_init();
#endif

    out_puts("=== RGB565-to-gray conversion test ===\n");

    /* ── Test 1: known pixel values ─────────────────────────────── */
    out_puts("Test 1: known pixels\n");
    {
        struct { uint8_t r5, g6, b5; uint8_t expected; const char *name; } cases[] = {
            {  0,  0,  0,   0, "black"  },
            { 31, 63, 31, 255, "white"  },
            { 31,  0,  0,  76, "red"    },
            {  0, 63,  0, 149, "green"  },
            {  0,  0, 31,  29, "blue"   },
            { 16, 32, 16, 130, "mid"    },
        };
        int ncases = (int)(sizeof(cases) / sizeof(cases[0]));

        /* allocate 4-byte aligned (for SIMD 32-bit loads) */
        uint8_t *src_msb __attribute__((aligned(4)));
        src_msb = (uint8_t *)malloc((size_t)(ncases * 2));
        uint8_t *dst_opt    = (uint8_t *)malloc((size_t)ncases);
        uint8_t *dst_scalar = (uint8_t *)malloc((size_t)ncases);

        for (int c = 0; c < ncases; c++)
            write_pixel_msb(src_msb + c * 2, make_rgb565(cases[c].r5, cases[c].g6, cases[c].b5));

        rgb565_to_gray(src_msb, dst_opt, ncases, 1);
        rgb565_to_gray_scalar(src_msb, dst_scalar, ncases, 1);

        for (int c = 0; c < ncases; c++) {
            ASSERT_NEAR(cases[c].name, dst_opt[c], cases[c].expected, 1);
            ASSERT_EQ(cases[c].name, dst_opt[c], dst_scalar[c]);
        }

        free(src_msb); free(dst_opt); free(dst_scalar);
    }

    /* ── Test 2: SIMD vs scalar on a larger buffer ──────────────── */
    out_puts("Test 2: SIMD vs scalar (1000 pixels)\n");
    {
        #define N_PIX 1000
        uint8_t *src     = (uint8_t *)malloc(N_PIX * 2);
        uint8_t *dst_opt = (uint8_t *)malloc(N_PIX);
        uint8_t *dst_sc  = (uint8_t *)malloc(N_PIX);

        if (!src || !dst_opt || !dst_sc) {
            out_puts("FAIL: malloc\n");
            test_exit(1);
            return 1;
        }

        /* gradient pattern, MSB-first */
        for (int i = 0; i < N_PIX; i++) {
            uint8_t r5 = (uint8_t)(i % 32);
            uint8_t g6 = (uint8_t)(i % 64);
            uint8_t b5 = (uint8_t)((i * 7) % 32);
            write_pixel_msb(src + i * 2, make_rgb565(r5, g6, b5));
        }

        rgb565_to_gray(src, dst_opt, N_PIX, 1);
        rgb565_to_gray_scalar(src, dst_sc, N_PIX, 1);

        int mismatches = 0;
        for (int i = 0; i < N_PIX; i++) {
            if (dst_opt[i] != dst_sc[i]) mismatches++;
        }

        if (mismatches > 0) {
            out_puts("  FAIL: ");
            out_putint(mismatches);
            out_puts(" mismatches out of ");
            out_putint(N_PIX);
            out_nl();
            test_failures++;
        }

        free(src); free(dst_opt); free(dst_sc);
        #undef N_PIX
    }

    /* ── Test 3: MSB-first vs LSB-first byte order ──────────────── */
    out_puts("Test 3: MSB vs LSB byte order\n");
    {
        /* 4-byte aligned buffer for SIMD (2 pixels = 4 bytes) */
        uint8_t src_msb[4] __attribute__((aligned(4)));
        uint8_t src_lsb[4] __attribute__((aligned(4)));
        uint8_t g_msb[2], g_lsb[2];

        uint16_t pix0 = make_rgb565(15, 30, 10);
        uint16_t pix1 = make_rgb565(20, 40, 5);

        write_pixel_msb(src_msb + 0, pix0);
        write_pixel_msb(src_msb + 2, pix1);
        write_pixel_lsb(src_lsb + 0, pix0);
        write_pixel_lsb(src_lsb + 2, pix1);

        rgb565_to_gray(src_msb, g_msb, 2, 1);
        rgb565_to_gray(src_lsb, g_lsb, 2, 0);

        ASSERT_EQ("p0 msb==lsb", g_msb[0], g_lsb[0]);
        ASSERT_EQ("p1 msb==lsb", g_msb[1], g_lsb[1]);
    }

    /* ── Test 4: odd pixel count (tail handling) ────────────────── */
    out_puts("Test 4: odd pixel count\n");
    {
        /* 8-byte aligned buffer, 3 pixels = 6 bytes, padded to 8 */
        uint8_t src[8] __attribute__((aligned(4)));
        uint8_t dst_opt[4], dst_sc[4];
        memset(src, 0, sizeof(src));

        for (int i = 0; i < 3; i++) {
            uint16_t pix = make_rgb565((uint8_t)(i * 10),
                                       (uint8_t)(i * 20),
                                       (uint8_t)(i * 5));
            write_pixel_msb(src + i * 2, pix);
        }

        rgb565_to_gray(src, dst_opt, 3, 1);
        rgb565_to_gray_scalar(src, dst_sc, 3, 1);

        for (int i = 0; i < 3; i++)
            ASSERT_EQ("odd", dst_opt[i], dst_sc[i]);
    }

    /* ── Test 5: single pixel ───────────────────────────────────── */
    out_puts("Test 5: single pixel\n");
    {
        uint8_t src[4] __attribute__((aligned(4)));
        uint8_t g1, g2;
        memset(src, 0, sizeof(src));
        write_pixel_msb(src, make_rgb565(10, 20, 5));

        rgb565_to_gray(src, &g1, 1, 1);
        rgb565_to_gray_scalar(src, &g2, 1, 1);
        ASSERT_EQ("single", g1, g2);
    }

#ifndef NATIVE_BUILD
    /* ── Benchmark: DWT cycle count for 240×320 frame ───────────── */
    out_puts("Benchmark: 76800 pixels (240x320)\n");
    {
        #define BENCH_N 76800
        uint8_t *src = (uint8_t *)malloc(BENCH_N * 2);
        uint8_t *dst = (uint8_t *)malloc(BENCH_N);

        if (!src || !dst) {
            out_puts("FAIL: malloc for benchmark\n");
            test_exit(1);
            return 1;
        }

        /* Fill with pseudo-random pattern */
        for (int i = 0; i < BENCH_N * 2; i++)
            src[i] = (uint8_t)(i * 17 + 53);

        /* Warm up caches */
        rgb565_to_gray(src, dst, BENCH_N, 1);

        dwt_reset();
        rgb565_to_gray(src, dst, BENCH_N, 1);
        uint32_t cyc_opt = dwt_read();

        dwt_reset();
        rgb565_to_gray_scalar(src, dst, BENCH_N, 1);
        uint32_t cyc_scalar = dwt_read();

        out_puts("  SIMD:   "); out_putuint(cyc_opt);   out_puts(" cycles\n");
        out_puts("  Scalar: "); out_putuint(cyc_scalar); out_puts(" cycles\n");

        if (cyc_opt > 0 && cyc_scalar > 0) {
            unsigned speedup_x10 = (unsigned)(cyc_scalar * 10u / cyc_opt);
            out_puts("  Speedup: ");
            out_putuint(speedup_x10 / 10);
            out_puts(".");
            out_putuint(speedup_x10 % 10);
            out_puts("x\n");
        } else {
            out_puts("  Speedup: (DWT not available in emulator)\n");
        }

        free(src); free(dst);
        #undef BENCH_N
    }
#endif

    /* ── Summary ────────────────────────────────────────────────── */
    out_nl();
    if (test_failures == 0) {
        out_puts("PASS\n");
        test_exit(0);
    } else {
        out_puts("FAIL: ");
        out_putint(test_failures);
        out_puts(" assertion(s) failed\n");
        test_exit(1);
    }

    return test_failures ? 1 : 0;
}
