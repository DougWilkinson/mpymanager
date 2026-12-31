# transition_rain.py

from versions import versions

versions[__name__] = 10
# 10: matrix like digital rain transition

import asyncio
import random

from logger import debug
from matrixtools import blend_rgb, display_height, display_width, xy_to_index

debug('transition_rain: loaded')

# transition must take three arguments and return True if successful
async def rain(leds, current_page, next_page) -> bool:

	fps = 10
	decay = 0.72
	twinkle_chance = 0.04
	num_leds = len(leds)

	frame_delay = max(1, int(1000 / fps))

	revealed = [False] * num_leds
	glow = [0.0] * num_leds

	# [head_y, speed, start_delay_frames, finished]
	drops = [
		[
			-1.0,
			random.uniform(0.35, 0.9),
			random.randint(0, 25),
			False,
		]
		for _ in range(display_width)
	]

	HEAD_COLOR = (12, 17, 12)
	TRAIL_COLOR = (0, 17, 1)

	all_drops_done = False
	max_glow = 1.0
	loops = 0

	while not all_drops_done and max_glow >= 0.00001:

		loops += 1

		all_drops_done = True
		max_glow = 0.0

		# 1. Advance each column's raindrop
		for x in range(display_width):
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

				for y in range(max(0, prev_y), min(display_height, curr_y + 1)):
					idx = xy_to_index(x, y)
					#info(f"rd: idx={idx} x={x}, y={y}")
					revealed[idx] = True
					glow[idx] = 1.0

				if curr_y >= display_height:
					drops[x][3] = True

		# 2. Decay glow, apply twinkling, and write frame
		for i in range(num_leds):
			
			if glow[i] > 0.00001:
				glow[i] *= decay
				
				if glow[i] > max_glow:  # noqa: PLR1730
					max_glow = glow[i]

				if glow[i] > 0.15 and random.random() < twinkle_chance:
					g_val = min(1.0, glow[i] + 0.35)
				else:
					g_val = glow[i]

				base_color = next_page[i] if revealed[i] else current_page[i]
				rain_color = HEAD_COLOR if g_val > 0.85 else TRAIL_COLOR
				leds[i] = blend_rgb(base_color, rain_color, g_val)
			else:
				glow[i] = 0.0
				leds[i] = next_page[i] if revealed[i] else current_page[i]

		leds.write()

		await asyncio.sleep_ms(frame_delay)

	# Final exact sync with target_buffer
	#debug(f"rain_display: end: all_drops_done={all_drops_done}, loops={loops}, max_glow={max_glow}")

	# only do final write and buffer update if we actually did a transition
	# TODO: figure out why this is happening!

	# if successful, do a final led.write() with next page
	if loops > 1:
		for i in range(num_leds):
			leds[i] = next_page[i]
		leds.write()
		return True
	
	# if failed, don't update display
	return False
