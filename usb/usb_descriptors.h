/*
 * USB Video Class descriptors for RP2350-Touch-LCD-2 camera output.
 *
 * Exposes the 240×320 RGB565 camera frame as a YUY2 UVC bulk-streaming device.
 * Based on the TinyUSB video_capture example (MIT-licensed, Koji Kitayama).
 */

#ifndef _USB_DESCRIPTORS_H_
#define _USB_DESCRIPTORS_H_

/* Endpoint address for UVC bulk-IN streaming */
#define EPNUM_VIDEO_IN    0x83

/* Frame geometry – must match CAM_WIDTH / CAM_HEIGHT in main.c */
#define UVC_FRAME_WIDTH   240
#define UVC_FRAME_HEIGHT  320
#define UVC_FRAME_RATE    5     /* declared default; host may negotiate */

/* Y800 GUID for 8-bit grayscale uncompressed format */
#define TUD_VIDEO_GUID_Y800  0x59,0x38,0x30,0x30,0x00,0x00,0x10,0x00, \
                             0x80,0x00,0x00,0xAA,0x00,0x38,0x9B,0x71

/* Format indices (1-based, matching descriptor order) */
#define UVC_FMT_YUY2   1
#define UVC_FMT_Y800   2

#endif /* _USB_DESCRIPTORS_H_ */
