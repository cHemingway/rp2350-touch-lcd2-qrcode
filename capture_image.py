#!/usr/bin/env python3

# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "pillow",
#     "pyserial"
# ]
# ///

"""
Serial Image Capture Script
Reads grayscale image data from serial port and saves as BMP file
"""

import serial
import struct
from PIL import Image
import argparse
import sys
import time
from datetime import datetime

# Magic header and image dimensions
MAGIC_HEADER = b"QUIRC_IMG"
HEADER_SIZE = 9 + 2 + 2  # magic (9 bytes) + width (2 bytes) + height (2 bytes)
IMAGE_WIDTH = 240
IMAGE_HEIGHT = 320
IMAGE_SIZE = IMAGE_WIDTH * IMAGE_HEIGHT

def capture_image(port, baudrate=115200, output_file=None):
    """
    Capture image data from serial port and save as BMP
    
    Args:
        port: Serial port name (e.g., 'COM3' on Windows, '/dev/ttyUSB0' on Linux)
        baudrate: Serial baud rate (default: 115200)
        output_file: Output filename (default: timestamp-based)
    """
    if output_file is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_file = f"capture_{timestamp}.bmp"
    
    print(f"Connecting to {port} at {baudrate} baud...")
    
    try:
        # Open serial port
        ser = serial.Serial(port, baudrate, timeout=30)
        print(f"Connected to {port}")
        ser.reset_input_buffer()
        print(f"Searching for magic header (30 second timeout)...")
        
        # Search for magic header using read_until
        start_time = time.time()
        try:
            # Read until we find the magic header
            data_before_header = ser.read_until(MAGIC_HEADER, size=None)
            
            if not data_before_header.endswith(MAGIC_HEADER):
                print(f"\n✗ Magic header not found within 30 seconds")
                return False
            
            print(f"✓ Magic header found after {time.time() - start_time:.1f}s")
            
            # Read the rest of the header (width and height)
            dimension_data = ser.read(4)
            if len(dimension_data) < 4:
                print(f"✗ Failed to read dimensions")
                return False
            
            width = struct.unpack('<H', dimension_data[0:2])[0]
            height = struct.unpack('<H', dimension_data[2:4])[0]
            print(f"✓ Valid header detected: {width}x{height}")
            
        except serial.SerialException as e:
            print(f"\n✗ Error searching for header: {e}")
            return False
        
        expected_size = width * height
        print(f"Waiting for {expected_size} bytes of image data...")
        
        # Read image data
        image_data = bytearray()
        
        while len(image_data) < expected_size:
            remaining = expected_size - len(image_data)
            chunk = ser.read(remaining)
            
            if not chunk:
                print(f"Timeout: Only received {len(image_data)}/{expected_size} bytes")
                break
                
            image_data.extend(chunk)
            
            # Show progress
            progress = (len(image_data) / expected_size) * 100
            print(f"\rProgress: {progress:.1f}% ({len(image_data)}/{expected_size} bytes)", end='', flush=True)
        
        print()  # New line after progress
        
        if len(image_data) == expected_size:
            # Create grayscale image from data
            img = Image.frombytes('L', (width, height), bytes(image_data))
            
            # Save as BMP
            img.save(output_file, 'BMP')
            print(f"✓ Image saved to {output_file}")
            print(f"  Dimensions: {width}x{height}")
            print(f"  Size: {len(image_data)} bytes")
            
            return True
        else:
            print(f"✗ Failed to capture complete image")
            return False
            
    except serial.SerialException as e:
        print(f"Serial error: {e}")
        return False
    except Exception as e:
        print(f"Error: {e}")
        return False
    finally:
        if 'ser' in locals() and ser.is_open:
            ser.close()
            print("Serial port closed")

def list_serial_ports():
    """List available serial ports"""
    import serial.tools.list_ports
    
    ports = serial.tools.list_ports.comports()
    if ports:
        print("Available serial ports:")
        for port in ports:
            print(f"  {port.device}: {port.description}")
    else:
        print("No serial ports found")

def main():
    parser = argparse.ArgumentParser(description="Capture grayscale image from serial port and save as BMP")
    parser.add_argument('port', nargs='?', help='Serial port (e.g., COM3, /dev/ttyUSB0)')
    parser.add_argument('-b', '--baudrate', type=int, default=115200, help='Baud rate (default: 115200)')
    parser.add_argument('-o', '--output', help='Output filename (default: capture_TIMESTAMP.bmp)')
    parser.add_argument('-l', '--list', action='store_true', help='List available serial ports')
    parser.add_argument('-c', '--continuous', action='store_true', help='Continuously capture images')
    
    args = parser.parse_args()
    
    if args.list:
        list_serial_ports()
        return
    
    if not args.port:
        print("Error: Serial port required")
        print("\nUse --list to see available ports")
        parser.print_help()
        sys.exit(1)
    
    if args.continuous:
        print("Continuous capture mode (Ctrl+C to stop)")
        frame_num = 0
        try:
            while True:
                frame_num += 1
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                output = args.output or f"capture_{timestamp}_frame{frame_num:04d}.bmp"
                print(f"\n--- Frame {frame_num} ---")
                capture_image(args.port, args.baudrate, output)
        except KeyboardInterrupt:
            print(f"\n\nStopped after {frame_num} frames")
    else:
        success = capture_image(args.port, args.baudrate, args.output)
        sys.exit(0 if success else 1)

if __name__ == '__main__':
    main()
