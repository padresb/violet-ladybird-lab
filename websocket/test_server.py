"""Offline tests. No sockets or host listeners."""
import io
import struct
import unittest
from server import Demo, ENTITY, TOKEN, accept_key, frame, serve, transmit


class Pipe:
    def __init__(self):
        self.data = bytearray()

    def sendall(self, block):
        self.data.extend(block)


def masked(text, opcode=1):
    data = text.encode()
    mask = b'abcd'
    wire = bytes([128 + opcode, 128 + len(data)]) if len(data) < 126 else struct.pack('!BBH', 128 + opcode, 254, len(data))
    return wire + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))


class TestFixture(unittest.TestCase):
    def test_handshake_and_frame_boundaries(self):
        self.assertEqual(accept_key('dGhlIHNhbXBsZSBub25jZQ=='), b's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')
        for n in (0, 1, 125, 126, 127, 255, 256, 8192):
            msg = 'A' * n
            self.assertEqual(frame(io.BytesIO(masked(msg))), (1, msg.encode()))
            sink = Pipe()
            transmit(sink, 1, msg.encode())
            self.assertEqual(sink.data[1] & 0x80, 0)
            self.assertEqual(len(sink.data), n + (2 if n < 126 else 4))

    def test_auth_and_per_connection_state(self):
        wrong = Demo('unit')
        wrong.log = lambda _: None
        self.assertEqual(wrong.receive(dict(type='get_states', id=1))[0]['type'], 'auth_invalid')
        for _ in range(2):
            fixture = Demo('unit')
            fixture.log = lambda _: None
            self.assertEqual(fixture.receive(dict(type='auth', access_token=TOKEN))[0]['type'], 'auth_ok')
            self.assertEqual(fixture.receive(dict(type='get_states',id=1))[0]['result'][0]['state'], 'off')
            fixture.receive(dict(type='subscribe_events',id=2,event_type='state_changed'))
            action = dict(type='call_service',id=3,domain='light',service='toggle',target=dict(entity_id='light.other'))
            self.assertFalse(fixture.receive(action)[0]['success'])
            action.update(id=4,target=dict(entity_id=ENTITY))
            event, reply = fixture.receive(action)
            self.assertEqual((event['id'], reply['id']), (2, 4))
            self.assertEqual(event['event']['data']['new_state']['state'],'on')
            self.assertEqual(event['event']['context'],reply['result']['context'])
            self.assertEqual(fixture.receive(dict(type='get_states',id=5))[0]['result'][0],event['event']['data']['new_state'])

    def test_origin_and_path_scope(self):
        for request, expected in [(b'GET / HTTP/1.1\r\nHost: localhost:8123',400),
                                  (b'GET /api/websocket HTTP/1.1\r\nHost: 127.0.0.1:8123\r\nOrigin: null',403),
                                  (b'GET /api/config HTTP/1.1\r\nHost: 127.0.0.1:8123',404)]:
            sink = Pipe()
            serve(sink,io.BytesIO(request+b'\r\n\r\n'),b'')
            self.assertTrue(sink.data.startswith(f'HTTP/1.1 {expected} '.encode()))

    def test_fixed_limits(self):
        for wire in (b'\x81\x00', b'\x01\x80', masked('x'*8193), masked('x'*126,9)):
            with self.assertRaises(ValueError):
                frame(io.BytesIO(wire))


if __name__ == '__main__':
    unittest.main()
