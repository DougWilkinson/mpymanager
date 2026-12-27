# stepperclock.py - class for controlling a clock driven with a stepper motor
# supports index for minute hand (using Binary class)
# tracks hour value in MQTT for recovering after power loss

from versions import versions
versions[__name__] = 23
# 5: created as separate class/file from toyclock and stepperclock (red clock converted)
# 6: fixed steps_per_second not being set
# 7: fixed quarter step
# 8: added support for fractional seconds and fixed startup per second value setting
# 9: added auto-correct after clock has restarted based on saved mqtt display time
# 10: added support to wait for time_synced event and adjust nicely (not all at once)
# 11: check for unset saved_display_time to avoid setting wrong display time
# 12: changed how clock startup sets display and combined into one function
# 13: fixed midnight changeover bug and shortest path update, added comments
# 14: fixed issue where seconds sync would also adjust minute hand while save_display_time was moving it.
# 15: fixed issue with saved_display_time_state needing to sync to saved_display_time to stop looping
# 16: added support for motor_reversed
# 17: added step distribution to make hourly time more accurate throughout the hour
# 18: turn off enable after move
# 19: set back to never turn off enable (hands don't move enough to keep location)
#     added support for variable length step_pattern (based on length of step_distribution)
# 20: added wait on mqtt for moving minute hand (don't move hands if we can't save the time to mqtt)
# 21: support for second correction up to +/- 20 minute drift
# 22: track display time separately - upon mqtt reconnect, display value will be incorrect
# 23: changed how minute index syncs time (adjusts minutes_to_sync instead of moving hands directly)

import asyncio
from machine import Pin
from binary import Binary
from device import Device
from logger import info, debug, error
from localtime import offset_time
from time import sleep_us
from system import start, exception_handler
from events import time_synced, mqtt_connected
from steppermotor import StepperMotor

hands_synced = asyncio.Event()

class StepperClock:
	# def __init__(self, name, enable_pin=5, step_pin=7, dir_pin=9, delay_us=600, 
	# 		minute_index_pin=None, ms1_pin=None, ms2_pin=None, ms3_pin=None, 
	# 		steps_per_hour=10800, debounce_ms=15000, seconds_correction=0,
	# 		motor_reversed=False, step_pattern=None):
	
	def __init__(self, name, stepper: StepperMotor, minute_index_pin=None, 
			steps_per_hour=10800, debounce_ms=60000, seconds_correction=0,
			motor_reversed=True, step_pattern=None):
		
		self.stepper = stepper

		# track minute hand index and make adjustment if drifting
		if minute_index_pin:
			self.minute_index_state = Binary(f"{name}_minute_index", 
									pin=minute_index_pin, invert=False, 
									debounce_ms=debounce_ms)
			
			self.seconds_correction = seconds_correction
			# start(self.seconds_correction_handler)

		# self.delay_us = Device(f"{name}_delay_us", delay_us)
		# self.motor_reversed = motor_reversed

		# Track clock actual displayed time
		# saved_display_time updated each minute if clock is running to save to mqtt
		self.write_display_time = Device(f"hass/mqtt/{name}_saved_display_time", "unset", dtype="mqtt")

		# subscribe only to saved display time "state" to get saved display on startup
		# must be used to set clock initially if never set
		# if hands show 11:20, set this to "11,20" to have clock hands move to correct time
		# mosquitto_pub -t "hass/mqtt/<clockname>_saved_display_time/state" -m "11,20" -r
		# TODO: find a better way to set clock through HA or profile config?
		
		self.read_display_time = Device(f"hass/mqtt/{name}_saved_display_time/state", "unset", dtype="mqtt", publish=False)
		
		self.minutes_to_sync = 0
		
		# hour and minute that the clock is currently displaying (not necessarily the actual time)
		# initially set to wait until last known values are seen from mqtt
		# may also change by setting through mqtt
		self.display_hour = -1
		self.display_minute = -1


		# track minutes adjusted
		self.minutes_corrected = Device(f"{name}_minutes_corrected", 0, units="minutes")

		# set mqtt values for this to set clock (minute move or absolute time)
		# n or -n to move n minutes forward or backward
		# hh,mm - move hands based on this time to match real time

		self.clock_setter = Device(f"{name}_clock_setter", "")
		start(self.clock_setter_handler)

		self.steps_per_hour = Device(f"{name}_steps_per_hour", steps_per_hour, save_state=True)

		# build step count per second based on steps per hour
		if step_pattern:
			self.step_distribution = step_pattern
			info(f"using static step pattern: {self.step_distribution}")
		else:
			self.generate_step_distribution()

		# if saved, use saved value to calculate steps per second
		# self.steps_per_second = int(self.steps_per_minute.state) / 60
		start(self.steps_per_hour_handler)

		info(f"steps/hour: {self.steps_per_hour.state}, min: {int(self.steps_per_hour.state)/60}, sec: {int(self.steps_per_hour.state)/3600}")

		# start clock
		start(self.advance_minute_hand)
	
	# take "hh,mm" and return (hour, minute) as integers
	# if invalid, return current display hour and minute (do nothing)
	def convert_time(self, csv_time) -> tuple:
		try:
			hour, minute = csv_time.split(",")
			return (int(hour), int(minute))
		except ValueError:
			return (self.display_hour, self.display_minute)

	def generate_step_distribution(self):
		steps_per_hour = int(self.steps_per_hour.state)
		base = int(steps_per_hour / 3600)
		remainder = steps_per_hour % 60
		step_distribution = [base,]*60

		# Distribute the remainder (+1) across the entire list
		# The remainder will be distributed evenly across the list
		
		if remainder:
			spread = int(59/remainder)
			for i in range(0, 60, spread):
				step_distribution[i] += 1
				remainder -= 1
				if remainder == 0:
					break
			

		info(f"step_distribution: {step_distribution}")
		self.step_distribution = step_distribution
	
	# def half_step(self):
	# 	if self.ms1:
	# 		self.ms1.on()
	# 	if self.ms2:
	# 		self.ms2.off()
	# 	if self.ms3:
	# 		self.ms3.off()
	
	# def quarter_step(self):
	# 	if self.ms1:
	# 		self.ms1.off()
	# 	if self.ms2:
	# 		self.ms2.on()
	# 	if self.ms3:
	# 		self.ms3.off()
	
	# def full_step(self):
	# 	if self.ms1:
	# 		self.ms1.off()
	# 	if self.ms2:
	# 		self.ms2.off()
	# 	if self.ms3:
	# 		self.ms3.off()

	# def move(self, steps):
	# 	# enable stepper (low is enabled)
	# 	self.enable_pin.off()
	# 	delay = int(self.delay_us.state)
	# 	for i in range(steps):
	# 		self.step_pin.on()
	# 		sleep_us(delay)
	# 		self.step_pin.off()
	# 		sleep_us(delay)
	# 	# self.enable_pin.on()

	# def step_forward(self, steps):
	# 	if self.motor_reversed:
	# 		self.dir_pin.on()
	# 	else:
	# 		self.dir_pin.off()
	# 	self.move(steps)

	# def step_backward(self, steps):
	# 	if self.motor_reversed:
	# 		self.dir_pin.off()
	# 	else:
	# 		self.dir_pin.on()
	# 	self.move(steps)

	def move_minutes(self, minutes):
		steps = int(minutes * int(int(self.steps_per_hour.state)/60))
		if steps > 0:
			self.stepper.move_forward(checker=None, steps=steps, limit=None)
		else:
			self.stepper.move_backward(checker=None, steps=-steps, limit=None)


	# check display_minute against seconds_correction value and adjust self.minutes_to_sync if needed
	# called from move_minute_hand when minute_index_state changes to "off"
	def minute_index_adjust(self):

		minute_diff = self.display_minute - int(self.seconds_correction / 60)
		error(f"minute_index_adjust: index triggered: diff: {minute_diff}")
		if abs(minute_diff) < 20:
			self.minutes_to_sync += minute_diff
			error(f"minute_index_adjust: minutes_to_sync: {self.minutes_to_sync}")
		else:
			error(f"minute_index_adjust: diff too large!")


	# # When minute index changes to "off", adjust minute hand
	# # to match self.seconds_correction
	# @exception_handler
	# async def seconds_correction_handler(self):
	# 	info("seconds_correction_handler: running")

	# 	while True:
	# 		await self.minute_index_state.off_event.wait()
	# 		self.minute_index_state.off_event.clear()
			
	# 		# if minutes_to_sync is not 0, then hands are waiting to be synced and we should not adjust here
	# 		if self.minutes_to_sync > 0:
	# 			continue

	# 		real_seconds = offset_time()[4] * 60 + offset_time()[5]
	# 		seconds_diff = real_seconds - self.seconds_correction
	# 		info(f"seconds_diff: {seconds_diff}")

	# 		if abs(seconds_diff) <= 1200:
	# 			move_steps = abs(int(seconds_diff * int( int(self.steps_per_hour.state)/3600) ) )
	# 			info(f"non-zero move_steps: {move_steps}")
	# 			if seconds_diff > 0:
	# 				self.stepper.move_forward(checker=None, steps=move_steps, limit=None)
	# 			else:
	# 				self.stepper.move_backward(checker=None, steps=move_steps, limit=None)
	# 			self.seconds_corrected.set_state(seconds_diff)
	# 		else:

	# 			# check if straddling the 0 minute with max 20 minutes apart
	# 			if abs(seconds_diff) >= 2400:

	# 				# We want the number of seconds to move the shorter way past zero
	# 				adjusted_seconds_diff = 3600 - abs(seconds_diff)

	# 				# move steps based on steps/hour
	# 				move_steps = abs(int(adjusted_seconds_diff * int( int(self.steps_per_hour.state)/3600) ) )

	# 				info(f"past zero move_steps: {move_steps}")

	# 				# move the hands backward if seconds_diff is negative, forward if positive
	# 				if seconds_diff > 0:
	# 					self.stepper.move_backward(checker=None, steps=move_steps, limit=None)
	# 				else:
	# 					self.stepper.move_forward(checker=None, steps=move_steps, limit=None)
					
	# 				info(f"adjusted_seconds_diff: {adjusted_seconds_diff}")
	# 				self.seconds_corrected.set_state(2400-abs(adjusted_seconds_diff) )
	# 				continue

	# 		info(f"seconds_correction: {seconds_diff}")
	# 		if seconds_diff > 0:
	# 			self.stepper.move_forward(checker=None, steps=int(seconds_diff * int( int(self.steps_per_hour.state)/3600) ), limit=None)
	# 			self.seconds_corrected.set_state(seconds_diff)
	
	def move_and_count(self, step_count=0):
		# move forward to find minute index
		debounce = step_count
		last_minute_state = self.minute_index_state.pin.value()

		# move forward until minute index changes
		while (step_count - debounce < 20) or self.minute_index_state.pin.value() == last_minute_state:
			self.stepper.move_forward(checker=None, steps=1, limit=None)
			sleep_us(600)
			step_count += 1
		
		return step_count


	# sending -1 to steps_per_minute will run calibration
	@exception_handler
	async def steps_per_hour_handler(self):
		info("steps_per_hour_handler: running")

		async for _ , ev in self.steps_per_hour.q:
			debug("steps_per_hour ev: {}".format(ev))
			
			# if ev is positive, then set steps per second based on steps per minute
			try:
				if int(ev) > 0:
					self.steps_per_hour.set_state(ev)
					self.generate_step_distribution()
					error(f"steps_per_hour_handler: set steps/hour to: {self.steps_per_hour.state}")
					continue

				if int(ev) == -1:
					error("steps_per_hour_handler: calibrating ...")

			except ValueError:
				error(f"steps_per_hour_handler: ValueError unpacking {ev}" )
				continue
			
			# If ev is negative, then run calibration to find steps per minute

			# move forward to find minute index
			self.move_and_count(0)

			# Start counting while finding next minute index
			step_count = self.move_and_count(0)

			# move forward again until minute index changes (keep counting here too)
			step_count = self.move_and_count(step_count)

			self.steps_per_hour.set_state( step_count)

			# generate step distribution for each second
			self.generate_step_distribution()

	@exception_handler
	async def clock_setter_handler(self):
		info("clock_setter_handler: running")

		async for _, ev in self.clock_setter.q:
			
			if not ev:
				continue
			
			# set clock based on currently displayed time
			# move_minute_handler will handle the actual movement of the hands
			if "," in ev:
				debug(f"clock_setter_handler: moving display: {ev}")
				self.display_hour, self.display_minute = self.convert_time(ev)
				continue
				
			try:
				minutes = int(ev)
			except ValueError:
				error(f"clock_setter_handler: ValueError unpacking {ev}")
				continue

			if minutes == 0:
				continue

			debug(f"clock_setter_handler: moving {minutes} minutes")
			self.minutes_to_sync = minutes

	# watch for changes in rtc (initial startup or Daylight savings)
	# set self.minutes_to_sync to move hands to match rtc time changes

	async def handle_sync(self):
		info("handle_sync: running")

		while True:
			if not time_synced.is_set():
				error("handle_sync: waiting for time sync")

			await time_synced.wait()

			# check if display is in sync with actual time
			# calculate rtc absolute minutes and display absolute minutes

			rtc_hour = int(offset_time()[3])
			if rtc_hour > 12:
				rtc_hour = rtc_hour - 12
			rtc_minute = int(offset_time()[4])

			rtc_abs_minutes = rtc_hour * 60 + rtc_minute

			if self.display_hour > 12:
				self.display_hour = self.display_hour - 12
			
			display_abs_minutes = self.display_hour * 60 + self.display_minute

			# find difference
			diff_minutes = rtc_abs_minutes - display_abs_minutes
			
			# 11:59 is 719 minutes, turn over at 11:59 to 0:00 should not trigger a move
			if abs(diff_minutes) >= 719:
				diff_minutes = 0

			# let minute index handle small adjustments
			if not first_set:
				if abs(diff_minutes) <= 3:
					diff_minutes = 0
			else:
				first_set = False
			
			# if diff_minutes is positive, display is behind actual time
			# Figure out the shortest path to move based on diff_minutes
			# Depending on pos/neg, move forward or backward
			# only move if diff_minutes > 1 to account for minute turnover
			# each minute, diff_minutes is 1
			
			if diff_minutes > 1:
				if diff_minutes < 360:
					info(f"diff_minutes 0-360: {diff_minutes} minutes")
					self.minutes_to_sync = diff_minutes
				else:
					info(f"diff_minutes > 360: {720 - diff_minutes} minutes")
					self.minutes_to_sync = diff_minutes - 720
			if diff_minutes < -1:
				if diff_minutes < -360:
					info(f"diff_minutes < -360: {720 + diff_minutes} minutes")
					self.minutes_to_sync = 720 + diff_minutes
				else:
					info(f"diff_minutes -360 - 0: {-diff_minutes} minutes")
					self.minutes_to_sync = diff_minutes




		info("handle_rtc_changes: time synced")


	@exception_handler
	async def advance_minute_hand(self):
		info("advance_minute_hand: running")

		step_length = len(self.step_distribution)
		step_index = 0

		while True:
			
			await time_synced.wait()

			if step_index >= len(self.step_distribution) or step_length != len(self.step_distribution):
				error(f"advance_minute_hand: step_distribution changed to: {self.step_distribution}")
				step_length = len(self.step_distribution)
				step_index = 0
			
			self.stepper.move_forward(checker=None, steps=self.step_distribution[step_index], limit=None)

			# increment step index and loop around
			step_index += 1

			# loop around if step_index exceeds step_length
			# display has moved 1 minute each time this loops around
			# increment self.display_hour and self.display_minute accordingly and save to mqtt

			if step_index >= step_length:
				step_index = 0
				self.display_minute += 1
				if self.display_minute >= 60:
					self.display_minute = 0
					self.display_hour += 1
					if self.display_hour > 12:
						self.display_hour = 1
				
				self.write_display_time.set_state( f"{self.display_hour},{self.display_minute}" )

			await asyncio.sleep(60/step_length)



	# @exception_handler
	# async def advance_minute_hand(self):
	# 	info("advance_minute_hand: running")

	# 	# wait for time sync and saved display to be set (from mqtt)
	# 	while not time_synced.is_set() or self.display_hour < 0 or self.display_minute < 0:
	# 		if self.read_display_time.state != "unset":
	# 			self.display_hour, self.display_minute = self.convert_time(self.read_display_time.state)
				
	# 		info(f"advance_minute_hand: time_synced: {time_synced.is_set()} - mqtt saved time: {self.read_display_time.state} - {self.display_hour}:{self.display_minute}")
			
	# 		await asyncio.sleep(2)
		
	# 	# use mqtt display time if first time through
	# 	self.display_hour, self.display_minute = self.convert_time(self.read_display_time.state)

	# 	info("advance_minute_hand: time synced")
	# 	info(f"advance_minute_hand: saved display: {self.read_display_time.state}")
	# 	error(f"stepper: ms1: {self.stepper.ms1.value()}, ms2: {self.stepper.ms2.value()}, ms3: {self.stepper.ms3.value()}")

	# 	# flag to show we are the first time through the loop
	# 	first_set = True

	# 	# Using array of values to move minute hand
	# 	step_index = 0
	# 	step_length = len(self.step_distribution)

	# 	error(f"advance_minute_hand: step_length: {step_length}")
	# 	error(f"advance_minute_hand: step_distribution: {self.step_distribution}")

	# 	while True:
			
	# 		# wait if not connected to mqtt to save hand locations (don't move hands)
	# 		await mqtt_connected.wait()

	# 		# check if display is in sync with actual time
	# 		# calculate rtc absolute minutes and display absolute minutes

	# 		rtc_hour = int(offset_time()[3])
	# 		if rtc_hour > 12:
	# 			rtc_hour = rtc_hour - 12
	# 		rtc_minute = int(offset_time()[4])

	# 		rtc_abs_minutes = rtc_hour * 60 + rtc_minute

	# 		if self.display_hour > 12:
	# 			self.display_hour = self.display_hour - 12
			
	# 		display_abs_minutes = self.display_hour * 60 + self.display_minute

	# 		# find difference
	# 		diff_minutes = rtc_abs_minutes - display_abs_minutes
			
	# 		# 11:59 is 719 minutes, turn over at 11:59 to 0:00 should not trigger a move
	# 		if abs(diff_minutes) >= 719:
	# 			diff_minutes = 0

	# 		# let minute index handle small adjustments
	# 		if not first_set:
	# 			if abs(diff_minutes) <= 3:
	# 				diff_minutes = 0
	# 		else:
	# 			first_set = False
			
	# 		# if diff_minutes is positive, display is behind actual time
	# 		# Figure out the shortest path to move based on diff_minutes
	# 		# Depending on pos/neg, move forward or backward
	# 		# only move if diff_minutes > 1 to account for minute turnover
	# 		# each minute, diff_minutes is 1
			
	# 		if diff_minutes > 1:
	# 			if diff_minutes < 360:
	# 				info(f"diff_minutes 0-360: {diff_minutes} minutes")
	# 				self.minutes_to_sync = diff_minutes
	# 			else:
	# 				info(f"diff_minutes > 360: {720 - diff_minutes} minutes")
	# 				self.minutes_to_sync = diff_minutes - 720
	# 		if diff_minutes < -1:
	# 			if diff_minutes < -360:
	# 				info(f"diff_minutes < -360: {720 + diff_minutes} minutes")
	# 				self.minutes_to_sync = 720 + diff_minutes
	# 			else:
	# 				info(f"diff_minutes -360 - 0: {-diff_minutes} minutes")
	# 				self.minutes_to_sync = diff_minutes

	# 		# check if minute index triggered and call minute_index_adjust to adjust hands if needed
	# 		# minute_index_adjust adds or subtracts minutes to self.minutes_to_sync
	# 		# just in case there is an adjustment made above at the same time.
	# 		if self.minute_index_state.off_event.is_set():
	# 			self.minute_index_state.off_event.clear()
	# 			self.minute_index_adjust()

	# 		# this may be set above or from clock_setter_handler to move minute hand
	# 		if self.minutes_to_sync != 0:
	# 			info(f"moving minutes: {self.minutes_to_sync}")
	# 			self.minutes_corrected.set_state(self.minutes_to_sync)
	# 			# minutes = abs(self.minutes_to_sync)
	# 			while self.minutes_to_sync != 0:
	# 				if abs(self.minutes_to_sync) > 30:
	# 					if self.minutes_to_sync > 0:
	# 						self.move_minutes(30)
	# 						self.minutes_to_sync -= 30
	# 					else:
	# 						self.move_minutes(-30)
	# 						self.minutes_to_sync += 30
	# 				else:
	# 					self.move_minutes(self.minutes_to_sync)
	# 					self.minutes_to_sync = 0
	# 				# minutes -= 30
	# 				await asyncio.sleep(1)
				
	# 			# make display time match actual time after moving hands
	# 			self.display_hour = rtc_hour
	# 			self.display_minute = rtc_minute

	# 			# force save of display time
	# 			step_index = step_length - 1
				
	# 			# self.minutes_to_sync = 0
	# 			# sync saved_display_time_state and saved_display_time to make sure we don't keep adjusting
	# 			# self.saved_display_time_state.state = self.saved_display_time.state
	# 			# last_minute = -1

	# 		# update the saved display time (clock is still moving as far as we know)
	# 		# wait until after the minute changes (10 seconds) to avoid the rtc update from mqtt
	# 		# if last_minute != offset_time()[4]:
	# 		# 	self.saved_display_time.set_state( f"{str(offset_time()[3])},{str(offset_time()[4])}" )
	# 		# 	last_minute = offset_time()[4]

	# 		self.stepper.move_forward(checker=None, steps=self.step_distribution[step_index], limit=None)

	# 		# increment step index and loop around
	# 		step_index += 1

	# 		# loop around if step_index exceeds step_length
	# 		# display has moved 1 minute each time this loops around
	# 		# increment self.display_hour and self.display_minute accordingly and save to mqtt

	# 		if step_index >= step_length:
	# 			step_index = 0
	# 			self.display_minute += 1
	# 			if self.display_minute >= 60:
	# 				self.display_minute = 0
	# 				self.display_hour += 1
	# 				if self.display_hour > 12:
	# 					self.display_hour = 1
				
	# 			self.write_display_time.set_state( f"{self.display_hour},{self.display_minute}" )

	# 		await asyncio.sleep(60/step_length)
			
			
