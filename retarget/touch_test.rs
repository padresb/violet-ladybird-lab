// Host harness for the generated mark update and draw loop against the SDK canvas.
#![allow(dead_code)]
mod canvas;
mod feedback;
mod raster;
use canvas::{Canvas, Rect};
use feedback::{Mark, Progress, MARK_MS, FRAME_MS};
use std::cell::RefCell;
mod colors { pub const ACCENT: u32 = 0xff5349cc; }

const W: usize = 720;
const H: usize = 1600;
include!("constants.rs");
const VIEW_W: u32 = W as u32 / SCALE as u32;
const VIEW_H: u32 = (H as i32 - TOP_BAR_H) as u32 / SCALE as u32;
const FULL: Rect = Rect::new(0, 0, W as i32, H as i32);
const PAGE: Rect = Rect::new(0, TOP_BAR_H, W as i32, H as i32);
const PLACEHOLDER: () = ();
const SPIN_BOX: Rect = Rect::new(320, 332, 400, 412);
const BAR: Rect = Rect::new(0, TOP_BAR_H - 6, W as i32, TOP_BAR_H);
fn spinner(_: &mut Canvas, _: (), _: u64) {}
fn progress_bar(_: &mut Canvas, _: Option<(f32, f32)>) {}

#[derive(Default, PartialEq)]
enum Typing { #[default] Off, Page }
#[derive(Default)]
struct Keyboard { pressed: Option<()> }
#[derive(Default)]
struct Chrome {
    mark: Option<Mark>, progress: Progress, pressed: Option<()>, kbd: Keyboard, typing: Typing,
}
struct Page {
    loading: bool, frame_w: usize, frame_h: usize, frame: Vec<u32>,
}
fn ready() -> Page {
    Page { loading: false, frame_w: VIEW_W as usize, frame_h: VIEW_H as usize,
           frame: (0..VIEW_W * VIEW_H).map(|n| n.wrapping_mul(77777) | 0xff000000).collect() }
}
impl Chrome {
    fn page_bottom(&self) -> i32 { H as i32 }
    // Use the unmodified overlay from the port as the pixel reference.
    fn draw(&self, c: &mut Canvas, st: &Page, now: u64) {
        let bottom = self.page_bottom();
        c.px[..TOP_BAR_H as usize * W].fill(0xff654321);
        if !Self::placeholder(st) {
            raster::paint(&mut c.px[TOP_BAR_H as usize * W..], W, &st.frame, st.frame_w, SCALE as usize);
        } else {
            c.fill(PAGE, 0xfff8f6fc);
        }
        include!("original.rs");
    }
}
include!("overlay.rs");

struct Screen { surface: Canvas, presented: Vec<Rect>, drawn_at: u64 }
impl Screen {
    fn canvas(&self) -> Canvas {
        let mut c = Canvas::new(W, H);
        c.px.copy_from_slice(&self.surface.px);
        c
    }
    fn show_all(&mut self, c: &Canvas) { self.show(c, FULL); }
    fn show(&mut self, c: &Canvas, area: Rect) {
        assert!(!area.is_empty() && area.intersect(FULL) == area);
        self.presented.push(area);
        for y in area.y0 as usize..area.y1 as usize {
            let span = y * W + area.x0 as usize .. y * W + area.x1 as usize;
            self.surface.px[span.clone()].copy_from_slice(&c.px[span]);
        }
        assert!(self.surface.px[..] == c.px[..], "canvas writes outside the submitted rectangle");
    }
}

fn tick(screen: &mut Screen, chrome: &mut Chrome, page: &RefCell<Page>, t: u64, dirty: bool, redraw: bool,
        mark_down: bool) -> Option<Rect> {
    screen.presented.clear();
    let mut drawn_at = screen.drawn_at;
    include!("decision.rs");
    screen.drawn_at = drawn_at;
    assert!(screen.presented.len() <= 1);
    if !screen.presented.is_empty() {
        let mut reference = Canvas::new(W, H);
        chrome.draw(&mut reference, &page.borrow(), t);
        assert!(screen.surface.px[..] == reference.px[..], "different pixels from full redraw at {t}");
    }
    screen.presented.first().copied()
}

fn start() -> (Screen, Chrome, RefCell<Page>) {
    let mut screen = Screen { surface: Canvas::new(W, H), presented: vec![], drawn_at: 0 };
    let mut chrome = Chrome::default();
    let page = RefCell::new(ready());
    assert_eq!(tick(&mut screen, &mut chrome, &page, 1, true, false, false), Some(FULL));
    (screen, chrome, page)
}

#[test]
fn mark_pixels_through_fade_and_final_erase() {
    for (x,y) in [(0,TOP_BAR_H), (719,TOP_BAR_H), (0,1599), (719,1599), (351,793), (360,820)] {
        let (s, c, p) = &mut start();
        c.mark = Some(Mark::down(x, y, 2));
        let mut area_total = 0;
        for t in [2, 35, 101, 143, 180, 221, 280, 347, 417, 450, 131 + MARK_MS + 33] {
            if t == 143 { c.mark.as_mut().unwrap().up(131); }
            let r = tick(s,c,p,t,false,false,t==2).unwrap();
            assert_eq!(r.intersect(PAGE), r);
            assert!(r.contains(x, y) && r.width() <= 129 && r.height() <= 129);
            area_total += r.width() * r.height();
        }
        assert!(area_total < 11 * FULL.width() * FULL.height() / 50);
        assert!(c.mark.is_none());
        assert_eq!(tick(s,c,p,600,false,false,false),None);
    }
}

#[test]
fn page_updates_scroll_resize_and_retap_keep_the_full_path() {
    let (s,c,p) = &mut start();
    c.mark = Some(Mark::down(42, 241, 2));
    assert_ne!(tick(s,c,p,2,false,false,true),Some(FULL));
    p.borrow_mut().frame.fill(0xff335599);
    assert_eq!(tick(s,c,p,3,true,false,false),Some(FULL));
    c.mark = Some(Mark::down(643, 1211, 4));
    assert_eq!(tick(s,c,p,4,false,true,true),Some(FULL));
    c.mark = None;
    assert_eq!(tick(s,c,p,5,false,true,false),Some(FULL));
    c.mark = Some(Mark::down(280, 489, 6));
    for n in 0..9 {
        match n {
            0 => c.typing = Typing::Page,
            1 => { c.typing = Typing::Off; c.pressed = Some(()); }
            2 => { c.pressed = None; c.kbd.pressed = Some(()); }
            3 => { c.kbd.pressed = None; p.borrow_mut().loading = true; }
            4 => { p.borrow_mut().loading = false; p.borrow_mut().frame_h -= 1; }
            5 => { p.borrow_mut().frame_h += 1; p.borrow_mut().frame_w -= 1; }
            6 => { p.borrow_mut().frame_w += 1; p.borrow_mut().frame.pop(); }
            7 => { p.borrow_mut().frame.clear(); }
            8 => { *p.borrow_mut() = ready(); c.progress.requested(350); }
            _ => unreachable!()
        }
        assert_eq!(tick(s,c,p,40 + n*40,false,false,n==0),Some(FULL));
    }
}

#[test]
fn quick_release_and_dirty_expiration_leave_no_mark() {
    let (s,c,p) = &mut start();
    c.mark = Some(Mark::down(50, 290, 2));
    c.mark.as_mut().unwrap().up(2);
    assert_ne!(tick(s,c,p,2,false,false,true).unwrap(),FULL);
    assert_eq!(tick(s,c,p,20,false,false,false),None);
    assert_eq!(tick(s,c,p,2+MARK_MS,true,false,false),Some(FULL));
    assert!(c.mark.is_none());
}
