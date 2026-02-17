#ifndef _USB_CAMERA_H_
#define _USB_CAMERA_H_

#include <stdbool.h>
#include <stdint.h>

/* Returns true when it is safe to overwrite the frame buffer used for USB TX. */
bool usb_camera_frame_slot_available(void);

/* Converts RGB565 (MSB-first) to YUY2 in-place and submits over UVC if possible. */
void usb_camera_try_stream_rgb565(uint8_t *buf, uint16_t width, uint16_t height);

#endif /* _USB_CAMERA_H_ */
