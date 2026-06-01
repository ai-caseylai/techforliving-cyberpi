#!/usr/bin/env python3
"""清除 CyberPi 所有殘留的 MQTT retained 訊息"""
import paho.mqtt.client as mqtt

BROKER = "broker.emqx.io"
PORT = 1883
TOPICS = [
    "techforliving-cyberpi/344C/msg",
    "techforliving-cyberpi/344c/msg",
    "techforliving-cyberpi/344C/cmd",
    "techforliving-cyberpi/344c/cmd",
    "techforliving-cyberpi/344C/online",
    "techforliving-cyberpi/344c/online",
]

c = mqtt.Client()
c.connect(BROKER, PORT)
for t in TOPICS:
    c.publish(t, "", retain=True)  # 空訊息清除 retained
    c.publish(t, "__clear__")      # 發一筆清除標記
    print(f"Cleared: {t}")
c.disconnect()
print("Done — 所有緩衝已清除")
