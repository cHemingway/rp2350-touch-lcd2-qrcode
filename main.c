#include <stdio.h>
#include <malloc.h>
#include <string.h>
#include <stdbool.h>

#include "GUI_Paint.h"
#include "LCD_2in.h"
#include "DEV_Config.h"
#include "cam.h"

#include "quirc.h"
#include "dwt.h"

#include "tusb.h"
#include "usb_camera.h"

#define CAM_HEIGHT 320
#define CAM_WIDTH  240

#define DEBUG_GPIO_A    28
#define DEBUG_GPIO_B    29


// DWT cycle-accurate benchmark macro (RP2350 runs at 150 MHz)
// Reports cycles and derived microseconds (cycles / 150).
#define DWT_CYCCNT_MHZ 150u
#define DWT_BENCH(name, block) \
    do { \
        dwt_reset(); \
        block \
        uint32_t _cyc = dwt_read(); \
        printf("DWT %-22s %8lu cyc  %6lu us\n", \
               name ":", (unsigned long)_cyc, \
               (unsigned long)(_cyc / DWT_CYCCNT_MHZ)); \
    } while (0)

struct quirc *g_qr;

/* Grayscale snapshot buffer for CDC GRAB command.
 * Filled during camera_to_quirc() before quirc_end() destroys the data. */
static uint8_t *g_gray_snapshot;
static volatile bool grab_pending;

void debug_gpio_setup(void)
{
    gpio_init(DEBUG_GPIO_A);
    gpio_set_dir(DEBUG_GPIO_A, GPIO_OUT);
    gpio_put(DEBUG_GPIO_A, 0);

    gpio_init(DEBUG_GPIO_B);
    gpio_set_dir(DEBUG_GPIO_B, GPIO_OUT);
    gpio_put(DEBUG_GPIO_B, 0);
}

void debug_gpio_set(bool a, bool b)
{
    gpio_put(DEBUG_GPIO_A, a);
    gpio_put(DEBUG_GPIO_B, b);
}

void print_memory_usage() {
    struct mallinfo info = mallinfo();

    printf("Total allocated: %d bytes\n", info.uordblks);
    printf("Total free: %d bytes\n", info.fordblks);
    printf("Total heap size: %d bytes\n", info.arena);
    printf("Largest free block: %d bytes\n", info.ordblks);
}

void camera_to_quirc(struct quirc *qr, uint8_t *camera_buffer, bool msb_first,
                     uint8_t *snapshot) {
    // Get pointer to quirc image buffer
    uint8_t *quirc_buffer = quirc_begin(qr, NULL, NULL);

    // Copy camera buffer to quirc buffer, converting from RGB565 to grayscale
    for (int i = 0, idx = 0; i < CAM_HEIGHT * CAM_WIDTH; i++, idx += 2)
    {
        uint16_t pixel = msb_first
            ? ((uint16_t)camera_buffer[idx] << 8) | camera_buffer[idx + 1]
            : ((uint16_t)camera_buffer[idx]) | ((uint16_t)camera_buffer[idx + 1] << 8);
        uint8_t r = (pixel >> 11) & 0x1F;
        uint8_t g = (pixel >> 5) & 0x3F;
        uint8_t b = pixel & 0x1F;

        // Convert 5 bit and 6 bit color to 8 bit
        r = (r << 3) | (r >> 2);
        g = (g << 2) | (g >> 4);
        b = (b << 3) | (b >> 2);

        // Convert to grayscale using 32-bit accumulator to avoid overflow
        uint32_t gray = (uint32_t)r * 299u + (uint32_t)g * 587u + (uint32_t)b * 114u;
        uint8_t val = (uint8_t)(gray / 1000u);
        quirc_buffer[i] = val;
        if (snapshot) snapshot[i] = val;
    }

    // Notify quirc that the image is ready — thresholds the buffer,
    // which is why we snapshot *before* this call.
    quirc_end(qr);
}

/*----------------------------------------------------------------
 * CDC serial command handler
 *
 * Supported commands (sent by the host, terminated by \n or \r):
 *   GRAB  – capture the next grayscale frame and send it back as
 *           a header line followed by raw 8-bit pixel data.
 *
 * Protocol:
 *   Host  →  "GRAB\n"
 *   Dev   ←  "IMG:<width>:<height>:<size>\n"  (ASCII header)
 *   Dev   ←  <size> raw bytes (row-major 8-bit grayscale)
 *----------------------------------------------------------------*/

static void handle_cdc_commands(void)
{
    if (!tud_cdc_available()) return;

    static char cmd_buf[16];
    static uint8_t cmd_len = 0;

    while (tud_cdc_available()) {
        uint8_t c;
        tud_cdc_read(&c, 1);
        if (c == '\n' || c == '\r') {
            cmd_buf[cmd_len] = '\0';
            if (cmd_len > 0 && strcmp(cmd_buf, "GRAB") == 0) {
                grab_pending = true;
            }
            cmd_len = 0;
        } else if (cmd_len < sizeof(cmd_buf) - 1) {
            cmd_buf[cmd_len++] = (char)c;
        }
    }
}

static void send_gray_snapshot(void)
{
    if (!g_gray_snapshot) return;

    uint32_t size = (uint32_t)CAM_HEIGHT * CAM_WIDTH;

    /* Flush any pending printf output so the header appears cleanly. */
    fflush(stdout);
    tud_cdc_write_flush();
    tud_task();

    /* ASCII header */
    char hdr[48];
    int hdr_len = snprintf(hdr, sizeof(hdr), "IMG:%d:%d:%lu\n",
                           CAM_WIDTH, CAM_HEIGHT, (unsigned long)size);
    tud_cdc_write(hdr, (uint32_t)hdr_len);
    tud_cdc_write_flush();
    tud_task();

    /* Raw pixel data in chunks */
    uint32_t sent = 0;
    while (sent < size) {
        tud_task();
        uint32_t avail = tud_cdc_write_available();
        if (avail == 0) continue;
        uint32_t chunk = size - sent;
        if (chunk > avail) chunk = avail;
        uint32_t written = tud_cdc_write(g_gray_snapshot + sent, chunk);
        tud_cdc_write_flush();
        sent += written;
    }
    tud_cdc_write_flush();
    tud_task();
}

int main(void)
{
    /* tud_init() must be called before DEV_Module_Init() because
     * stdio_init_all() → stdio_usb_init() asserts tud_inited()
     * when LIB_TINYUSB_DEVICE is defined. */
    tud_init(BOARD_TUD_RHPORT);

    if(DEV_Module_Init()!=0){
        return -1;
    }
    DEV_SET_PWM(0);

    /* Debug GPIO setup */
    debug_gpio_setup();

    /* Enable DWT cycle counter for benchmarking */
    dwt_init();

    printf("USB composite device init (CDC + UVC camera)\r\n");

    /* LCD Init */
    printf("2inch LCD demo...\r\n");
    LCD_2IN_Init(VERTICAL);
    LCD_2IN_Clear(BLACK);
    DEV_SET_PWM(100);

    UDOUBLE Imagesize = LCD_2IN_HEIGHT*LCD_2IN_WIDTH*2;
    UWORD *BlackImage;
    if((BlackImage = (UWORD *)malloc(Imagesize)) == NULL) {
        printf("Failed to apply for black memory...\r\n");
        exit(0);
    }

    /* Create a new image cache named IMAGE_RGB and fill it with white */
    Paint_NewImage((UBYTE *)BlackImage,LCD_2IN.WIDTH,LCD_2IN.HEIGHT, 0, WHITE);
    Paint_SetScale(65);
    Paint_Clear(WHITE);
    sleep_ms(10);

    /* QR code scanner init */
    g_qr = quirc_new();
    if (!g_qr) {
        fprintf(stderr, "Failed to allocate memory for QR scanner\n");
        exit(0);
    }

    if (quirc_resize(g_qr, CAM_WIDTH, CAM_HEIGHT) < 0) {
        perror("Failed to allocate video memory");
        exit(0);
    }

    /* Camera init */
    init_cam();          // initialize camera
    config_cam_buffer(); // config buffer
    start_cam();         // start streaming

    /* Grayscale snapshot buffer for CDC GRAB command */
    g_gray_snapshot = (uint8_t *)malloc(CAM_HEIGHT * CAM_WIDTH);
    if (!g_gray_snapshot) {
        printf("Warning: could not allocate GRAB snapshot buffer\n");
    }

    /* Show memory usage */
    print_memory_usage();

    absolute_time_t loop_time = get_absolute_time();
    while(1)
    {
        tud_task();              /* service USB */
        handle_cdc_commands();   /* check for CDC serial commands */

        if (buffer_ready)
        {
            if (!usb_camera_frame_slot_available()) {
                buffer_ready = false;
                continue;
            }

            debug_gpio_set(true, true);
            buffer_ready = false;  // Reset the flag

            int64_t capture_time = absolute_time_diff_us(loop_time, get_absolute_time());
            loop_time = get_absolute_time();


            // Draw camera image to LCD buffer
            DWT_BENCH("Paint_DrawImage",
                Paint_DrawImage(cam_ptr, 0, 0, LCD_2IN.WIDTH, LCD_2IN.HEIGHT);
            );

            // Process camera buffer for QR code, TODO: run on 2nd core
            // When a GRAB is pending, snapshot the grayscale data before
            // quirc_end() thresholds it.
            DWT_BENCH("camera_to_quirc",
                camera_to_quirc(g_qr, Paint.Image, true,
                                grab_pending ? g_gray_snapshot : NULL);
            );

            if (grab_pending) {
                grab_pending = false;
                send_gray_snapshot();
            }

            debug_gpio_set(false, true);

            int num_codes = quirc_count(g_qr);

            printf("Detected QR codes: %d\n", num_codes);
            if (num_codes > 0) {
                struct quirc_code code;
                struct quirc_data data;
                quirc_decode_error_t err;
                // Extract the first QR code
                DWT_BENCH("quirc_extract",
                    quirc_extract(g_qr, 0, &code);
                );
                // Display lines around QR code
                for (int i = 0; i < 4; i++) {
                    Paint_DrawLine(code.corners[i].x, code.corners[i].y,
                                   code.corners[(i + 1) % 4].x, code.corners[(i + 1) % 4].y,
                                   RED,
                                   DOT_PIXEL_2X2,
                                   LINE_STYLE_SOLID);
                }
                // Decode the QR code
                DWT_BENCH("quirc_decode",
                    err = quirc_decode(&code, &data);
                );
                if (err == QUIRC_ERROR_DATA_ECC) { // Handle mirrored QR codes
                    quirc_flip(&code);
                    DWT_BENCH("quirc_decode_flip",
                        err = quirc_decode(&code, &data);
                    );
                }

                if (err == QUIRC_SUCCESS) {
                    char buf[30];
                    printf("QR Code Data: %.*s\n", data.payload_len, data.payload);
                    sprintf(buf, "%19s", data.payload);
                    // Show text mirrored, to undo mirrored display
                    Paint_SetMirroring(MIRROR_HORIZONTAL);
                    Paint_DrawString_EN(10, 30, buf, &Font12, WHITE, BLACK);
                    Paint_SetMirroring(MIRROR_NONE);
                } else {
                    printf("Failed to decode QR code: %d\n", err);
                }
            }


            // Display FPS on LCD
            printf("Capture Time: %lld ms\r\n", capture_time/1000);
            {
                float fps = 1000000.0f / capture_time;
                printf("fps: %.2f\r\n", fps);
                char buf[30];
                sprintf(buf, "FPS: %02.2f", fps);
                // Show text mirrored, to undo mirrored display
                Paint_SetMirroring(MIRROR_HORIZONTAL);
                Paint_DrawString_EN(10, 10, buf, &Font16, WHITE, BLACK);
                Paint_SetMirroring(MIRROR_NONE); 
            }
            DWT_BENCH("LCD_2IN_Display",
                LCD_2IN_Display((UBYTE *)BlackImage);
            );

            usb_camera_try_stream_rgb565(Paint.Image, CAM_WIDTH, CAM_HEIGHT);

            debug_gpio_set(false, false);
            
            printf("\n\n");
        }
    }

    return 0;
}
