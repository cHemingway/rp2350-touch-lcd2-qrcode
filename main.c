#include <stdio.h>
#include <malloc.h>
#include <string.h>
#include <stdbool.h>

#include "GUI_Paint.h"
#include "LCD_2in.h"
#include "DEV_Config.h"
#include "cam.h"

#include "quirc.h"

#include "tusb.h"
#include "device/usbd_pvt.h"   /* usbd_edpt_clear_stall / release */
#include "usb_descriptors.h"

#define CAM_HEIGHT 320
#define CAM_WIDTH  240

#define DEBUG_GPIO_A    28
#define DEBUG_GPIO_B    29

// Macro to measure time for a block of code (uses absolute_time_t)
#define MEASURE_TIME(name, block) \
    do { \
        absolute_time_t start_time = get_absolute_time(); \
        block \
        int64_t elapsed_time = absolute_time_diff_us(start_time, get_absolute_time()); \
        printf("%s took %lld ms\n", name, elapsed_time / 1000); \
    } while (0)

struct quirc *g_qr;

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

void camera_to_quirc(struct quirc *qr, uint8_t *camera_buffer, bool msb_first) {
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
        quirc_buffer[i] = (uint8_t)(gray / 1000u);
    }

    // Notify quirc that the image is ready
    quirc_end(qr);
}

/*----------------------------------------------------------------
 * UVC helpers
 *----------------------------------------------------------------*/
static volatile bool uvc_tx_busy = false;
static unsigned      uvc_interval_ms = 1000 / UVC_FRAME_RATE;
static absolute_time_t uvc_tx_start;  /* when the current transfer began */
#define UVC_TX_TIMEOUT_MS   500   /* force-clear busy flag after this  */
static int  uvc_xfer_fails = 0;
#define UVC_MAX_XFER_FAILS  5     /* stop converting after N consecutive fails */

/* Convert RGB565 (MSB-first) to YUY2 in-place.
 * Both formats are 16 bpp so no size change.
 * YUY2 packs two pixels as [Y0 Cb Y1 Cr].
 * Called AFTER LCD_2IN_Display(), so the buffer is no longer needed
 * as RGB565 until Paint_DrawImage() repopulates it from cam_ptr. */
static void rgb565_to_yuy2_inplace(uint8_t *buf, uint16_t w, uint16_t h)
{
    uint32_t total_pairs = (uint32_t)w * h / 2;
    for (uint32_t p = 0; p < total_pairs; p++) {
        uint32_t off = p * 4;

        uint16_t px0 = ((uint16_t)buf[off + 0] << 8) | buf[off + 1];
        uint16_t px1 = ((uint16_t)buf[off + 2] << 8) | buf[off + 3];

        int r0 = (px0 >> 11) & 0x1F; r0 = (r0 << 3) | (r0 >> 2);
        int g0 = (px0 >>  5) & 0x3F; g0 = (g0 << 2) | (g0 >> 4);
        int b0 =  px0        & 0x1F; b0 = (b0 << 3) | (b0 >> 2);

        int r1 = (px1 >> 11) & 0x1F; r1 = (r1 << 3) | (r1 >> 2);
        int g1 = (px1 >>  5) & 0x3F; g1 = (g1 << 2) | (g1 >> 4);
        int b1 =  px1        & 0x1F; b1 = (b1 << 3) | (b1 >> 2);

        int y0 = (( 66 * r0 + 129 * g0 +  25 * b0 + 128) >> 8) +  16;
        int y1 = (( 66 * r1 + 129 * g1 +  25 * b1 + 128) >> 8) +  16;
        int cb = ((-38 * r0 -  74 * g0 + 112 * b0 + 128) >> 8) + 128;
        int cr = ((112 * r0 -  94 * g0 -  18 * b0 + 128) >> 8) + 128;

        if (y0 < 16) y0 = 16; else if (y0 > 235) y0 = 235;
        if (y1 < 16) y1 = 16; else if (y1 > 235) y1 = 235;
        if (cb < 16) cb = 16; else if (cb > 240) cb = 240;
        if (cr < 16) cr = 16; else if (cr > 240) cr = 240;

        buf[off + 0] = (uint8_t)y0;
        buf[off + 1] = (uint8_t)cb;
        buf[off + 2] = (uint8_t)y1;
        buf[off + 3] = (uint8_t)cr;
    }
}

/* TinyUSB callbacks */
void tud_video_frame_xfer_complete_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx)
{
    (void)ctl_idx; (void)stm_idx;
    uvc_tx_busy = false;
}

int tud_video_commit_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx,
                        video_probe_and_commit_control_t const *parameters)
{
    (void)ctl_idx; (void)stm_idx;
    uvc_interval_ms = parameters->dwFrameInterval / 10000;
    if (uvc_interval_ms == 0) uvc_interval_ms = 1;
    uvc_xfer_fails = 0;  /* new host session — allow retries */
    uvc_tx_busy = false;
    return VIDEO_ERROR_NONE;
}

/* Clear our UVC flags when the USB bus resets or the device is unplugged so
 * the next enumeration starts from a known-good state. */
void tud_umount_cb(void)
{
    uvc_tx_busy    = false;
    uvc_xfer_fails = 0;
}

void tud_suspend_cb(bool remote_wakeup_en)
{
    (void)remote_wakeup_en;
    uvc_tx_busy    = false;
    uvc_xfer_fails = 0;
}

void tud_resume_cb(void) { /* nothing needed */ }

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

    if (quirc_resize(g_qr, CAM_HEIGHT, CAM_WIDTH) < 0) {
        perror("Failed to allocate video memory");
        exit(0);
    }

    /* Camera init */
    init_cam();          // initialize camera
    config_cam_buffer(); // config buffer
    start_cam();         // start streaming

    /* Show memory usage */
    print_memory_usage();

    absolute_time_t loop_time = get_absolute_time();
    while(1)
    {
        tud_task();  /* service USB — must be called frequently */

        if (buffer_ready)
        {
            /* Paint.Image is the UVC transfer source buffer.
             * If TinyUSB is still sending the previous frame over USB
             * (in 64-byte bulk packets), we must NOT overwrite it.
             * For bulk endpoints the xfer_complete callback may never fire
             * if the host stops polling (e.g. ffmpeg exits mid-frame),
             * so we also apply a timeout to avoid a permanent stall. */
            if (uvc_tx_busy) {
                int64_t elapsed = absolute_time_diff_us(uvc_tx_start,
                                                       get_absolute_time());
                if (elapsed > (int64_t)UVC_TX_TIMEOUT_MS * 1000) {
                    uvc_tx_busy = false;  /* transfer stalled — force clear */
                    /* Also reset TinyUSB's internal endpoint busy/claimed
                     * flags so a future usbd_edpt_claim() can succeed when
                     * the host reconnects and sends a new COMMIT. */
                    usbd_edpt_clear_stall(0, EPNUM_VIDEO_IN);
                    usbd_edpt_release(0, EPNUM_VIDEO_IN);
                } else {
                    buffer_ready = false;
                    continue;  /* transfer still in progress — drop frame */
                }
            }

            debug_gpio_set(true, true);
            buffer_ready = false;  // Reset the flag

            int64_t capture_time = absolute_time_diff_us(loop_time, get_absolute_time());
            loop_time = get_absolute_time();

            // Process and display image
            absolute_time_t start_time = get_absolute_time();

            // Draw camera image to LCD buffer
            Paint_DrawImage(cam_ptr, 0, 0, LCD_2IN.WIDTH, LCD_2IN.HEIGHT);

            // Process camera buffer for QR code, TODO: run on 2nd core
            MEASURE_TIME("camera_to_quirc", 
                camera_to_quirc(g_qr, Paint.Image, true);
            );

            debug_gpio_set(false, true);

            int num_codes = quirc_count(g_qr);

            printf("Detected QR codes: %d\n", num_codes);
            if (num_codes > 0) {
                struct quirc_code code;
                struct quirc_data data;
                quirc_decode_error_t err;
                // Extract the first QR code
                MEASURE_TIME("quirc_extract",
                    quirc_extract(g_qr, 0, &code);
                );
                // Display lines around QR code
                for (int i = 0; i < 4; i++) {
                    Paint_DrawLine(code.corners[i].x, code.corners[i].y,
                                   code.corners[(i + 1) % 4].x, code.corners[(i + 1) % 4].y,
                                   RED,
                                   DOT_PIXEL_2X2,
                                   LINE_STYLE_DOTTED);
                }
                // Decode the QR code
                err = quirc_decode(&code, &data);
                if (err == QUIRC_ERROR_DATA_ECC) { // Handle mirrored QR codes
                    quirc_flip(&code);
                    err = quirc_decode(&code, &data);
                }

                if (err == QUIRC_SUCCESS) {
                    char buf[30];
                    printf("QR Code Data: %.*s\n", data.payload_len, data.payload);
                    sprintf(buf, "%19s", data.payload);
                    Paint_DrawString_EN(300, 10, buf, &Font12, WHITE, BLACK);
                } else {
                    printf("Failed to decode QR code: %d\n", err);
                }
            }

            int64_t process_time = absolute_time_diff_us(start_time, get_absolute_time());
            printf("Processing Time: %lld ms\r\n", process_time/1000);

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
                LCD_2IN_Display((UBYTE *)BlackImage);
            }

            /* Stream the displayed frame over UVC.
             * Convert Paint.Image to YUY2 in-place — this is safe because
             * LCD_2IN_Display() has already sent the RGB565 data, and the
             * next Paint_DrawImage() will overwrite it with fresh cam_ptr. */
            if (tud_video_n_streaming(0, 0) && !uvc_tx_busy
                && uvc_xfer_fails < UVC_MAX_XFER_FAILS) {
                rgb565_to_yuy2_inplace(Paint.Image, CAM_WIDTH, CAM_HEIGHT);
                if (tud_video_n_frame_xfer(0, 0, (void *)Paint.Image,
                                           UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 2)) {
                    uvc_tx_busy = true;
                    uvc_tx_start = get_absolute_time();
                    uvc_xfer_fails = 0;
                } else {
                    uvc_xfer_fails++;
                }
            }

            debug_gpio_set(false, false);
            
            printf("\n\n");
        }
    }

    return 0;
}
