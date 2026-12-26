#!/bin/python3 -u
"""Guest-only HTTP and WebSocket protocol fixture. No upstream or real credentials."""
import base64
import hashlib
import json
import socket
import struct
import sys
import threading

HOST = '127.0.0.1:8123'
ORIGIN = 'http://' + HOST
ENTITY = 'light.violet_protocol_demo'
TOKEN = 'SYNTHETIC_VIOLET_PROTOCOL_TEST_ONLY'
VERSION = '2026.12.0-mock'
GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
PAGE = '/apps/hademo/index.html'
LIMIT = 8192


def read(file, n):
    data = file.read(n)
    if len(data) != n:
        raise EOFError()
    return data


def frame(file):
    # RFC 6455 subset for these compact, unfragmented JSON messages.
    first, second = read(file, 2)
    op = first & 15
    if (first & 0xf0) != 0x80 or not second & 128 or op not in (1, 8, 9, 10):
        raise ValueError()
    n = second & 127
    if n == 127 or (op >= 8 and n > 125):
        raise ValueError()
    if n == 126:
        n, = struct.unpack('!H', read(file, 2))
        if n < 126 or n > LIMIT:
            raise ValueError()
    mask = read(file, 4)
    return op, bytes(v ^ mask[j & 3] for j, v in enumerate(read(file, n)))


def transmit(sock, op, data):
    n = len(data)
    if n > LIMIT:
        raise ValueError()
    header = bytes([0x80 | op, n]) if n < 126 else struct.pack('!BBH', 0x80 | op, 126, n)
    sock.sendall(header + data)


def result(cmd, payload=None):
    return dict(id=cmd, type='result', success=True, result=payload)


def state(change):
    stamp = '2026-12-25T12:00:%02d.000000+00:00' % change
    context = dict(id='mock-context-%d' % change, parent_id=None, user_id='fake-user')
    return dict(entity_id=ENTITY, state='on' if change % 2 else 'off',
                attributes=dict(friendly_name='Reading light', supported_features=0),
                last_changed=stamp, last_updated=stamp, last_reported=stamp, context=context)


class Demo:
    """Each connection has a fresh simulated lamp. No cross-session state."""
    def __init__(self, label):
        self.label = label
        self.authorized = False
        self.subscription = None
        self.previous_id = 0
        self.change = 0
        self.confirmed = -1

    def log(self, event):
        # One write prevents interleaving with concurrent guest service logs.
        sys.stdout.write(f'WS_PROTOCOL {self.label} {event}\n')
        sys.stdout.flush()

    def receive(self, obj):
        if not isinstance(obj, dict):
            raise ValueError()
        if not self.authorized:
            if obj != {'type': 'auth', 'access_token': TOKEN}:
                self.log('auth_invalid')
                return [dict(type='auth_invalid', message='Synthetic fixture only')]
            self.authorized = True
            self.log('auth_ok')
            return [dict(type='auth_ok', ha_version=VERSION)]

        cmd, kind = obj.get('id'), obj.get('type')
        if type(cmd) is not int or cmd <= self.previous_id or cmd > 10000:
            raise ValueError()
        self.previous_id = cmd
        if kind == 'get_states':
            current = state(self.change)
            self.confirmed = self.change
            self.log('get_states ' + current['state'])
            return [result(cmd, [current])]
        if kind == 'subscribe_events' and obj.get('event_type') == 'state_changed':
            self.subscription = cmd
            self.log('subscribed state_changed')
            return [result(cmd)]
        if kind == 'call_service' and obj.get('domain') == 'light' and obj.get('service') == 'toggle' \
                and obj.get('target') == {'entity_id': ENTITY} and not obj.get('service_data') \
                and self.subscription is not None and self.change < 48:
            old = state(self.change)
            self.change += 1
            new = state(self.change)
            event = dict(event_type='state_changed', origin='LOCAL', time_fired=new['last_updated'],
                         context=new['context'], data=dict(entity_id=ENTITY, old_state=old, new_state=new))
            self.log('call_service toggle -> state_changed ' + new['state'])
            # Emit the subscription event before acknowledging the action to
            # exercise asynchronous message routing by id.
            return [dict(id=self.subscription, type='event', event=event),
                    result(cmd, dict(context=new['context'], response=None))]
        if kind == 'ping':
            if self.change > 0 and self.confirmed == self.change:
                self.log('state_confirmed ' + state(self.change)['state'])
            return [dict(id=cmd, type='pong')]
        return [dict(type='result', id=cmd, success=False,
                     error=dict(code='not_supported', message='Outside the simulated subset'))]


def websocket(sock, file, label):
    session = Demo(label)
    def send(obj):
        transmit(sock, 1, json.dumps(obj, separators=(',', ':')).encode('utf-8'))
    send(dict(type='auth_required', ha_version=VERSION))
    session.log('auth_required')
    for _ in range(180):
        op, payload = frame(file)
        if op == 8:
            transmit(sock, 8, payload)
            return
        if op == 9:
            transmit(sock, 10, payload)
        elif op == 1:
            for reply in session.receive(json.loads(payload.decode('utf-8'))):
                send(reply)
            if not session.authorized:
                transmit(sock, 8, struct.pack('!H', 1008))
                return
    transmit(sock, 8, struct.pack('!H', 1000))


def reply(sock, status, body=b''):
    sock.sendall(('HTTP/1.1 %s\r\nContent-Type: text/html; charset=utf-8\r\n'
                  'Content-Length: %d\r\nConnection: close\r\nCache-Control: no-store\r\n'
                  'X-Content-Type-Options: nosniff\r\n\r\n' % (status, len(body))).encode() + body)


def accept_key(value):
    if len(value) != 24 or len(base64.b64decode(value, validate=True)) != 16:
        raise ValueError()
    return base64.b64encode(hashlib.sha1(value.encode('ascii') + GUID).digest())


def serve(sock, file, page):
    header = bytearray()
    while len(header) < LIMIT and not header.endswith(b'\r\n\r\n'):
        header.extend(read(file, 1))
    if not header.endswith(b'\r\n\r\n'):
        return reply(sock, '400 Bad Request')
    lines = header[:-4].decode('latin1').split('\r\n')
    fields = {}
    for line in lines[1:]:
        key, value = line.split(':', 1)
        key = key.strip().lower()
        if key in fields:
            return reply(sock, '400 Bad Request')
        fields[key] = value.strip()
    req = lines[0].split()
    if len(req) != 3 or req[0] != 'GET' or fields.get('host') != HOST:
        return reply(sock, '400 Bad Request')
    if req[1] in ('/', '/index.html'):
        reply(sock, '200 OK', page)
        print('WS_PROTOCOL page delivered', flush=True)
        return
    if req[1] != '/api/websocket':
        return reply(sock, '404 Not Found')
    if (req[2] != 'HTTP/1.1' or fields.get('origin') != ORIGIN
            or fields.get('upgrade', '').lower() != 'websocket'
            or 'upgrade' not in [x.lower().strip() for x in fields.get('connection', '').split(',')]
            or fields.get('sec-websocket-version') != '13'):
        return reply(sock, '403 Forbidden')
    try:
        accept = accept_key(fields.get('sec-websocket-key', ''))
    except ValueError:
        return reply(sock, '400 Bad Request')
    sock.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                 b'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
    sock.settimeout(240)
    label = 'native' if fields.get('user-agent') == 'VioletGuestNativeProbe/1' else 'browser'
    websocket(sock, file, label)


def main():
    if sys.argv[0] != '/apps/hademo/server.py':
        raise SystemExit('Run the packaged fixture in the isolated VioletOS guest.')
    with open(PAGE, 'rb') as page_file:
        page = page_file.read()
    permit = threading.BoundedSemaphore(4)

    def worker(sock):
        try:
            with sock:
                sock.settimeout(8)
                with sock.makefile('rb') as file:
                    serve(sock, file, page)
        except (ValueError, OSError, EOFError, RecursionError) as exc:
            print('WS_PROTOCOL stream ended', type(exc).__name__, flush=True)
        finally:
            permit.release()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1', 8123))
        listener.listen(4)
        print('hademo ready on 127.0.0.1:8123 (WebSocket protocol test only)', flush=True)
        while True:
            permit.acquire()
            sock, _ = listener.accept()
            threading.Thread(target=worker, args=(sock,), daemon=True).start()


if __name__ == '__main__':
    main()
