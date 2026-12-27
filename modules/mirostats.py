# mirostats.py
# USB stick wifi cellular router stats module

from versions import versions
versions[__name__] = 1

import urequests
import time
import json
from system import start, exception_handler, config
from logger import debug, info, error
from device import Device
from events import wifi_connected
import asyncio

"""
Sample response for network usage stats:
>>> r=urequests.get(url)
>>> r
<Response object at 3c1b8bd0>
>>> r.text
'{"statistics":{"duration":106847,"total_duration":106847,"rx_bytes":7030231,"tx_bytes":12657924,"rx_tx_bytes":19688155,"error_bytes":0,"total_rx_bytes":7030231,"total_tx_bytes":12657924,"total_rx_tx_bytes":19688155,"total_error_bytes":0}}'

"""
network_usage_url_fstring = "http://mobile.router/api.cgi?path=statistics&method=stat_get_common_data&timeout=20&_={timestamp}"

class MiroStats:
	def __init__(self, name, poll_sec=3600):
		self.network_usage_total = Device(name + "_usage_total", "0", "bytes" )
		self.network_usage_rx = Device(name + "_usage_rx", "0", "bytes" )
		self.network_usage_tx = Device(name + "_usage_tx", "0", "bytes" )
		self.name = name
		self.poll_sec = poll_sec
	
		# only start if we're on the mobile router
		if config.wifi_ssid == "MobileRouter-25A1":
			start(self.network_usage_handler)
	
	@exception_handler
	async def network_usage_handler(self):
		info("network_usage_handler for: {} - running".format(self.name) )

		last_rx = 0
		last_tx = 0
		last_total = 0


		while True:
			# read stats
			for i in range(4):
				url = network_usage_url_fstring.format(timestamp=int(time.time() * 1000) )
				r = urequests.get(url)
				try:
					j = json.loads(r.text)
					self.network_usage_total.set_state( str( int( j['statistics']['total_rx_tx_bytes'] / 1000000 ) ) )
					self.network_usage_rx.set_state( str( int( j['statistics']['total_rx_bytes'] / 1000000 ) ) )
					self.network_usage_tx.set_state( str( int( j['statistics']['total_tx_bytes'] / 1000000 ) ) )
					rx_per_sec = (int(self.network_usage_rx.state) - last_rx ) / self.poll_sec
					tx_per_sec = (int(self.network_usage_tx.state) - last_tx ) / self.poll_sec
					total_per_sec = (int(self.network_usage_total.state) - last_total ) / self.poll_sec
					last_rx = int(self.network_usage_rx.state)
					last_tx = int(self.network_usage_tx.state)
					last_total = int(self.network_usage_total.state)
					info(f'rx: {rx_per_sec} bytes/s, tx: {tx_per_sec} bytes/s, total: {total_per_sec} bytes/s')
					info(f'rx: {self.network_usage_rx.state} MB, tx: {self.network_usage_tx.state} MB, total: {self.network_usage_total.state} MB')
					break
				except ValueError:
					error("network_usage_handler: Error processing: {} - try# {i}".format(r.text) )
					await asyncio.sleep(15)

			info(f'network_usage_handler: sleeping {self.poll_sec} seconds')
			await asyncio.sleep(self.poll_sec)
