//! Milestones emit no URLs, page text, tokens or input data.
use super::{DEVICE_PIXEL_RATIO, DIAGNOSTICS, VIEW_H, VIEW_W};
pub fn report(stage: &str, millis: u64) {
    if DIAGNOSTICS {
        let memory = violet::sys("memory");
        let values = memory.split_whitespace().filter(|part| {
            matches!(part.split_once('=').map(|p| p.0),
                Some("free" | "total" | "apps_pool" | "heap_free" | "pm_heap_free" |
                     "apps" | "refused" | "pressure"))
        }).collect::<Vec<_>>().join(" ");
        violet::log(&format!("raster: {stage} {millis}ms {VIEW_W}x{VIEW_H} dpr={DEVICE_PIXEL_RATIO} {values}"));
    }
}
