/*
 * Composite USB descriptors for RP2350-Touch-LCD-2 (OUTPUT_IMAGE=1).
 *
 * Exposes three functions on a single configuration:
 *   ITF 0-1  CDC ACM    – USB serial (printf, picotool baud-rate reset)
 *   ITF 2    Vendor     – picotool BOOTSEL reset (handled by SDK reset_interface)
 *   ITF 3-4  UVC        – YUY2 240×320 bulk camera stream
 *
 * The Vendor Reset interface MUST be ITF 2 to match the SDK's hardcoded
 * USBD_ITF_RPI_RESET used in the MS OS 2.0 descriptor set.
 */

#include "tusb.h"
#include "usb_descriptors.h"
#include "pico/usb_reset_interface.h"   /* RESET_INTERFACE_SUBCLASS/PROTOCOL */
#include <string.h>

/*----------------------------------------------------------------
 * IDs
 *----------------------------------------------------------------*/
#define USB_VID   0x2E8A   /* Raspberry Pi */
#define USB_PID   0x0009   /* Raspberry Pi Pico SDK CDC (RP2350) — must match
                              picotool's known PID list for force-reset to work */
#define USB_BCD   0x0210   /* USB 2.1 for BOS descriptor support */

/* String descriptor indices */
enum {
    STRID_LANGID = 0,
    STRID_MANUFACTURER,
    STRID_PRODUCT,
    STRID_SERIAL,
    STRID_CDC,
    STRID_UVC_CONTROL,
    STRID_UVC_STREAMING,
};

static char const *string_desc_arr[] = {
    (const char[]){0x09, 0x04},   /* 0: English */
    "Waveshare",                  /* 1: Manufacturer */
    "RP2350 Touch LCD Camera",    /* 2: Product */
    NULL,                         /* 3: Serial (auto) */
    "CDC Serial",                 /* 4 */
    "UVC Control",                /* 5 */
    "UVC Streaming",              /* 6 */
};

/*----------------------------------------------------------------
 * Device descriptor
 *----------------------------------------------------------------*/
static tusb_desc_device_t const desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = USB_BCD,
    /* IAD composite-style device class codes */
    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor           = USB_VID,
    .idProduct          = USB_PID,
    .bcdDevice          = 0x0100,
    .iManufacturer      = STRID_MANUFACTURER,
    .iProduct           = STRID_PRODUCT,
    .iSerialNumber      = STRID_SERIAL,
    .bNumConfigurations = 1,
};

uint8_t const *tud_descriptor_device_cb(void) {
    return (uint8_t const *)&desc_device;
}

/*----------------------------------------------------------------
 * Configuration descriptor  (byte-array using TinyUSB macros)
 *----------------------------------------------------------------*/

/* Interface numbers – order matters for SDK reset interface compatibility */
enum {
    ITF_NUM_CDC_CTRL   = 0,
    ITF_NUM_CDC_DATA   = 1,
    ITF_NUM_VENDOR_RST = 2,   /* must match SDK's USBD_ITF_RPI_RESET */
    ITF_NUM_VIDEO_CTRL = 3,
    ITF_NUM_VIDEO_STRM = 4,
    ITF_NUM_TOTAL      = 5,
};

/* Endpoint addresses */
#define EPNUM_CDC_NOTIF   0x81
#define EPNUM_CDC_OUT     0x02
#define EPNUM_CDC_IN      0x82
/* EPNUM_VIDEO_IN is defined in usb_descriptors.h */

/* CDC notification EP packet size */
#define CDC_NOTIF_SIZE    8

/* UVC entity IDs */
#define UVC_ENTITY_CAP_INPUT_TERMINAL   0x01
#define UVC_ENTITY_CAP_OUTPUT_TERMINAL  0x02
#define UVC_CLOCK_FREQUENCY             27000000

/* UVC class-specific descriptor sub-lengths (excluding standard ITF/EP)
 * passed to the TinyUSB macros that auto-add their own header sizes.   */
#define UVC_VC_SUB_LEN   (TUD_VIDEO_DESC_CAMERA_TERM_LEN + \
                          TUD_VIDEO_DESC_OUTPUT_TERM_LEN)

/* Combined length of format+frame+color descriptors for one format */
#define UVC_VS_FMT_TOTAL_LEN   (TUD_VIDEO_DESC_CS_VS_FMT_UNCOMPR_LEN + \
                                TUD_VIDEO_DESC_CS_VS_FRM_UNCOMPR_CONT_LEN + \
                                TUD_VIDEO_DESC_CS_VS_COLOR_MATCHING_LEN)

/* VS Input Header: base (13) + 2 bmaControls bytes (one per format) */
#define UVC_VS_INPUT_HDR_LEN   (TUD_VIDEO_DESC_CS_VS_IN_LEN + 2)

/* Total VS class-specific descriptors (header + 2 formats) */
#define UVC_VS_CLASS_TOTAL_LEN (UVC_VS_INPUT_HDR_LEN + UVC_VS_FMT_TOTAL_LEN * 2)

/* Total config descriptor length */
#define CONFIG_TOTAL_LEN  (TUD_CONFIG_DESC_LEN + \
                           TUD_CDC_DESC_LEN + \
                           9 /* vendor reset interface */ + \
                           TUD_VIDEO_DESC_IAD_LEN + \
                           TUD_VIDEO_DESC_STD_VC_LEN + \
                           TUD_VIDEO_DESC_CS_VC_LEN + 1 /* 1 streaming itf */ + \
                           TUD_VIDEO_DESC_CAMERA_TERM_LEN + \
                           TUD_VIDEO_DESC_OUTPUT_TERM_LEN + \
                           TUD_VIDEO_DESC_STD_VS_LEN + \
                           UVC_VS_CLASS_TOTAL_LEN + \
                           7 /* bulk EP */)

static uint8_t const desc_fs_configuration[] = {

    /* ---- Configuration descriptor ---- */
    TUD_CONFIG_DESCRIPTOR(1, ITF_NUM_TOTAL, 0, CONFIG_TOTAL_LEN,
                          0x00, 100),

    /* ============================================================
     * CDC ACM  (ITF 0 + 1, EP 0x81 notif, EP 0x02/0x82 data)
     * ============================================================ */
    TUD_CDC_DESCRIPTOR(ITF_NUM_CDC_CTRL, STRID_CDC,
                       EPNUM_CDC_NOTIF, CDC_NOTIF_SIZE,
                       EPNUM_CDC_OUT, EPNUM_CDC_IN, 64),

    /* ============================================================
     * Vendor Reset interface  (ITF 2, 0 endpoints)
     * Claimed by SDK's reset_interface.c via usbd_app_driver_get_cb.
     * ============================================================ */
    9, TUSB_DESC_INTERFACE,
       ITF_NUM_VENDOR_RST, 0,          /* bInterfaceNumber, bAlternateSetting */
       0,                              /* bNumEndpoints */
       TUSB_CLASS_VENDOR_SPECIFIC,
       RESET_INTERFACE_SUBCLASS,
       RESET_INTERFACE_PROTOCOL,
       0,                              /* iInterface */

    /* ============================================================
     * UVC Video  (ITF 3 control + ITF 4 streaming, EP 0x83 bulk)
     * ============================================================ */

    /* -- IAD -- */
    TUD_VIDEO_DESC_IAD(ITF_NUM_VIDEO_CTRL, 2, 0),

    /* -- Video Control interface -- */
    TUD_VIDEO_DESC_STD_VC(ITF_NUM_VIDEO_CTRL, 0, STRID_UVC_CONTROL),

    /* CS VC Header (1 streaming interface: ITF_NUM_VIDEO_STRM) */
    TUD_VIDEO_DESC_CS_VC(VIDEO_BCD_1_50, UVC_VC_SUB_LEN,
                         UVC_CLOCK_FREQUENCY, ITF_NUM_VIDEO_STRM),

    /* Camera Terminal */
    TUD_VIDEO_DESC_CAMERA_TERM(UVC_ENTITY_CAP_INPUT_TERMINAL, 0, 0,
                               0, 0, 0, 0),

    /* Output Terminal */
    TUD_VIDEO_DESC_OUTPUT_TERM(UVC_ENTITY_CAP_OUTPUT_TERMINAL,
                               VIDEO_TT_STREAMING, 0,
                               UVC_ENTITY_CAP_INPUT_TERMINAL, 0),

    /* -- Video Streaming interface -- */
    TUD_VIDEO_DESC_STD_VS(ITF_NUM_VIDEO_STRM, 0, 1, STRID_UVC_STREAMING),

    /* CS VS Input Header (2 formats, link to output terminal)
     * Written as raw bytes because the TinyUSB macro doesn't handle
     * bControlSize correctly for multiple formats. */
    UVC_VS_INPUT_HDR_LEN,                   /* bLength              */
    TUSB_DESC_CS_INTERFACE,                 /* bDescriptorType      */
    VIDEO_CS_ITF_VS_INPUT_HEADER,           /* bDescriptorSubType   */
    2,                                      /* bNumFormats          */
    U16_TO_U8S_LE(UVC_VS_CLASS_TOTAL_LEN), /* wTotalLength         */
    EPNUM_VIDEO_IN,                         /* bEndpointAddress     */
    0,                                      /* bmInfo               */
    UVC_ENTITY_CAP_OUTPUT_TERMINAL,         /* bTerminalLink        */
    0,                                      /* bStillCaptureMethod  */
    0,                                      /* bTriggerSupport      */
    0,                                      /* bTriggerUsage        */
    1,                                      /* bControlSize         */
    0,                                      /* bmaControls(1) YUY2  */
    0,                                      /* bmaControls(2) Y800  */

    /* ---- Format 1: Uncompressed YUY2, 16 bpp ---- */
    TUD_VIDEO_DESC_CS_VS_FMT_UNCOMPR(
        1, 1, TUD_VIDEO_GUID_YUY2, 16, 1, 0, 0, 0, 0),

    /* Frame 1-1: 240×320, continuous interval */
    TUD_VIDEO_DESC_CS_VS_FRM_UNCOMPR_CONT(
        1, 0,
        UVC_FRAME_WIDTH, UVC_FRAME_HEIGHT,
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 16 * 1,         /* min bitrate */
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 16 * UVC_FRAME_RATE, /* max */
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 2,               /* max buf */
        10000000 / UVC_FRAME_RATE,                            /* default interval */
        10000000 / UVC_FRAME_RATE,                            /* min interval */
        10000000 / 1,                                         /* max interval */
        10000000 / UVC_FRAME_RATE),                           /* step */

    /* Color matching (format 1) */
    TUD_VIDEO_DESC_CS_VS_COLOR_MATCHING(VIDEO_COLOR_PRIMARIES_BT709,
                                        VIDEO_COLOR_XFER_CH_BT709,
                                        VIDEO_COLOR_COEF_SMPTE170M),

    /* ---- Format 2: Uncompressed Y800 (8-bit grayscale) ---- */
    TUD_VIDEO_DESC_CS_VS_FMT_UNCOMPR(
        2, 1, TUD_VIDEO_GUID_Y800, 8, 1, 0, 0, 0, 0),

    /* Frame 2-1: 240×320, continuous interval */
    TUD_VIDEO_DESC_CS_VS_FRM_UNCOMPR_CONT(
        1, 0,
        UVC_FRAME_WIDTH, UVC_FRAME_HEIGHT,
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 8 * 1,          /* min bitrate */
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 8 * UVC_FRAME_RATE, /* max */
        UVC_FRAME_WIDTH * UVC_FRAME_HEIGHT * 1,               /* max buf */
        10000000 / UVC_FRAME_RATE,                            /* default interval */
        10000000 / UVC_FRAME_RATE,                            /* min interval */
        10000000 / 1,                                         /* max interval */
        10000000 / UVC_FRAME_RATE),                           /* step */

    /* Color matching (format 2) */
    TUD_VIDEO_DESC_CS_VS_COLOR_MATCHING(VIDEO_COLOR_PRIMARIES_BT709,
                                        VIDEO_COLOR_XFER_CH_BT709,
                                        VIDEO_COLOR_COEF_SMPTE170M),

    /* Bulk endpoint */
    TUD_VIDEO_DESC_EP_BULK(EPNUM_VIDEO_IN, 64, 1),
};

/* Sanity check */
TU_VERIFY_STATIC(sizeof(desc_fs_configuration) == CONFIG_TOTAL_LEN,
                 "Configuration descriptor size mismatch");

uint8_t const *tud_descriptor_configuration_cb(uint8_t index) {
    (void)index;
    return desc_fs_configuration;
}

/*----------------------------------------------------------------
 * String descriptor callback
 *----------------------------------------------------------------*/
static uint16_t _desc_str[32 + 1];

uint16_t const *tud_descriptor_string_cb(uint8_t index, uint16_t langid) {
    (void)langid;
    size_t chr_count;

    switch (index) {
        case STRID_LANGID:
            memcpy(&_desc_str[1], string_desc_arr[0], 2);
            chr_count = 1;
            break;

        case STRID_SERIAL: {
            /* Use Pico's unique board ID */
            extern void pico_get_unique_board_id_string(char *, uint);
            char serial[17];
            pico_get_unique_board_id_string(serial, sizeof(serial));
            chr_count = strlen(serial);
            if (chr_count > 31) chr_count = 31;
            for (size_t i = 0; i < chr_count; i++)
                _desc_str[1 + i] = serial[i];
            break;
        }

        default:
            if (index >= sizeof(string_desc_arr) / sizeof(string_desc_arr[0]))
                return NULL;

            const char *str = string_desc_arr[index];
            chr_count = strlen(str);
            if (chr_count > 31) chr_count = 31;
            for (size_t i = 0; i < chr_count; i++)
                _desc_str[1 + i] = str[i];
            break;
    }

    _desc_str[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2 * chr_count + 2));
    return _desc_str;
}
