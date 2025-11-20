#include <stdio.h>
#include <malloc.h>

#include "LCD_Test.h"
#include "LCD_2in.h"
#include "DEV_Config.h"
#include "cam.h"

#include "quirc.h"

#define CAM_HEIGHT 320
#define CAM_WIDTH  240

// Macro to measure time for a block of code (uses absolute_time_t)
#define MEASURE_TIME(name, block) \
    do { \
        absolute_time_t start_time = get_absolute_time(); \
        block \
        int64_t elapsed_time = absolute_time_diff_us(start_time, get_absolute_time()); \
        printf("%s took %lld ms\n", name, elapsed_time / 1000); \
    } while (0)

struct quirc *g_qr;

void print_memory_usage() {
    struct mallinfo info = mallinfo();

    printf("Total allocated: %d bytes\n", info.uordblks);
    printf("Total free: %d bytes\n", info.fordblks);
    printf("Total heap size: %d bytes\n", info.arena);
    printf("Largest free block: %d bytes\n", info.ordblks);
}

void camera_to_quirc(struct quirc *qr, uint8_t *camera_buffer) {
    // Get pointer to quirc image buffer
    uint8_t *quirc_buffer = quirc_begin(qr, NULL, NULL);

    // Copy camera buffer to quirc buffer, converting from RGB565 to grayscale
    for (int i = 0; i < CAM_HEIGHT * CAM_WIDTH; i++)
    {
        uint16_t pixel = ((uint16_t *)camera_buffer)[i];
        uint8_t r = (pixel >> 11) & 0x1F;
        uint8_t g = (pixel >> 5) & 0x3F;
        uint8_t b = pixel & 0x1F;

        // Convert to 8-bit per channel
        r = (r << 3) | (r >> 2);
        g = (g << 2) | (g >> 4);
        b = (b << 3) | (b >> 2);

        // Convert to grayscale
        quirc_buffer[i] = (uint8_t)((r * 299 + g * 587 + b * 114) / 1000);
    }

    // Notify quirc that the image is ready
    quirc_end(qr);
}

int main(void)
{
    if(DEV_Module_Init()!=0){
        return -1;
    }
    DEV_SET_PWM(0);

    /* LCD Init */
    printf("2inch LCD demo...\r\n");
    LCD_2IN_Init(VERTICAL);
    LCD_2IN_Clear(WHITE);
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
        if (buffer_ready)
        {
            char buf[30];

            buffer_ready = false;  // Reset the flag
            int64_t capture_time = absolute_time_diff_us(loop_time, get_absolute_time());
            loop_time = get_absolute_time();
            printf("Capture Time: %lld ms\r\n", capture_time/1000);
            printf("fps: %.2f\r\n", 1000000.0 / capture_time);

            // Process and display image
            absolute_time_t start_time = get_absolute_time();

            // Draw camera image to LCD buffer
            Paint_DrawImage(cam_ptr, 0, 0, LCD_2IN.WIDTH, LCD_2IN.HEIGHT);

            // Process camera buffer for QR code, TODO: run on 2nd core
            MEASURE_TIME("camera_to_quirc", 
                camera_to_quirc(g_qr, cam_ptr);
            );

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
            float fps = 1000000.0f / capture_time;
            sprintf(buf, "FPS: %02.2f", fps);
            Paint_DrawString_EN(10, 10, buf, &Font16, WHITE, BLACK);
            LCD_2IN_Display((UBYTE *)BlackImage);

            // Display memory usage
            print_memory_usage();
            
            printf("\n\n");
        }
    }

    return 0;
}
