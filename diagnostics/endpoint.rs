// This route exists only in the instrumented fixture. The host, method and
// decoded path have already passed the original server's request validation.
fn diagnostic_fields(key: &str) -> Option<(u8, &str, &str)> {
    let path = key.strip_prefix("/__violet_diag__/")?;
    let mut parts = path.split('/');
    let seq = parts.next()?.parse::<u8>().ok()?;
    let event = parts.next()?;
    let message = parts.next()?;
    if !(1..=40).contains(&seq) || parts.next().is_some()
        || !matches!(event, "start" | "error" | "resource" | "rejection" | "module"
            | "module_error" | "apis" | "missing" | "dom" | "dashboard" | "waiting"
            | "probe_error" | "gate" | "tla" | "transport_test")
        || message.is_empty() || message.len() > 168
        || !message.bytes().all(|b| b.is_ascii_alphanumeric() || b"_. =:(),+-".contains(&b)) {
        return None;
    }
    Some((seq, event, message))
}

fn diagnostic_reply(s: &mut TcpStream, key: &str) -> io::Result<()> {
    static MESSAGES: AtomicUsize = AtomicUsize::new(0);
    let Some((seq, event, message)) = diagnostic_fields(key) else {
        return fail(s, "400 Bad Request");
    };
    if MESSAGES.fetch_add(1, Ordering::Relaxed) >= 64 {
        return fail(s, "429 Too Many Requests");
    }
    println!("HA_DIAG {seq} {event} {message}");
    s.write_all(b"HTTP/1.1 204 No Content\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n")
}

#[test]
fn bounded_diagnostic_path() {
    let sample = path("/__violet_diag__/4/module_error/TypeError%3A%20array.findLast").unwrap();
    assert_eq!(diagnostic_fields(&sample), Some((4, "module_error", "TypeError: array.findLast")));
    for raw in ["0/dom/test", "41/dom/test", "1/bogus/test", "2/dom/x/y",
                "2/start/", "1/dom/x\n", "1/dom/secret?query"] {
        assert!(diagnostic_fields(&format!("/__violet_diag__/{raw}")).is_none());
    }
    assert!(diagnostic_fields(&format!("/__violet_diag__/1/dom/{}", "a".repeat(169))).is_none());
}
