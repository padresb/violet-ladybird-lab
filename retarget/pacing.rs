//! Limit sustained CPU animation from the Rust event loop. Poll for input
//! between short rests. Never delay the first frame, user input or a load.

const PERIOD_MS: u64 = 50;
const MIN_STREAK: u8 = 8;
const BREAK_MS: u64 = 100;
const INPUT_GRACE_MS: u64 = 250;
const REPORT_MS: u64 = 5_000;

#[derive(Default)]
pub struct Pacer {
    streak: u8,
    last: Option<u64>,
    immediate_until: u64,
}

impl Pacer {
    pub fn input(&mut self, now: u64) {
        self.streak = 0;
        self.immediate_until = now.saturating_add(INPUT_GRACE_MS);
    }

    pub fn paint(&mut self, now: u64, loading: bool) {
        if loading {
            self.streak = 0;
        } else if self.last.is_some_and(|t| now.saturating_sub(t) <= BREAK_MS) {
            self.streak = self.streak.saturating_add(1);
        } else {
            self.streak = 1;
        }
        self.last = Some(now);
    }

    pub fn pacing(&self) -> bool {
        self.streak >= MIN_STREAK
    }

    /// The shim's timeout is an upper bound. Its pump returns immediately
    /// when IPC is ready, so leave queued animation work for the next turn.
    pub fn rest_ms(&self, now: u64, input_pending: bool, max_ms: u64) -> u64 {
        if !self.pacing() || input_pending || now < self.immediate_until {
            return 0;
        }
        let elapsed = now.saturating_sub(self.last.unwrap_or(now));
        PERIOD_MS.saturating_sub(elapsed).min(max_ms)
    }
}

#[derive(Default, Debug, PartialEq, Eq)]
pub struct Counts {
    pub callbacks: u32,
    pub paints: u32,
    pub native: u32,
    pub inputs: u32,
    pub rests_ms: u64,
    pub samples: u32,
    pub changed: u32,
}

#[derive(Default)]
pub struct Stats {
    pub counts: Counts,
    pub last_paint: Option<u64>,
    next_report: Option<u64>,
    next_sample: u64,
    previous: Option<(usize, usize, u64)>,
}

impl Stats {
    pub fn input(&mut self) {
        self.counts.inputs += 1;
    }

    pub fn paint(&mut self, now: u64, callbacks: u32, frame: &[u32], width: usize) {
        self.counts.callbacks += callbacks;
        self.counts.paints += 1;
        self.last_paint = Some(now);
        if now >= self.next_sample {
            self.next_sample = now.saturating_add(1_000);
            // At most once a second compare guest page content before any
            // touch marks or toolbar overlay. Never log pixels or checksums.
            let mut sum = 0u64;
            for &px in frame {
                sum = sum.rotate_left(7).wrapping_add(u64::from(px));
            }
            let sample = (width, frame.len(), sum);
            if let Some(old) = self.previous.replace(sample) {
                self.counts.samples += 1;
                self.counts.changed += u32::from(old != sample);
            }
        }
    }

    /// Emit five-second activity windows and one final quiet window. No
    /// reporting timer or extra pump is armed for a stationary page.
    pub fn report(&mut self, now: u64) -> Option<Counts> {
        let busy = self.counts.callbacks != 0 || self.counts.inputs != 0 || self.counts.native != 0;
        let Some(due) = self.next_report else {
            if busy {
                self.next_report = Some(now.saturating_add(REPORT_MS));
            }
            return None;
        };
        if now < due {
            return None;
        }
        self.next_report = busy.then_some(now.saturating_add(REPORT_MS));
        Some(std::mem::take(&mut self.counts))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn stream() -> Pacer {
        let mut p = Pacer::default();
        for i in 1..=8 {
            p.paint(i * 15, false);
        }
        p
    }

    #[test]
    fn wait_only_for_continuous_animation() {
        let mut p = Pacer::default();
        for i in 1..8 {
            p.paint(i * 15, false);
            assert_eq!(p.rest_ms(i * 15, false, 4), 0);
        }
        p.paint(120, false);
        assert_eq!(p.rest_ms(120, false, 4), 4);
        assert_eq!(p.rest_ms(169, false, 4), 1);
        assert_eq!(p.rest_ms(170, false, 4), 0);
        assert_eq!(p.rest_ms(2000, false, 4), 0);
        p.paint(2000, false);
        assert!(!p.pacing());
    }

    #[test]
    fn busy_pump_can_present_twenty_frames_a_second() {
        let mut p = stream();
        let mut now = 120;
        let mut frames = 0;
        while now < 1_120 {
            let rest = p.rest_ms(now, false, 4);
            if rest == 0 {
                frames += 1;
                p.paint(now, false);
            } else {
                now += rest;
            }
        }
        assert_eq!(frames, 19); // the frame at t=120 was already shown
        assert_eq!(p.rest_ms(now, false, 4), 0);
    }

    #[test]
    fn contact_keyboard_and_loading_avoid_pacing() {
        let mut p = stream();
        assert_eq!(p.rest_ms(121, true, 4), 0);
        p.input(121);
        assert!(!p.pacing());
        for now in (130..370).step_by(10) {
            p.paint(now, false);
            assert_eq!(p.rest_ms(now, false, 4), 0);
        }
        assert_eq!(p.rest_ms(371, false, 4), 4);
        p.paint(372, true);
        assert_eq!(p.rest_ms(373, false, 4), 0);
    }

    #[test]
    fn count_callbacks_separately_from_native_presents_and_content_changes() {
        let mut s = Stats::default();
        assert_eq!(s.report(0), None);
        s.paint(10, 2, &[1, 2], 2);
        assert_eq!(s.report(10), None);
        s.paint(1010, 1, &[1, 2], 2);
        s.paint(2010, 1, &[2, 1], 2);
        s.input();
        s.counts.native = 14;
        let c = s.report(5010).unwrap();
        assert_eq!((c.callbacks, c.paints, c.native, c.inputs), (4, 3, 14, 1));
        assert_eq!((c.samples, c.changed), (2, 1));
        assert_eq!(s.last_paint, Some(2010));
        assert_eq!(s.report(10_010), Some(Counts::default()));
        assert_eq!(s.report(15_010), None);
    }
}
