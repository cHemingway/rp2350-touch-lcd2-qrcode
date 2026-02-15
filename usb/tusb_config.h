/*
 * TinyUSB configuration for composite CDC + UVC mode (OUTPUT_IMAGE=1).
 *
 * When OUTPUT_IMAGE is disabled the Pico SDK's own pico_stdio_usb provides
 * a CDC-based tusb_config.h instead; this file is only on the include path
 * during OUTPUT_IMAGE builds.
 *
 * The composite device exposes:
 *   - CDC ACM   (USB serial for printf / picotool reset)
 *   - Vendor    (picotool BOOTSEL reset interface, handled by SDK)
 *   - UVC       (camera streaming)
 */

#ifndef _TUSB_CONFIG_H_
#define _TUSB_CONFIG_H_

#ifdef __cplusplus
extern "C" {
#endif

/*----------------------------------------------------------------
 * Board / RHPort
 *----------------------------------------------------------------*/
#ifndef BOARD_TUD_RHPORT
#define BOARD_TUD_RHPORT      0
#endif

#ifndef BOARD_TUD_MAX_SPEED
#define BOARD_TUD_MAX_SPEED   OPT_MODE_DEFAULT_SPEED
#endif

/*----------------------------------------------------------------
 * Common
 *----------------------------------------------------------------*/
#ifndef CFG_TUSB_MCU
#error CFG_TUSB_MCU must be defined
#endif

#ifndef CFG_TUSB_OS
#define CFG_TUSB_OS           OPT_OS_NONE
#endif

#ifndef CFG_TUSB_DEBUG
#define CFG_TUSB_DEBUG        0
#endif

#define CFG_TUD_ENABLED       1
#define CFG_TUD_MAX_SPEED     BOARD_TUD_MAX_SPEED

#ifndef CFG_TUSB_MEM_SECTION
#define CFG_TUSB_MEM_SECTION
#endif

#ifndef CFG_TUSB_MEM_ALIGN
#define CFG_TUSB_MEM_ALIGN    __attribute__((aligned(4)))
#endif

/*----------------------------------------------------------------
 * Device
 *----------------------------------------------------------------*/
#ifndef CFG_TUD_ENDPOINT0_SIZE
#define CFG_TUD_ENDPOINT0_SIZE  64
#endif

/*----------------------------------------------------------------
 * CDC Class  (USB serial for printf + picotool baud-rate reset)
 *----------------------------------------------------------------*/
#define CFG_TUD_CDC                1
#define CFG_TUD_CDC_RX_BUFSIZE     256
#define CFG_TUD_CDC_TX_BUFSIZE     256

/*----------------------------------------------------------------
 * Video Class (UVC)
 *----------------------------------------------------------------*/
#define CFG_TUD_VIDEO              1   /* one video control interface  */
#define CFG_TUD_VIDEO_STREAMING    1   /* one video streaming interface */

/* Internal EP staging buffer.  Larger = fewer USB transactions per frame. */
#define CFG_TUD_VIDEO_STREAMING_EP_BUFSIZE  256

/* Use bulk transfer (simpler, same throughput as ISO on Full-Speed). */
#define CFG_TUD_VIDEO_STREAMING_BULK  1

#ifdef __cplusplus
}
#endif

#endif /* _TUSB_CONFIG_H_ */
