//! Single-use app for checking the simulator's additional guest pages.
fn main() {
    const MIB: usize = 352;
    const WORDS_PER_PAGE: usize = 4096 / 4;
    let mut pages = vec![0u32; MIB * 1024 * 1024 / 4];
    println!("capcheck: checking {MIB} MiB of guest pages");
    for (i, row) in pages.chunks_exact_mut(WORDS_PER_PAGE).enumerate() {
        row[0] = (i as u32) + 1;
        row[WORDS_PER_PAGE - 1] = !row[0];
        if (i + 1) % 16384 == 0 {
            println!("capcheck: {} MiB written", (i + 1) / 256);
        }
    }
    let readback = std::hint::black_box(&pages);
    for (i, row) in readback.chunks_exact(WORDS_PER_PAGE).enumerate() {
        let value = (i as u32) + 1;
        assert_eq!(row[0], value);
        assert_eq!(row[WORDS_PER_PAGE - 1], !value);
    }
    println!("capcheck: read back {} pages in {MIB} MiB", pages.len() / WORDS_PER_PAGE);
}
