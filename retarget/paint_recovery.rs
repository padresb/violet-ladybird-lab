//! Bounded requests for an engine frame after an unanswered interaction.
//! The caller supplies monotonic milliseconds and the live renderer height.
//! Native toolbar draws, touch marks and spinner ticks are not page paints.

const RESPONSE_MS: u64 = 1_200;
const RETRY_MS: u64 = 1_200;
const RESTORE_MS: u64 = 200;
const COOLDOWN_MS: u64 = 10_000;
const REPEAT_MS: u64 = 30_000;

#[derive(Clone, Copy, Default)]
enum State {
    #[default]
    Idle,
    Await { due: u64, confirmed: bool },
    Retry { due: u64 },
    Grown { until: u64, base: u32, target: u32 },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Request {
    pub stage: &'static str,
    pub height: u32,
}

#[derive(Default)]
pub struct Recovery {
    state: State,
    unanswered: Option<u64>,
    requested: Option<u64>,
    quiet_until: u64,
}

impl Recovery {
    pub fn active(&self) -> bool {
        !matches!(self.state, State::Idle)
    }

    pub fn has_unanswered_input(&self, now: u64) -> bool {
        self.unanswered.is_some_and(|t| now.saturating_sub(t) <= REPEAT_MS)
    }

    /// One report per page gesture or forwarded key. Never one per move.
    pub fn input(&mut self, now: u64) {
        if now < self.quiet_until || matches!(self.state, State::Grown { .. }) {
            return;
        }
        self.arm(now, self.has_unanswered_input(now));
        self.unanswered = Some(now);
    }

    /// A completed navigation or a confirmed route change after user input.
    pub fn navigated(&mut self, now: u64) {
        if now >= self.quiet_until {
            self.arm(now, true);
        }
    }

    fn arm(&mut self, now: u64, confirmed: bool) {
        match &mut self.state {
            State::Idle => self.state = State::Await { due: now.saturating_add(RESPONSE_MS), confirmed },
            State::Await { confirmed: old, .. } => *old |= confirmed,
            State::Retry { .. } | State::Grown { .. } => {}
        }
    }

    /// A focus change cancels pending work. A temporary size must still be restored.
    pub fn cancel(&mut self) {
        self.unanswered = None;
        self.requested = None;
        if let State::Grown { until, .. } = &mut self.state {
            *until = 0;
        } else {
            self.state = State::Idle;
        }
    }

    /// Only a real on_paint callback calls this. Return latency for diagnostics.
    pub fn painted(&mut self, now: u64, height: u32) -> Option<u64> {
        self.unanswered = None;
        if let State::Grown { until, target, .. } = &mut self.state {
            if height == *target {
                *until = 0;
            }
        } else {
            self.state = State::Idle;
        }
        self.requested.take().map(|t| now.saturating_sub(t)).filter(|&ms| ms <= COOLDOWN_MS)
    }

    /// No new resize while an input is down or the view is inactive. Always
    /// restore to the caller's current size if the keyboard or focus changes.
    pub fn tick(&mut self, now: u64, base: u32, extra: u32, ready: bool) -> Option<Request> {
        match self.state {
            State::Await { due, confirmed } if ready && now >= due => {
                self.requested = Some(now);
                self.state = if confirmed {
                    State::Retry { due: now.saturating_add(RETRY_MS) }
                } else {
                    State::Idle
                };
                Some(Request { stage: "same-size", height: base })
            }
            State::Retry { due } if ready && now >= due => {
                let target = base.saturating_add(extra.max(1));
                self.unanswered = None;
                self.requested = Some(now);
                self.quiet_until = now.saturating_add(COOLDOWN_MS);
                self.state = State::Grown { until: now.saturating_add(RESTORE_MS), base, target };
                Some(Request { stage: "grow", height: target })
            }
            State::Grown { until, base: original, .. } if now >= until || base != original || !ready => {
                self.state = State::Idle;
                Some(Request { stage: "restore", height: base })
            }
            _ => None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tick(r: &mut Recovery, now: u64) -> Option<Request> {
        r.tick(now, 1528, 2, true)
    }

    fn same() -> Option<Request> {
        Some(Request { stage: "same-size", height: 1528 })
    }

    fn grow() -> Option<Request> {
        Some(Request { stage: "grow", height: 1530 })
    }

    fn restored(height: u32) -> Option<Request> {
        Some(Request { stage: "restore", height })
    }

    const GROW_AT: u64 = RESPONSE_MS + RETRY_MS;

    #[test]
    fn no_ticks_when_idle_or_painted() {
        let mut r = Recovery::default();
        assert_eq!(tick(&mut r, 0), None);
        r.input(20);
        assert_eq!(r.painted(80, 1528), None);
        assert!(!r.has_unanswered_input(81));
        assert!(!r.active());
        assert_eq!(tick(&mut r, 12_000), None);
    }

    #[test]
    fn a_single_tap_only_asks_once_even_if_nothing_changes() {
        let mut r = Recovery::default();
        r.input(0);
        assert_eq!(tick(&mut r, RESPONSE_MS - 1), None);
        assert_eq!(tick(&mut r, RESPONSE_MS), same());
        assert_eq!(tick(&mut r, GROW_AT), None);
        assert!(!r.active());
        r.input(REPEAT_MS + 1);
        assert_eq!(tick(&mut r, REPEAT_MS + 1 + RESPONSE_MS), same());
        assert_eq!(tick(&mut r, REPEAT_MS + 1 + GROW_AT), None);
    }

    #[test]
    fn callback_between_stages_prevents_growth() {
        let mut r = Recovery::default();
        r.navigated(0);
        assert_eq!(tick(&mut r, RESPONSE_MS), same());
        assert_eq!(r.painted(RESPONSE_MS + 42, 1528), Some(42));
        assert_eq!(tick(&mut r, GROW_AT), None);
        assert!(!r.active());
    }

    #[test]
    fn two_unanswered_gestures_grow_once_then_restore_after_larger_paint() {
        let mut r = Recovery::default();
        r.input(0);
        assert_eq!(tick(&mut r, RESPONSE_MS), same());
        let second = 8_000;
        r.input(second);
        assert_eq!(tick(&mut r, second + RESPONSE_MS), same());
        assert_eq!(tick(&mut r, second + GROW_AT - 1), None);
        let raised = second + GROW_AT;
        assert_eq!(tick(&mut r, raised), grow());
        assert_eq!(tick(&mut r, raised + 1), None);
        assert_eq!(r.painted(raised + 50, 1530), Some(50));
        assert_eq!(tick(&mut r, raised + 50), restored(1528));
        r.input(raised + 51);
        r.navigated(raised + 55);
        assert_eq!(tick(&mut r, raised + COOLDOWN_MS - 1), None);
        assert!(!r.active());
        r.input(raised + COOLDOWN_MS);
        assert_eq!(tick(&mut r, raised + COOLDOWN_MS + RESPONSE_MS), same());
    }

    #[test]
    fn confirmed_route_has_a_hard_restore_deadline_and_no_retry_loop() {
        let mut r = Recovery::default();
        r.input(0);
        r.navigated(250);
        assert_eq!(tick(&mut r, RESPONSE_MS), same());
        assert_eq!(tick(&mut r, GROW_AT), grow());
        r.painted(GROW_AT + 10, 1528); // The previous size is still in flight.
        assert_eq!(tick(&mut r, GROW_AT + RESTORE_MS - 1), None);
        assert_eq!(tick(&mut r, GROW_AT + RESTORE_MS), restored(1528));
        assert_eq!(tick(&mut r, 100_000), None);
    }

    #[test]
    fn restore_follows_keyboard_and_scale_changes() {
        let mut r = Recovery::default();
        r.navigated(0);
        assert_eq!(r.tick(RESPONSE_MS, 724, 1, true), Some(Request { stage: "same-size", height: 724 }));
        assert_eq!(r.tick(GROW_AT, 724, 1, true), Some(Request { stage: "grow", height: 725 }));
        assert_eq!(r.tick(GROW_AT + 1, 494, 1, true), restored(494));
        assert_eq!(r.tick(GROW_AT + RESTORE_MS, 494, 1, true), None);
    }

    #[test]
    fn pause_during_a_gesture_and_cancel_on_loss_of_focus() {
        let mut r = Recovery::default();
        r.input(0);
        r.input(500);
        assert_eq!(r.tick(RESPONSE_MS, 1528, 2, false), None);
        assert_eq!(tick(&mut r, RESPONSE_MS + 50), same());
        r.cancel();
        assert_eq!(tick(&mut r, 10_000), None);
        r.navigated(10_000);
        assert_eq!(tick(&mut r, 10_000 + RESPONSE_MS), same());
        assert_eq!(tick(&mut r, 10_000 + GROW_AT), grow());
        r.cancel();
        assert_eq!(r.tick(10_001 + GROW_AT, 988, 2, false), restored(988));
        assert!(!r.active());
    }
}
