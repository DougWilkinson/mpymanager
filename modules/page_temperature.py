# page_mqtt_text.py

from versions import versions

versions[__name__] = 10
# 10: Text page for matrix display

from device import Device
from logger import debug, error, info
from matrixtools import display_height, display_width, filldigit
from system import exception_handler, start


class Text:
	
	def __init__(self, name, normal_color=(0,0,1), warning_color=(1,0,0)):
		self.normal_color = normal_color
		self.warning_color = warning_color
		info(f'page_mqtt_text: using colors: normal={normal_color}, warning={warning_color}')
		self.buffer=[ (0,0,0) ] * (display_width * display_height)

		self.text = Device(name + "_text", state="")
		self.text.set_state("00'F random")
		self.text.needs_publishing.clear()
		self.display_text = "00'F"
		self.last_display_text = ""

		start(self.handle_update)

	def update(self):

		# render text buffer with current display_text
		
		if self.last_display_text == self.display_text:
			#debug(f"update_text_buffer: same = '{self.display_text}'" )
			return
		
		debug(f"page_mqtt_text: changed to '{self.display_text}'" )
		self.last_display_text = self.display_text
		
		buffer_index = len(self.display_text) - 1
		for digit in self.display_text:
			filldigit(self.buffer, self.normal_color, ord(digit), digit=buffer_index, buffrow=1)
			buffer_index -= 1
	
	@exception_handler
	async def handle_update(self):
		info("page_mqtt_text: handle_update: running")

		async for _ , ev in self.text.q: # type: ignore
			
			# sanitize text using first word up to 5 characters
			try:
				# take first value in string and add padding
				padded = f'     {str(ev).split(" ")[0][-5:]}'
				
				# use only five characters
				self.display_text = padded[-5:]
				debug(f"page_mqtt_text: updated to: '{self.display_text}'" )

			except Exception as e:  # noqa: BLE001
				error(f"page_mqtt_text: error parsing: '{ev}' - {e}" )
				self.display_text = "Error"

