#include "usb_camera.h"

#include "tusb.h"
#include "device/usbd_pvt.h"
#include "usb_descriptors.h"

#include "pico/time.h"

static volatile bool uvc_tx_busy = false;
static absolute_time_t uvc_tx_start;
static unsigned uvc_interval_ms = 1000 / UVC_FRAME_RATE;
static int uvc_xfer_fails = 0;
static uint8_t uvc_current_format = UVC_FMT_YUY2;

#define UVC_TX_TIMEOUT_MS   500
#define UVC_MAX_XFER_FAILS  5

static void rgb565_to_yuy2_inplace(uint8_t *buf, uint16_t w, uint16_t h)
{
    uint32_t total_pairs = (uint32_t)w * h / 2;
    for (uint32_t pair = 0; pair < total_pairs; pair++) {
        uint32_t off = pair * 4;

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

bool usb_camera_frame_slot_available(void)
{
    if (!uvc_tx_busy) {
        return true;
    }

    uint32_t timeout_ms = UVC_TX_TIMEOUT_MS;
    if (uvc_interval_ms * 4 > timeout_ms) {
        timeout_ms = uvc_interval_ms * 4;
    }

    int64_t elapsed = absolute_time_diff_us(uvc_tx_start, get_absolute_time());
    if (elapsed <= (int64_t)timeout_ms * 1000) {
        return false;
    }

    uvc_tx_busy = false;
    usbd_edpt_clear_stall(0, EPNUM_VIDEO_IN);
    usbd_edpt_release(0, EPNUM_VIDEO_IN);
    return true;
}

uint8_t usb_camera_get_format(void)
{
    return uvc_current_format;
}

/* Convert RGB565 (MSB-first) to 8-bit grayscale (Y) in-place.
 * Reads 2 bytes per pixel, writes 1 byte — safe to do from the start
 * because the write pointer always trails the read pointer. */
static void rgb565_to_y8_inplace(uint8_t *buf, uint16_t w, uint16_t h)
{
    uint32_t total_pixels = (uint32_t)w * h;
    for (uint32_t i = 0; i < total_pixels; i++) {
        uint32_t src_off = i * 2;
        uint16_t px = ((uint16_t)buf[src_off] << 8) | buf[src_off + 1];

        int r = (px >> 11) & 0x1F; r = (r << 3) | (r >> 2);
        int g = (px >>  5) & 0x3F; g = (g << 2) | (g >> 4);
        int b =  px        & 0x1F; b = (b << 3) | (b >> 2);

        /* BT.601 luma */
        int y = ((66 * r + 129 * g + 25 * b + 128) >> 8) + 16;
        if (y < 16)  y = 16;
        if (y > 235) y = 235;

        buf[i] = (uint8_t)y;
    }
}

void usb_camera_try_stream_rgb565(uint8_t *buf, uint16_t width, uint16_t height)
{
    if (!tud_video_n_streaming(0, 0) || uvc_tx_busy || uvc_xfer_fails >= UVC_MAX_XFER_FAILS) {
        return;
    }

    uint32_t frame_size;
    if (uvc_current_format == UVC_FMT_Y800) {
        rgb565_to_y8_inplace(buf, width, height);
        frame_size = (uint32_t)width * height;
    } else {
        rgb565_to_yuy2_inplace(buf, width, height);
        frame_size = (uint32_t)width * height * 2;
    }

    if (tud_video_n_frame_xfer(0, 0, (void *)buf, frame_size)) {
        uvc_tx_busy = true;
        uvc_tx_start = get_absolute_time();
        uvc_xfer_fails = 0;
    } else {
        uvc_xfer_fails++;
    }
}

void tud_video_frame_xfer_complete_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx)
{
    (void)ctl_idx;
    (void)stm_idx;
    uvc_tx_busy = false;
}

int tud_video_commit_cb(uint_fast8_t ctl_idx, uint_fast8_t stm_idx,
                        video_probe_and_commit_control_t const *parameters)
{
    (void)ctl_idx;
    (void)stm_idx;
    uvc_interval_ms = parameters->dwFrameInterval / 10000;
    if (uvc_interval_ms == 0) {
        uvc_interval_ms = 1;
    }
    uvc_current_format = parameters->bFormatIndex;
    if (uvc_current_format == 0) {
        uvc_current_format = UVC_FMT_YUY2;
    }
    uvc_xfer_fails = 0;
    uvc_tx_busy = false;
    return VIDEO_ERROR_NONE;
}

void tud_umount_cb(void)
{
    uvc_tx_busy = false;
    uvc_xfer_fails = 0;
}

void tud_suspend_cb(bool remote_wakeup_en)
{
    (void)remote_wakeup_en;
    uvc_tx_busy = false;
    uvc_xfer_fails = 0;
}

void tud_resume_cb(void)
{
}
