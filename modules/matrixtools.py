# matrixtools.py

from versions import versions

versions[__name__] = 10
# 10: Toolset for rendering fonts or other LED matrix related functions


from matrix_font import font_width, matrix_font_6x8

# translates the font columns to the correct order for the zig-zag wiring of the matrix strip
# TODO: change to use xy_to_index() instead of this font_xlate list?
font_xlate=[40,41,42,43,44,45,46,47,39,38,37,36,35,34,33,32,24,25,26,27,28,29,30,31,23,22,21,20,19,18,17,16,8,9,10,11,12,13,14,15,7,6,5,4,3,2,1,0]

# All the bottom leds on the matrix strip
bottom_pixels = [240,239,224,223,208,207,192,191,176,175,160,159,144,143,128,127,112,111,96,95,80,79,64,63,48,47,32,31,16,15]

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

# Shift a specific digit on the leds buffer down a row
def shiftdown(buffer, digit):
	for col in range(3):
		for row in range(7):
			#even columns
			buffer[digit*font_width*8 + col*16 + row] = buffer[digit*font_width*8 + col*16 + 1 + row]
			#odd columns
			buffer[digit*font_width *8 + col*16 + 15 - row] = buffer[digit*font_width*8 + col*16 + 14 - row]

	# fill digit buffer with single digit or character
	# digit determines where a number is placed on the matrix display
	# For the clock, we use digits 1,2,3,4 for the four digits of time
	# For text, we use all 5 digits to display text (one character per digit)
	# buffrow specifies which row to start filling in the buffer (used for scrolling)
	# digitrow specifies which row of the digit to start filling in the buffer (also used for scrolling)
	# to fill the entire digit, use buffrow=1 and digitrow=0.

def filldigit(buffer, color, ordnum=32, digit=0, buffrow=0, digitrow=0):
	#buffrow can be negative, c=col, r=row
	achar = matrix_font_6x8[ordnum*6:ordnum*6+6]
	for c in range(font_width):
		for r in range(digitrow, 8-buffrow):
			if ( achar[c] & 1 << r):
				buffer[(digit * 8 * font_width) + font_xlate[r + buffrow - digitrow + (c*8)]] = color
			if not ( achar[c] & 1 << r):
				buffer[(digit * 8 * font_width) + font_xlate[r + buffrow - digitrow + (c*8)]] = (0,0,0)
	return buffer

