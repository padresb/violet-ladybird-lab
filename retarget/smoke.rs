//! Replaces only the test bundle's main process. The C helper and library stay intact.
mod profile;
const DIAGNOSTICS: bool = true;
const VIEW_H: u32 = 0;
const VIEW_W: u32 = 0;
const DEVICE_PIXEL_RATIO: f32 = 1.0;

unsafe extern "C" {
    fn next_count() -> u32;
}

fn main() {
    profile::report("link-test", 0);
    assert_eq!(unsafe { next_count() }, 2);
    let counter = std::thread::spawn(|| unsafe { next_count() }).join().unwrap();
    assert_eq!(counter, 2);
    assert_eq!(unsafe { next_count() }, 3);
    let status = std::process::Command::new("/apps/ldcheck/libexec/worker").arg("child").status().unwrap();
    assert!(status.success());
    assert_eq!(unsafe { next_count() }, 4);
    println!("retarget: Rust TLS and C worker passed");
}
