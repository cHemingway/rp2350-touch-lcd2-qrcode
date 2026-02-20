/*
 * QEMU Cortex-M33 test for the quirc QR-code library.
 *
 * ARM build:  BMP image is compiled-in (grab_qr_bmp.h); output goes
 *             through MPS2-AN505 UART0 (no semihosting required).
 * Native build: reads the BMP from disk via standard C I/O.
 *
 * Build & run:
 *   cmake -B tests/qemu_m33/build/arm -S tests/qemu_m33 -DCMAKE_TOOLCHAIN_FILE=tests/qemu_m33/toolchain-arm-m33.cmake
 *   cmake --build tests/qemu_m33/build/arm    # QEMU ELF
 *   cmake -B tests/qemu_m33/build/native -S tests/qemu_m33
 *   cmake --build tests/qemu_m33/build/native # host binary
 *
 * This runs on the MPS2-AN505 QEMU machine (Cortex-M33 with DSP + FPU).
 */

#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "quirc.h"

/* ------------------------------------------------------------------ */
/*  Platform abstraction                                              */
/* ------------------------------------------------------------------ */

#ifdef NATIVE_BUILD
/* ---- Native (host) build: standard C I/O ---- */
#include <stdio.h>

static uint8_t *load_bmp(int *out_len)
{
    FILE *f = fopen("grab_qr.bmp", "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long len = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *buf = (uint8_t *)malloc((size_t)len);
    if (!buf) { fclose(f); return NULL; }
    fread(buf, 1, (size_t)len, f);
    fclose(f);
    *out_len = (int)len;
    return buf;
}

static void test_exit(int code) { exit(code); }

#define out_puts(s)     fputs(s, stdout)
#define out_putint(n)   printf("%d", (n))
#define out_nl()        putchar('\n')

#else
/* ---- Bare-metal build: UART output, embedded BMP ---- */
#include "uart.h"
#include "grab_qr_bmp.h"

static uint8_t *load_bmp(int *out_len)
{
    /* Image is in flash (.rodata) — copy to heap so free() works
     * uniformly with the native path. */
    uint8_t *buf = (uint8_t *)malloc(grab_qr_bmp_len);
    if (!buf) return NULL;
    memcpy(buf, grab_qr_bmp, grab_qr_bmp_len);
    *out_len = (int)grab_qr_bmp_len;
    return buf;
}

static void test_exit(int code)
{
    (void)code;
    /* QEMU 10.2 semihosting SYS_EXIT is unreliable on MPS2-AN505.
     * Loop with WFI; gtimeout kills the QEMU process. */
    for (;;) __asm__ volatile ("wfi");
}

#define out_puts(s)     uart_puts(s)
#define out_putint(n)   uart_putint(n)
#define out_nl()        uart_nl()

/* ---- Minimal newlib stubs (heap only — no stdio) ---- */
#include <sys/stat.h>
#include <errno.h>

extern char _end;   /* from linker script */

void *_sbrk(int incr)
{
    static char *heap = 0;
    char *prev;
    if (heap == 0)
        heap = &_end;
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
/*  BMP helpers                                                       */
/* ------------------------------------------------------------------ */

static inline uint16_t read_u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static inline int32_t  read_i32(const uint8_t *p) { return (int32_t)(p[0] | (p[1]<<8) | (p[2]<<16) | (p[3]<<24)); }

/*
 * parse_bmp -- extract a grayscale image from a BMP file buffer.
 *
 * Supports 8-bit (palette) and 24-bit (BGR) BMPs.
 * Returns a freshly malloc'd grayscale buffer (caller frees).
 */
static uint8_t *parse_bmp(const uint8_t *file, int file_len,
                           int *out_w, int *out_h)
{
    if (file_len < 54 || file[0] != 'B' || file[1] != 'M') {
        out_puts("ERROR: not a BMP file\n");
        return NULL;
    }

    int data_off = read_i32(file + 10);
    int w        = read_i32(file + 18);
    int h_raw    = read_i32(file + 22);
    int bpp      = read_u16(file + 28);

    int h        = h_raw < 0 ? -h_raw : h_raw;
    int top_down = h_raw < 0;

    out_puts("BMP: ");
    out_putint(w); out_puts("x"); out_putint(h);
    out_puts(", "); out_putint(bpp); out_puts(" bpp, offset ");
    out_putint(data_off);
    out_puts(top_down ? ", top-down\n" : ", bottom-up\n");

    uint8_t *gray = (uint8_t *)malloc((size_t)(w * h));
    if (!gray) {
        out_puts("ERROR: malloc failed for grayscale buffer\n");
        return NULL;
    }

    if (bpp == 8) {
        /* 8-bit indexed -- row stride padded to 4 bytes */
        int row_stride = (w + 3) & ~3;
        for (int y = 0; y < h; y++) {
            int src_y = top_down ? y : (h - 1 - y);
            const uint8_t *row = file + data_off + src_y * row_stride;
            memcpy(gray + y * w, row, (size_t)w);
        }
    } else if (bpp == 24) {
        /* 24-bit BGR -- convert to grayscale */
        int row_stride = ((w * 3) + 3) & ~3;
        for (int y = 0; y < h; y++) {
            int src_y = top_down ? y : (h - 1 - y);
            const uint8_t *row = file + data_off + src_y * row_stride;
            for (int x = 0; x < w; x++) {
                uint8_t b = row[x * 3 + 0];
                uint8_t g = row[x * 3 + 1];
                uint8_t r = row[x * 3 + 2];
                uint32_t v = (uint32_t)r * 299u + (uint32_t)g * 587u + (uint32_t)b * 114u;
                gray[y * w + x] = (uint8_t)(v / 1000u);
            }
        }
    } else {
        out_puts("ERROR: unsupported BPP "); out_putint(bpp); out_nl();
        free(gray);
        return NULL;
    }

    *out_w = w;
    *out_h = h;
    return gray;
}

/* ------------------------------------------------------------------ */
/*  Main test                                                         */
/* ------------------------------------------------------------------ */

int main(void)
{
    out_puts("=== QEMU Cortex-M33 quirc decode test ===\n");

    /* 1. Load BMP -------------------------------------------------- */
    int file_len = 0;
    uint8_t *file_buf = load_bmp(&file_len);
    if (!file_buf) {
        out_puts("FAIL: cannot load BMP\n");
        test_exit(1);
        return 1;
    }
    out_puts("Loaded "); out_putint(file_len); out_puts(" bytes\n");

    /* 2. Parse BMP -> grayscale ------------------------------------ */
    int w = 0, h = 0;
    uint8_t *gray = parse_bmp(file_buf, file_len, &w, &h);
    free(file_buf);
    if (!gray) {
        out_puts("FAIL: BMP parse error\n");
        test_exit(1);
        return 1;
    }

    /* 3. Feed to quirc --------------------------------------------- */
    struct quirc *qr = quirc_new();
    if (!qr) {
        out_puts("FAIL: quirc_new returned NULL\n");
        free(gray);
        test_exit(1);
        return 1;
    }

    if (quirc_resize(qr, w, h) < 0) {
        out_puts("FAIL: quirc_resize failed\n");
        quirc_destroy(qr);
        free(gray);
        test_exit(1);
        return 1;
    }

    uint8_t *qbuf = quirc_begin(qr, NULL, NULL);
    memcpy(qbuf, gray, (size_t)(w * h));
    free(gray);
    quirc_end(qr);

    /* 4. Check results --------------------------------------------- */
    int count = quirc_count(qr);
    out_puts("Codes detected: "); out_putint(count); out_nl();

    if (count == 0) {
        out_puts("FAIL: no QR codes detected\n");
        quirc_destroy(qr);
        test_exit(1);
        return 1;
    }

    int any_pass = 0;
    for (int i = 0; i < count; i++) {
        struct quirc_code code;
        struct quirc_data data;

        quirc_extract(qr, i, &code);
        quirc_decode_error_t err = quirc_decode(&code, &data);

        if (err == QUIRC_ERROR_DATA_ECC) {
            /* Retry with mirror flip (matches main.c behaviour) */
            quirc_flip(&code);
            err = quirc_decode(&code, &data);
        }

        if (err == QUIRC_SUCCESS) {
            out_puts("Code "); out_putint(i);
            out_puts(": version="); out_putint(data.version);
            out_puts(", ecc="); out_putint(data.ecc_level);
            out_puts(", len="); out_putint(data.payload_len);
            out_nl();
            out_puts("Payload: ");
            for (int j = 0; j < data.payload_len; j++) {
                char c[2] = { (char)data.payload[j], '\0' };
                out_puts(c);
            }
            out_nl();
            any_pass = 1;
        } else {
            out_puts("Code "); out_putint(i);
            out_puts(": decode error: ");
            out_puts(quirc_strerror(err));
            out_nl();
        }
    }

    quirc_destroy(qr);

    if (any_pass) {
        out_puts("PASS\n");
        test_exit(0);
        return 0;
    } else {
        out_puts("FAIL: all codes failed to decode\n");
        test_exit(1);
        return 1;
    }
}
