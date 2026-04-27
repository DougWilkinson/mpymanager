# aconsole.py

from nicegui import ui, app, Client

# used for pausing console output in /console
import httpx

import asyncio
import threading
import subprocess
import re
import time
import pathlib
from datetime import datetime
from mqttconnector import MQTTConnector
import sys, os

from update import update_device

def pflush(*args):
	print(*args, flush=True)

settings_path = "/mmdata"
if settings_path not in sys.path:
	sys.path.append(settings_path)

import settings

mqtt_connectors = {}

for connector, details in settings.mqtt_servers.items():
	mqtt_connectors[connector] = MQTTConnector(details)

# used to track which connector is being displayed on the main device table
# and also build the buttons to switch between them

connector_list = []

# Build connector list based on size or default if specified
def build_connector_list(default=None):

	global connector_list
	connector_list.clear()

	last_length = 0
	
	for connector_name, connector_object in mqtt_connectors.items():

		# find the largest list if no default specified and add to beginning
		if not default and len(connector_object.devices) > last_length:
			last_length = len(connector_object.devices)
			connector_list.insert(0, connector_name)
			continue
		
		# If default is specified, add it to beginning of list
		if connector_name == default:
			connector_list.insert(0, connector_name)
			continue

		# append to end of list if not default or not largest
		connector_list.append(connector_name)

	pflush(f"new connector_list: {connector_list}")

# Build initial connector list
build_connector_list()

	
device_password = os.environ.get("CONSOLE_PASSWORD", "")

waitfor_continue = threading.Event()


attributes = {"freq": 80.0, 
			  "rgblight": 3, 
			  "mac": "ecfabc281b13", 
			  "flag": 3, 
			  "ledclock": 3, 
			  "device": 3, 
			  "core": 3, 
			  "hostname": "toyclock", 
			  "ipv4": "192.168.1.165", 
			  "toyclock": 3, 
			  "hass": 3, 
			  "main": 3, 
			  "mysecrets": ""}


style_sheet = '''
	<style>
	.ag-theme-balham {
		--ag-foreground-color: rgb(126, 46, 132);
		--ag-background-color: rgb(249, 245, 227);
		--ag-header-foreground-color: rgb(204, 245, 172);
		--ag-header-background-color: rgb(209, 64, 129);
		--ag-odd-row-background-color: rgb(0, 0, 0, 0.03);
		--ag-header-column-resize-handle-color: rgb(126, 46, 132);

		--ag-font-size: 18px;
		--ag-font-family: monospace;
	}
	</style>
	'''


row_data = ["loading...","",""]

# output = []

def local_time():
	return time.strftime("%Y/%m/%d-T%H:%M:%S",time.localtime())

# def call_check_output(command, thread_done):
# 	global output

# 	for i in range(3):
# 		try:
# 			output.insert(0, (subprocess.check_output(command) ) )
# 			break
# 		except subprocess.CalledProcessError as e:
# 			pflush("retry: {}: ".format(i+1), command)
# 			output.insert(0, "error" )

# 	thread_done.set()

# async def outsource_function(command, logger=None):
# 	global output
# 	thread_done = asyncio.Event()

# 	if logger:
# 		logger.push("outsource_function: command: {}".format(command))

# 	pflush("outsource_function: command: {}".format(command))
	
# 	process = threading.Thread(target=call_check_output, args=(command, thread_done))
# 	process.start()

# 	await thread_done.wait()

###########################################
## LAUNCHPAD
###########################################

@ui.page('/launchpad/{mac_server}')
async def launchpad(mac_server, client: Client):
	mac_address = mac_server.split(".")[0]
	details = mqtt_connectors[connector_list[0]].devices[mac_server]

	pflush("{}: loading launchpad".format(mac_address))

	ui.page_title(mac_address)

	with ui.button_group():
		if "ipv4" in details:
			open_config = ui.button(f"open: http://{details['ipv4']}", on_click=lambda: ui.navigate.to("http://{}".format(details['ipv4']) ) )
		if "hostname" in details:
			open_config = ui.button(f"open: http://{details['hostname']}", on_click=lambda: ui.navigate.to("http://{}".format(details['hostname']) ) )

	log = ui.log(max_lines=50).classes('h-screen').style('white-space: pre-wrap')



	keys_sorted = sorted(details.keys())

	for k in keys_sorted:
		v = details[k]
		log.push("{}: {}".format(k,v))





###########################################
## ESP32 proxy for SSE messages
###########################################
	


async def sse_proxy(hostname: str, queue: asyncio.Queue):
	# Authenticate with ESP32 (password only) and stream /tail_console into queue.

	pflush("sse_proxy: setting up: {}".format(hostname))

	login_url = f"http://{hostname}/"
	sse_url = f"http://{hostname}/tail_console"

	timeout = httpx.Timeout(connect=10, read=130, write=130, pool=130)
	
	while True:
		try:
			pflush("sse_proxy: connecting to: {}".format(hostname))
			await queue.put(f"[INFO] Starting proxy connection to: {hostname}")
			
			async with httpx.AsyncClient(timeout=timeout) as client:
				# 1) Authenticate with password only
				pflush("sse_proxy: authenticating to: {}".format(hostname))
				resp = await client.post(
					login_url,
					data={"password": device_password},
					follow_redirects=True,
				)
				if resp.status_code != 200:
					pflush("sse_proxy: login failed for: {}".format(hostname))
					await queue.put(f"[ERROR] Login failed for {hostname}: {resp.text}")
					return

				# 2) Connect to SSE with session cookie
				pflush("sse_proxy: starting sse stream to: {}".format(hostname))
				async with client.stream("GET", sse_url) as response:
					if response.status_code != 200:
						pflush("sse_proxy: SSE connection failed for: {}".format(hostname))
						await queue.put(f"[ERROR] SSE connection failed: {response.status_code}")
						return

					pflush("sse_proxy: handling responses for: {}".format(hostname))
					async for raw_line in response.aiter_lines():
						#pflush("raw_line: ", raw_line)
						if raw_line.startswith("data: "):
							msg = raw_line[6:]  # strip "data: "
							await queue.put(msg)
		
		except httpx.ReadTimeout:
			pflush("sse_proxy: read timeout for: {}".format(hostname))
			await queue.put(f"[ERROR] Read timeout")
			await asyncio.sleep(1)

		except Exception as e:
			pflush("sse_proxy: exception for: {}: {}".format(hostname, e))
			await queue.put(f"[ERROR] Lost connection to {hostname}: {e}")
			await asyncio.sleep(1)

async def generate_text(log_area):
	for i in range(100):
		log_area.push("This is line {}".format(i))
		await asyncio.sleep(.5)







async def reboot_nodes(rows):

	# NODE REBOOTS
	for each_row in rows:
		# if each_row['status'] != "online":
		# 	pflush(f"update: skipping offline node: {each_row['hostname']}")
		# 	continue

		hostname = each_row['hostname']
		pflush(f"reboot_node: {hostname}")

		login_url = f"http://{hostname}/"
		reboot_url = f"http://{hostname}/reboot"

		timeout = httpx.Timeout(connect=10, read=10, write=10, pool=10)
		
		try:
			async with httpx.AsyncClient(timeout=timeout) as client:
				# 1) Authenticate with password only
				pflush("reboot_node: authenticating to: {}".format(hostname))
				resp = await client.post(
					login_url,
					data={"password": device_password},
					follow_redirects=True,
				)
				if resp.status_code != 200:
					pflush("reboot_node: login failed for: {}".format(hostname))
					ui.notify(f'{hostname} - login failed', type='negative')
					return

				# 2) Reboot node
				pflush("reboot_node: sending reboot request to: {}".format(hostname))
				resp = await client.get(reboot_url)
				if resp.status_code != 200:
					pflush("reboot_node: failed for: {}".format(hostname))
					ui.notify(f'{hostname} - reboot request failed', type='negative')
					return

				pflush("reboot_node: rebooted: {}".format(hostname))
				ui.notify(f'{hostname} - reboot success!', type='positive')
		
		except Exception as e:
			pflush(f"reboot_node: {hostname}: exception: {e}")
			ui.notify(f'{hostname} - Exception! - {e}', type='warning')
			return









# ChatGPT generated code (denser and alignment fixed)
@ui.page('/update')
async def update(client: Client):

	await ui.context.client.connected()
	rows = app.storage.tab['selected_nodes']

	with ui.column().classes('h-screen w-full overflow-hidden gap-0 space-y-0'):
		# HEADER
		ui.label(f'Updating started: {local_time()}').classes(
			'px-4 py-2 bg-gray-200 w-full shrink-0 text-2xl font-bold'
		)

		# NODE UPDATES
		for row in rows:
			# if row['status'] != "online":
			# 	pflush(f"update: skipping offline node: {row['hostname']}")
			# 	continue

			hostname = row['hostname']
			ip_address = mqtt_connectors[connector_list[0]].devices[row['mac']]['ipv4']
			mac_address = row['mac'].split('.')[0]
			password = os.environ.get('CONSOLE_PASSWORD', '')

			# ---- per-node container (compact) ----
			# container that holds ALL rows
			with ui.column().classes('w-full gap-0 space-y-0'):

				# ONE NODE ROW (no column!)
				with ui.element('div').classes('w-full q-ma-none q-pa-none'):

					with ui.row().classes(
						'w-full items-center gap-0 q-ma-none q-pa-none q-mb-none'
					):
						toggle_btn = ui.button(
							hostname,
							icon='expand_more'
						).props(
							'flat dense no-caps'
						).classes(
							'text-left leading-tight q-ma-none q-pa-none q-mb-none'
						).style(
							'width: 14rem; min-height: 0;'
						)

						progress_bar = ui.linear_progress().props(
							'dense size=10px'
						).classes(
							'flex-1 q-ma-none q-mb-none'
						)

						status_button = ui.button(
							"--------",
						).props(
							'flat dense no-caps'
						).classes(
							'text-left leading-tight q-ma-none q-pa-none q-mb-none'
						).style(
							'width: 14rem; min-height: 0;'
						)

					log_area = ui.log().classes(
						'w-full hidden overflow-auto text-xs font-mono bg-black text-green-400 q-ma-none'
					).style(
						'padding: 0.25rem; max-height: 200px;'
					)
					log_area.set_visibility(False)

				# toggle handler (closure-safe)
				def make_toggle(log=log_area, btn=toggle_btn):
					def toggle():
						visible = not log.visible
						log.set_visibility(visible)
						btn.props(
							'icon=expand_less' if visible else 'icon=expand_more'
						)
					return toggle

				toggle_btn.on('click', make_toggle())

				# initial log line
				log_area.push(f'Updating: {hostname} - {mac_address}')

				threading.Thread(
					target=update_device,
					kwargs={
						'hostname': hostname,
						'ip_address': ip_address,
						'password': password,
						'log_area': log_area,
						'progress_bar': progress_bar,
						'status_button': status_button,
					},
					daemon=True,
				).start()

		# FOOTER
		ui.label('').classes('px-4 py-2 bg-gray-200 w-full shrink-0')

		await client.disconnected()









@ui.page('/cmd/{hostname}')
async def console_cmd(hostname: str, client: Client):

	cmd_url = f"http://{hostname}/cmd/"

	timeout = httpx.Timeout(connect=10, read=130, write=130, pool=130)
	

	async def on_send(cmd):
		pflush("on_send: cmd: {}".format(cmd))
		async with httpx.AsyncClient(timeout=timeout) as client:
			r = await client.get(cmd_url + cmd)
			pflush("on_send: response: {}".format(r.text))
			log_area.value += r.text + "\n"
		
	# hostname = hostkey.split(".")[0]
	# mac_address = hostkey.split(".")[1]
	
	ui.button("Send").on('click', lambda: on_send(cmd_to_send.text) )
	ui.input(label="Repl command", on_change=lambda e: cmd_to_send.set_text(e.value)  )
	cmd_to_send = ui.label()

	with ui.column().classes('h-screen w-full overflow-hidden'):

		# LOG (fills remaining space)
		#log_area = ui.log().style('white-space: pre-wrap !important; word-break: break-word !important;' )

		log_area = ui.textarea( value='').props('readonly autogrow').classes('flex-1 w-full font-mono text-lg')

		# FOOTER (fixed height at bottom)
		ui.label('').classes(
			'p-4 bg-gray-200 w-full shrink-0'
		)







state = {"nodename": "sse_task" }

@ui.page('/console/{action}/{hostkey}/{webconfig}')
async def console_page(action, hostkey, webconfig, client: Client):
	
	hostname = hostkey.split(".")[0]
	mac_address = hostkey.split(".")[1]
	webconfig = int(webconfig)

	pflush("{}: console: action: {}, hostname: {}, mac_address: {}".format(local_time(), action, hostname, mac_address))
	pflush(f"sse_tasks: {state}")

	await ui.context.client.connected()

	rows = app.storage.tab['selected_nodes']


	# for row in rows:
	# 	if 'node' in row and row['node'] == hostname:
	# 		mac_address = row['mac']
	# 		break

	# if not mac_address:
	# 	ui.notify("FATAL: no mac address for node {} in rows? Unexpected Error!".format(hostname))
	# 	return

	# used to signal exit from console for classic netrepl
	user_exit = asyncio.Event()

	#ui.label(f"Console for {hostname}").classes("text-lg font-bold")
	
	# previous AI generated values
	#log_area = ui.log(max_lines=200).classes("w-full h-96")
	
	#log_area = ui.log(max_lines=500).classes('h-full').classes('text-2xl').classes('monospace')
	
	paused = {"value": False}
	buffer = []  # will hold lines while paused

	def toggle_pause():
		paused["value"] = not paused["value"]
		if paused["value"]:
			btn.text = hostname + " - PAUSED"
		else:
			btn.text = hostname + " - press to Pause"
			# flush buffered lines into log
			for line in buffer:
				log_area.push(line)
			buffer.clear()

	#btn = ui.button("Pause", on_click=toggle_pause).classes("mt-2")

	with ui.column().classes('h-screen w-full overflow-hidden'):
		# HEADER (fixed height)
		btn = ui.button(hostname + " - press to Pause", on_click=toggle_pause).classes(
			'p-4 bg-gray-200 w-full shrink-0' ).classes('text-3xl font-bold')

		# LOG (fills remaining space)
		log_area = ui.log().classes(
			'flex-1 w-full overflow-auto text-lg font-bold monospace'
		).style('padding-bottom: 1rem;')

		# FOOTER (fixed height at bottom)
		ui.label('').classes(
			'p-4 bg-gray-200 w-full shrink-0'
		)

	log_area.push("{}: [INFO] Starting: {}".format(local_time(), action))


	# for webconfig devices only, console is done here and not in netrepl
	pflush("console: webconfig console opened for: {}".format(hostname))

	# check for existing sse_task in state
	if state.get(hostname):
		pflush(f"console: existing sse_task found for: {hostname} - task: {state[hostname]}")
		state[hostname].cancel()
		state.pop(hostname)

	# Start http console using webconfig
	#ui.navigate.to("/console_start/{}".format(hostname), new_tab=True)

	q = asyncio.Queue()

	sse_task = asyncio.create_task(sse_proxy(hostname, q))
	pflush(f"console: sse_task started for: {hostname} - adding to state as task: {sse_task}")

	# add sse_task to state
	state[hostname] = sse_task

	async def reader():
		while True:
			line = await q.get()
			if paused["value"]:
				buffer.append(line)
				continue
			log_area.push(line)

	reader_task = asyncio.create_task(reader())
	pflush(f"console: reader_task started for: {hostname} as task: {reader_task}")

	await client.disconnected()
	
	pflush("console: client disconnected, cleaning up tasks for: {}".format(hostname))

	sse_task.cancel()
	await asyncio.sleep(3)
	if sse_task.cancelled():
		pflush(f"console: sse_task confirmed cancelled for: {hostname} - removing task: {sse_task} from state")
		state.pop(hostname)
	else:
		pflush(f"console: sse_task not cancelled for: {hostname} - task: {sse_task}")

	reader_task.cancel()

	await asyncio.sleep(3)
	if reader_task.cancelled():
		pflush(f"console: reader_task confirmed cancelled for: {hostname} - removing task: {reader_task} from state")
	else:
		pflush(f"console: reader_task not cancelled for: {hostname} - task: {reader_task}")

	pflush("console: Page closed for: {}".format(hostname))

###########################################
## MAIN TABLE
###########################################

@ui.page('/')
def mqtt_nodelist():
	pflush('home page opened - mqtt_nodelist')

	#ui.add_head_html('<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">')

	ui.add_head_html('''
	<style>
	@keyframes blink {
	0%   { opacity: 1; }
	50%  { opacity: 0; }
	100% { opacity: 1; }
	}
	.status-blink {
	animation: blink 500ms infinite;
	}
	</style>
	''')


	ui.add_body_html(style_sheet)
	# dark = ui.dark_mode()
	# dark.enable()

	# Called every 3 seconds to check for changes to the table data
	@ui.refreshable
	def update_rows(update_grid=True):

		# always display the first connector in the list
		# if button selected to change connector, then it will switch that connector to position 0
		mqtt_nodes = mqtt_connectors[connector_list[0]].devices
		last_table = row_data.copy()
		#pflush(last_table)

		row_data.clear()

		name2mac_index = {}
		sorted_node_names = []

		for mac, node in mqtt_nodes.items():
			#pflush(f"mac: {mac}, node: {node}")

			if 'hostname' not in node:
				pflush(f"!!!!!!! hostname not in node: {node} mac {mac}")
				continue

			unique_name = node['hostname'] + "." + mac
			#pflush(f"unique_name: {unique_name}")
			if unique_name in sorted_node_names: 
				continue

			sorted_node_names.append(unique_name)
			name2mac_index[unique_name] = mac

		sorted_node_names.sort()

		#for mac, node in mqtt_nodes.items():
		for node_name in sorted_node_names:
			mac = name2mac_index[node_name]
			node = mqtt_nodes[mac]
			#pflush("node: {}".format(node))
			# hostname = node.get('hostname', "cubeclock")
			hostname = node.get('hostname', "")
			build = node.get('platform', "")
			chip = "unknown"
			platform = ""

			if build:
				if "ESP32S3" in build:
					if "SPIRAM" in build:
						platform = "3d"
					else:
						platform = "3m"
				elif "ESP32S2" in build:
					platform = "2m"
				elif "ESP32" in build:
					platform = "32"

			# total_mem = node.get('memory', 0)
			#pflush(f"{hostname}: {node} {total_mem} {chip} {build} {platform}")
			# if total_mem:

			# 	if total_mem > 1000000:
			# 		platform = "{}({:.0f}M) {}".format(chip, total_mem / 1000000, build)
			# 	else:
			# 		platform = "{}({:.0f}K) {}".format(chip, total_mem / 1000, build)

			last_restart = node.get('last_restart', "")

			uptime = "?"
			
			if last_restart:

				# only calculate days passed if it is a valid date
				# otherwise, a reboot just happened
				if '1999' in last_restart:
					uptime = "?"
				else:
					input_format = "%Y/%m/%d-T%H:%M:%S"
					target_datetime = datetime.strptime(last_restart, input_format)

					now = datetime.now()
					delta = now - target_datetime
					days_passed = delta.days
					hours_passed = delta.seconds // 3600

					time_str = target_datetime.strftime("%H:%M")

					uptime = "{}d".format(days_passed)

			mpy = node.get('mpy', "?.??.0")[0:4]

			signal = node.get('signal', 0)
			reboots = node.get('reboots', 0)

			try:
				server = node['mysecrets']
			except KeyError:
				try:
					server = node['server']
				except KeyError:
					server = "n/a"
			
			status = node.get('status', "unknown")

			webconfig = node.get('webconfig', "")

			row_data.append( {"node": node_name,
					"hostname": hostname, 
					"mac": mac, 
					"status": status,
					"webconfig": webconfig,
					"server": server,
					"mpy": mpy,
					"signal": signal,
					"reboots": reboots,
					"uptime": uptime,
					"platform": platform
					} )

		#pflush(row_data)
		
		# for device in pathlib.Path('/dev').glob('tty[UA][SC][BM]*'):
		# 	timestamp = datetime.datetime.fromtimestamp(device.stat()[7])
		# 	row_data.append( {"node": "/dev/" + device.name , "mac": timestamp.strftime("%m/%d %H:%M:%S"), "status": "", "server": "" } )

		if update_grid and last_table != row_data:
			#pflush(f"updating grid - {row_data} ")
			#grid.update()
			ui.navigate.to("/")
			#grid.run_grid_method('autoSizeAllColumns')


	async def connector_button_select_handler(button: ui.button):
		global connector_list

		pflush(f"connector button clicked: {button.text} before update {connector_list}")

		await ui.context.client.connected()

		build_connector_list(default=button.text)

		pflush(f"connector button clicked: {button.text} after update {connector_list}")
		update_rows()
		return


	# Called when a console related action button is clicked
	# reboot, update, console, mqttserver
	async def main_button_handler(button: ui.button):
		pflush(f"main page button clicked: {button.text}")
		
		action = button.text
		connector = connector_list[0]
		
		await ui.context.client.connected()

		rows = await grid.get_selected_rows()

		if not rows:
			return
		
		pflush(rows)
		
		app.storage.tab.update({'selected_nodes': rows})
		pflush(app.storage.tab)
	
		if action == "update":
			ui.navigate.to("/update", new_tab=True)
			return

		if action == "reboot":
			await reboot_nodes(rows)
			return
		
		for row in rows:
			hostname = row['node']
			mac_address = hostname.split(".")[1]
			webconfig = str(row['webconfig'])
			if not webconfig:
				webconfig = "0"
			
			# if row['status'] == "online":
			if  action == "console":
				ui.navigate.to("/console/{}/{}/{}".format(action, hostname, webconfig), new_tab=True)
				pflush(f"Returned from navigate.to for: {hostname}")

			if action == "shutdown":

				mqtt_connectors[connector].shutdown_node(mac_address)
				ui.notify("shutdown: {} ".format(hostname) )

			# remove mqtt config and sensor
			# homeassistant/sensor/esp/ecfabc281b13/config
				
			# hostname is hostname.mac_addr.server_name
			if action == "remove":
				mqtt_connectors[connector].remove_node(mac_address)				
				ui.notify("removed: {}".format(hostname) )

	# async def output_selected_rows():
	# 	rows = await grid.get_selected_rows()
	# 	if rows:
	# 		for row in rows:
	# 			detail = mqtt_nodes[row['mac']]
	# 			ui.notify(detail)
	# 	else:
	# 		ui.notify('No rows selected.')


	# refresh mqtt node list completely
	async def reload_mqtt():
		for connector_name, connector_object in mqtt_connectors.items():
			connector_object.refresh_devices()


	def reload_nodes():
		exit(1)

	with ui.button_group():
		#ui.link('console', "/console", new_tab=True)
		ui.button('console', on_click=lambda e: main_button_handler(e.sender)).style('font-size: 14px; width: 80px; height: 10px;')
		ui.button('update', on_click=lambda e: main_button_handler(e.sender)).style('font-size: 14px; width: 80px; height: 10px;')
		ui.button('reboot', on_click=lambda e: main_button_handler(e.sender)).style('font-size: 14px; width: 80px; height: 10px;')
		ui.button('shutdown', on_click=lambda e: main_button_handler(e.sender)).style('font-size: 14px; width: 80px; height: 10px;')
		ui.button('remove', on_click=lambda e: main_button_handler(e.sender)).style('font-size: 14px; width: 80px; height: 10px;')
		ui.button('resize', on_click=lambda e: grid.run_grid_method('autoSizeAllColumns') ).style('font-size: 14px; width: 80px; height: 10px;')

	with ui.button_group():
		count = 0
		
		with ui.row():
			for device in connector_list:
				# skip current table
				if count == 0:
					ui.label(f"Showing: {device}").style('font-weight: bold; font-size: 22px; width: 240px; height: 10px;')
					count += 1
					continue
				ui.button(device, on_click=lambda e: connector_button_select_handler(e.sender)).style('font-size: 14px; width: 120px; height: 10px;')

	ui.timer(3, update_rows)


	def icon_renderer(params):
		"""Custom cell renderer to display an icon based on cell value."""
		if params.value == 'online':
			return '<i class="fa fa-check-circle text-green-500"></i>'
		
		if params.value == 'offline':
			return '<i class="fa fa-times-circle text-red-500"></i>'
		
		return '<i class="fa fa-times-circle text-blue-500"></i>'
		
	# column_defs = [
	# 	{'headerName': 'Status', 'field': 'status', 'cellRenderer': icon_renderer},
	# 	{'headerName': 'Name', 'field': 'name'},
	# ] 

	# 'hide': False, 'hide': True 
	# useful icons: ⚠️✅ ❌ ⚠️ ℹ️ ⛔ 🔴 🟢 🟡 🔵 ☑️ ⬜ ⬛ ✔ ✖ ❗ ❓⏰️

	column_data = [
		{'headerName': 'Hostname', 'field': 'hostname',
		'checkboxSelection': True, 'headerCheckboxSelection': True, 'width': 270},

		{'headerName': 'Node', 'field': 'node', 'width': 95, 'hide': True},

		{
			'headerName': 'St',
			'field': 'status',
			'width': 80,

			':valueFormatter': '''
				(params) =>
					params.value === "online"    ? "✅" :
					params.value === "wdt"       ? "⏰️" :
					params.value === "shutdown"  ? "💤" :
					params.value === "degraded"  ? "⚠️" :
					params.value === "offline"   ? "❌" :
					params.value === "critical"  ? "⛔" :
					"❓"
			''',

			'cellClassRules': {
				'status-blink': 'x === "degraded" || x === "offline" || x === "critical"'
			}
		},


		{'headerName': 'WC', 'field': 'webconfig', 'width': 95},
		{'headerName': 'up', 'field': 'uptime', 'width': 140},
		{'headerName': 'db', 'field': 'signal', 'width': 100},
		{'headerName': 'RB', 'field': 'reboots', 'width': 95},
		{'headerName': 'Server', 'field': 'server'} ]
	
	update_rows(update_grid=False)

	grid = ui.aggrid( {'columnDefs': column_data,
		#'autoSizeStrategy': 'fitCellContents',
		'rowData': row_data,
		'rowSelection': 'multiple',
		'rowHeight': 22,
	} ).classes('h-[1500px]' )

	ui.button('Reload MQTT', on_click=reload_mqtt)

	def handle_cell_click(event):
		# event.args['data'] has the row data (even if sorted in the gui)
		# row_index is the row selected based on the gui order and may not match the grid.options['rowData']
		# so use the event.args data for handling this
		#pflush(event.args)
		col = event.args['colId']
		#row_index = event.args['rowIndex']
		#pflush(f"col: {col}, row: {row_index}")
		#row_data = grid.options['rowData'][row_index]
		#pflush(f'row_data: {row_data}')
		row_data = event.args['data']
		#detail = mqtt_nodes[row_data['mac']]
		mac_address = row_data['mac']
		ui.navigate.to(f"/launchpad/{mac_address}", new_tab=True)

		#ui.notify(detail)

	grid.on('cellClicked', handle_cell_click)


@ui.page('/test')
async def test(client: Client):
	pflush('preparing')
	await client.connected()
	pflush('connected')
	#ui.context.client.page_container.default_slot.children[0].props(':style-fn="o => ({ height: `calc(100vh - ${o}px)` })"')
	#ui.context.client.content.classes('h-full')
	#log = ui.log(max_lines=500).classes('text-lg').classes('monospace')

	log = ui.log(max_lines=5).classes('text-1xl').classes('monospace bold')
	log.push("1xl monospace")
	log = ui.log(max_lines=5).classes('text-2xl').classes('monospace')
	log.push("2xl monospace")
	log = ui.log(max_lines=5).classes('text-lg font-bold monospace')
	log.push("text-lg font-bold monospace")

	# with ui.dialog() as dialog, ui.card():
	# 	ui.label('Are you sure?')
	# 	with ui.row():
	# 		ui.button('Yes', on_click=lambda: dialog.submit('Yes'))
	# 		ui.button('No', on_click=lambda: dialog.submit('No'))

	# result = await dialog
	# log.push(f'You chose {result}')

	#pflush("tabs: {}\n".format(app.storage.tab))
	#pflush("client: {}\n".format(app.storage.client))
	#pflush("user: {}\n".format(app.storage.user))
	#pflush("general: {}\n".format(app.storage.general))
	#pflush("browser: {}\n".format(app.storage.browser))
	await client.disconnected()
	pflush('disconnected')



if __name__ in {"__main__", "__mp_main__"}:
	ui.run(port=8082, host="0.0.0.0")
