# matrixrandomclock.py

from versions import versions

versions[__name__] = 13
# 1: randomly set pixels to switch between clock and temperature
# 13: cleaned up using ruff/linter

# text displayed based on values, not when sent from mqtt
import asyncio
import random

from device import Device
from events import time_synced
from localtime import offset_time
from logger import debug, info, error
from machine import Pin
from neopixel import NeoPixel
from system import exception_handler, start

width=6
map=[40,41,42,43,44,45,46,47,39,38,37,36,35,34,33,32,24,25,26,27,28,29,30,31,23,22,21,20,19,18,17,16,8,9,10,11,12,13,14,15,7,6,5,4,3,2,1,0]

# All the bottom leds on the matrix strip to use if we want to show seconds
seconds_map = [240,239,224,223,208,207,192,191,176,175,160,159,144,143,128,127,112,111,96,95,80,79,64,63,48,47,32,31,16,15]

display_width = 32
display_height = 8

# convert x,y coordinates to index in the NeoPixel matrix strip
# The matrix is wired in a zig-zag pattern, so the even columns
# from the right go up and the odd columns from the right go down.
def xy_to_index(x, y):
	col_from_right = (display_width - 1) - x
	if col_from_right % 2 == 0:
		row_offset = (display_height - 1) - y  # Even col from right goes UP
	else:
		row_offset = y                 # Odd col from right goes DOWN
	return (col_from_right * display_height) + row_offset

# --- Color Blending Helper ---
def blend_rgb(color_a, color_b, t):
	"""Linearly blends color_a to color_b. t=0.0 is color_a, t=1.0 is color_b."""
	return (
		int(color_a[0] + (color_b[0] - color_a[0]) * t),
		int(color_a[1] + (color_b[1] - color_a[1]) * t),
		int(color_a[2] + (color_b[2] - color_a[2]) * t),
	)

def convert_time(hour,minute):
	h = ' ' + str(hour)
	m = '0' + str(minute)
	return [ord(h[-2]), ord(h[-1]), 32, ord(m[-2]), ord(m[-1])]

def burst(leds, empty=6):
	leds[random.getrandbits(8)] = (random.getrandbits(1), random.getrandbits(1), random.getrandbits(1))
	for i in range(empty):
		leds[random.getrandbits(8)] = (0,0,0)
	leds.write()

class MatrixClock:
	
	def __init__(self, name, clock_color=(0,1,1), 
			  text_color=(0,0,1), pin=13, num_leds=256,
			  fade_delay_ms=0, cycle_delay_ms=5000):
		self.leds = NeoPixel(Pin(pin), num_leds)
		self.setall()
		self.clock_color = clock_color
		self.warn_color = (1,0,0)
		self.text_color = text_color

		self.display_columns = 32
		self.display_rows = 8
		self.num_leds = self.display_columns * self.display_rows

		# delay between random pixel fill (should be short)
		self.fade_delay_ms = fade_delay_ms

		# delay between buffer being displayed (time, text, etc)
		self.cycle_delay_ms = cycle_delay_ms

		self.text = Device(name + "_text", state="")
		self.text.set_state("00'F random")
		self.text.needs_publishing.clear()
		self.display_text = "00'F"
		self.last_display_text = ""

		# self.render_text_buffer() uses this to store text for sliding
		# enough for 30 characters of text (48 * 50 =  2400)
		self.text_buffer = [(0,0,0)]*2400
		
		self.onoff = Device(name, state="ON", dtype="switch")
		self.map = map
		self.width = width

		# used to store time digits for display
		self.time_buffer = [(0,0,0)]*256

		# single digit buffer (6x8 pixels)
		self.digit_buffer = [(0,0,0)]*48
		
		self.textindex = -1
		self.fivesec = False
		self.lasthour = 0
		self.last_minute = -1
		self.colon = (0,0,0)
		
		self.show_display = asyncio.Event()
		self.show_display.set()

		self.show_colon = asyncio.Event()
		self.show_colon.set()

		self.colon_off = asyncio.Event()
		self.colon_off.set()

		self.random_order = [-1]*255

		# when set, it is ok to update buffers
		self.between_fade = asyncio.Event()

		# included here instead of separate font file
		self.font = b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00?!!!!!!!!!!!!!!!?\x0c?9-'!!!!!!!!!!!!?\x0c?9-'9-'!!!!!!!!!?\x0c?9-'9-'9-'!!!!!!?\x0c?9-'9-'9-'9-'!!!?\x0c?9-'9-'9-'9-'9-'?\x0c\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x17\x00\x00\x00\x00\x03\x00\x03\x00\x00\n\x1f\n\x1f\n\x00\x12\x15\x1f\x15\t\x00\x13\x0b\x04\x1a\x19\x00\r\x12\x15\x08\x14\x00\x00\x00\x03\x00\x00\x00\x00\x0e\x11\x00\x00\x00\x00\x00\x11\x0e\x00\x00\x00\x05\x02\x05\x00\x00\x04\x04\x1f\x04\x04\x00\x00\x10\x08\x00\x00\x00\x04\x04\x04\x04\x04\x00\x00\x18\x18\x00\x00\x00\x10\x08\x04\x02\x01\x00\x0e\x11\x15\x11\x0e\x00\x00\x12\x1f\x10\x00\x00\x00\x1d\x15\x15\x17\x00\x00\x11\x15\x15\x0e\x00\x00\x07\x04\x04\x1f\x00\x00\x17\x15\x15\t\x00\x00\x1f\x15\x15\x1d\x00\x00\x03\x19\x05\x03\x00\x00\n\x15\x15\n\x00\x00\x02\x15\x15\x0e\x00\x00\x00\x12\x00\x00\x00\x00\x08\x1a\x00\x00\x00\x00\x04\n\x11\x00\x00\x00\n\n\n\n\x00\x00\x11\n\x04\x00\x00\x00\x01\x15\x05\x02\x00\x0e\x11\x15\x05\x06\x00\x00\x1f\x05\x05\x1f\x00\x00\x1f\x15\x15\x0e\x00\x00\x0e\x11\x11\n\x00\x00\x1f\x11\x11\x0e\x00\x00\x1f\x15\x15\x11\x00\x00\x1f\x05\x05\x01\x00\x00\x0e\x11\x15\x1d\x00\x00\x1f\x04\x04\x1f\x00\x00\x11\x1f\x11\x00\x00\x00\x18\x10\x10\x1f\x00\x00\x1f\x04\n\x11\x00\x00\x1f\x10\x10\x10\x00\x1f\x02\x0c\x02\x1f\x00\x00\x1f\x06\x0c\x1f\x00\x00\x0e\x11\x11\x0e\x00\x00\x1f\x05\x05\x02\x00\x00\x0e\x15\x19\x1e\x00\x00\x1f\x05\r\x12\x00\x00\x12\x15\x15\t\x00\x01\x01\x1f\x01\x01\x00\x00\x0f\x10\x10\x0f\x00\x03\x0c\x10\x0c\x03\x00\x0f\x10\x0c\x10\x0f\x00\x11\n\x04\n\x11\x00\x01\x02\x1c\x02\x01\x00\x00\x19\x15\x13\x11\x00\x00\x1f\x11\x11\x00\x00\x01\x02\x04\x08\x10\x00\x00\x11\x11\x1f\x00\x00\x00\x02\x01\x02\x00\x00\x10\x10\x10\x10\x10\x00\x00\x01\x02\x00\x00\x00\x00\x08\x1a\x1a\x1c\x00\x00\x1f\x14\x14\x08\x00\x00\x0c\x12\x12\x12\x00\x00\x08\x14\x14\x1f\x00\x00\x0c\x16\x16\x14\x00\x00\x04\x1e\x05\x01\x00\x00\x0c\x12\x1a\x08\x00\x00\x1f\x04\x04\x18\x00\x00\x14\x14\x1d\x10\x00\x00\x18\x10\x10\x1d\x00\x00\x1f\x08\x0c\x10\x00\x00\x11\x1f\x10\x00\x00\x1e\x02\x1e\x02\x1c\x00\x00\x1e\x02\x02\x1c\x00\x00\x0c\x12\x12\x0c\x00\x00\x1e\n\n\x04\x00\x00\x04\n\n\x1e\x00\x00\x1c\x02\x02\x02\x00\x00\x14\x1e\x1a\n\x00\x00\x04\x0f\x14\x10\x00\x00\x0e\x10\x10\x1e\x00\x00\x06\x18\x18\x06\x00\x0e\x10\x0e\x10\x0e\x00\x00\x12\x0c\x0c\x12\x00\x00\x02\x14\x1c\x02\x00\x00\x12\x1a\x16\x12\x00\x00\x04\x1f\x11\x11\x00\x00\x00\x1f\x00\x00\x00\x00\x11\x11\x1f\x04\x00\x00\x01\x03\x02\x02\x00"
		
		start(self.rain_display)
		start(self.onoff_handler)
		start(self.handle_text_update)
		
		# asyncio.create_task(self.colon_handler())
		# asyncio.create_task(self.seconds_bar_handler())

	@exception_handler
	async def onoff_handler(self):
		async for _ , ev in self.onoff.q: # type: ignore
			debug(f"{self.onoff.name} switch: {ev}" )
			if 'OFF' in ev:
				self.setall()
				self.show_display.clear()
			else:
				#await self.colon_off.wait() 
				self.show_display.set()

	# def render_text_buffer(self):
	# 	# limit to first 30 characters of text
	# 	text = f'     {self.text.state[0:30]}     '

	# 	self.render(text, 1)

		# buffer_index = len(text) - 1
		# for digit in text:
		# 	self.filldigit(self.text_buffer, self.text_color, ord(digit), digit=buffer_index, buffrow=1)
		# 	buffer_index -= 1


	def update_text_buffer(self):
		# render text buffer with current display_text
		
		if self.last_display_text == self.display_text:
			debug(f"update_text_buffer: same = '{self.display_text}'" )
			return
		
		debug(f"update_text_buffer: to '{self.display_text}'" )
		self.last_display_text = self.display_text
		
		buffer_index = len(self.display_text) - 1
		for digit in self.display_text:
			self.filldigit(self.text_buffer, self.text_color, ord(digit), digit=buffer_index, buffrow=1)
			buffer_index -= 1
	
	@exception_handler
	async def handle_text_update(self):
		info("matrixrandomclock: handle_text_update: running")

		async for _ , ev in self.text.q:
			
			# temperature value is first word in string from HA
			try:
				# take first value and add padding for rendering
				self.display_text = f'     {str(ev).split(" ")[0][-5:]}'
				debug(f"handle_text_update: display_text = '{self.display_text}'" )

			except Exception as e:  # noqa: BLE001
				error(f"handle_text_update: error parsing display_text from '{ev}' - {e}" )
				self.display_text = "Error"

			# format string with spaces and only 5 digits of temperature
			# render should only use last 5 characters of string to fill buffer
			# row=1 to place text centered top to bottom
			#self.render(f'     {temp_only[-5:]}', 1)

	# generate list of 255 digits in random order
	# 0-254 to use for switching between buffers
	def generate_random_order(self):

		for i in range(255):
			self.random_order[i] = -1

		i = 0
		while -1 in self.random_order:
			r = random.getrandbits(8)
			if r != 255 and r not in self.random_order:
				self.random_order[i] = r
				i += 1

	@exception_handler
	async def display_handler(self):
		info("matrixrandomclock: display_handler: running")

		# create list of buffers to display and cycle through them
		# only two buffers for now, time and text
		buffers = [self.time_buffer, self.text_buffer]
		buffer_index = 0

		# generate pattern to randomly flip to next buffer
		self.generate_random_order()
		random_index = 0
		
		while True:

			# wait for display to be on
			await self.show_display.wait()	

			# only update leds if needed.
			# this speeds up the fade to new buffer SIGNIFICANTLY !!

			if self.leds[self.random_order[random_index]] != buffers[buffer_index][self.random_order[random_index]]:
				self.leds[self.random_order[random_index]] = buffers[buffer_index][self.random_order[random_index]]
				self.leds.write()
				await asyncio.sleep_ms(self.fade_delay_ms)
			
			random_index += 1

			# if done with random switch to next buffer
			# increment buffer index and generate new random order

			if random_index > 254:
				random_index = 0
				self.generate_random_order()
				
				buffer_index += 1
				
				if buffer_index > len(buffers) - 1:
					buffer_index = 0
				
				# signal that it is ok to update buffers for next cycle
				# and pause on current display
					
				self.between_fade.set()
				await asyncio.sleep_ms(self.cycle_delay_ms)
				self.between_fade.clear()

	def setall(self, color=(0,0,0)):
		self.leds.fill(color)
		self.leds.write()

	# used to shift all four clock digits down one row (used for scrolling text)
	# Use with filldigit (one row ata time) to fill top row as you scroll down
	def shiftdown(self, leds, digit):
		for col in range(3):
			for row in range(7):
				#even columns
				leds[digit*self.width*8 + col*16 + row] = leds[digit*self.width*8 + col*16 + 1 + row]
				#odd columns
				leds[digit*self.width *8 + col*16 + 15 - row] = leds[digit*self.width*8 + col*16 + 14 - row]

	# fill digit buffer with single digit or character
	# digit determines where a number is placed on the matrix display
	# For the clock, we use digits 1,2,3,4 for the four digits of time
	# For text, we use all 5 digits to display text (one character per digit)
	# buffrow specifies which row to start filling in the buffer (used for scrolling)
	# digitrow specifies which row of the digit to start filling in the buffer (also used for scrolling)
	# to fill the entire digit, use buffrow=1 and digitrow=0.
	def filldigit(self, buffer, color, ordnum=32, digit=0, buffrow=0, digitrow=0):
		#buffrow can be negative, c=col, r=row
		w = self.width
		achar = self.font[ordnum*6:ordnum*6+6]
		for c in range(w):
			for r in range(digitrow, 8-buffrow):
				if ( achar[c] & 1 << r):
					buffer[(digit * 8 * w) + self.map[r + buffrow - digitrow + (c*8)]] = color
				if not ( achar[c] & 1 << r):
					buffer[(digit * 8 * w) + self.map[r + buffrow - digitrow + (c*8)]] = (0,0,0)


	# @exception_handler
	# async def colon_handler(self):
	# 	info("blink_colon: started")
	# 	# 114,115,117,118,121,124 to make larger colon
	# 	while True:
	# 		await self.show_colon.wait()
			
	# 		# colon on
	# 		self.leds[122] = self.colon
	# 		self.leds[125] = self.colon
	# 		#self.leds.write()
	# 		self.colon_off.clear()
	# 		await asyncio.sleep(1)

	# 		# colon off
	# 		self.leds[122] = (0,0,0)
	# 		self.leds[125] = (0,0,0)
	# 		#self.leds.write()
	# 		self.colon_off.set()
	# 		await asyncio.sleep(1)

	def update_time_buffer(self):
		#info("matrixrandomclock: handle_time_buffer: running")

		ot = offset_time()
		minute = ot[4]

		if self.last_minute == minute:
			debug(f"update_time_buffer: same min = ({minute})" )
			return
					
		debug(f"update_time_buffer: to {ot[3]}:{ot[4]:02d}" )
		self.last_minute = minute

		hour = ot[3]

		if not time_synced.is_set():
			color = self.warn_color
		else:
			color = self.clock_color

		# update display with current time
		digit_ordinals = convert_time(hour, minute)

		for d in range(4,-1,-1):
			# render time digits
			self.filldigit(self.time_buffer, color, ordnum=digit_ordinals[4-d],digit=d, buffrow = 1, digitrow=0)

		# colon always on
		self.time_buffer[122] = color # type: ignore
		self.time_buffer[125] = color # type: ignore


#####################################################################
# --- Matrix Rain Transition Engine ---
#####################################################################

	def xy_to_index(self, x, y):
		"""
		Maps (x, y) where (0,0) is top-left to a bottom-right
		vertical serpentine (zigzag) LED index.
		"""
		col_from_right = (self.display_columns - 1) - x
		if col_from_right % 2 == 0:
			row_offset = (self.display_rows - 1) - y  # Even col from right goes UP
		else:
			row_offset = y                      # Odd col from right goes DOWN
		return (col_from_right * self.display_rows) + row_offset

	@staticmethod
	def _blend_rgb(color_a, color_b, t):
		"""Linearly blends color_a to color_b (t=0.0 -> color_a, t=1.0 -> color_b)."""
		return (
			int(color_a[0] + (color_b[0] - color_a[0]) * t),
			int(color_a[1] + (color_b[1] - color_a[1]) * t),
			int(color_a[2] + (color_b[2] - color_a[2]) * t),
		)

	async def rain_display(self):

		fps = 10
		decay = 0.72
		twinkle_chance = 0.04

		buffers = [self.time_buffer, self.text_buffer]
		last_buffer_index = 0
		current_buffer_index = 0

		frame_delay = max(1, int(1000 / fps))

		# main loop
		while True:

			# wait for display to be on
			await self.show_display.wait()

			debug(f"rain_display: start: last = {last_buffer_index}, current = {current_buffer_index}")

			# use last buffer as the starting point for the rain effect
			current_buf = buffers[last_buffer_index].copy()

			revealed = [False] * self.num_leds
			glow = [0.0] * self.num_leds

			# [head_y, speed, start_delay_frames, finished]
			drops = [
				[
					-1.0,
					random.uniform(0.35, 0.9),
					random.randint(0, 25),
					False,
				]
				for _ in range(self.display_columns)
			]

			HEAD_COLOR = (12, 17, 12)
			TRAIL_COLOR = (0, 17, 1)

			all_drops_done = False
			max_glow = 1.0
			loops = 0

			while not all_drops_done and max_glow >= 0.00001:

				# wait for display to be on
				await self.show_display.wait()

				loops += 1

				all_drops_done = True
				max_glow = 0.0

				# 1. Advance each column's raindrop
				for x in range(self.display_columns):
					#info(f"rd: {drops[x]}")
					head_y, speed, delay, finished = drops[x]

					if delay > 0:
						drops[x][2] -= 1
						all_drops_done = False
						continue

					if not finished:
						all_drops_done = False
						prev_y = int(head_y)
						head_y += speed
						curr_y = int(head_y)
						drops[x][0] = head_y

						for y in range(max(0, prev_y), min(self.display_rows, curr_y + 1)):
							idx = self.xy_to_index(x, y)
							#info(f"rd: idx={idx} x={x}, y={y}")
							revealed[idx] = True
							glow[idx] = 1.0

						if curr_y >= self.display_rows:
							drops[x][3] = True

				# 2. Decay glow, apply twinkling, and write frame
				for i in range(self.num_leds):
					
					if glow[i] > 0.00001:
						glow[i] *= decay
						
						if glow[i] > max_glow:  # noqa: PLR1730
							max_glow = glow[i]

						if glow[i] > 0.15 and random.random() < twinkle_chance:
							g_val = min(1.0, glow[i] + 0.35)
						else:
							g_val = glow[i]

						base_color = buffers[current_buffer_index][i] if revealed[i] else current_buf[i]
						rain_color = HEAD_COLOR if g_val > 0.85 else TRAIL_COLOR
						self.leds[i] = self._blend_rgb(base_color, rain_color, g_val)
					else:
						glow[i] = 0.0
						self.leds[i] = buffers[current_buffer_index][i] if revealed[i] else current_buf[i]

				self.leds.write()

				# if all_drops_done and max_glow < 0.02:
				# 	break

				#info(f"fd: {frame_delay}")

				# Yield control back to the asyncio event loop
				await asyncio.sleep_ms(frame_delay)

			# Final exact sync with target_buffer
			debug(f"rain_display: end: all_drops_done={all_drops_done}, loops={loops}, max_glow={max_glow}")

			# only do final write and buffer update if we actually did a transition
			# TODO: figure out why this is happening!

			if loops > 1:
				for i in range(self.num_leds):
					self.leds[i] = buffers[current_buffer_index][i]
				self.leds.write()

				last_buffer_index = current_buffer_index
				current_buffer_index += 1
			
				if current_buffer_index > len(buffers) - 1:
					current_buffer_index = 0
			
				# update the time buffer if needed
				self.update_time_buffer()

				# update the text buffer if needed
				self.update_text_buffer()			

				#await asyncio.sleep_ms(self.cycle_delay_ms)
