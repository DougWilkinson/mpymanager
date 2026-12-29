# timesync.py

from versions import versions

versions[__name__] = 10
# 10: new time sync module to just set time from ntp

import asyncio

import ntptime
from events import config_changed, time_lost, time_synced, wifi_connected
from logger import error, info
from system import config, exception_handler, start


@exception_handler
async def ntp_handler():
	info("ntp_handler: running" )
	
	ntp_update_attempts = 0

	while True:
		
		await wifi_connected.wait()

		if not config.ntp_servers:
			error("ntp_handler: no NTP servers configured, waiting for config change" )
			await config_changed.wait()
			continue

		# If no interval set, use default of 5 minutes
		interval = int(config.ntp_interval) if config.ntp_interval else 300
		
		success = False

		for host in range(len(config.ntp_servers)):
			
			# use hosts in order
			if config.ntp_servers[host] != ntptime.host:
				ntptime.host = config.ntp_servers[host]
				
			try:
				ntptime.settime()
				success = True
				break
			except OSError as e:
				error(f"ntp_handler: OS error: {e} trying: {ntptime.host}" )
				await asyncio.sleep(1)
		
		if success:
			ntp_update_attempts = 0
			time_synced.set()
			time_lost.clear()
		else:
			ntp_update_attempts += 1
			error(f"ntp_handler: failed to reach any NTP servers (attempts: {ntp_update_attempts})" )
		
		if ntp_update_attempts > 3:
			time_lost.set()
			time_synced.clear()
			error(f"ntp_handler: time_sync lost after {ntp_update_attempts * interval} seconds" )
			
		await asyncio.sleep(interval)

start(ntp_handler)