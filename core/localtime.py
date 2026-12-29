# localtime.py

import time

from versions import versions

versions[__name__] = 11
# 10: converted to new device and hass
# 11: changed timezone to actual value (was offset to be positive only)

class LocalTime:
	def __init__(self, timezone):
		self.timezone = timezone

	def now(self):
		return time.localtime(time.time() + (self.timezone * 3600) )

local_time = LocalTime(0)

def offset_time(timezone=None):
	if timezone is not None:
		local_time.timezone = timezone
	return local_time.now()
