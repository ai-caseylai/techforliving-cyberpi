#!/usr/bin/env python3
"""
EMQX + Abu Bridge — 雙向轉發
  Terminal ←→ MQTT ←→ CyberPi
                      ↕
  Abu WS ←→ MQTT ←→ CyberPi

用法：
  python3 emqx_bridge.py [--abu-ws ws://127.0.0.1:18081]
"""

import paho.mqtt.client as mqtt
import sys
import threading
import time
import struct
import socket
import select
import hashlib
import base64
import os
from urllib.parse import urlparse

# ============================================================
# 設定
# ============================================================
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
TOPIC_SUB = "techforliving-cyberpi/#"  # 收所有 CyberPi
TOPIC_PUB = "techforliving-cyberpi/000/cmd"  # 預設發送目標（可改）
CLIENT_ID = "emqx-bridge-mac"
ABU_WS_URL = "ws://127.0.0.1:18081"

# ============================================================
# WebSocket 客戶端（連 Abu）
# ============================================================

class WsClient:
    def __init__(self, url):
        p = urlparse(url)
        self.host = p.hostname or '127.0.0.1'
        self.port = p.port or 80
        self.path = p.path or '/'
        self.sock = None
        self._buf = b''
        self._running = False

    def connect(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=10)
        except OSError as e:
            print(f"[AbuWS] Connect fail: {e}")
            return False
        key = base64.b64encode(hashlib.sha1(str(time.time()).encode()).digest()).decode()
        req = (f"GET {self.path} HTTP/1.1\r\n"
               f"Host: {self.host}:{self.port}\r\n"
               f"Upgrade: websocket\r\n"
               f"Connection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\n"
               f"Sec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b''
        while b'\r\n\r\n' not in resp:
            c = self.sock.recv(4096)
            if not c:
                return False
            resp += c
        if b'101' not in resp:
            print(f"[AbuWS] Handshake fail")
            return False
        self._running = True
        print(f"[AbuWS] Connected to {self.host}:{self.port}")
        return True

    def send(self, msg):
        if not self.sock:
            return
        data = msg.encode('utf-8')
        f = bytearray([0x81])
        n = len(data)
        if n < 126:
            f.append(0x80 | n)
        elif n < 65536:
            f.append(0x80 | 126)
            f.extend(struct.pack('>H', n))
        else:
            f.append(0x80 | 127)
            f.extend(struct.pack('>Q', n))
        m = os.urandom(4)
        f.extend(m)
        f.extend(bytes(b ^ m[i % 4] for i, b in enumerate(data)))
        try:
            self.sock.sendall(bytes(f))
        except OSError:
            self._running = False

    def recv(self, timeout=0.1):
        if not self.sock or not self._running:
            return None
        try:
            r, _, _ = select.select([self.sock], [], [], timeout)
            if not r:
                return None
            d = self.sock.recv(65536)
            if not d:
                self._running = False
                return None
            self._buf += d
        except OSError:
            self._running = False
            return None
        return self._parse()

    def _parse(self):
        buf = self._buf
        if len(buf) < 2:
            return None
        op = buf[0] & 0x0F
        masked = buf[1] & 0x80
        length = buf[1] & 0x7F
        off = 2
        if length == 126:
            if len(buf) < 4:
                return None
            length = struct.unpack('>H', buf[2:4])[0]
            off = 4
        elif length == 127:
            if len(buf) < 10:
                return None
            length = struct.unpack('>Q', buf[2:10])[0]
            off = 10
        if masked:
            if len(buf) < off + 4:
                return None
            mask = buf[off:off + 4]
            off += 4
        if len(buf) < off + length:
            return None
        payload = buf[off:off + length]
        if masked:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._buf = buf[off + length:]
        if op == 0x01:
            return payload.decode('utf-8', errors='replace')
        elif op == 0x08:
            self._running = False
            return None
        elif op == 0x09:
            self._send_pong(payload)
            return None
        return None

    def _send_pong(self, data):
        if not self.sock:
            return
        f = bytearray([0x8A])
        n = len(data)
        if n < 126:
            f.append(n)
        elif n < 65536:
            f.append(126)
            f.extend(struct.pack('>H', n))
        f.extend(data)
        try:
            self.sock.sendall(bytes(f))
        except OSError:
            self._running = False

    def alive(self):
        return self._running and self.sock is not None

    def close(self):
        self._running = False
        if self.sock:
            try:
                self.sock.close()
            except:
                pass


# ============================================================
# MQTT 端
# ============================================================

mqtt_client = None


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print(f"[MQTT] Connected {MQTT_BROKER}")
        client.subscribe(TOPIC)
        print(f"[MQTT] Subscribed {TOPIC}")
    else:
        print(f"[MQTT] Fail, rc={rc}")


def on_message(client, userdata, msg):
    text = msg.payload.decode()
    print(f"\n← MQTT: {text}\n> ", end="", flush=True)


def on_disconnect(client, userdata, rc):
    print(f"\n[MQTT] Disconnected rc={rc}")


# ============================================================
# Abu WS → MQTT 轉發
# ============================================================

def abu_thread(ws):
    """監聽 Abu WS 回覆 → 發布到 MQTT → CyberPi"""
    while True:
        if not ws.alive():
            print("[AbuWS] Disconnected, retry in 5s...")
            time.sleep(5)
            if ws.connect():
                print("[AbuWS] Reconnected")
            else:
                continue

        msg = ws.recv(timeout=0.5)
        if msg:
            print(f"\n← Abu: {msg[:80]}")
            if mqtt_client:
                mqtt_client.publish(TOPIC, msg)
            print("> ", end="", flush=True)


# ============================================================
# Terminal 輸入 → MQTT + Abu
# ============================================================

def input_thread(ws):
    """Terminal 打字 → MQTT + Abu WS"""
    print("[Bridge] Type msg, Ctrl+C to quit")
    print("> ", end="", flush=True)
    for line in sys.stdin:
        text = line.strip()
        if not text:
            print("> ", end="", flush=True)
            continue

        # 發到 MQTT → CyberPi
        if mqtt_client:
            mqtt_client.publish(TOPIC, text)
            print(f"→ MQTT: {text}")

        # 也發到 Abu WS（如果連上的話）
        if ws and ws.alive():
            ws.send(text)
            print(f"→ Abu:  {text}")

        print("> ", end="", flush=True)


# ============================================================
# 主程式
# ============================================================

def main():
    global mqtt_client
    args = sys.argv[1:]
    abu_url = ABU_WS_URL
    if '--abu-ws' in args:
        i = args.index('--abu-ws')
        if i + 1 < len(args):
            abu_url = args[i + 1]

    # 連 Abu WS
    ws = WsClient(abu_url)
    ws_connected = ws.connect()

    # 連 MQTT
    mqtt_client = mqtt.Client(CLIENT_ID)
    mqtt_client.on_connect = on_connect
    mqtt_client.on_message = on_message
    mqtt_client.on_disconnect = on_disconnect
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)

    # 背景執行緒
    threading.Thread(target=abu_thread, args=(ws,), daemon=True).start()
    threading.Thread(target=input_thread, args=(ws,), daemon=True).start()

    mqtt_client.loop_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBye")
