# page_clock.py

from versions import versions

versions[__name__] = 10
# 10: Clock page for matrix display

from events import time_synced
from localtime import offset_time
from logger import debug, info
from matrixtools import convert_time, display_height, display_width, filldigit


class ClockPage:
	
	def __init__(self, normal_color=(0,1,1), warning_color=(1,0,0)):
		self.normal_color = normal_color
		self.warning_color = warning_color
		info(f'clockpage: loaded colors: normal={normal_color}, warning={warning_color}')
		self.buffer=[ (0,0,0) ] * (display_width * display_height)
		self.last_minute = -1

	def update(self):

		ot = offset_time()
		minute = ot[4]

		if self.last_minute == minute:
			debug(f"update_time_buffer: same min = ({minute})" )
			return
					
		debug(f"update_time_buffer: to {ot[3]}:{ot[4]:02d}" )
		self.last_minute = minute

		hour = ot[3]

		if not time_synced.is_set():
			color = self.warning_color
		else:
			color = self.normal_color

		# update display with current time
		digit_ordinals = convert_time(hour, minute)

		for d in range(4,-1,-1):
			# render time digits
			filldigit(self.buffer, color, ordnum=digit_ordinals[4-d],digit=d, buffrow = 1, digitrow=0)

		# colon always on here
		# if you want a blinking colon, turn it off as a transition
		self.buffer[122] = color # type: ignore
		self.buffer[125] = color # type: ignore


