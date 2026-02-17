#ifndef _USB_CAMERA_H_
#define _USB_CAMERA_H_

#include <stdbool.h>
#include <stdint.h>

/* Returns true when it is safe to overwrite the frame buffer used for USB TX. */
bool usb_camera_frame_slot_available(void);

/* Returns the currently negotiated UVC format index (UVC_FMT_YUY2 or UVC_FMT_Y800). */
uint8_t usb_camera_get_format(void);

/* Converts RGB565 (MSB-first) to the negotiated format in-place and submits over UVC.
 * Format 1 (YUY2): RGB565 → YUY2, frame_size = w*h*2.
 * Format 2 (Y800): RGB565 → 8-bit grayscale, frame_size = w*h. */
void usb_camera_try_stream_rgb565(uint8_t *buf, uint16_t width, uint16_t height);

#endif /* _USB_CAMERA_H_ */
