# clock3dnew.py

from versions import versions
versions[__name__] = 20
# 5: compatible with PC version and includes async scrolling
# 10: refactored version with new Device and hass changes
# 11: speed set to 0 where noted
# 15: complete rewrite to use blit buffers and pre-rendered segments
# 16: added on/off handling back in
# 17: added support to turn clock updates on or off to allow other functions (like scale display)
# 18: used digists3d.py to define digits
# 19: changed init to require digits parameter (imported elsewhere), scaling removed (default was 0.4)
# 20: added low_power support

clock_color = 1

import asyncio
from logger import info, error, debug
from localtime import offset_time
from system import start, exception_handler
from events import low_power

from device import Device

class Clock:
	def __init__(self, name, display, digits, x=0, y=21):

		info(f"clock3d: init {name} at {x}, {y}")

		self.x = x
		self.y = y

		self.display = display

		# digits provided by calling function
		self.digits = digits

		self.onoff = Device(name, state="ON", dtype="switch")

		# set to signal a refresh of display is needed
		self.refresh = asyncio.Event()
		self.refresh.set()

		# when set, update display with clock
		self.show_clock = asyncio.Event()
		self.show_clock.set()

		# when set, clock has been stopped
		self.clock_stopped = asyncio.Event()
		self.clock_stopped.clear()

		self.last_time = [0, 0, 10, 0, 0, 10, 0, 0]
		self.current_time = [0, 0, 10, 0, 0, 10, 0, 0]

		always_event = asyncio.Event()
		always_event.set()

		# triggered when you want the cascading flip to happen (every 10 seconds?)
		self.cascade_trigger = asyncio.Event()

		self.every_second = asyncio.Event()
		self.seconds_done = asyncio.Event()

		self.cascade_done = asyncio.Event()
		self.cascade_done.set()

		x = -15

		for place in range(7):
			
			# each digit is placed 12 pixels apart
			# TODO: make this pull Digit.width from one of the digits

			x += 16

			chain_event = asyncio.Event()

			if place == 2 or place == 5:
				info("clock3d: colon at x={}".format(x) )
				self.display.blit(self.digits[10].from_blits[0], x, y)
				continue

			info("clock3d: digit: {} at x={}".format(place, x) )

			# first digit of hour, also has flag to know when it completes flipping to allow pausing clock
			if place == 0:
				asyncio.create_task(self.maintain_digit(place, x, y, always_event, chain_event, done_event=self.cascade_done ) )
				next_event = chain_event
				continue
			
			# first digit of seconds, cascade_trigger starts with this digit and flips
			# remaining minute and hour digits
			if place == 6:
				asyncio.create_task(self.maintain_digit(place, x, y, next_event, self.cascade_trigger ) )
				continue

			asyncio.create_task(self.maintain_digit(place, x, y, next_event, chain_event ) )

			next_event = chain_event

		# do seconds last digit last
		x += 16
		info("clock3d: digit: 7 at x={}".format(x) )
		asyncio.create_task(self.maintain_digit( 7, x, y, self.seconds_done, self.every_second ) )

		start(self.maintain_time)
		start(self.update_display )
		start(self.onoff_handler)
	
	def show_colons(self):
		self.display.blit(self.digits[10].from_blits[0], 33, 21)
		self.display.blit(self.digits[10].from_blits[0], 81, 21)

	@exception_handler
	async def onoff_handler(self):
		async for _ , ev in self.onoff.q:
			debug("onoff: {}".format(ev) )
			if 'OFF' in ev:
				self.display.display_off()
			else:
				self.display.display_on()

	@exception_handler
	async def maintain_digit(self, place, x, y, next_trigger, wait_until, done_event=None):
		# set the digit to the current value when initialized
		info("clock3d: maintain_digit: place: {}".format(place) )
		self.display.blit(self.digits[self.current_time[place]].from_blits[0], x, y)
		self.refresh.set()
		last = self.current_time[place]
		while True:
			# wait for last digit to trigger this one
			await wait_until.wait()
			wait_until.clear()

			if low_power.is_set():
				
				current = self.current_time[place]
				self.display.blit(self.digits[current].from_blits[0], x, y)
				self.refresh.set()
				next_trigger.set()

			else:
				
				# spin digit
				for blit in self.digits[last].from_blits:
					self.display.blit(blit, x, y)
					self.refresh.set()
					await asyncio.sleep(0)
					#self.display.show()
					#time.sleep(0.01)
				next_trigger.set()

				# set the digit to the current value when initialized
				current = self.current_time[place]
				# spin digit
				for blit in self.digits[current].to_blits:
					self.display.blit(blit, x, y)
					self.refresh.set()
					await asyncio.sleep(0)
					# self.display.show()
					# time.sleep(0.01)
				
			last = current

			if done_event:
				done_event.set()

	@exception_handler
	async def maintain_time(self):
		info("clock3d: maintain_time: started")
		last_second = -1
		while True:

			hour = "{:02d}".format(offset_time()[3] )
			minute = "{:02d}".format(offset_time()[4] )
			second = "{:02d}".format(offset_time()[5] )

			self.current_time[0] = int(hour[0])
			self.current_time[1] = int(hour[1])
			self.current_time[3] = int(minute[0])
			self.current_time[4] = int(minute[1])
			self.current_time[6] = int(second[0])
			self.current_time[7] = int(second[1])

			if last_second == second:
				await asyncio.sleep(0.2)
				continue
			
			# check to see if a call was made to stop clock updates (show_clock is not set)
			# if so, signal that the clock has stopped and wait until it is resumed

			if not self.show_clock.is_set():
				debug("clock3d: maintain_time: clock stop requested - waiting for cascade to finish")
				await self.cascade_done.wait()
				debug("clock3d: maintain_time: clock stopped - waiting for start")
				self.clock_stopped.set()
				await self.show_clock.wait()

				debug("clock3d: maintain_time: resuming clock")
				self.clock_stopped.clear()

				# clear the display, redraw colons and trigger a cascade to display all digits
				self.display.clear()
				self.show_colons()
				self.cascade_trigger.set()

			# print("last: {} current: {}".format(last_second, second) )
			
			# kick off seconds digit to flip
			last_second = second
			self.every_second.set()

			# wait for seconds digit to start flip before starting the rest
			self.seconds_done.clear()
			await self.seconds_done.wait()

			# start cascading flip of all digits and clear done flag to signal when display is free to use
			if second[1] == "0":
				self.cascade_trigger.set()
				self.cascade_done.clear()

	@exception_handler
	async def update_display(self):
		info("started: updating display")
		while True:
			await self.refresh.wait()
			self.display.show()
			self.refresh.clear()

	# Must clear show_clock before calling this!
	def show_weight(self, value):

		# wait for the clock to stop	
		#await self.clock_stopped.wait()

		# clear the display buffer only
		self.display.fill(0)

		# draw a big dot for decimal point
		self.display.text(".",80,29,1)
		self.display.text(".",82,29,1)
		self.display.text(".",80,31,1)
		self.display.text(".",82,31,1)

		# draw "g" at rightmost digit
		self.display.text("g",118,31,1)

		# build the value string and take first 7 characters
		value_str = f"        {value:.1f}"[-7:]

		debug(f'show_weight: value_str: "{value_str}"')

		# leave a space for the "g" at the end
		x = 1

		# display the weight
		for i in range(7):

			# skip spaces and periods
			if value_str[i] == " " or value_str[i] == ".":
				x += 16
				continue
			
			if value_str[i] == "-":
				show_value = 11
			else:
				show_value = int(value_str[i])

			
			# draw the digit
			self.display.blit(self.digits[show_value].from_blits[0], x, self.y)

			x += 16
		
		self.display.show()

		

# def demo(display, scale=1, speed=0):
# 	blits = []
# 	for d in range(10):
# 		blits.append(DigitView(d, scale=scale))
# 	last = 0
# 	current = 0
# 	while True:
# 		for blit in blits[last].blits_out:
# 			display.blit(blit, 20, 10)
# 			display.show()
# 			time.sleep(speed)

# 		for blit in blits[current].blits_in:
# 			display.blit(blit, 20, 10)
# 			display.show()
# 			time.sleep(speed)

# 		last = current
# 		current = (current + 1) % 10
# 		time.sleep(.2)
	
# class Clock3D:
# 	def __init__(self, name, display, scale=0.44):

# 		self.display = display
# 		self.scale = scale

# 		# array to hold Digit objects for each digit
# 		self.digits = []

# 		# generate Digit objects 0 - 9 (10 is colon)
# 		for digit in range(11):
# 			self.digits.append(DigitView(digit, scale=self.scale) )

# 		# used to compare to current time
# 		self.last_time = [0, 0, 10, 0, 0, 10, 0, 0]

# 		self.onoff = Device(name, state="ON", dtype="switch")

# 		# asyncio.create_task(self.onoff_handler())
# 		# asyncio.create_task(self.update_display())
# 		asyncio.create_task(self.onoff_handler())
# 		asyncio.create_task(self.update_display())

# 	async def onoff_handler(self):
# 		async for _ , ev in self.onoff.q:
# 			debug("onoff: {}".format(ev) )
# 			if 'OFF' in ev:
# 				self.display.display_off()
# 			else:
# 				self.display.display_on()

# 	# current digit, new digit values (integers) to display
# 	# speed is delay to slow flip down
# 	# offset is x offset where digit should be drawn on display
# 	# wait_for_event used to wait until previous digit flip is complete
# 	# finished_event used to signal when flip is complete (signal to next digit to start flip)
	
# 	async def flip_digit(self, current, new, speed, offset, wait_for_event, finished_event ):
# 		#print("In flip_digit new value: {}".format(new_value) )
# 		await wait_for_event.wait()
		
# 		if low_power.is_set():
# 			self.display.blit(self.digits[new].blits_out[0], offset, self.cy, 1)
# 			digit.x_angle = 0
# 			digit.y_angle = 0
# 			digit.z_angle = 0
# 			digit.render(new_value)
# 			self.draw(digit, clock_color)
# 			finished_event.set()
# 			return
		
# 		digit.in_spin = True

# 		for angle in range(5):
# 			self.draw(digit, 0)
# 			digit.rotate(0.32, 0, 0 )
# 			#print("Out: {} :".format(i), self.buffer[i].y_angle)
# 			self.draw(digit, clock_color)
# 			await asyncio.sleep(speed)

# 		# erase old digit
# 		self.draw(digit, 0)

# 		# draw new digit while rotating
# 		digit.x_angle = -1
# 		digit.render(new_value)
# 		self.draw(digit, clock_color)
# 		#print("Addnew: {} :".format(i), self.buffer[i].y_angle)

# 		finished_event.set()
# 		await asyncio.sleep(speed)

# 		for angle in range(5):
# 			self.draw(digit, 0)
# 			if angle == 9: 
# 				digit.x_angle = 0
# 				digit.y_angle = 0
# 				digit.z_angle = 0
# 				digit.render(new_value)
# 			else:
# 				digit.rotate(0.2, 0, 0 )
# 			#print("In: {} :".format(i), self.buffer[i].y_angle)
# 			self.draw(digit, clock_color)
# 			await asyncio.sleep( speed)

# 		digit.in_spin = False


# 	async def update_display(self):
		
# 		try:		
# 			while True:

# 				hour = "{:02d}".format(offset_time()[3] )
# 				minute = "{:02d}".format(offset_time()[4] )
# 				second = "{:02d}".format(offset_time()[5] )

# 				current_time = [int(hour[0]), int(hour[1]), 10, int(minute[0]), int(minute[1]), 10, int(second[0]), int(second[1]) ]
# 				#print(f'current_time: {current_time} last_time: {self.last_time} ' )

# 				x_position = self.display.width - self.digits[0].blits_out[0].width
# 				x_offset = self.digits[0].blits_out[0].width

# 				if current_time != self.last_time:

# 					always_do = asyncio.Event()
# 					always_do.set()

# 					# speed set to 0 for new rewrite
# 					# always flip the last digit (seconds)
# 					asyncio.create_task(self.flip_digit(self.last_time[7], [current_time[7]], 0 , x_offset, always_do, always_do ) )
					
# 					wait_for_next = asyncio.Event()

# 					# flip all others in sequence if seconds turns over to 0
# 					if second[1] == '0':
# 						for i in range(7):

# 							# check for colon positions
# 							if i == 2 or i == 5:
# 								# just draw the colons, do not flip them
# 								self.draw(self.buffer[i], clock_color)
# 								continue

# 							# if current_time[i] != self.last_time[i]:
# 							finished_event = asyncio.Event()
							
# 							asyncio.create_task(self.flip_digit(self.last_time[i], [current_time[i]], 0.01, x_offset , finished_event, wait_for_next ) )
							
# 							wait_for_next = finished_event
						
# 						finished_event.set()
# 					self.last_time = current_time
				
# 				self.display.show()
				
# 				# speed set to 0 for version 11
# 				await asyncio.sleep(0)
# 		except Exception as e:
# 			config.last_exception = 'clock3da.update_display: ' + e
# 			print("clock3da.update_display error: {}".format(e) )

