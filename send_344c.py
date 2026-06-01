#!/usr/bin/env python3
"""發送 MQTT 訊息給 CyberPi 344C"""
import paho.mqtt.client as mqtt
import sys

BROKER = "broker.emqx.io"
PORT = 1883
TOPIC = "techforliving-cyberpi/344C/msg"

msg = sys.argv[1] if len(sys.argv) > 1 else "hello"

c = mqtt.Client()
c.connect(BROKER, PORT)
c.publish(TOPIC, msg)
c.disconnect()
print(f"→ {msg}")
