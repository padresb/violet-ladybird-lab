//! test_offline.py supplies the generated draw branch and pinned port's feedback.rs.
#![allow(dead_code)]
mod feedback;
use feedback::{Mark, Progress, MARK_MS};
use std::cell::RefCell;

const PLACEHOLDER: () = ();
const SPIN_BOX: &str = "spinner";
const BAR: &str = "bar";
type Canvas = Vec<&'static str>;

fn spinner(c: &mut Canvas, _: (), _: u64) { c.push(SPIN_BOX); }
fn progress_bar(c: &mut Canvas, _: Option<(f32, f32)>) { c.push(BAR); }

#[derive(Default)]
struct Chrome { mark: Option<Mark>, progress: Progress }
impl Chrome {
    fn placeholder(page: &bool) -> bool { *page }
    fn draw(&self, c: &mut Canvas, _: &bool, _: u64) { c.push("full"); }
}

#[derive(Default)]
struct Screen(Canvas);
impl Screen {
    fn canvas(&self) -> Canvas { Vec::new() }
    fn show(&mut self, c: &Canvas, area: &'static str) {
        assert_eq!(c[self.0.len()], area, "rectangle should be drawn before presentation");
        self.0.push(area);
    }
    fn show_all(&mut self, c: &Canvas) { self.show(c, "full"); }
}

fn tick(chrome: &mut Chrome, blank: bool, dirty: bool, redraw: bool, t: u64) -> Canvas {
    let mut screen = Screen::default();
    let page = RefCell::new(blank);
    let mut drawn_at = 0;
    let page_moves = blank || chrome.mark.is_some_and(|m| m.look(t).is_some());
    let frame_due = t >= feedback::FRAME_MS;
    include!("draw.rs");
    assert_eq!(drawn_at, if screen.0.is_empty() { 0 } else { t });
    screen.0
}

#[test]
fn only_idle_placeholder_updates_are_partial() {
    let c = &mut Chrome::default();
    assert!(tick(c, true, false, false, 1).is_empty());
    assert_eq!(tick(c, true, false, false, 40), [SPIN_BOX, BAR]);
    assert_eq!(tick(c, true, true, false, 80), ["full"]);
    assert_eq!(tick(c, true, false, true, 81), ["full"]);
    assert_eq!(tick(c, false, true, false, 82), ["full"]);
    assert!(tick(c, false, false, false, 120).is_empty());
}

#[test]
fn fade_and_erase_touch_before_returning_to_spinner() {
    let c = &mut Chrome::default();
    c.mark = Some(Mark::down(50, 500, 0));
    assert_eq!(tick(c, true, false, false, 50), ["full"]);
    c.mark.as_mut().unwrap().up(50);
    assert_eq!(tick(c, true, false, false, 50 + MARK_MS - 1), ["full"]);
    assert_eq!(tick(c, true, false, false, 50 + MARK_MS), ["full"]);
    assert_eq!(tick(c, true, false, false, 90 + MARK_MS), [SPIN_BOX, BAR]);
}
