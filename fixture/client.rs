// Guest-only probe for the unpacked Home Assistant demo or a synthetic fixture.
use std::io::{Read, Write};
use std::net::TcpStream;

const SERVER: &str = "127.0.0.1:8123";

fn request(method: &str, path: &str, host: &str, status: u16, mime: &str) -> Vec<u8> {
    let mut socket = TcpStream::connect(SERVER).expect("connect to guest");
    socket.set_read_timeout(Some(std::time::Duration::from_secs(12))).unwrap();
    write!(socket, "{method} {path} HTTP/1.1\r\nHost: {host}\r\nAccept: */*\r\nConnection: close\r\n\r\n").unwrap();
    let mut data = Vec::new();
    socket.take(4 * 1024 * 1024).read_to_end(&mut data).unwrap();
    let pos = data.windows(4).position(|b| b == b"\r\n\r\n").expect("response headers");
    let meta = std::str::from_utf8(&data[..pos]).unwrap();
    let len = data.len() - pos - 4;
    println!("haclient {method} {path} {} ({len} bytes)", meta.lines().next().unwrap_or_default());
    assert!(meta.starts_with(&format!("HTTP/1.1 {status} ")));
    assert!(meta.contains(mime));
    if method == "GET" {
        let n = meta.lines().find_map(|s| s.strip_prefix("Content-Length: ")).unwrap();
        assert_eq!(len, n.parse::<usize>().unwrap());
    }
    data[pos+4..].to_vec()
}

fn demo(index: &str) {
    assert!(index.contains("<ha-demo></ha-demo>"));
    let (_, preload) = index.split_once("rel=\"modulepreload\" href=\"").unwrap();
    let (path, _) = preload.split_once('"').unwrap();
    assert!(path.starts_with("/frontend_latest/main.") && path.ends_with(".js"));
    assert!(index.contains(&format!("import(\"{path}\")")));
    let js = request("GET", path, SERVER, 200, "Content-Type: text/javascript");
    let source = std::str::from_utf8(&js).unwrap();
    assert!(source.contains("ha-demo") && source.contains("mockTheme"));
    // Resolve a second module through the pinned demo's Rspack chunk map.
    let (_, hashes) = source.split_once("1002:\"").unwrap();
    let (hash, _) = hashes.split_once('"').unwrap();
    assert!(hash.len() == 16 && hash.bytes().all(|ch| ch.is_ascii_hexdigit()));
    let chunk = format!("/frontend_latest/1002.{hash}.js");
    let module = request("GET", &chunk, SERVER, 200, "Content-Type: text/javascript");
    assert!(std::str::from_utf8(&module).unwrap().contains("__rspack_esm_ids=[1002]"));
    let manifest = request("GET", "/manifest.json", SERVER, 200, "Content-Type: application/json");
    assert!(std::str::from_utf8(&manifest).unwrap().contains("Home Assistant Demo"));
    let logo = request("GET", "/static/images/home-assistant-logo-loading.svg", SERVER, 200, "Content-Type: image/svg+xml");
    assert!(std::str::from_utf8(&logo).unwrap().contains("<svg"));
    let font = request("GET", "/static/fonts/roboto/Roboto-Regular.woff2", SERVER, 200, "Content-Type: font/woff2");
    assert!(font.starts_with(b"wOF2"));
    println!("haclient: Home Assistant Demo assets passed");
}

fn main() {
    let index = request("GET", "/?v=2", SERVER, 200, "Content-Type: text/html");
    let index = std::str::from_utf8(&index).unwrap();
    if index.contains("<title>Home Assistant Demo</title>") {
        return demo(index);
    }
    assert!(index.starts_with("<!doctype html>"));
    let js = request("GET", "/app.js", SERVER, 200, "Content-Type: text/javascript");
    assert!(js.starts_with(b"export const"));
    let big = request("GET", "/large.bin", SERVER, 200, "Content-Type: application/octet-stream");
    assert_eq!(big.len(), 128 * 1024);
    assert!(big.iter().enumerate().all(|(i,v)| *v == (i % 256) as u8));
    assert!(request("HEAD", "/index.html", SERVER, 200, "Content-Type: text/html").is_empty());
    request("GET", "/missing.js", SERVER, 404, "");
    request("GET", "/%2e%2e/foo", SERVER, 400, "");
    request("GET", "/", "invalid", 400, "");
    request("POST", "/", SERVER, 405, "");
    println!("haclient: loopback passed");
}
