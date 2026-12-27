from os import path
import pathlib
import subprocess
import shutil
import requests
import hashlib
from time import sleep

MPY_EXLCUDES = ("boot.py", 
				"natives.py",
				"main.py",
				"gc9a01.py",
				"mysecrets.py")
skip = ("#", 
		"array",
		"asyncio", 
		"bluetooth", 
		"dht", 
		"framebuf",
		"functools",
		"gc",
		"hashlib",
		"inspect",
		"io",
		"json",
		"machine", 
		"math",
		#"microdot",
		"micropython",
		"neopixel", 
		"network", 
		"ntptime", 
		"platform", 
		"random",
		"re",
		"os",
		"select",
		"socket",
		"struct", 
		"sys",
		"time",
		"traceback",
		"types",
		"binascii", 
		"umqtt.simple", 
		"webrepl")



def logprint(msg):
	print(msg)

def make_mpy(source_path):

	stem = source_path.stem
	output_path = "/mmdata/build/{}.mpy".format(stem)

	# changed to cd <path> to make the .mpy file embed just the filename when compiled
	rc = subprocess.run(f" cd {source_path.parent} ; mpy-cross {source_path} -o {output_path}", shell=True, capture_output=True)
	if rc.returncode > 0:
		logprint("Error ({}) generating {}".format(rc.returncode, output_path))
		logprint(rc.stderr.decode("utf-8"))
		return ""
	return output_path


def find_imports(filename) -> dict:
	found = {filename: filename}
	stack = [filename]  # Stack of files to process

	while stack:
		current_filename = stack.pop()

		# Not sure I need the "" prefix
		for prefix in ["/mmdata/devices/", "/mmdata/mpymanager/core/", "/mmdata/mpymanager/modules/"]:

			# should be from current directory (not mmdata)
			full_path = pathlib.Path(prefix + current_filename) 

			if full_path.exists():
				print("find_imports: added to found: {}".format(full_path) )
				found[current_filename] = full_path

				with open(full_path) as file:
					for line in file:
						items = line.strip().split()

						# Handle #fakeimport
						if "#fakeimport" in line and len(items) > 1:
							fake = items[1]
							print("fakeimport: {}".format(fake))
							stack.append(fake)
							continue

						# Ignore imports of the same file
						if len(items) > 1 and current_filename.split(".")[0] == items[1]:
							#print(f"filename=import: {line.strip()}")
							continue
						if len(items) > 3 and current_filename.split(".")[0] == items[3]:
							#print(f"filename=import: {line.strip()}")
							continue

						# Process actual imports
						if "import" in line or "from " in line:
							#print(f"{current_filename}: import or from: {items}")
							if len(items) > 1 and items[1] not in skip and "#" not in items[0]:
								#print(f"item1 {items[1]} and item0 {items[0]} not in skip or comment")
								if items[0] in ("from", "import"):
									nextfile = items[1] + ".py"
									if nextfile not in found:  # Prevent duplicates
										print("looking at nextfile:", nextfile)
										stack.append(nextfile)
										#found[nextfile] = full_path.parents

	print("find_imports: total found:", found)
	return found



# Check that local file exists and mpy version exists if applicable
def confirm_files(source_files, use_mpy=False) -> bool:

	for source_name, source_path in source_files.items():
		
		name_no_ext = source_name.split(".")[0]

		#print("confirm_files: file: {}".format(source_name) )

		if ".py" in source_name and use_mpy and source_name not in MPY_EXLCUDES:
			# generate .mpy and make this the source file
			#print("confirm_files: trying mpy-cross for {}".format(source_name))
			if not make_mpy(source_path):
				logprint("mpy-cross failed for: {} in {}".format(source_name, source_files[source_name]) )
				return False
			#print("confirm_files: mpy-cross OK for: {}".format(source_name) )

		else:
			try:
				shutil.copy(source_path, "/mmdata/build")
			except FileNotFoundError:
				logprint("confirm_files: source file {} from {} not found".format(source_name, source_files[source_name]) )
				return False
		
		print("file: {} - OK".format(name_no_ext) )

	return True

def get_files(seed) -> dict:
	all_files = {}
	
	if len(seed) > 0:
		for file in seed:
			print("get_files: file: {}".format(file))
			all_files.update( find_imports(file) )

		print("get_files: all_files:", all_files)

	else:
		print("No files specified to get!")
	
	return all_files

def update_device(hostname, ip_address, password, log_area, progress_bar=None, status_button=None):
	
	def logprint(msg):
		print(msg)
		log_area and log_area.push(msg)
	
	logprint(f"update_device: checking source files for {hostname} ({ip_address})")
	
	hostname_path = path.abspath( f"/mmdata/devices/{hostname}.py" )

	logprint(f"update_device: starting with: {hostname_path}")
	
	if not path.exists( hostname_path ):
		logprint("update_device: FATAL - no hostname file found - stopping")
		status_button and status_button.set_text("Failed - no hostname")
		return False

	args = ["boot.py", "main.py", hostname + ".py"]
	imported_files = get_files(args)

	if not confirm_files(imported_files, use_mpy=True):
		logprint("update: FAIL - check for missing files or mpy compiler issues - stopping")
		return False

	logprint(f"update_device: precheck OK - pushing files to {hostname}")

	status_button and status_button.set_text("Starting")
	# setup websocket to connect to sha256
	# Device and file info
	login_url = "http://{}/".format(hostname)
	upload_url = "http://{}/upload/{{}}".format(hostname)
	sha256_url = "http://{}/sha256/{{}}".format(hostname)

	login_data = { "password": password }
	session = requests.Session()

	resp = session.post(login_url, data=login_data)

	if resp.status_code != 200:
		print("Status:", resp.status_code)
		print("Response:", resp.text)
		return False

	all_success = True
	remove_py_files = []
	reboot_needed = False
	files_processed = 0

	# get_files returns a dictionary of filenames without paths
	for local_file_name in imported_files:
		
		# update progress bar
		progress_bar and progress_bar.set_value( round(files_processed/len(imported_files), 2) )
		files_processed += 1

		if ".py" in local_file_name and local_file_name not in MPY_EXLCUDES:
			stripped_name = local_file_name.split(".")[0]
			remove_py_files.append(local_file_name)
			local_file_name = stripped_name + ".mpy"

		with open(f"/mmdata/build/{local_file_name}", "rb") as f:
			data = f.read()

		sha256 = hashlib.sha256(data).hexdigest()

		# Send raw binary (application/octet-stream)
		resp = session.get( sha256_url.format( local_file_name ) )

		if resp.status_code == 200 and resp.text == sha256:
			logprint("Skipped: {}".format(local_file_name))
			status_button and status_button.set_text(f"skipped: {local_file_name}")
			continue
		
		print(f"update_device: {local_file_name}:\nlocal : {sha256}\nremote: {resp.text}")
		status_button and status_button.set_text(f"copying: {local_file_name}")

		resp = session.post( upload_url.format( local_file_name ), 
				data=data,
				headers={"Content-Type": "application/octet-stream"} )

		if resp.status_code == 200 and resp.text == sha256:
			logprint("Copied : {}: Updated".format(local_file_name))
			status_button and status_button.set_text(f"copied: {local_file_name}")
			reboot_needed = True
		else:
			logprint("Failed : {}".format(local_file_name))
			status_button.set_text(f"failed: {local_file_name}")
			
			if ".mpy" in local_file_name:
				# Don't remove .py if .mpy didn't get updated with success
				remove_py_files.pop()

			all_success = False

	progress_bar and progress_bar.set_value( 1.0 )

	if not all_success:
		logprint("Update failed for some files, stopping")
		return False

	if not reboot_needed:
		logprint("update: No files updated - skipping reboot")
		status_button and status_button.set_text("Done - no reboot")
		return True

	# Cleanup_files code added			
	logprint("update: completed: cleaning up any .py files")

	if "main.py" in imported_files:
		imported_files.pop("main.py")

	if "boot.py" in imported_files:
		imported_files.pop("boot.py")

	url_cleanup = f"http://{hostname}/cleanup_files"
	response = session.post(url_cleanup, json={"imported_files": list(imported_files.keys() ) }, headers={"Content-Type": "application/json"})

	logprint(response.text)

	logprint("update: sending reboot request")

	resp = session.get("http://{}/reboot".format(hostname) )

	if resp.status_code != 200:
		logprint("update: reboot failed, stopping")
		status_button.set_text("reboot failed")
		return False
	
	sleep(1)
	logprint("update: reboot success!")
	status_button.set_text("reboot success")
	return True


