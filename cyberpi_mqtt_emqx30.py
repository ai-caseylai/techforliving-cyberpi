# cyberpi_mqtt_emqx.py — CyberPi → broker.emqx.io (plain MQTT)
# 公開 MQTT broker，不需 TLS、不需帳密
# 功能：收發訊息、分頁翻頁、Flash 存檔、非阻塞 LED

import cyberpi
import network
import socket
import struct
import time
from time import sleep
from binascii import hexlify

# ============================================================
# 設定
# ============================================================

WIFI_SSID = "Casey"
WIFI_PASS = "aabbccddee"
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
# TOPIC 後面會用 MAC 位址動態產生
MQTT_TOPIC_PREFIX = "techforliving-cyberpi"
MQTT_CLIENT_ID = "cyberpi-" + str(time.ticks_ms())[-4:]

# ============================================================
# MQTT 客戶端
# ============================================================

class MQTTClient:
    def __init__(self, client_id, server, port):
        self.client_id = client_id
        self.server = server
        self.port = port
        self.sock = None
        self.pid = 0
        self.cb = None

    def _send_str(self, s):
        self.sock.write(struct.pack("!H", len(s)))
        self.sock.write(s)

    def _recv_len(self):
        n = 0
        sh = 0
        while True:
            b = self.sock.read(1)[0]
            n |= (b & 0x7F) << sh
            if not b & 0x80:
                return n
            sh += 7

    def set_callback(self, f):
        self.cb = f

    def connect(self):
        self.sock = socket.socket()
        self.sock.settimeout(10)
        addr = socket.getaddrinfo(self.server, self.port)[0][-1]
        self.sock.connect(addr)
        # MQTT CONNECT
        premsg = bytearray(b"\x10\0\0\0\0\0")
        msg = bytearray(b"\x04MQTT\x04\x02\0\0")
        sz = 10 + 2 + len(self.client_id)
        i = 1
        while sz > 0x7F:
            premsg[i] = (sz & 0x7F) | 0x80
            sz >>= 7
            i += 1
        premsg[i] = sz
        self.sock.write(premsg, i + 2)
        self.sock.write(msg)
        self._send_str(self.client_id)
        resp = self.sock.read(4)
        if resp[0] != 0x20 or resp[3] != 0:
            raise Exception("MQTT fail")

    def subscribe(self, topic, qos=0):
        pkt = bytearray(b"\x82\0\0\0")
        self.pid += 1
        struct.pack_into("!BH", pkt, 1, 2 + 2 + len(topic) + 1, self.pid)
        self.sock.write(pkt)
        self._send_str(topic)
        self.sock.write(qos.to_bytes(1, "little"))
        while True:
            op = self.wait_msg()
            if op == 0x90:
                resp = self.sock.read(4)
                return

    def publish(self, topic, msg, retain=False):
        """發布 MQTT 訊息（QoS 0）"""
        pkt = bytearray(b"\x30\0\0\0")
        if retain:
            pkt[0] |= 1
        sz = 2 + len(topic) + len(msg)
        i = 1
        while sz > 0x7F:
            pkt[i] = (sz & 0x7F) | 0x80
            sz >>= 7
            i += 1
        pkt[i] = sz
        self.sock.write(pkt, i + 1)
        self._send_str(topic)
        self.sock.write(msg)

    def ping(self):
        self.sock.write(b"\xc0\0")

    def wait_msg(self):
        self.sock.setblocking(True)
        res = self.sock.read(1)
        if res is None or res == b"":
            raise OSError(-1)
        if res == b"\xd0":
            self.sock.read(1)
            return None
        op = res[0]
        if op & 0xF0 != 0x30:
            return op
        sz = self._recv_len()
        topic_len = self.sock.read(2)
        topic_len = (topic_len[0] << 8) | topic_len[1]
        topic = self.sock.read(topic_len)
        sz -= topic_len + 2
        if op & 6:
            pid = self.sock.read(2)
            sz -= 2
        msg = self.sock.read(sz)
        if self.cb:
            self.cb(topic, msg)
        if op & 6 == 2:
            pkt = bytearray(b"\x40\x02\0\0")
            struct.pack_into("!H", pkt, 2, pid)
            self.sock.write(pkt)
        return op

    def check_msg(self):
        """非阻塞檢查訊息 — 有訊息立刻處理，無訊息立刻返回"""
        self.sock.setblocking(False)
        try:
            return self._wait_msg_nb()
        except OSError:
            return None

    def _wait_msg_nb(self):
        """內部：不改變 blocking 模式的 wait_msg"""
        res = self.sock.read(1)
        if res is None or res == b"":
            raise OSError(-1)
        if res == b"\xd0":
            self.sock.read(1)
            return None
        op = res[0]
        if op & 0xF0 != 0x30:
            return op
        sz = self._recv_len()
        topic_len = self.sock.read(2)
        topic_len = (topic_len[0] << 8) | topic_len[1]
        topic = self.sock.read(topic_len)
        sz -= topic_len + 2
        if op & 6:
            pid = self.sock.read(2)
            sz -= 2
        msg = self.sock.read(sz)
        if self.cb:
            self.cb(topic, msg)
        if op & 6 == 2:
            pkt = bytearray(b"\x40\x02\0\0")
            struct.pack_into("!H", pkt, 2, pid)
            self.sock.write(pkt)
        return op


# ============================================================
# 顯示邏輯
# ============================================================

_messages = []
LINES_PER_PAGE = 6
CHARS_PER_LINE = 20
_page = 0
MSG_FILE = "mqtt_msgs.txt"


def save_messages():
    try:
        with open(MSG_FILE, "w") as f:
            for msg in _messages:
                f.write(msg.replace("\n", "\\n") + "\n")
    except:
        pass


def load_messages():
    global _messages
    try:
        with open(MSG_FILE, "r") as f:
            for line in f:
                text = line.rstrip("\n")
                if text:
                    _messages.append(text.replace("\\n", "\n"))
    except:
        pass


def wrap_text(text, width=CHARS_PER_LINE):
    lines = []
    for i in range(0, len(text), width):
        lines.append(text[i:i + width])
    return lines


def make_pages():
    all_lines = []
    for msg in _messages:
        all_lines.extend(wrap_text(msg))
    pages = []
    for i in range(0, len(all_lines), LINES_PER_PAGE):
        pages.append(all_lines[i:i + LINES_PER_PAGE])
    if not pages:
        pages = [["(no messages)"]]
    return pages


def show_page():
    cyberpi.console.clear()
    pages = make_pages()
    global _page
    if _page >= len(pages):
        _page = len(pages) - 1
    if _page < 0:
        _page = 0
    page = pages[_page]
    for line in page:
        cyberpi.console.println(line)


def add_message(text):
    _messages.insert(0, text)
    if len(_messages) > 20:
        _messages.pop()
    save_messages()
    global _page
    _page = 0
    show_page()


def clear_messages():
    global _messages, _page
    _messages = []
    _page = 0
    save_messages()
    show_page()


def page_down():
    global _page
    pages = make_pages()
    if _page < len(pages) - 1:
        _page += 1
        show_page()


def page_up():
    global _page
    if _page > 0:
        _page -= 1
        show_page()


def on_message(topic, msg):
    try:
        text = msg.decode("utf-8")
    except:
        text = str(msg)
    add_message(text)
    cyberpi.led.on("red")
    # 提示音
    try:
        cyberpi.audio.play_note(80, 0.1)
    except:
        pass


# ============================================================
# 主程式
# ============================================================

cyberpi.console.clear()
cyberpi.console.println("Loading...")
load_messages()
show_page()
sleep(0.8)

cyberpi.console.clear()
cyberpi.console.println("WiFi...")

wlan = network.WLAN(network.STA_IF)
wlan.active(True)
wlan.connect(WIFI_SSID, WIFI_PASS)

while not wlan.isconnected():
    sleep(0.5)

ip = wlan.ifconfig()[0]

# 用 WiFi MAC 位址當裝置 ID（唯一、不需手動設定）
try:
    mac_bytes = wlan.config('mac')
    DEVICE_ID = hexlify(mac_bytes).decode()[-4:].upper()  # 尾 4 碼，大寫
except:
    DEVICE_ID = str(time.ticks_ms())[-4:]  # fallback
# SUB msg（收 Abu 回覆）, PUB cmd（發命令給 Abu）
MQTT_SUB_TOPIC = MQTT_TOPIC_PREFIX + "/" + DEVICE_ID.upper() + "/msg"
MQTT_PUB_TOPIC = MQTT_TOPIC_PREFIX + "/" + DEVICE_ID.upper() + "/cmd"
MQTT_CLIENT_ID = "cyberpi-" + DEVICE_ID

cyberpi.console.clear()
cyberpi.console.println("WiFi OK")
cyberpi.console.println("IP:" + ip)
cyberpi.console.println("ID:" + DEVICE_ID)
cyberpi.led.on("cyan")
sleep(1.0)

cyberpi.console.println("MQTT...")
client = None

while True:
    try:
        client = MQTTClient(MQTT_CLIENT_ID, MQTT_BROKER, MQTT_PORT)
        client.set_callback(on_message)
        client.connect()

        cyberpi.console.clear()
        cyberpi.console.println("MQTT OK")
        cyberpi.console.println("emqx.io")
        cyberpi.console.println(MQTT_SUB_TOPIC)
        cyberpi.led.on("green")
        try:
            cyberpi.audio.play_note(60, 0.15)
            sleep(0.15)
            cyberpi.audio.play_note(72, 0.15)
        except:
            pass
        sleep(0.3)

        client.subscribe(MQTT_SUB_TOPIC)

        # 發送註冊訊息到儀表板
        ONL_TOPIC = MQTT_TOPIC_PREFIX + "/" + DEVICE_ID + "/online"
        try:
            client.publish(ONL_TOPIC, "[CyberPi " + DEVICE_ID + " online]", retain=True)
        except:
            pass

        flash_until = 0
        last_ping = time.ticks_ms()
        last_hb = time.ticks_ms()  # 心跳計時
        btn_cd = 0
        show_page()
        cyberpi.led.on("green")

        while True:
            now_btn = time.ticks_ms()

            if now_btn > btn_cd:
                # 測多種 API
                try:
                    y = cyberpi.joystick.get_y()
                except:
                    y = 0
                try:
                    up_p = cyberpi.controller.is_press('up')
                    dn_p = cyberpi.controller.is_press('down')
                except:
                    up_p = False
                    dn_p = False

                if y > 30 or up_p:
                    cyberpi.led.on("blue")
                    page_up()
                    flash_until = now_btn + 300
                    btn_cd = now_btn + 500
                    try:
                        cyberpi.audio.play_note(84, 0.05)
                    except:
                        pass
                elif y < -30 or dn_p:
                    cyberpi.led.on("yellow")
                    page_down()
                    flash_until = now_btn + 300
                    btn_cd = now_btn + 500
                    try:
                        cyberpi.audio.play_note(72, 0.05)
                    except:
                        pass
                # 中鍵清除（controller.is_press）
                try:
                    if cyberpi.controller.is_press('middle'):
                        cyberpi.led.on("red")
                        clear_messages()
                        flash_until = now_btn + 300
                        btn_cd = now_btn + 500
                except:
                    pass

            if flash_until > 0 and time.ticks_ms() > flash_until:
                cyberpi.led.on("green")
                flash_until = 0

            try:
                client.check_msg()
            except:
                pass

            now = time.ticks_ms()
            if now - last_ping > 30000:
                try:
                    client.ping()
                except:
                    pass
                last_ping = now
            # 每 60 秒發一次心跳（儀表板用）
            if now - last_hb > 60000:
                try:
                    client.publish(ONL_TOPIC, "[hb]", retain=True)
                except:
                    pass
                last_hb = now

    except Exception as e:
        cyberpi.console.println("Err:" + str(e))
        sleep(5)

    if client:
        try:
            client.sock.close()
        except:
            pass
    client = None

    cyberpi.led.on("cyan")
    cyberpi.console.clear()
    cyberpi.console.println("Retry...")
    sleep(5)
