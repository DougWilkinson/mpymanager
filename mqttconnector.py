# mqttconnector.py

import paho.mqtt.client as mqtt
import json
import time

class MQTTConnector:
	def __init__(self, mqtt_object):

		self.devices = {}
		self.server = mqtt_object['mqtt_server']

		print(f"mqttconnector: connecting to {self.server}")

		self.client = mqtt.Client()
		self.client.username_pw_set(mqtt_object['username'], password=mqtt_object['password'])
		self.client.connect(self.server, mqtt_object['port'], 60 )
		self.client.on_message=self.on_message
		self.subscribe_all()
		self.client.loop_start()

	def subscribe_all(self):
		self.client.subscribe('hass/sensor/esp/+/state')
		self.client.subscribe('hass/sensor/esp/+/attrs')

	def add_update_node(self, topic, message):

		if type(topic) != str:
			return

		try:
			device_id = "{}.{}".format(topic.split('/')[3], self.server)

			if not message:
				self.devices.pop(device_id, None)
				return

			if device_id not in self.devices:
				self.devices[device_id] = {}

			
			if "/attrs" in topic:

				message = json.loads(message)
				print("")
				print(topic, message)
				print(self.devices[device_id])

				# if "last_restart" not in mqtt_nodes[device_id] and "last_restart" in message:
				# 	print("{}: hostname: {}: mac: {} - new attributes added from server {}".format(self.server, message['hostname'], device_id, self.server))
				# 	if 'status' in mqtt_nodes[device_id]:
				# 		keep_status = mqtt_nodes[device_id]['status']
				# 	mqtt_nodes[device_id] = message
				# 	mqtt_nodes[device_id]['status'] = keep_status
				# 	return
				
				# if "last_restart" in message:
				# 	print("{}: hostname: {}: mac: {} - last_restart: {}".format(self.server, message['hostname'], device_id, message['last_restart']))
				# 	if message['last_restart'] > mqtt_nodes[device_id]['last_restart']:
				# 		print("{}: hostname: {}: mac: {} - old attributes replaced".format(self.server, message['hostname'], device_id))
				# 		if 'status' in mqtt_nodes[device_id]:
				# 			keep_status = mqtt_nodes[device_id]['status']
				# 		mqtt_nodes[device_id] = message
				# 		mqtt_nodes[device_id]['status'] = keep_status
				# 	return

				print("{}: hostname: {}: mac: {} - new attributes added from server {}".format(self.server, message['hostname'], device_id, self.server))
				self.devices[device_id].update(message)
				self.devices[device_id]['server'] = self.server
				if "last_restart" not in message:
					self.devices[device_id].pop("last_restart", None)
				
				
				# print("{}: Error: add_update_node - last_restart not in message".format(self.server) )

				# return

				# for k,v in message.items():
				# 	mqtt_nodes[device_id][k] = v

			if "/state" in topic:
				self.devices[device_id]['status'] = message
				print("{}: state for device: {} = {}".format(self.server, device_id, message))

		except:
			print("{}: error while processing topic: {}, message: {}".format(self.server, topic, message))

	def on_message(self, client, userdata, mqtt_message):
		#print(client.host, mqtt_message.topic)
		# device_id = "{}/{}".format(self.server, message.topic.split('/')[3] )
		topic = mqtt_message.topic
		server = client.host
		
		message = mqtt_message.payload.decode()
		self.add_update_node( topic, message)

	def shutdown_node(self, mac_address):

		print(f"mqttconnector: shutdown_node: server {self.server}, mac_address {mac_address}")
		self.client.publish( "hass/sensor/esp/{}/state".format(mac_address), "shutdown", retain=True)

		return

	def remove_node(self, mac_address):

		# for server in servers:
		print(f"mqttconnector: remove_node: server {self.server}, mac_address {mac_address}")
		self.client.publish( "hass/sensor/esp/{}/state".format(mac_address), "", retain=True)
		self.client.publish( "hass/sensor/esp/{}/attrs".format(mac_address), "", retain=True)
		self.client.publish( "hass/sensor/esp/{}/set".format(mac_address), "", retain=True)
		self.client.publish( "homeassistant/sensor/esp/{}/config".format(mac_address), "", retain=True)
		self.devices.pop(mac_address, None)
		return

	def refresh_devices(self):
		self.devices = {}
		self.subscribe_all()

