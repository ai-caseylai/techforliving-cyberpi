#!/usr/bin/env python3
"""
Simple WebSocket server for CyberPi.
CyberPi 連過來後，可以在 terminal 打字回覆。
"""

import socket
import struct
import hashlib
import base64
import sys
import select
import os

HOST = '0.0.0.0'
PORT = 18081

def ws_handshake(conn):
    """Perform WebSocket handshake."""
    conn.settimeout(5)  # 5s timeout for handshake
    data = conn.recv(4096).decode()
    conn.settimeout(None)  # back to blocking for send
    conn.setblocking(False)
    key = None
    for line in data.split('\r\n'):
        if line.startswith('Sec-WebSocket-Key:'):
            key = line.split(':')[1].strip()
    if not key:
        return False
    guid = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
    accept = base64.b64encode(hashlib.sha1((key + guid).encode()).digest()).decode()
    resp = (
        'HTTP/1.1 101 Switching Protocols\r\n'
        'Upgrade: websocket\r\n'
        'Connection: Upgrade\r\n'
        f'Sec-WebSocket-Accept: {accept}\r\n\r\n'
    )
    conn.sendall(resp.encode())
    return True

def ws_recv(conn):
    """Receive one WebSocket text frame."""
    try:
        r, _, _ = select.select([conn], [], [], 0.5)
        if not r:
            return None
        data = conn.recv(65536)
        if not data:
            return None
    except:
        return None

    buf = data
    if len(buf) < 2:
        return None
    op = buf[0] & 0x0F
    masked = buf[1] & 0x80
    length = buf[1] & 0x7F
    off = 2

    if length == 126:
        if len(buf) < 4: return None
        length = struct.unpack('>H', buf[2:4])[0]
        off = 4
    elif length == 127:
        if len(buf) < 10: return None
        length = struct.unpack('>Q', buf[2:10])[0]
        off = 10

    if masked:
        if len(buf) < off + 4: return None
        mask = buf[off:off+4]
        off += 4

    if len(buf) < off + length:
        return None

    payload = buf[off:off+length]
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

    if op == 0x01:
        return payload.decode('utf-8', errors='replace')
    elif op == 0x08:
        return None  # close
    return None

def ws_send(conn, text):
    """Send a text frame."""
    data = text.encode('utf-8')
    frame = bytearray([0x81])  # FIN + text, unmasked
    n = len(data)
    if n < 126:
        frame.append(n)
    elif n < 65536:
        frame.append(126)
        frame.extend(struct.pack('>H', n))
    else:
        frame.append(127)
        frame.extend(struct.pack('>Q', n))
    frame.extend(data)
    try:
        conn.sendall(bytes(frame))
    except:
        pass


def main():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)
    server.setblocking(False)

    print(f'WebSocket server on ws://{HOST}:{PORT}')
    print('Waiting for CyberPi...')

    conn = None
    addr = None

    while True:
        if conn is None:
            r, _, _ = select.select([server], [], [], 1)
            if r:
                conn, addr = server.accept()
                print(f'\nConnected: {addr}')
                if not ws_handshake(conn):
                    print('Handshake failed')
                    conn.close()
                    conn = None
                    continue
                conn.setblocking(False)  # back to non-blocking for main loop
                print('Handshake OK. Type to send, Ctrl+C to quit.\n> ', end='', flush=True)
            # Check stdin
            r, _, _ = select.select([sys.stdin], [], [], 0)
            if r:
                line = sys.stdin.readline()
                if conn:
                    ws_send(conn, line.strip())
                    print('> ', end='', flush=True)
            continue

        # Check for incoming WebSocket messages
        msg = ws_recv(conn)
        if msg is not None:
            if msg:
                print(f'\n← CyberPi: {msg}\n> ', end='', flush=True)

        # Check stdin for outgoing messages
        r, _, _ = select.select([sys.stdin], [], [], 0)
        if r:
            line = sys.stdin.readline()
            if not line:
                break
            if conn:
                ws_send(conn, line.strip())
            print('> ', end='', flush=True)

        # Check if connection is still alive
        if conn:
            try:
                # Send empty probe
                pass
            except:
                print(f'\nDisconnected: {addr}')
                conn.close()
                conn = None


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nBye')
