# OV2640.py

from versions import versions
versions[__name__] = 13

# 10: reworked to add binary_sensor for motion and using webconfig
# 11: changed get_image to async (using refresh_msecs), changed motion detect algorithm
# 12: added get_image to return image as bytes for webconfig download
# 13: typo?

import asyncio
import machine
import time
import ubinascii
import gc
from logger import info, debug, error
from system import start, exception_handler
from events import registered_urls
from device import Device

# load constants for camera
from ov2640_constants import *
from ov2640_lores_constants import *
from ov2640_hires_constants import *

resolutions = {
	"OV2640_320x240_JPEG": OV2640_320x240_JPEG,
	"OV2640_352x288_JPEG": OV2640_352x288_JPEG,
	"OV2640_640x480_JPEG": OV2640_640x480_JPEG,
	"OV2640_1024x768_JPEG": OV2640_1024x768_JPEG,
    "OV2640_1280x1024_JPEG": OV2640_1280x1024_JPEG,
	"OV2640_1600x1200_JPEG": OV2640_1600x1200_JPEG,
    
}

class OV2640(object):
    def __init__(self, name, cspin=10, sda=8, scl=9, mosi=12, miso=13, 
                 resolution="OV2640_320x240_JPEG", polarity=0, phase=0,
                 refresh_msecs=100, motion_threshold=4):

        self.hspi = machine.SPI(1, baudrate=2000000, polarity=polarity, phase=phase, sck=machine.Pin(14), mosi=machine.Pin(mosi), miso=machine.Pin(miso))
        self.i2c = machine.SoftI2C(scl=machine.Pin(scl), sda=machine.Pin(sda), freq=1000000)
    
        # first init spi assuming the hardware spi is connected
        self.hspi.init()

        # chip select -- active low
        self.cspin = machine.Pin(cspin, machine.Pin.OUT)
        self.cspin.on()

        # init the i2c interface
        addrs = self.i2c.scan()
        info("i2c scan: %s" % addrs)
   
        # select register set table 13
        self.i2c.writeto_mem(SENSORADDR, 0xff, b'\x01')
        # initiate system reset bit 7 (bits 4,5,6=0 sets full UXGA resolution)
        self.i2c.writeto_mem(SENSORADDR, 0x12, b'\x80')
       
        # let it come up
        time.sleep_ms(100)
    
        # jpg init registers
        cam_write_register_set(self.i2c, SENSORADDR, OV2640_JPEG_INIT)
        cam_write_register_set(self.i2c, SENSORADDR, OV2640_YUV422)
        cam_write_register_set(self.i2c, SENSORADDR, OV2640_JPEG)
   
        # select register set (table 13 in datasheet)
        self.i2c.writeto_mem(SENSORADDR, 0xff, b'\x01')
        # set 
        self.i2c.writeto_mem(SENSORADDR, 0x15, b'\x00')
        
        self.resolution = resolution
        self.setresolution()
    
        # test the SPI bus
        cam_spi_write(b'\x00', b'\x55', self.hspi, self.cspin)
        res = cam_spi_read(b'\x00', self.hspi, self.cspin)
        if (res == b'\x55'):
            info("ov2640_init: register test successful")
        else:
            error("ov2640_init: register test failed! %s" % ubinascii.hexlify(res) )

        self.name = name
        
        # holds last and current images seen by camera
        self.current_image = bytearray()
        self.last_image = bytearray()

        # holds last image that triggered a motion event
        self.motion_image = b''

        # flag to indicate new image was taken
        self.image_ready = asyncio.Event()

        asyncio.create_task(self.motion_handler(motion_threshold))
        asyncio.create_task(self.handle_image_read(refresh_msecs))

        # register for web config
        registered_urls[f"/{self.name}_image.jpeg"] = self.get_camera_image

    @exception_handler
    async def motion_handler(self, motion_threshold):
        info(f"motion_handler: starting with threshold: {motion_threshold}")
        
        motion = Device(f"{self.name}_motion", "OFF", dtype="binary_sensor" )
        motion.needs_publishing.set()

        error("motion_handler: waiting for images")

        await self.image_ready.wait()

        error("motion_handler: starting compare loop")

        while True:

            # wait for new image
            self.image_ready.clear()

            try:
                await asyncio.wait_for(self.image_ready.wait(), 5)
            except asyncio.TimeoutError:
                error("motion_handler: timed out waiting for new image")
                continue
             
            # Extract payload length without JPEG markers/headers
            len1, len2 = len(self.last_image), len(self.current_image)
            diff = abs(len1 - len2)
            max_len = max(len1, len2)

            # Calculate percentage difference in compressed stream size
            pct_change = (diff / max_len) * 100.0 if max_len > 0 else 0.0
            #info(f"motion_handler ({motion_threshold}): JPEG size shift: {pct_change:.2f} %")

            # Trigger on/off if motion is detected
            if pct_change > motion_threshold: # Try setting motion_threshold to ~4.0
                
                # convert current image to bytes for downloading using microdot
                self.motion_image = bytes(self.current_image)

                motion.set_state("ON")
            
                # leave motion on for 3 seconds
                await asyncio.sleep_ms(3000)

                motion.set_state("OFF")

                await asyncio.sleep_ms(1000)


    async def get_camera_image(self, request):
        """
        Returns the JPEG bytearray as an HTTP response.
        Suitable for Home Assistant's downloader integration.
        """
        
        info("get_camera_image: called")
        
        if not self.motion_image:
            # Return 404 or 503 if the frame buffer isn't populated yet
            error("get_camera_image: no image frame available")
            return {'error': 'No image frame available'}, 404

        # Response tuple format: (body, status_code, headers)
        headers = {
            'Content-Type': 'image/jpeg',
            'Content-Length': str(len(self.motion_image)),
            'Cache-Control': 'no-store, no-cache, must-revalidate',
        }

        # Return the JPEG image as bytes (already converted when it was saved)
        return self.motion_image, 200, headers

    def setresolution(self):
        # select jpg resolution
        cam_write_register_set(self.i2c, SENSORADDR, resolutions[self.resolution])

    # get image using burst read and return image in byte array
    async def handle_image_read(self, refresh_msec):
        info(f"handle_image_read: starting with refresh_msec: {refresh_msec}")

        while True:
            start_time = time.ticks_ms()

            # bit 0 - clear FIFO write done flag
            cam_spi_write(b'\x04', b'\x01', self.hspi, self.cspin)
        
            # bit 1 - start capture then read status
            cam_spi_write(b'\x04', b'\x02', self.hspi, self.cspin)
            time.sleep_ms(10)
        
            # read status
            res = cam_spi_read(b'\x41', self.hspi, self.cspin)
            cnt = 0
            #if (res == b'\x00'):
            #    print("initiate capture may have failed, return byte: %s" % ubinascii.hexlify(res))

            # read the image from the camera fifo
            while True:
                res = cam_spi_read(b'\x41', self.hspi, self.cspin)
                mask = b'\x08'
                if (res[0] & mask[0]):
                    break
                #print("continuing, res register %s" % ubinascii.hexlify(res))
                time.sleep_ms(10)
                cnt += 1
            #print("slept in loop %d times" % cnt)
    
            # read the fifo size
            b1 = cam_spi_read(b'\x44', self.hspi, self.cspin)
            b2 = cam_spi_read(b'\x43', self.hspi, self.cspin)
            b3 = cam_spi_read(b'\x42', self.hspi, self.cspin)
            fifo_size = b1[0] << 16 | b2[0] << 8 | b3[0] 
            #info(f"image_read: {fifo_size} bytes in {time.ticks_ms() - start_time} ms")
            gc.collect()
        
            fifo = cam_spi_burst_read(fifo_size, self.hspi, self.cspin)

            for i in range(len(fifo) - 2, -1, -1):
                if fifo[i:i + 2] == b'\xff\xd9':
                    break
            # header for streaming mjpeg
            # b'--frame\r\nContent-Type: image/jpeg\r\n\r\n'

            self.last_image = self.current_image
            self.current_image = bytes(fifo[1:i+2])
            self.image_ready.set()

            await asyncio.sleep_ms(refresh_msec)
            #return fifo[1:i+2]

def cam_write_register_set(i, addr, set):
    for el in set:
        raddr = el[0]
        val = bytes([el[1]])
        if (raddr == 0xff and val == b'\xff'):
            return
        #print("writing byte %s to addr %x register addr %x" % \
        #   (ubinascii.hexlify(val), addr, raddr))
        i.writeto_mem(addr, raddr, val)

def appendbuf(fn, picbuf, howmany):
    try:
        f = open(fn, 'ab')
        c = 1
        for by in picbuf:
            if (c > howmany):
                break
            c += 1
            f.write(bytes([by[0]]))
        f.close()
    except OSError:
        print("error writing file")
    print("write %d bytes from buffer" % howmany)

def cam_spi_write(address, value, hspi, cspin):
    cspin.off()
    modebit = b'\x80'
    d = bytes([address[0] | modebit[0], value[0]])
    #print("bytes %s" % ubinascii.hexlify(d))
    #print (ubd.hex())
    hspi.write(d)
    cspin.on()

def cam_spi_burst_read(fifo_size, hspi, cspin):
    buf = bytearray(fifo_size)
    cspin.off()
    address=b'\x3c'
    maskbits = b'\x7f'
    burst_read = bytes([address[0] & maskbits[0]])
    hspi.write(burst_read)
    hspi.readinto(buf)
    cspin.on()
    return buf

def cam_spi_read(address, hspi, cspin):
    cspin.off()
    maskbits = b'\x7f'
    wbuf = bytes([address[0] & maskbits[0]])
    hspi.write(wbuf)
    buf = hspi.read(1)
    cspin.on()
    return (buf)

def compare_jpeg_streams(jpeg1, jpeg2, stride=8, sensitivity=15, threshold=6.0):
    """
    Compares two raw JPEG streams for structural motion detection.
    - stride: Scan every Nth byte to keep performance fast.
    - sensitivity: Byte value delta to count as a change.
    - threshold: Percentage of checked bytes changed to trigger an alert.
    """
    # 1. Quick exit if file sizes are completely different (massive structural shift)
    if abs(len(jpeg1) - len(jpeg2)) > (len(jpeg1) * 0.12):
        info(f"lengths differ by {abs(len(jpeg1) - len(jpeg2))}")
        return True # Definitely motion
        
    # 2. Skip the first 600 bytes of JPEG header to focus strictly on image data
    start_index = 600
    end_index = min(len(jpeg1), len(jpeg2))
    
    if end_index <= start_index:
        info("no data to compare")
        return False
        
    mismatched_bytes = 0
    total_checks = 0
    
    # 3. Compare slices of the compressed pixel data stream
    for i in range(start_index, end_index, stride):
        total_checks += 1
        if abs(jpeg1[i] - jpeg2[i]) > sensitivity:
            mismatched_bytes += 1
            
    # 4. Calculate percentage change
    changed_percentage = (mismatched_bytes / total_checks) * 100
    info(f"changed_percentage: {changed_percentage}")
    return changed_percentage >= threshold


# cam driver code
# https://github.com/kanflo/esparducam/blob/master/arducam/arducam.c
# register info
# https://github.com/ArduCAM/Sensor-Regsiter-Decoder/blob/master/OV2640_JPEG_INIT.csv
