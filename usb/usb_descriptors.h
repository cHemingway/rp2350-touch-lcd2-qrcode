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

#endif /* _USB_DESCRIPTORS_H_ */
