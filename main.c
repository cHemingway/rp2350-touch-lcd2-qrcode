#include <stdio.h>
#include <malloc.h>
#include <string.h>
#include <stdbool.h>

#include "GUI_Paint.h"
#include "LCD_2in.h"
#include "DEV_Config.h"
#include "cam.h"

#include "quirc.h"

#ifndef OUTPUT_IMAGE
#define OUTPUT_IMAGE 0  // Set to 1 to output raw buffer data over serial
#endif
#ifndef OUTPUT_IMAGE_TYPE
#define OUTPUT_IMAGE_TYPE 0  // 1 = output camera buffer, 0 = output quirc buffer
#endif


#if OUTPUT_IMAGE
    // Disable printf/fprintf to output only raw buffer data
    #define printf(...) ((void)0)
    #define fprintf(...) ((void)0)
    #define perror(...) ((void)0)
#endif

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

#if OUTPUT_IMAGE
    // Output magic header followed by raw buffer data to serial
    const char magic[] = "QUIRC_IMG";
    fwrite(magic, 1, 9, stdout);
    uint16_t width = CAM_WIDTH;
    uint16_t height = CAM_HEIGHT;
    fwrite(&width, sizeof(uint16_t), 1, stdout);
    fwrite(&height, sizeof(uint16_t), 1, stdout);
    #if OUTPUT_IMAGE_TYPE == 0
    uint8_t bits_per_pixel = 8;  // Grayscale = 8 bits per pixel
    fwrite(&bits_per_pixel, sizeof(uint8_t), 1, stdout);
    fwrite(quirc_buffer, 1, CAM_HEIGHT * CAM_WIDTH, stdout);
    #else
    uint8_t bits_per_pixel = 16;  // RGB565 = 16 bits per pixel
    fwrite(&bits_per_pixel, sizeof(uint8_t), 1, stdout);
    for (int i = 0, idx = 0; i < CAM_HEIGHT * CAM_WIDTH; i++, idx += 2) {
        uint16_t pixel = msb_first
            ? ((uint16_t)camera_buffer[idx] << 8) | camera_buffer[idx + 1]
            : ((uint16_t)camera_buffer[idx]) | ((uint16_t)camera_buffer[idx + 1] << 8);
        uint8_t out[2] = { (uint8_t)(pixel & 0xFF), (uint8_t)(pixel >> 8) };
        fwrite(out, 1, 2, stdout);
    }
    #endif
    
    fflush(stdout);
#endif

    // Notify quirc that the image is ready
    quirc_end(qr);
}

int main(void)
{
    if(DEV_Module_Init()!=0){
        return -1;
    }
    DEV_SET_PWM(0);

    /* Debug GPIO setup */
    debug_gpio_setup();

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
        if (buffer_ready)
        {
            debug_gpio_set(true, true);
            buffer_ready = false;  // Reset the flag
            // TODO: How can we avoid tearing here?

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

            debug_gpio_set(false, false);
            
            printf("\n\n");
        }
    }

    return 0;
}
