/*
 * RP2350 on-hardware benchmark for quirc QR-code decoding.
 *
 * Uses the real Cortex-M33 DWT CYCCNT register to measure cycles per phase.
 * Output is over USB CDC serial (printf via Pico SDK stdio_usb).
 *
 * Build:   ninja -C build bench_quirc
 * Flash:   picotool load build/bench/bench_quirc.uf2 -fx
 * Capture: cat /dev/cu.usbmodem*   (or screen, minicom, etc.)
 *
 * Results repeat every 5 s so you can connect after flashing.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>

#include "pico/stdlib.h"
#include "hardware/clocks.h"

#include "quirc.h"
#include "quirc_internal.h"

/* Generated at build time from captures/grab_qr.bmp */
#include "grab_qr_bmp.h"

/* Internal phase cycle counts from instrumented quirc_end() */
extern volatile uint32_t quirc_bench_phase_cycles[4];
/* Internal cycle counts from instrumented quirc_extract() */
extern volatile uint32_t quirc_bench_extract_cycles[2];
/* Internal cycle counts from instrumented quirc_decode() */
extern volatile uint32_t quirc_bench_decode_cycles[4];

/* ------------------------------------------------------------------ */
/*  DWT cycle counter                                                 */
/* ------------------------------------------------------------------ */

#define DEMCR       (*(volatile uint32_t *)0xE000EDFC)
#define DWT_CTRL    (*(volatile uint32_t *)0xE0001000)
#define DWT_CYCCNT  (*(volatile uint32_t *)0xE0001004)

static void dwt_enable(void)
{
    DEMCR      |= (1u << 24);   /* TRCENA              */
    DWT_CYCCNT  = 0;
    DWT_CTRL   |= (1u << 0);    /* CYCCNTENA           */
}

static inline void dwt_reset(void)  { DWT_CYCCNT = 0; }
static inline uint32_t dwt_read(void) { return DWT_CYCCNT; }

/* ------------------------------------------------------------------ */
/*  BMP parser  (8-bpp and 24-bpp, bottom-up or top-down)             */
/* ------------------------------------------------------------------ */

static inline uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static inline int32_t  rd32(const uint8_t *p) { return (int32_t)(p[0]|(p[1]<<8)|(p[2]<<16)|(p[3]<<24)); }

static uint8_t *parse_bmp(const uint8_t *file, int file_len,
                           int *out_w, int *out_h)
{
    if (file_len < 54 || file[0] != 'B' || file[1] != 'M') return NULL;
    int data_off = rd32(file + 10);
    int w = rd32(file + 18);
    int h_raw = rd32(file + 22);
    int bpp = rd16(file + 28);
    int h = h_raw < 0 ? -h_raw : h_raw;
    int top_down = (h_raw < 0);

    uint8_t *gray = malloc((size_t)(w * h));
    if (!gray) return NULL;

    if (bpp == 8) {
        int stride = (w + 3) & ~3;
        for (int y = 0; y < h; y++) {
            int sy = top_down ? y : (h - 1 - y);
            memcpy(gray + y * w, file + data_off + sy * stride, (size_t)w);
        }
    } else if (bpp == 24) {
        int stride = ((w * 3) + 3) & ~3;
        for (int y = 0; y < h; y++) {
            int sy = top_down ? y : (h - 1 - y);
            const uint8_t *row = file + data_off + sy * stride;
            for (int x = 0; x < w; x++) {
                uint32_t v = (uint32_t)row[x*3+2]*299u +
                             (uint32_t)row[x*3+1]*587u +
                             (uint32_t)row[x*3  ]*114u;
                gray[y * w + x] = (uint8_t)(v / 1000u);
            }
        }
    } else {
        free(gray);
        return NULL;
    }
    *out_w = w;
    *out_h = h;
    return gray;
}

/* ------------------------------------------------------------------ */
/*  Standalone hot-loop reimplementations for per-phase profiling      */
/* ------------------------------------------------------------------ */

static void bench_otsu_histogram(const uint8_t *img, int n,
                                  unsigned int hist[256])
{
    memset(hist, 0, 256 * sizeof(unsigned int));
    for (int i = 0; i < n; i++)
        hist[img[i]]++;
}

static uint8_t bench_otsu_threshold(const unsigned int hist[256], unsigned int n)
{
    double sum = 0;
    for (int i = 0; i < 256; i++) sum += (double)i * hist[i];

    double sumB = 0;
    unsigned int q1 = 0;
    double max_var = 0;
    uint8_t thr = 0;

    for (int i = 0; i < 256; i++) {
        q1 += hist[i];
        if (q1 == 0) continue;
        unsigned int q2 = n - q1;
        if (q2 == 0) break;
        sumB += (double)i * hist[i];
        double m1 = sumB / q1;
        double m2 = (sum - sumB) / q2;
        double d  = m1 - m2;
        double v  = d * d * q1 * q2;
        if (v >= max_var) { thr = (uint8_t)i; max_var = v; }
    }
    return thr;
}

static void bench_pixels_setup(const uint8_t *img, uint8_t *px,
                                int n, uint8_t thr)
{
    for (int i = 0; i < n; i++)
        px[i] = (img[i] < thr) ? 1 : 0;
}

/* ------------------------------------------------------------------ */
/*  Finder-scan standalone estimate  (row-by-row run-length scan)     */
/*  This mimics the inner loop of quirc's finder_scan().              */
/* ------------------------------------------------------------------ */

/* Volatile sink prevents dead-code elimination of benchmark loops */
static volatile uint32_t bench_sink;

static void bench_finder_scan(const uint8_t *px, int w, int h)
{
    /* Simplified 1:1:3:1:1 ratio check — we just want cycle cost */
    uint32_t checksum = 0;
    for (int y = 0; y < h; y++) {
        const uint8_t *row = px + y * w;
        int run[5] = {0};
        int ri = 0;
        uint8_t prev = row[0];
        run[0] = 1;
        for (int x = 1; x < w; x++) {
            if (row[x] == prev) {
                run[ri]++;
            } else {
                if (ri == 4) {
                    /* shift runs left */
                    run[0] = run[1]; run[1] = run[2];
                    run[2] = run[3]; run[3] = run[4];
                    run[4] = 1;
                } else {
                    ri++;
                    run[ri] = 1;
                }
                prev = row[x];
            }
        }
        checksum += (uint32_t)run[0] + run[2] + ri;
    }
    bench_sink = checksum;  /* prevent entire function from being eliminated */
}

/* ------------------------------------------------------------------ */
/*  Reporting helpers                                                  */
/* ------------------------------------------------------------------ */

static void report_pct(const char *label, uint32_t cycles, uint32_t total,
                        uint32_t clk_mhz)
{
    uint32_t us = cycles / clk_mhz;
    uint32_t pct = total ? (uint32_t)((uint64_t)cycles * 100 / total) : 0;
    printf("  %-28s %10" PRIu32 " cyc  %7" PRIu32 " us  %3" PRIu32 "%%\n",
           label, cycles, us, pct);
}

/* ------------------------------------------------------------------ */
/*  Main benchmark                                                    */
/* ------------------------------------------------------------------ */

#define ITERATIONS 10

typedef struct {
    uint32_t memcpy_img;
    int num_capstones;
    /* Standalone measurements (same algorithm, separate data) */
    uint32_t sa_otsu_hist;
    uint32_t sa_otsu_thresh;
    uint32_t sa_pixels_setup;
    uint32_t sa_finder_scan;
    /* Real internal measurements from instrumented quirc_end() */
    uint32_t real_otsu;
    uint32_t real_pixels_setup;
    uint32_t real_finder_scan;
    uint32_t real_grouping;
    uint32_t quirc_end_total;
    /* Real internal measurements from instrumented quirc_extract() */
    uint32_t ext_perspective;
    uint32_t ext_read_cells;
    uint32_t extract;
    /* Real internal measurements from instrumented quirc_decode() */
    uint32_t dec_read_format;
    uint32_t dec_read_data;
    uint32_t dec_ecc;
    uint32_t dec_payload;
    uint32_t decode;
} bench_results_t;

static bench_results_t run_benchmark(const uint8_t *gray, int w, int h)
{
    int npixels = w * h;
    unsigned int *hist = malloc(256 * sizeof(unsigned int));
    uint8_t *px_buf    = malloc((size_t)npixels);
    bench_results_t avg = {0};
    uint32_t el;

    for (int iter = 0; iter < ITERATIONS; iter++) {
        struct quirc *qr = quirc_new();
        if (!qr || quirc_resize(qr, w, h) < 0) {
            printf("FAIL: quirc alloc\n");
            break;
        }

        /* Phase 1 — memcpy into quirc buffer */
        uint8_t *qbuf = quirc_begin(qr, NULL, NULL);
        dwt_reset();
        memcpy(qbuf, gray, (size_t)npixels);
        el = dwt_read(); avg.memcpy_img += el;

        /* Phase 2 — otsu histogram (standalone) */
        dwt_reset();
        bench_otsu_histogram(gray, npixels, hist);
        el = dwt_read(); avg.sa_otsu_hist += el;

        /* Phase 3 — otsu threshold (standalone) */
        dwt_reset();
        uint8_t thr = bench_otsu_threshold(hist, (unsigned int)npixels);
        el = dwt_read(); avg.sa_otsu_thresh += el;

        /* Phase 4 — pixel threshold (standalone) */
        dwt_reset();
        bench_pixels_setup(gray, px_buf, npixels, thr);
        el = dwt_read(); avg.sa_pixels_setup += el;

        /* Phase 4b — finder scan (standalone, simplified) */
        dwt_reset();
        bench_finder_scan(px_buf, w, h);
        el = dwt_read(); avg.sa_finder_scan += el;

        /* Phase 5 — quirc_end (the real thing, instrumented) */
        dwt_reset();
        quirc_end(qr);
        el = dwt_read(); avg.quirc_end_total += el;

        /* Collect internal phase data from instrumented quirc_end */
        avg.real_otsu         += quirc_bench_phase_cycles[0];
        avg.real_pixels_setup += quirc_bench_phase_cycles[1];
        avg.real_finder_scan  += quirc_bench_phase_cycles[2];
        avg.real_grouping     += quirc_bench_phase_cycles[3];
        avg.num_capstones     += qr->num_capstones;

        /* Phases 6 & 7 — extract + decode */
        int count = quirc_count(qr);
        if (count > 0) {
            struct quirc_code code;
            struct quirc_data data;

            dwt_reset();
            quirc_extract(qr, 0, &code);
            el = dwt_read(); avg.extract += el;

            /* Collect internal extract phase data */
            avg.ext_perspective += quirc_bench_extract_cycles[0];
            avg.ext_read_cells  += quirc_bench_extract_cycles[1];

            dwt_reset();
            quirc_decode_error_t err = quirc_decode(&code, &data);
            if (err == QUIRC_ERROR_DATA_ECC) {
                quirc_flip(&code);
                err = quirc_decode(&code, &data);
            }
            el = dwt_read(); avg.decode += el;

            /* Collect internal decode phase data */
            avg.dec_read_format += quirc_bench_decode_cycles[0];
            avg.dec_read_data   += quirc_bench_decode_cycles[1];
            avg.dec_ecc         += quirc_bench_decode_cycles[2];
            avg.dec_payload     += quirc_bench_decode_cycles[3];

            if (iter == 0) {
                if (err == QUIRC_SUCCESS)
                    printf("  QR payload: %.*s\n", data.payload_len, data.payload);
                else
                    printf("  QR decode error: %d\n", err);
            }
        } else if (iter == 0) {
            printf("  No QR codes found!\n");
        }

        quirc_destroy(qr);
    }

    free(hist);
    free(px_buf);

    /* Average */
    avg.memcpy_img      /= ITERATIONS;
    avg.sa_otsu_hist    /= ITERATIONS;
    avg.sa_otsu_thresh  /= ITERATIONS;
    avg.sa_pixels_setup /= ITERATIONS;
    avg.sa_finder_scan  /= ITERATIONS;
    avg.real_otsu         /= ITERATIONS;
    avg.real_pixels_setup /= ITERATIONS;
    avg.real_finder_scan  /= ITERATIONS;
    avg.real_grouping     /= ITERATIONS;
    avg.quirc_end_total /= ITERATIONS;
    avg.ext_perspective /= ITERATIONS;
    avg.ext_read_cells  /= ITERATIONS;
    avg.extract         /= ITERATIONS;
    avg.dec_read_format /= ITERATIONS;
    avg.dec_read_data   /= ITERATIONS;
    avg.dec_ecc         /= ITERATIONS;
    avg.dec_payload     /= ITERATIONS;
    avg.decode          /= ITERATIONS;
    avg.num_capstones   /= ITERATIONS;

    return avg;
}

static void print_results(const bench_results_t *r, uint32_t clk_mhz)
{
    uint32_t total = r->memcpy_img + r->quirc_end_total + r->extract + r->decode;

    printf("=== quirc RP2350 benchmark (avg of %d iterations) ===\n", ITERATIONS);
    printf("Clock: %" PRIu32 " MHz, capstones found: %d (3 expected for 1 QR)\n\n",
           clk_mhz, r->num_capstones);

    printf("Phase                         Cycles        Time   Share\n");
    printf("------------------------------------------------------------\n");
    report_pct("memcpy (image load)",      r->memcpy_img,      total, clk_mhz);

    printf("\n  quirc_end() REAL internal breakdown:\n");
    report_pct("  otsu (hist+thresh)",     r->real_otsu,          total, clk_mhz);
    report_pct("  pixels_setup (B/W)",     r->real_pixels_setup,  total, clk_mhz);
    report_pct("  finder_scan+floodfill",  r->real_finder_scan,   total, clk_mhz);
    report_pct("  test_grouping (persp)",  r->real_grouping,      total, clk_mhz);
    printf("\n");
    report_pct("quirc_end() TOTAL",        r->quirc_end_total, total, clk_mhz);

    printf("\n  quirc_extract() breakdown:\n");
    report_pct("  perspective_map",        r->ext_perspective,  total, clk_mhz);
    report_pct("  read_cell grid loop",    r->ext_read_cells,   total, clk_mhz);
    report_pct("quirc_extract() TOTAL",    r->extract,          total, clk_mhz);

    printf("\n  quirc_decode() breakdown:\n");
    report_pct("  read_format",            r->dec_read_format,  total, clk_mhz);
    report_pct("  read_data (bit walk)",   r->dec_read_data,    total, clk_mhz);
    report_pct("  codestream_ecc (RS)",    r->dec_ecc,          total, clk_mhz);
    report_pct("  decode_payload",         r->dec_payload,      total, clk_mhz);
    report_pct("quirc_decode() TOTAL",     r->decode,           total, clk_mhz);
    printf("------------------------------------------------------------\n");
    report_pct("TOTAL",                    total,              total, clk_mhz);

    printf("\n  Standalone loop measurements (for SIMD comparison):\n");
    report_pct("  otsu histogram",         r->sa_otsu_hist,    total, clk_mhz);
    report_pct("  otsu threshold calc",    r->sa_otsu_thresh,  total, clk_mhz);
    report_pct("  pixels_setup (B/W)",     r->sa_pixels_setup, total, clk_mhz);
    report_pct("  finder scan (row RLE)",  r->sa_finder_scan,  total, clk_mhz);
    printf("\n");

    /* SIMD opportunity summary */
    uint32_t simd_real = r->real_otsu + r->real_pixels_setup;
    uint32_t pct_simd = total ? (uint32_t)((uint64_t)simd_real * 100 / total) : 0;
    printf("--- SIMD / optimization opportunity ---\n");
    printf("  Byte loops (otsu+pixels_setup): %10" PRIu32 " cyc = %3" PRIu32 "%%\n",
           simd_real, pct_simd);
    printf("  finder_scan + flood fill:       %10" PRIu32 " cyc = %3" PRIu32 "%%\n",
           r->real_finder_scan,
           total ? (uint32_t)((uint64_t)r->real_finder_scan * 100 / total) : 0);
    printf("  test_grouping (perspective):    %10" PRIu32 " cyc = %3" PRIu32 "%%\n",
           r->real_grouping,
           total ? (uint32_t)((uint64_t)r->real_grouping * 100 / total) : 0);
    printf("  extract + decode:               %10" PRIu32 " cyc = %3" PRIu32 "%%\n",
           r->extract + r->decode,
           total ? (uint32_t)((uint64_t)(r->extract + r->decode) * 100 / total) : 0);
    printf("    extract: perspective_map %" PRIu32 " + read_cell %" PRIu32 "\n",
           r->ext_perspective, r->ext_read_cells);
    printf("    decode:  read_data %" PRIu32 " + RS_ecc %" PRIu32 " + payload %" PRIu32 "\n",
           r->dec_read_data, r->dec_ecc, r->dec_payload);
    printf("\nPASS\n");
}

int main(void)
{
    stdio_init_all();

    /* Give the host time to open the serial port */
    sleep_ms(3000);

    printf("\n\n--- RP2350 quirc benchmark starting ---\n");

    /* Enable DWT cycle counter */
    dwt_enable();

    /* Verify DWT works */
    dwt_reset();
    for (volatile int i = 0; i < 1000; i++) {}
    uint32_t test_cyc = dwt_read();
    printf("DWT sanity check: %lu cycles for 1000-iter loop\n",
           (unsigned long)test_cyc);
    if (test_cyc == 0) {
        printf("ERROR: DWT_CYCCNT not incrementing! Aborting.\n");
        while (1) sleep_ms(1000);
    }

    uint32_t clk_hz = clock_get_hz(clk_sys);
    uint32_t clk_mhz = clk_hz / 1000000;
    printf("System clock: %" PRIu32 " Hz (%" PRIu32 " MHz)\n", clk_hz, clk_mhz);

    /* Parse the embedded BMP */
    int w = 0, h = 0;
    uint8_t *gray = parse_bmp(grab_qr_bmp, (int)grab_qr_bmp_len, &w, &h);
    if (!gray) {
        printf("FAIL: BMP parse\n");
        while (1) sleep_ms(1000);
    }
    printf("Image: %d x %d = %d pixels\n\n", w, h, w * h);

    /* Run benchmark */
    bench_results_t results = run_benchmark(gray, w, h);

    /* Print results in a loop so the user can connect at any time */
    while (1) {
        print_results(&results, clk_mhz);
        printf("\n(repeats in 5 s — Ctrl-C to stop)\n\n");
        sleep_ms(5000);
    }

    free(gray);
    return 0;
}
