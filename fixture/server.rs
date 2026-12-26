// Guest-only fixture server. Reads the packed, immutable public assets once per request.
// URL input is never joined to a filesystem path. There is no upstream or proxy.
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;
use std::sync::atomic::{AtomicUsize, Ordering};

const ADDRESS: &str = "127.0.0.1:8123";
const SITE: &str = "/apps/hademo/site/content";
const INDEX: &str = "/apps/hademo/site/index";
const MAX_HEADERS: u64 = 16384;
const MAX_ENTRIES: usize = 50000;

struct Asset {
    offset: u64,
    bytes: u64,
    mime: String,
    gzip: bool,
}
type Catalog = BTreeMap<String, Asset>;

fn catalog(text: &str, size: u64) -> Option<Catalog> {
    let mut map = BTreeMap::new();
    for line in text.lines() {
        let mut parts = line.split('\t');
        let key = parts.next()?;
        let offset: u64 = parts.next()?.parse().ok()?;
        let bytes: u64 = parts.next()?.parse().ok()?;
        let mime = parts.next()?.to_string();
        let gzip = match parts.next()? { "1"=>true, "0"=>false, _=>return None };
        if map.len() >= MAX_ENTRIES || offset.checked_add(bytes)? > size || parts.next().is_some()
            || !mime.is_ascii() || mime.chars().any(|c| c.is_control()) {return None;}
        if map.insert(key.to_string(), Asset { offset, bytes, mime, gzip }).is_some() {return None;}
    }
    map.contains_key("/index.html").then_some(map)
}

fn path(raw: &str) -> Option<String> {
    let raw = raw.split('?').next()?;
    if !raw.starts_with('/') || raw.starts_with("//") || raw.len() > 2048 { return None; }
    let mut s = Vec::with_capacity(raw.len());
    let mut chars = raw.bytes();
    while let Some(mut byte) = chars.next() {
        if byte == b'%' {
            let hi = (chars.next()? as char).to_digit(16)?;
            let lo = (chars.next()? as char).to_digit(16)?;
            byte = (hi * 16 + lo) as u8;
            if byte==b'/' {return None;}
        }
        if byte < 32 || byte == 127 || byte == b'\\' {return None;}
        s.push(byte);
    }
    let mut key=String::from_utf8(s).ok()?;
    if key.contains("//") || key.split('/').any(|part| part=="." || part=="..") {return None;}
    if key.ends_with('/') {key.push_str("index.html");}
    Some(key)
}

// Log only known asset names from the immutable site index. Never echo a
// request header, query string, or user-supplied URL into the guest log.
fn trace(asset_name: &str, size: u64, head: bool) {
    static INDEX: AtomicUsize = AtomicUsize::new(0);
    static MAIN: AtomicUsize = AtomicUsize::new(0);
    static CHUNKS: AtomicUsize = AtomicUsize::new(0);
    let (count, limit) = if asset_name == "/index.html" {
        (&INDEX, 2)
    } else if asset_name.starts_with("/frontend_latest/main.") && asset_name.ends_with(".js") {
        (&MAIN, 2)
    } else if asset_name.starts_with("/frontend_latest/") && asset_name.ends_with(".js") {
        (&CHUNKS, 6)
    } else {
        return;
    };
    if count.fetch_add(1, Ordering::Relaxed) < limit {
        let method = if head { "HEAD" } else { "GET" };
        println!("hademo {method} {asset_name} 200 ({size} bytes)");
    }
}

fn fail(s: &mut TcpStream, status: &str) -> io::Result<()> {
    static ERRORS: AtomicUsize = AtomicUsize::new(0);
    if ERRORS.fetch_add(1, Ordering::Relaxed) < 4 {
        println!("hademo response {status}");
    }
    write!(s,"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
}

fn serve(mut s: TcpStream, map: &Catalog) -> io::Result<()> {
    s.set_read_timeout(Some(Duration::from_secs(4)))?;
    let mut req = BufReader::new((&s).take(MAX_HEADERS));
    let mut line = String::new();
    req.read_line(&mut line)?;
    let mut fields = line.split_ascii_whitespace();
    let head = match fields.next() {
        Some("HEAD") => true,
        Some("GET") => false,
        Some(_) => return fail(&mut s,"405 Method Not Allowed"),
        None => return Ok(()),
    };
    let Some(key)=fields.next().and_then(path) else {return fail(&mut s,"400 Bad Request");};
    if !matches!(fields.next(),Some("HTTP/1.1" | "HTTP/1.0")) || fields.next().is_some() {
        return fail(&mut s,"400 Bad Request");
    }
    let mut host = false;
    let mut html = false;
    let mut gzip = false;
    loop {
        line.clear();
        if req.read_line(&mut line)?==0 {return fail(&mut s,"431 Request Header Fields Too Large");}
        if line=="\r\n" || line=="\n" {break;}
        let Some((k,v))=line.trim_end().split_once(':') else {return fail(&mut s,"400 Bad Request");};
        if k.eq_ignore_ascii_case("Host") {
            if host || v.trim()!=ADDRESS {return fail(&mut s,"400 Bad Request");}
            host=true;
        } else if k.eq_ignore_ascii_case("Accept") {
            html=v.contains("text/html");
        } else if k.eq_ignore_ascii_case("Accept-Encoding") {
            gzip=v.split(',').any(|e|e.trim().eq_ignore_ascii_case("gzip"));
        }
    }
    if !host {return fail(&mut s,"400 Bad Request");}
    let Some((name, asset))=map.get_key_value(&key).or_else(|| {
        if html && !key.rsplit('/').next()?.contains('.') && !key.starts_with("/api/") {
            map.get_key_value("/index.html")
        } else {None}
    }) else {return fail(&mut s,"404 Not Found");};
    if asset.gzip && !gzip {return fail(&mut s,"406 Not Acceptable");}
    let mut file=File::open(SITE)?;
    file.seek(SeekFrom::Start(asset.offset))?;
    let encoding=if asset.gzip {"Content-Encoding: gzip\r\n"} else {""};
    write!(s,"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: {}\r\nContent-Length: {}\r\n{}X-Content-Type-Options: nosniff\r\nCache-Control: private, max-age=3600\r\n\r\n",asset.mime,asset.bytes,encoding)?;
    if !head {
        let mut remaining=asset.bytes;
        let mut buf=[0u8; 16384];
        while remaining>0 {
            let n=remaining.min(buf.len() as u64) as usize;
            file.read_exact(&mut buf[..n])?;
            s.write_all(&buf[..n])?;
            remaining-=n as u64;
        }
    }
    trace(name, if head { 0 } else { asset.bytes }, head);
    Ok(())
}
fn main()->io::Result<()> {
    let text=std::fs::read_to_string(INDEX)?;
    let size=std::fs::metadata(SITE)?.len();
    let map=catalog(&text,size).ok_or_else(||io::Error::other("invalid fixture index"))?;
    drop(text);
    let listener=TcpListener::bind(ADDRESS)?;
    println!("hademo ready on {ADDRESS} ({} files)", map.len());
    std::thread::scope(|scope| {
        for _ in 0..4 {
            scope.spawn(|| {
                for conn in listener.incoming() {
                    match conn {
                        Ok(stream) => {if let Err(err)=serve(stream,&map) {eprintln!("hademo: {err}");}}
                        Err(err) if err.kind()==io::ErrorKind::Interrupted=>continue,
                        Err(err)=>{eprintln!("hademo accept: {err}"); break;}
                    }
                }
            });
        }
    });
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn paths() {
        assert_eq!(path("/?demo"), Some("/index.html".to_string()));
        assert_eq!(path("/assets/file%20path.mjs?v=3"), Some("/assets/file path.mjs".to_string()));
        for v in ["http://host/", "//foo", "/%2fexample", "/a/../b", "/%2e%2e/a", "/%00", "/a\\b", "/%xy", "/bad%"] {
            assert_eq!(path(v),None);
        }
    }
    #[test]
    fn index_bounds() {
        let valid="/index.html\t0\t12\ttext/html\t0\n";
        assert!(catalog(valid,12).is_some());
        assert!(catalog(valid,11).is_none());
        assert!(catalog(&valid.repeat(2),24).is_none());
        assert!(catalog("/a.js\t0\t12\ttext/plain\t0",20).is_none());
        assert!(catalog("/index.html\t18446744073709551615\t1\ttext/plain\t0",20).is_none());
    }
}
