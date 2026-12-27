# steppermotor.py
# mover methods: move_forward(checker, steps), move_backward(checker, steps)

from versions import versions
versions[__name__] = 13
# 10: using webconfig (no hass_setup)
# 11: added limit support for limit switches
# 12: added stepperclock extensions to offload that here
# 13: added option to maintain_enable (don't disable motor after move)

from machine import Pin
import time
from logger import info, error, debug
from device import Device

# checker to complete after max steps
# checker is called after each step to check if the move is complete
class MaxSteps:

	def start(self, max_steps):
		self.steps_moved = 0
		self.max_steps = max_steps
	
	def completed(self):
		if self.steps_moved == self.max_steps:
			return self.max_steps
		self.steps_moved += 1
		return 0
	
class Limit:
	def start(self):
		pass

	# never reaches limit
	def completed(self):
		return 0


## TODO: Fix how limit/checker work with max_steps
## steppermotor does too much? move some of the limit/checker to Cover() ?


class StepperMotor:
	def __init__(self, name=None, enable_pin=4, step_pin=5, dir_pin=6, 
			  	ms1_pin=None, ms2_pin=None, ms3_pin=None, motor_reversed=False,
				delay=1250, backoff_steps=300, max_steps=1000, maintain_enable=False):

		self.enable_pin = Pin(enable_pin, Pin.OUT)
		self.enable_pin.value(1)

		if name:
			self.name = name
			self.delay_us = Device(f"{name}_delay_us", delay)


		# ms1 ms2 ms3
		# 1 1 0 = 1/8 step
		# 0 1 0 = 1/4 step
		# 1 0 0 = 1/2 step
		# 0 0 0 = normal step

		if ms1_pin:
			self.ms1 = Pin(ms1_pin, Pin.OUT)
			self.ms1.off()
		
		if ms2_pin:
			self.ms2 = Pin(ms2_pin, Pin.OUT)
			self.ms2.off()
		
		if ms3_pin:
			self.ms3 = Pin(ms3_pin, Pin.OUT)
			self.ms3.off()
		
		error("steppermotor: ms pins reset to off")

		self.motor_reversed = motor_reversed

		self.dir_pin = Pin(dir_pin, Pin.OUT)
		self.step_pin = Pin(step_pin, Pin.OUT)
		self.limit_pin = None
		self.invert_limit = False
		self.delay = delay
		self.backoff_steps = backoff_steps
		self.max_steps = max_steps
		self.maintain_enable = maintain_enable

	def half_step(self):
		error("steppermotor: set half step")
		if self.ms1:
			self.ms1.on()
		if self.ms2:
			self.ms2.off()
		if self.ms3:
			self.ms3.off()
	
	def quarter_step(self):
		if self.ms1:
			self.ms1.off()
		if self.ms2:
			self.ms2.on()
		if self.ms3:
			self.ms3.off()
	
	def full_step(self):
		if self.ms1:
			self.ms1.off()
		if self.ms2:
			self.ms2.off()
		if self.ms3:
			self.ms3.off()

	def onestep(self):
		self.step_pin.value(1)
		time.sleep_us(self.delay)
		self.step_pin.value(0)
		time.sleep_us(self.delay)
	
	def move_forward(self, checker=None, steps=None, limit=None):
		if self.motor_reversed:
			self.dir_pin.off()
		else:
			self.dir_pin.on()
		self._move(checker, steps, limit)

	def move_backward(self, checker=None, steps=None, limit=None):
		if self.motor_reversed:
			self.dir_pin.on()
		else:
			self.dir_pin.off()
		self._move(checker, steps, limit)

	def _move(self, checker, steps, limit):
		
		if not steps:
			steps = self.max_steps

		# # use MaxSteps as default checker
		# if checker is None:
		# 	checker = MaxSteps()

		# # use Limit as default limit
		# if limit is None:
		# 	limit = Limit()
		
		# start the checker at zero, must provide max thing you are counting
		if checker:
			checker.start(steps)

		# initialize limit check
		if limit:
			limit.start()

		# enable motor		
		self.enable_pin.value(0)

		# perform simple stepper move with no checks/limits
		if not checker and not limit:
			for _ in range(steps):
				self.onestep()
			if not self.maintain_enable:
				self.enable_pin.value(1)
			return

		# Perform stepper move with checker and limit

		info("stepper moving: {} steps".format(steps))

		# keep stepping until checker.completed is non-zero
		while not checker.completed() and not limit.completed():
			self.onestep()
		
		# if timeout or limit checker reached before max steps, back off a little
		if checker.completed() < 0 or limit.completed():
			error("stepper limit or timeout reach: moved: {} steps".format(checker.completed()) )
			info("stepper backing off: {} steps".format(self.backoff_steps) )
			
			# reverse direction and move backoff_steps
			self.dir_pin.value(not self.dir_pin.value())
			checker.start(self.backoff_steps)

			# move until not at limit anymore
			while not checker.completed():
				self.onestep()
			
			debug("stepper backed off: {} steps".format(checker.completed() ) )
		else:
			info("stepper moved: {} steps".format(checker.completed() ) )

		# disable motor
		if not self.maintain_enable:
			self.enable_pin.value(1)
