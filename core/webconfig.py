# webconfig.py

from versions import versions

versions[__name__] = 19
# 2: supported profiles and logger split
# 12: changed logger to non-class
# 13: log_level added to tail_console (future url support log level filtering)
# 14: modified tail_console to handle exceptions better
# 15: added exception_history to tail_console
# 16: added tail_console exception handling
# 17: added check for line length in tail_console - truncate if too long
# 18: added 404 support for registered_urls handling
# 19: added devices values page in config

import asyncio
import binascii
import gc
import hashlib
import os
import sys
import time
from io import StringIO

import logger
import machine
import microdot
from device import device_list
from events import config_changed, registered_urls
from profiles import Profile, espMAC, get_profiles, profile_field_display
from sse import with_sse
from system import config, reboot

microdot.Response.default_content_type = "text/html"

class CaptivePortalServer(microdot.Microdot):
	def __init__(self):
		super().__init__()
		self.sessions = set()
		self._setup_routes()
		self.profile_result_message = None

	def _sanitize_filename(self, name):
		"""Return a safe, flat filename; disallow path traversal and absolute paths."""
		# Strip directory components and reject suspicious names
		name = str(name or "").strip()
		# remove any leading slashes
		while name.startswith("/"):
			name = name[1:]
		# collapse traversal
		if ".." in name or "/" in name or "\\" in name or name == "":
			raise ValueError("Invalid filename")
		return name

	def _sha256_bytes_of_data(self, data_bytes):
		"""Return SHA-256 digest (bytes) of a bytes-like object."""
		h = hashlib.sha256()
		# MicroPython can handle big updates; still keep it simple
		h.update(data_bytes)
		return h.digest()

	def _sha256_bytes_of_file(self, path, chunk_size=4096):
		"""Return SHA-256 digest (bytes) of a file, or None if file doesn't exist."""
		
		h = hashlib.sha256()
		
		try:
			with open(path, "rb") as f:
				while True:
					chunk = f.read(chunk_size)
					if not chunk:
						break
					h.update(chunk)
			return h.digest()
		except:  # noqa: E722
			return None

	def _digest_to_hex(self, digest_bytes):
		"""Hex string for logging/UX (not stored)."""
		return binascii.hexlify(digest_bytes).decode("ascii")

	def _html_page(self, title, body):
		return f"""<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 20px; }}
button, input[type=submit] {{ font-size: 1.1em; padding: 8px; margin-top: 10px; }}
input[type=password], input[type=text] {{ font-size: 1.1em; padding: 6px; width: 100%; }}
select {{ font-size: 1.1em; padding: 6px; width: 100%; }}
label {{ display:block; margin-top: 10px; }}
@media print {{ .pagebreak-with-line {{ page-break-after: always; }} }}
</style>
</head>
<body>
{body}
</body>
</html>"""

	def _require_auth(self, request):
		return request.cookies.get("session") in self.sessions

	def _setup_routes(self):
		@self.route("/", methods=["GET", "POST"])
		async def login(request):
			if request.method == "POST":
				pwd = request.form.get("password", "")
				if pwd == config.password:
					token = str(id(request))
					self.sessions.add(token)
					resp = microdot.Response.redirect("/home")
					resp.set_cookie("session", token)
					logger.info(f"Successful login from {request.client_addr}")
					return resp
				else:
					logger.error(f"Failed login attempt from {request.client_addr}")
					return self._html_page("Login", "<h2>Invalid password</h2>" + self._login_form())
			return self._html_page("Login", self._login_form())


		@self.errorhandler(404)
		async def catch_all_handler(request):
			# Check if the requested path exists in our dynamic routes map
			handler = registered_urls.get(request.path)
			
			if handler:
				# Call and return the coroutine response dynamically
				return await handler(request)
			
			# Return 404 if no matching route is found in routes_map
			return {'error': 'Route not found'}, 404

		@self.route("/home")
		async def home(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")
			
			# Memory stats in KB
			mem_free = gc.mem_free()
			mem_alloc = gc.mem_alloc()
			mem_total = mem_free + mem_alloc
			mem_used_kb = mem_alloc // 1024
			mem_total_kb = mem_total // 1024
			mem_used_pct = (mem_alloc * 100) // mem_total if mem_total else 0

			# Flash stats in KB
			try:
				stat = os.statvfs("/")
				flash_free = stat[0] * stat[3]
				flash_total = stat[0] * stat[2]
				flash_used = flash_total - flash_free
				flash_used_kb = flash_used // 1024
				flash_total_kb = flash_total // 1024
				flash_used_pct = (flash_used * 100) // flash_total if flash_total else 0
			except:  # noqa: E722
				flash_used_kb = flash_total_kb = flash_used_pct = 0

			# CPU Frequency in MHz
			try:
				cpu_freq = machine.freq() // 1_000_000
			except:  # noqa: E722
				cpu_freq = "N/A"

			# MicroPython version - only second value
			mp_version = ".".join([str(a) for a in sys.implementation.version])[0:-1]

			mac = espMAC

			# Uptime
			uptime_sec = time.ticks_ms() // 1000
			uptime_str = f"{uptime_sec // 86400}d {(uptime_sec % 86400) // 3600:02}:{(uptime_sec % 3600) // 60:02}:{uptime_sec % 60:02}"

			# Build aligned info table
			info_rows = [
				("Hostname", config.hostname),
				("MicroPython Version", mp_version),
				("Memory Used/Total", f"{mem_used_kb} KB / {mem_total_kb} KB ({mem_used_pct}%)"),
				("Flash Used/Total", f"{flash_used_kb} KB / {flash_total_kb} KB ({flash_used_pct}%)"),
				("CPU Frequency", f"{cpu_freq} MHz"),
				("Uptime", uptime_str),
				("Timezone", config.persistent.get("timezone", "UTC")),
				("Reboots", config.reboots)
			]

			info_html = "<table style='border-collapse:collapse;'>"
			for label, value in info_rows:
				info_html += f"<tr><td style='padding:4px; font-weight:bold;'>{label}:</td><td style='padding:4px;'>{value}</td></tr>"
			info_html += "</table>"

			body = f"""
			<h2>{config.hostname} - {mac}</h2>
			{info_html}
			<div style="margin-top:15px;">
				<a href="/profiles"><button>Profiles</button></a>
				<a href="/update"><button>Update</button></a>
				<a href="/versions"><button>Versions</button></a>
				<a href="/devices"><button>Devices</button></a>
				<a href="/reboot"><button>Reboot</button></a>
			</div>
			"""

			logger.info(f"Home page served to {request.client_addr}")
			return self._html_page(f"{config.hostname} - {mac}", body)

		@self.route("/versions")
		async def versions_page(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")
			
			rows = "".join(
				f"<tr><td>{k}</td><td>{v}</td></tr>"
				for k, v in versions.items()
			)
			body = f"""
			<h2>Module Versions</h2>
			<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;">
				<tr><th>Module</th><th>Version</th></tr>
				{rows}
			</table>
			"""
			
			logger.info(f"Versions page served to {request.client_addr}")
			return self._html_page("Versions", body)

		# similar to /versions, create a table for device information one row per device
		# call the attributes method for each device in device_list to get a dict for each device

		@self.route("/devices")
		async def devices_page(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")
			
			header = None
			rows = ""
			for device in device_list.values():
				attributes = device.attributes()
				
				if not header:
					
					header = "".join(
						f"<th>{k}</th>" for k in attributes)
					
				row = "".join(
					"<td>{}</td>".format(attributes.get(k, "")) for k in attributes
				)

				rows += f"<tr>{row}</tr>"

			body = f"""
			<h2>Devices</h2>
			<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;">
				{header}
				{rows}
			</table>
			"""
			
			logger.info(f"Devices page served to {request.client_addr}")
			return self._html_page("Devices", body)

		@self.route("/profiles")
		async def profiles_page(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")
			
			# get a list of all saved profiles (not including default)
			profiles = get_profiles()
			options = "".join(
				"<option value='{}'{}>{}</option>".format(
					p, " selected" if p == espMAC else "", p
				) for p in profiles
			)

			show_message = ""

			if self.profile_result_message:
				show_message = """
				<div style="margin-top:15px;">
				<p class="notice"></p>
				</div>
				"""

			body = f"""
			<h2>Profiles</h2>
			<select id="profileSelect">{options}</select>
			<div style="display:flex;gap:10px;">
				<button onclick="editProfile()">Edit</button>
				<button onclick="deleteProfile()">Delete</button>
				<button onclick="loadProfile()">Load</button>
				<button onclick="saveAs()">Save As...</button>
			</div>
			{show_message}
			<script>
			function saveAs() {{
				const name = prompt('Enter a new profile name:');
				if (name && name.trim() !== '') {{
				fetch('/save_profile_as', {{
					method: 'POST',
					headers: {{ 'Content-Type': 'application/json' }},
					body: JSON.stringify({{ 'new_name': name.trim() }})
				}})
				.then(response => response.text())
				.then(text => alert(text))
				.catch(err => alert('Error: ' + err));
				}}
			}}
			function editProfile() {{
				let p = document.getElementById('profileSelect').value;
				if(p) window.location.href = '/edit/' + encodeURIComponent(p);
			}}
			function loadProfile() {{
				let p = document.getElementById('profileSelect').value;
				if(p) window.location.href = '/load/' + encodeURIComponent(p);
			}}
			function deleteProfile() {{
				let p = document.getElementById('profileSelect').value;
				if (p) {{
					let msg = "Delete profile " + p + "?";
					if (confirm(msg)) {{
						fetch('/delete/' + encodeURIComponent(p), {{method:'POST'}})
						.then(() => location.reload());
					}}
				}}
			}}
			</script>
			"""
			self.profile_result_message = None
			logger.info(f"Profiles page served to {request.client_addr}")
			return self._html_page("Profiles", body)

		@self.route('/save_profile_as', methods=['POST'])
		async def save_profile_as(request):
			if not self._require_auth(request):
				return microdot.Response('Unauthorized', status_code=401)

			try:
				data = request.json
				new_name = data.get('new_name', '').strip()
				if not new_name:
					return microdot.Response('Invalid name', status_code=400)

				if config.save_as(new_name):
					self.profile_result_message = f"Profile saved as {new_name}"
				else:
					self.profile_result_message = "Invalid name or error saving profile"
			except Exception as e:  # noqa: BLE001
				self.profile_result_message = f"Error saving profile: {e}"

			return microdot.Response.redirect("/profiles")

		@self.route("/load/<profile>")
		async def load_profile(request, profile):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			# Already checked for trying to set default as active above
			# go ahead and set the selected one
						
			logger.info(f"Loading profile: {profile}")

			load_success = config.load(profile)
			
			if load_success:
				return microdot.Response.redirect("/reboot")
			else:
				self.profile_result_message = "Load profile failed - configuration may be invalid"
				return microdot.Response.redirect("/profiles")

			return microdot.Response.redirect("/")


		@self.route("/edit/<profile>")
		async def edit_profile(request, profile):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")
			
			details = config.persistent

			fields = ""

			for section in profile_field_display.values():
				for field in section:
					if field in details:
						k = field
						v = details[field]
						

						# for k, v in details.items():
						if isinstance(v, bool):
							true_checked = " checked" if v else ""
							false_checked = " checked" if not v else ""
							fields += (
								f"<label>{k}:<br>"
								f"<input type='radio' name='{k}' value='True'{true_checked}> True "
								f"<input type='radio' name='{k}' value='False'{false_checked}> False"
								"</label>"
							)
						elif isinstance(v, list):
							value_str = ",".join(str(item) for item in v)
							input_type = "password" if k in Profile.masked_values else "text"
							fields += (
								f"<label>{k}:"
								f"<input type='{input_type}' name='{k}' value='{value_str}' autocapitalize='none'>"
								"</label>"
							)
						else:
							input_type = "password" if k in Profile.masked_values else "text"
							fields += (
								f"<label>{k}:"
								f"<input type='{input_type}' name='{k}' value='{v}' autocapitalize='none'>"
								"</label>"
							)

				# add a horizontal line after each section
				fields += "<hr style='margin:15px 0;'>"

			# Add "New Profile Name" field
			# fields += (
			# 	"<label>New Profile Name:"
			# 	"<input type='text' name='_new_profile' value='' autocapitalize='none'>"
			# 	"</label>"
			# )

			body = f"""
			<h2>Edit profile: {profile}</h2>
			<form method="POST" action="/update/{profile}">
				{fields}
				<div style="margin-top:10px;">
					<input type="submit" name="_action" value="Save">
					<input type="submit" name="_action" value="Cancel">
				</div>
			</form>
			"""
			logger.info(f"Edit page for profile '{profile}' served to {request.client_addr}")
			return self._html_page(f"Edit {profile}", body)


		@self.route("/update/<profile>", methods=["POST"])
		async def update_profile(request, profile):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			# new_profile_name = request.form.get("_new_profile", "").strip().lower()

			action = request.form.get("_action", "Cancel")
			logger.info(f"action: {action}" )

			if action == "Cancel":
				return microdot.Response.redirect("/profiles")
			
			# if new_profile_name:
			# 	logger.info("new_profile_name: {}".format(new_profile_name) )

			# set to true later if one of the settings changed to avoid unnecessary saves
			something_changed = False

			# Update fields from form
			for k, v in request.form.items():
				
				# v is returned as a list of one item for some reason (str)
				v = v[0]

				if k.startswith("_"):  # skip special form fields
					continue
				orig_val = config.persistent.get(k)

				#print("updating values: key: {}, orig_val: {}, new_val: {}".format(k, orig_val, v))
				
				if isinstance(orig_val, bool):
					config.persistent[k] = True if v == "True" else False # type: ignore  # noqa: SIM210
				elif isinstance(orig_val, list):
					config.persistent[k] = [item.strip() for item in v.split(",") if item.strip()] # type: ignore
				elif isinstance(orig_val, int):
					config.persistent[k] = int(v) # type: ignore
				else:
					config.persistent[k] = v

				if orig_val != config.persistent[k]:
					something_changed = True

			#print("updated_target_config_persistent: ", config.persistent)
			#print("updated_target_config_saved.raw_state: ", config.saved.raw_state)
			
			if something_changed:
				config.save()
				logger.info(f"Profile updated: {profile}")
				
				# notify other modules that the config has changed
				config_changed.set()

			return microdot.Response.redirect("/home")

		@self.route("/delete/<profile>", methods=["POST"])
		async def delete_profile(request, profile):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			os.remove(f'profile.{profile}')
			
			if profile == espMAC:
				return microdot.Response.redirect("/reboot")
			else:
				return microdot.Response.redirect("/profiles")

		@self.route("/reboot")
		async def reboot_page(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			# Reboot countdown page
			body = """
			<h2>Rebooting...</h2>
			<p>Device will reboot in <span id="countdown">10</span> seconds.</p>
			<script>
			let counter = 10;
			let timer = setInterval(function() {
				counter--;
				document.getElementById('countdown').innerText = counter;
				if (counter <= 0) {
					clearInterval(timer);
					window.location.href = "/";
				}
			}, 1000);
			</script>
			"""

			# Schedule actual device reboot after response is sent
			async def do_reboot():
				await asyncio.sleep(1)  # let page flush to client
				reboot(0)

			asyncio.create_task(do_reboot())

			return self._html_page("Reboot", body)


		# Captive portal triggers
		@self.route("/generate_204")
		@self.route("/hotspot-detect.html")
		@self.route("/ncsi.txt")
		@self.route("/fwlink")
		async def captive_redirect(request):
			logger.info(f"Captive portal redirect from {request.client_addr}")
			return microdot.Response.redirect("/")

		@self.route("/upload/<filename>", methods=["GET", "POST"])
		async def upload_file(request, filename):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			# Basic HTML helper for responses
			def result_page(title, msg_html):
				return self._html_page(title, f"<h2>{title}</h2><div>{msg_html}</div>")

			if request.method == "GET":
				# Minimal upload UI that sends RAW bytes (not multipart)
				safe_name = ""
				try:
					safe_name = self._sanitize_filename(filename)
				except Exception as e:  # noqa: BLE001
					return result_page("Upload Error", f"Invalid filename: {e}")

				body = f"""
				<h2>Upload File: {safe_name}</h2>
				<p>This form sends the file as raw bytes to <code>/upload/{safe_name}</code>. Works for .py and .mpy.</p>
				<input type="file" id="file" />
				<button id="send">Upload</button>
				<pre id="out" style="white-space:pre-wrap;background:#f5f5f5;padding:8px;"></pre>
				<script>
				const btn = document.getElementById('send');
				const out = document.getElementById('out');
				btn.onclick = async () => {{
					const f = document.getElementById('file').files[0];
					if (!f) {{ out.textContent = "Choose a file first."; return; }}
					try {{
						const buf = await f.arrayBuffer();
						const resp = await fetch("/upload/{safe_name}", {{
							method: "POST",
							headers: {{"Content-Type":"application/octet-stream"}},
							body: buf
						}});
						out.textContent = await resp.text();
					}} catch (e) {{
						out.textContent = "Upload failed: " + e;
					}}
				}};
				</script>
				"""
				return self._html_page(f"Upload {safe_name}", body)

			# POST path: accept raw bytes and write if different
			try:
				safe_name = self._sanitize_filename(filename)
			except Exception as e:  # noqa: BLE001
				logger.error(f"Upload rejected (bad filename '{filename}'): {e}")
				return result_page("Upload Error", f"Invalid filename: {e}")

			# Read raw request body (should be bytes)
			data = request.body
			if data is None:
				# Some microdot builds might expose .body as None with small posts; try .stream.read()
				try:
					data = request.stream.read()
				except:  # noqa: E722
					data = None

			if not data:
				return result_page("Upload Error", "No data received. Send raw bytes (Content-Type: application/octet-stream).")

			# Compute incoming hash
			in_digest = self._sha256_bytes_of_data(data)
			in_hex = self._digest_to_hex(in_digest)

			# Compare with existing file if present
			existing_digest = self._sha256_bytes_of_file(safe_name)
			if existing_digest is not None and existing_digest == in_digest:
				logger.info("Upload skipped: '{}' unchanged (sha256={})".format( safe_name, in_hex[:16] + "..." ))

				return microdot.Response(self._digest_to_hex(existing_digest),
										headers={"Content-Type": "text/plain"})

			# Write atomically via temp file then rename
			tmp_name = safe_name + ".tmp"
			
			try:
				with open(tmp_name, "wb") as f:  # noqa: ASYNC230
					f.write(data)
					f.flush()
				
				# Remove existing target if present to avoid rename errors on some FS
				try:
					os.remove(safe_name)
				except:  # noqa: E722
					logger.error(f"Upload: could not remove existing file '{safe_name}' (may not exist)")
				os.rename(tmp_name, safe_name)
			
			except Exception as e:  # noqa: BLE001
				# cleanup temp
				try:
					os.remove(tmp_name)
				except:  # noqa: E722
					logger.error(f'Upload: could not remove temp file {tmp_name} after failure')

				logger.error(f"Upload failed for '{safe_name}': {e}")
				return microdot.Response(f"Failed to write file: {e}", status_code=500)

			# Optional: free RAM after big upload
			try:
				del data
				gc.collect()
			except:  # noqa: E722
				logger.error("Upload: failed to free memory after upload")

			logger.info("Uploaded '{}' (sha256={})".format(safe_name, in_hex[:16] + "..."))
			return microdot.Response(in_hex, headers={"Content-Type": "text/plain"})

		@self.route("/cleanup_files", methods=["POST"])
		async def cleanup_files(request):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			print(request.json)
			f = "before file loop"
			try:
				# Accept JSON list or form-encoded string
				if request.headers.get("Content-Type") == "application/json":
					filenames = request.json['imported_files']
				else:
					raw = request.form.get("filenames", "")
					filenames = [f.strip() for f in raw.split(",") if f.strip()]

				if not isinstance(filenames, list):
					return microdot.Response("Cleanup Files Error: Invalid input format", 
							  status_code=400, headers={"Content-Type": "text/plain"})

				logger.info(f"Cleaning up {len(filenames)} files")

				# Get current .py and .mpy files
				flash_files = [f for f in os.listdir() if f.endswith(".py") or f.endswith(".mpy")]

				# Delete any .py files only if .mpy is also present
				removed = []
				for f in filenames:
					py_name = f.split(".")[0] + ".py"
					mpy_name = f.split(".")[0] + ".mpy"
					if mpy_name in flash_files and py_name in flash_files:
						try:
							os.remove(py_name)
							removed.append(py_name)
							logger.info(f"cleanup: Removed file {py_name}")
						except Exception as e:  # noqa: BLE001
							logger.error(f"cleanup: Failed to remove {py_name}: {e}")

				if removed:
					return microdot.Response("Removed {} .py files: {}".format(len(removed), ", ".join(removed)), 
							 status_code=200, headers={"Content-Type": "text/plain"})
				else:
					return microdot.Response("No .py files to remove", 
							 status_code=200, headers={"Content-Type": "text/plain"})

			except Exception as e:  # noqa: BLE001
				logger.error(f"Cleanup failed: {e}")
				return microdot.Response(f"<h3>error during file cleanup: {f}: {e}</h3>", 
							 status_code=500, headers={"Content-Type": "text/html"} )

		@self.route("/remove/<filename>")
		async def remove_file(request, filename):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			try:
				safe_name = self._sanitize_filename(filename)
			except Exception as e:  # noqa: BLE001
				return microdot.Response("Invalid filename", status_code=400)

			try:
				os.remove(safe_name)
				logger.info(f"Removed: {safe_name}")
				return microdot.Response(f"Removed: {safe_name}", headers={"Content-Type": "text/plain"})
			except OSError:
				logger.error(f"Error removing: {safe_name}")
				return microdot.Response(f"Error removing: {safe_name}", headers={"Content-Type": "text/plain"})

		@self.route("/sha256/<filename>")
		async def sha256_query(request, filename):
			if not self._require_auth(request):
				return microdot.Response.redirect("/")

			try:
				safe_name = self._sanitize_filename(filename)
			except Exception as e:  # noqa: BLE001
				return microdot.Response("Invalid filename", status_code=400)

			digest = self._sha256_bytes_of_file(safe_name)
			if digest is None:
				return microdot.Response("File not found", status_code=404)

			hexval = self._digest_to_hex(digest)
			logger.info(f"SHA256({safe_name}) = {hexval}")

			# Plain text output
			return microdot.Response(hexval, headers={"Content-Type": "text/plain"})

		# Add memory error handling? for tail_console: Exception: memory allocation failed, allocating 131072 bytes
		# air-s3 was getting this error and not doing a tail_console at the time?
		
		@self.route('/tail_console')
		@with_sse
		async def tail_console(request, sse):
			
			if not self._require_auth(request):
				return microdot.Response('Unauthorized', status_code=401)

			error_count = 0
			client_connected = True
			logger.debug(f"tail_console opened: request: {request}, sse: {sse}")
			
			# send exceptions to the client
			for e in logger.exception_history:
				for each_line in e.split("\n"):
					await sse.send( each_line )
					await sse.send( "" )

			while client_connected:
				try:
					async for log_level, line in logger.console_history: # type: ignore
						if len(line) > 500:
							line  = f"({len(line)}) !> {line[0:80]} <!"
						await sse.send( line.strip() )
						await sse.send( "" )

				except asyncio.CancelledError:
					logger.error(f"tail_console: asyncio.CancelledError for sse: {sse}")
					client_connected = False

				except Exception as e:  # noqa: BLE001
					exception_buffer = StringIO()
					sys.print_exception(e, exception_buffer) # type: ignore
					logger._exception(exception_buffer.getvalue(), func_name='tail_console', count=error_count)
					error_count += 1
					
		@self.route('/cmd/<cmd>')
		async def cmd(request, cmd):
			# if not self._require_auth(request):
			# 	return microdot.Response('Unauthorized', status_code=401)

			try:
				return microdot.Response(str( eval(cmd) ), headers={"Content-Type": "text/plain"})
			except Exception as e:  # noqa: BLE001
				return microdot.Response(str(e), headers={"Content-Type": "text/plain"})


	def _login_form(self):
		return """
		<h2>Please Login</h2>
		<form method="POST">
			<input type="password" name="password" placeholder="Password" autocapitalize="none">
			<input type="submit" value="Login">
		</form>
		"""
	
# Instantiate for external startup
app = CaptivePortalServer()
