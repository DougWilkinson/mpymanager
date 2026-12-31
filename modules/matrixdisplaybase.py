# matrixdisplaybase.py

from versions import versions

versions[__name__] = 10
# 10: Basis for LED matrix display to support various uses

import asyncio

from device import Device
from logger import debug, error
from machine import Pin
from neopixel import NeoPixel
from page_clock import ClockPage
from system import exception_handler, start
from transition_blinking_colon import blink_colon


class MatrixDisplayBase:
	
	def __init__(self, name, led_pin=13, pages=None, transitions=None):

		self.leds = NeoPixel(Pin(led_pin), 256)
		self.setall()

		# use default of clock if no pages provided
		if not pages:
			self.pages = [ClockPage()]
		else:
			self.pages = pages

		if not transitions:
			self.transitions = [blink_colon]
		else:
			self.transitions = transitions

		if len(self.pages) > len(self.transitions):
			error("matrixbase: pages > transitions - extending")
			for t in range(len(self.pages) - len(self.transitions)):
				self.transitions.append[self.transitions[-1:]]

		# truncate transitions to match number of pages
		if len(self.pages) < len(self.transitions):
			error("matrixbase: pages < transitions - truncating")
			for t in range(len(self.transitions) - len(self.pages)):
				self.transitions.pop()

		self.onoff = Device(name, state="ON", dtype="switch")

		self.show_display = asyncio.Event()
		self.show_display.set()

		start(self.onoff_handler)
		start(self.handle_display_update)

	# Set all LEDs to a specific color and write to the display
	def setall(self, color=(0,0,0)):
		self.leds.fill(color)
		self.leds.write()

	# Turns display on or off (pauses and clears LEDs in handle_display_update)
	@exception_handler
	async def onoff_handler(self):
		async for _ , ev in self.onoff.q: # type: ignore
			debug(f"{self.onoff.name} switch: {ev}" )
			if 'OFF' in ev:
				#self.setall()
				self.show_display.clear()
			else:
				#await self.colon_off.wait() 
				self.show_display.set()

	async def handle_display_update(self):

		last_page_index = 0
		current_page_index = 0

		# main loop
		while True:

			# clear LEDs and wait for display ON
			if not self.show_display.is_set():
				debug("rain_display: waiting for display to be on")
				self.setall()
				await self.show_display.wait()

			# call update method for next buffer to be rendered
			self.pages[current_page_index].update()

			# call transition coro and wait for it to finish
			# if False is returned, the transition failed and should retry

			if not await self.transitions[last_page_index](self.leds, self.pages[last_page_index].buffer, self.pages[current_page_index].buffer ):
				continue
			
			last_page_index = current_page_index
			current_page_index += 1
			
			if current_page_index > len(self.pages) - 1:
				current_page_index = 0
			
