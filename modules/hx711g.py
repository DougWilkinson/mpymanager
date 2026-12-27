# hx711g.py

from versions import versions
versions[__name__] = 14

# 12: gemini version (values bouncing between high and low every few seconds)
# 13: revised version to use higher frequency sampling and two-tier averaging
# 14: revised average() to incorporate EMA filter and buffer/trim

from time import sleep_ms
from machine import Pin
import asyncio

from logger import info, debug, error
from system import start, exception_handler

def toggle(p):
	p.value(1)
	p.value(0)

class HX711():
	
	def __init__(self, hxclock_pin=12, hxdata_pin=14, 
			  k=386, offset=0, samples=40, rate_ms=12,
			  min=-100000, max=100000, discard=12 ):
		self.k = k
		self.offset = offset
		self.samples = samples

		self.raw_read_count = 0
		self.rate_ms = rate_ms
		self.discard = discard

		self.min = min
		self.max = max

		self.last_average = 0.0
		self.smoothed_weight = 0.0  # Used for EMA smoothing
		
		self.dataPin = Pin(hxdata_pin, Pin.IN)
		self.pdsckPin = Pin(hxclock_pin, Pin.OUT, value=0)
		
		self.values = [0.0, ] * samples
		self.tare = 0.0
		self.powerup()
		start(self.update_samples)

	def average(self):
		if self.raw_read_count < len(self.values):
			return 0.0

		newcopy = self.values.copy()
		newcopy.sort()

		# Aggressive trim to strip out extremes from high-speed 80Hz sampling
		if self.discard > 0 and len(newcopy) > (2 * self.discard):
			valid_samples = newcopy[self.discard:-self.discard]
		else:
			valid_samples = newcopy

		current_average = sum(valid_samples) / len(valid_samples)
		corrected_weight = current_average - self.tare # (plus apply_weight_multiplier if used)

		# Initialize smoothed weight on first valid read
		if self.smoothed_weight == 0.0:
			self.smoothed_weight = corrected_weight

		# Exponential Moving Average (EMA) filter alpha (lower = heavier smoothing, e.g., 0.15)
		alpha = 0.15
		self.smoothed_weight = (alpha * corrected_weight) + ((1.0 - alpha) * self.smoothed_weight)

		# Round to 1/10th gram precision
		final_value = round(self.smoothed_weight, 1)

		# Hysteresis deadzone: require a slightly firmer delta to flip displayed state
		# This stops the 0.2g bounce when raw numbers hover right on a threshold boundary.
		if abs(final_value - self.last_average) >= 0.15:
			self.last_average = final_value

		return self.last_average
	
	def powerup(self):
		self.pdsckPin.value(0)
		self.powered = True
		sleep_ms(10)

	def isready(self):
		return self.dataPin.value() == 0  # HX711 data line is LOW when ready

	def apply_weight_multiplier(self, weight):
		"""
		Optional non-linearity correction multiplier based on weight.
		Adjust as needed after calibrating against known reference weights.
		"""
		multiplier = 1.0
		return weight * multiplier
	
	def set_tare(self):
		temp_discard = self.discard
		self.discard = 0
		total_sum = 0
		for _ in range(10):
			total_sum += (sum(self.values) / len(self.values))
			sleep_ms(15)
		self.tare = total_sum / 10
		self.discard = temp_discard
		self.last_average = 0.0

	@exception_handler
	async def update_samples(self):
		while True:
			raw = self.raw_read()

			if self.min <= raw < self.max:
				self.raw_read_count += 1
				self.values.append(raw)
				self.values.pop(0)
	
			await asyncio.sleep_ms(self.rate_ms)

	def raw_read(self):
		my = 0
		for idx in range(24):
			toggle(self.pdsckPin)
			data = self.dataPin.value()
			if not idx:
				neg = data
			else:
				my = (my << 1) | data
		
		# 25th pulse sets gain to 128 for channel A
		toggle(self.pdsckPin)
		
		if neg: 
			my = my - (1 << 23)
			
		return (my - self.offset) / self.k