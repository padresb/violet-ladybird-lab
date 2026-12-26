// Independent VioletOS AArch64 client for the local, synthetic protocol test.
// The fixed RFC example handshake is only for this disposable loopback check.
use std::fs::File;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::time::Duration;

const HOST: &str = "127.0.0.1:8123";
const ORIGIN: &str = "http://127.0.0.1:8123";
const AUTH: &str = r#"{"type":"auth","access_token":"SYNTHETIC_VIOLET_PROTOCOL_TEST_ONLY"}"#;
const SUBSCRIBE: &str = r#"{"id":2,"type":"subscribe_events","event_type":"state_changed"}"#;
const TOGGLE: &str = r#"{"id":3,"type":"call_service","domain":"light","service":"toggle","target":{"entity_id":"light.violet_protocol_demo"},"service_data":{}}"#;

fn connect() -> TcpStream {
    let stream = TcpStream::connect(HOST).expect("guest-only server");
    stream.set_read_timeout(Some(Duration::from_secs(12))).unwrap();
    stream
}

struct Probe {
    stream: BufReader<TcpStream>,
    random: File,
}

impl Probe {
    fn handshake(origin: &str, expected: u16) -> Self {
        let mut socket = connect();
        write!(socket, "GET /api/websocket HTTP/1.1\r\nHost: {HOST}\r\nOrigin: {origin}\r\n\
            User-Agent: VioletGuestNativeProbe/1\r\nUpgrade: websocket\r\nConnection: keep-alive, Upgrade\r\n\
            Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").unwrap();
        let mut stream = BufReader::new(socket);
        let mut head = String::new();
        while !head.ends_with("\r\n\r\n") {
            assert!(head.len() < 8192 && stream.read_line(&mut head).unwrap() > 0);
        }
        assert!(head.starts_with(&format!("HTTP/1.1 {expected} ")));
        if expected == 101 {
            assert!(head.contains("Upgrade: websocket\r\n"));
            assert!(head.contains("Connection: Upgrade\r\n"));
            assert!(head.contains("Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n"));
        }
        Self {stream, random:File::open("/dev/urandom").unwrap()}
    }

    fn send(&mut self, opcode: u8, data: &[u8]) {
        assert!(data.len() < 8192);
        let mut wire = vec![0x80 | opcode];
        if data.len() < 126 {
            wire.push(0x80 | data.len() as u8);
        } else {
            wire.push(0xfe);
            wire.extend_from_slice(&(data.len() as u16).to_be_bytes());
        }
        let mut mask = [0u8;4];
        self.random.read_exact(&mut mask).unwrap();
        wire.extend_from_slice(&mask);
        wire.extend(data.iter().enumerate().map(|(i, b)| b ^ mask[i%4]));
        self.stream.get_mut().write_all(&wire).unwrap();
    }

    fn read_frame(&mut self, opcode: u8) -> Vec<u8> {
        let mut hdr = [0u8;2];
        self.stream.read_exact(&mut hdr).unwrap();
        assert_eq!(hdr[0], 0x80 | opcode);
        assert!(hdr[1] <= 126);
        let n = if hdr[1] == 126 {
            self.stream.read_exact(&mut hdr).unwrap();
            u16::from_be_bytes(hdr) as usize
        } else {hdr[1] as usize};
        assert!(n <= 8192);
        let mut body = vec![0; n];
        self.stream.read_exact(&mut body).unwrap();
        body
    }

    fn expect(&mut self, prefix: &str) -> String {
        let text = String::from_utf8(self.read_frame(1)).unwrap();
        assert!(text.starts_with(prefix));
        text
    }

    fn command(&mut self, json: &str) { self.send(1, json.as_bytes()); }
}

fn main() {
    let mut http = connect();
    write!(http, "GET / HTTP/1.1\r\nHost: {HOST}\r\nConnection: close\r\n\r\n").unwrap();
    let mut page = String::new();
    http.take(65536).read_to_string(&mut page).unwrap();
    assert!(page.starts_with("HTTP/1.1 200 OK"));
    assert!(page.contains("WebSocket protocol test") && page.contains("ws://127.0.0.1:8123/api/websocket"));
    println!("wsclient: local protocol page loaded");

    drop(Probe::handshake("null", 403));
    let mut refused = Probe::handshake(ORIGIN, 101);
    refused.expect(r#"{"type":"auth_required","#);
    refused.command(r#"{"type":"auth","access_token":"INVALID_SYNTHETIC_TEST"}"#);
    refused.expect(r#"{"type":"auth_invalid","#);
    assert_eq!(refused.read_frame(8), 1008u16.to_be_bytes());
    drop(refused);
    println!("wsclient: origin and synthetic rejection checks passed");

    let mut ws = Probe::handshake(ORIGIN, 101);
    ws.expect(r#"{"type":"auth_required","#);
    ws.command(AUTH);
    ws.expect(r#"{"type":"auth_ok","#);
    ws.send(9, b"test");
    assert_eq!(ws.read_frame(10), b"test");
    ws.command(r#"{"id":1,"type":"get_states"}"#);
    let before = ws.expect(r#"{"id":1,"type":"result","success":true,"result":[{"entity_id":"light.violet_protocol_demo","state":"off","#);
    ws.command(SUBSCRIBE);
    assert_eq!(ws.expect("{"), r#"{"id":2,"type":"result","success":true,"result":null}"#);
    ws.command(TOGGLE);
    let event = ws.expect(r#"{"id":2,"type":"event","event":{"event_type":"state_changed","origin":"LOCAL","#);
    let action = ws.expect(r#"{"id":3,"type":"result","success":true,"result":{"context":{"id":"mock-context-1","#);
    assert!(event.contains("mock-context-1") && action.contains(r#""response":null"#));
    ws.command(r#"{"id":4,"type":"get_states"}"#);
    let after = ws.expect(r#"{"id":4,"type":"result","success":true,"result":[{"entity_id":"light.violet_protocol_demo","state":"on","#);
    let entry = |s:String| s.split_once("\"result\":[").unwrap().1.strip_suffix("]}").unwrap().to_owned();
    assert!(event.contains(&format!(r#""old_state":{},"new_state":{}"#, entry(before), entry(after))));
    ws.command(r#"{"id":5,"type":"ping"}"#);
    assert_eq!(ws.expect("{"),r#"{"id":5,"type":"pong"}"#);
    ws.send(8, &1000u16.to_be_bytes());
    assert_eq!(ws.read_frame(8), 1000u16.to_be_bytes());
    println!("wsclient: protocol passed, synthetic state off to on");
}
