# transition_blinking_colon.py

from versions import versions

versions[__name__] = 10
# 10: blinking colon for clock transition

import asyncio


# transition must take three arguments and return True if successful
async def blink_colon(leds, current_page, next_page) -> bool:

	for i in range(len(leds)):
		leds[i] = current_page[i]

	leds.write()
	
	await asyncio.sleep(1)

	# clear colon

	leds[122] = (0,0,0) # type: ignore
	leds[125] = (0,0,0) # type: ignore

	leds.write()

	await asyncio.sleep(1)

	return True
