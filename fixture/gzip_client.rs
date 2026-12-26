// Check gzip negotiation and streaming inside the guest. tools/verify_demo.py
// independently decompresses every file and compares it with the upstream ZIP.
use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

fn check(encoding: &str, expected: u16) {
    let host = "127.0.0.1:8123";
    let mut socket = TcpStream::connect(host).expect("connect to guest");
    socket.set_read_timeout(Some(Duration::from_secs(12))).unwrap();
    write!(socket, "GET / HTTP/1.1\r\nHost: {host}\r\nAccept-Encoding: {encoding}\r\nConnection: close\r\n\r\n").unwrap();
    let mut data = Vec::new();
    socket.take(65536).read_to_end(&mut data).unwrap();
    let pos = data.windows(4).position(|w| w == b"\r\n\r\n").unwrap();
    let meta = std::str::from_utf8(&data[..pos]).unwrap();
    assert!(meta.starts_with(&format!("HTTP/1.1 {expected} ")));
    let len = meta.lines().find_map(|s| s.strip_prefix("Content-Length: ")).unwrap();
    let body = &data[pos+4..];
    assert_eq!(len.parse::<usize>().unwrap(), body.len());
    if expected == 200 {
        assert!(meta.contains("Content-Encoding: gzip") && meta.contains("Content-Type: text/html"));
        assert!(body.starts_with(&[0x1f, 0x8b, 8]));
    } else {
        assert!(body.is_empty());
    }
}

fn main() {
    check("identity", 406);
    check("gzip;q=0", 406);
    check("gzip, deflate, br", 200);
    println!("haclient: gzip delivery passed");
}
