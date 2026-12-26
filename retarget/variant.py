"""Small, audited substitutions on a private copy of the pinned Rust chrome."""
def replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError("Unexpected port source near " + before[:60])
    return text.replace(before, after)


def optimize_spinner(text):
    """Use the startup animation's two damage rectangles on placeholder-only ticks."""
    return replace(text, '''            // Everything (a new frame, a change, or the page area animating).
            let mut canvas = screen.canvas();
            chrome.draw(&mut canvas, &page.borrow(), t);
            screen.show_all(&canvas);''', '''            let mut canvas = screen.canvas();
            let placeholder = Chrome::placeholder(&page.borrow());
            if placeholder && !dirty && !redraw && chrome.mark.is_none() {
                // The static placeholder, header and keyboard are already on the surface.
                spinner(&mut canvas, PLACEHOLDER, t);
                progress_bar(&mut canvas, chrome.progress.bar(t));
                screen.show(&canvas, SPIN_BOX);
                screen.show(&canvas, BAR);
            } else {
                chrome.draw(&mut canvas, &page.borrow(), t);
                screen.show_all(&canvas);
                // One final full repaint clears the last pixels of a faded touch.
                if placeholder && chrome.mark.is_some_and(|m| m.look(t).is_none()) {
                    chrome.mark = None;
                }
            }''')


def with_paint_recovery(text):
    """Observe real page callbacks and issue only bounded viewport requests."""
    text = replace(text, 'mod raster;', 'mod raster;\nmod paint_recovery;')
    text = replace(text, '    painted: bool,', '    painted: bool,\n    route_changed: bool,')
    for dirty in ('true', 'false'):
        text = replace(text, f'        painted: false,\n        dirty: {dirty},',
                       f'        painted: false,\n        route_changed: false,\n        dirty: {dirty},')
    text = replace(text, '        st.url = text(ptr, len);', '''        let url = text(ptr, len);
        st.route_changed |= url != st.url;
        st.url = url;''')
    text = replace(text, '    let mut sampled_finish = false;', '''    let mut sampled_finish = false;
    let mut recovery = paint_recovery::Recovery::default();
    let mut focused = true;
    let mut sent_scroll = false;
    let extra_rows = DEVICE_PIXEL_RATIO.ceil() as u32;''')
    text = replace(text, '            if std::mem::take(&mut st.started) {', '''            let changed = std::mem::take(&mut st.route_changed);
            // Ignore startup and count an in-page route only after unanswered input.
            if focused && sampled_finish && !st.painted && (st.finished ||
                    (changed && !st.loading && recovery.has_unanswered_input(t))) {
                recovery.navigated(t);
            }
            if std::mem::take(&mut st.started) {''')
    text = replace(text, '                chrome.progress.painted(t);', '''                if let Some(latency) = recovery.painted(t, st.frame_h as u32) {
                    if DIAGNOSTICS {
                        log(&format!("paint-watch: on_paint {t}ms after={latency}ms height={}", st.frame_h));
                    }
                }
                chrome.progress.painted(t);''')
    text = replace(text, '                match ev.value {', '''                if matches!(ev.value, FOCUS_GAINED | FOCUS_LOST) {
                    focused = ev.value == FOCUS_GAINED;
                    recovery.cancel();
                }
                match ev.value {''')
    text = replace(text, '                        touch = Some((x, y, y, false));', '''                        sent_scroll = false;
                        touch = Some((x, y, y, false));''')
    text = replace(text, '                        if *moved && dy != 0 {', '''                        if *moved && dy != 0 {
                            if !sent_scroll {
                                recovery.input(t);
                                sent_scroll = true;
                            }''')
    tap = '''                                ffi::violet_webview_mouse_up(view, sx, vy);
                            }'''
    text = replace(text, tap, tap + '\n                            recovery.input(t);')
    for prefix in ('                redraw |= ', '                            '):
        text = replace(text, prefix+'press(&mut chrome, view, key, t);',
                       prefix+'press(&mut chrome, view, key, t, &mut recovery);')
    text = replace(text, 'view: *mut ffi::VioletWebView, key: Key, now: u64) -> bool {',
                   'view: *mut ffi::VioletWebView, key: Key, now: u64, recovery: &mut paint_recovery::Recovery) -> bool {')
    text = replace(text, '            if !typed.is_empty() {', '''            if !typed.is_empty() || matches!(key, Key::Back | Key::Go) {
                recovery.input(now);
            }
            if !typed.is_empty() {''')
    text = replace(text, '        let dirty = std::mem::take(&mut page.borrow_mut().dirty);', '''        if recovery.active() {
            let height = raster::height((chrome.page_bottom() - TOP_BAR_H).max(1) as u32, SCALE as u32);
            let ready = focused && touch.is_none() && chrome.pressed.is_none()
                && chrome.kbd.pressed.is_none() && chrome.typing != Typing::Address
                && sampled_first_paint && !page.borrow().loading;
            if let Some(request) = recovery.tick(t, height, extra_rows, ready) {
                if DIAGNOSTICS {
                    log(&format!("paint-watch: {} {t}ms height={} base={height}", request.stage, request.height));
                }
                // Never hold a page borrow when an FFI call may deliver callbacks.
                unsafe { ffi::violet_webview_resize(view, VIEW_W, request.height) };
            }
        }
        let dirty = std::mem::take(&mut page.borrow_mut().dirty);''')
    return text


def with_animation_pacing(text):
    """Throttle only a sustained stream of real Ladybird paints."""
    text = replace(text, 'mod raster;', 'mod raster;\nmod pacing;')
    text = replace(text, '    painted: bool,', '    painted: bool,\n    callbacks: u32,')
    for dirty in ('true', 'false'):
        text = replace(text, f'        dirty: {dirty},', f'        callbacks: 0,\n        dirty: {dirty},')
    text = replace(text, '    st.painted = true;', '''    if DIAGNOSTICS {
        st.callbacks += 1;
    }
    st.painted = true;''')
    text = replace(text, '    let mut samples = 0;', '''    let mut samples = 0;
    let mut pacer = pacing::Pacer::default();
    let mut frame_stats = pacing::Stats::default();''')
    text = replace(text, '''        if DIAGNOSTICS && samples < 36 && t >= next_sample {
            profile::report("active", t);
            samples += 1;
            next_sample = t + 5_000;
        }''', '''        if DIAGNOSTICS {
            if samples < 66 && t >= next_sample {
                profile::report(if samples < 36 { "active" } else { "delayed" }, t);
                samples += 1;
                next_sample = t + if samples < 36 { 5_000 } else { 30_000 };
            }
            if let Some(c) = frame_stats.report(t) {
                let age = frame_stats.last_paint.map_or(-1, |last| t.saturating_sub(last) as i64);
                log(&format!("page-frames: {t}ms callbacks={} paints={} full={} inputs={} changed={}/{} last_ms={age} paced_ms={}",
                             c.callbacks, c.paints, c.native, c.inputs, c.changed, c.samples, c.rests_ms));
            }
        }''')
    text = replace(text, '                chrome.progress.painted(t);', '''                pacer.paint(t, st.loading || !sampled_finish);
                if DIAGNOSTICS {
                    frame_stats.paint(t, st.callbacks, &st.frame, st.frame_w);
                    st.callbacks = 0;
                }
                chrome.progress.painted(t);''')
    text = replace(text, '                Ok(ev) => ev,', '''                Ok(ev) => {
                    pacer.input(t);
                    if DIAGNOSTICS { frame_stats.input(); }
                    ev
                },''')
    text = replace(text, '                screen.show_all(&canvas);',
                   '                screen.show_all(&canvas);\n                if DIAGNOSTICS { frame_stats.counts.native += 1; }')
    text = replace(text, '        // Ladybird\'s work (IPC from the helpers, timers) and its callbacks.',
                   '''        let contact = touch.is_some() || chrome.pressed.is_some() || chrome.kbd.pressed.is_some();
        let rest_ms = pacer.rest_ms(if dirty || redraw { now() } else { t }, contact, IDLE_WAIT_MS as u64);
        if rest_ms > 0 {
            if DIAGNOSTICS { frame_stats.counts.rests_ms += rest_ms; }
            std::thread::sleep(std::time::Duration::from_millis(rest_ms));
            continue;
        }
        // Ladybird's work (IPC from the helpers, timers) and its callbacks.''')
    return text


def with_touch_damage(text):
    """Restore only a touch overlay on an otherwise stationary page."""
    # Share the port's clip and alpha blending code with the full draw.
    start = text.index('        if let Some((r, a)) = self.mark.and_then(')
    end = text.index('        if self.typing != Typing::Off {', start)
    mark = text[start:end]
    text = text[:start] + '        self.draw_mark(c, now);\n' + text[end:]
    methods = '''    fn draw_mark(&self, c: &mut Canvas, now: u64) {
        let bottom = self.page_bottom();
''' + mark + '''    }

    /// Reuse the mapped page only when it exactly matches the current viewport.
    fn update_mark(&self, c: &mut Canvas, st: &Page, previous: u64, now: u64) -> Option<Rect> {
        let m = self.mark?;
        if self.typing != Typing::Off || self.pressed.is_some() || self.kbd.pressed.is_some()
            || self.progress.animating() || st.loading
            || st.frame_w != VIEW_W as usize || st.frame_h != VIEW_H as usize
            || st.frame.len() != st.frame_w * st.frame_h
            || !(0..W as i32).contains(&m.x) || !(TOP_BAR_H..H as i32).contains(&m.y) {
            return None;
        }
        // A replacement touch always forces a full draw. For a single touch
        // cover both radii, retaining the previous one for the final erase.
        let reach = [previous, now].into_iter().filter_map(|t| m.look(t))
            .map(|(r, _)| r.ceil() as i32).max()?;
        let rect = Rect::new(m.x - reach, m.y - reach, m.x + reach + 1, m.y + reach + 1)
            .intersect(Rect::new(0, TOP_BAR_H, W as i32, H as i32));
        let (left, right) = (rect.x0 as usize, rect.x1 as usize);
        for y in rect.y0 as usize..rect.y1 as usize {
            let base = (y - TOP_BAR_H as usize) / SCALE as usize * st.frame_w;
            let row = &mut c.px[y * W + left..y * W + right];
            if SCALE == 1 {
                row.copy_from_slice(&st.frame[base + left..base + right]);
            } else {
                for (i, dest) in row.iter_mut().enumerate() {
                    *dest = st.frame[base + (left + i) / SCALE as usize];
                }
            }
        }
        self.draw_mark(c, now);
        Some(rect)
    }

'''
    text = replace(text, '    /// The page (or its placeholder)', methods + '    /// The page (or its placeholder)')
    # Keep every original redraw reason, including moving a finger into a
    # scroll. Distinguish one new page contact from combined event batches.
    text = replace(text, '        let mut redraw = false;', '''        let mut redraw = false;
        let mut mark_down = false;''')
    text = replace(text, '''                    } else if y >= TOP_BAR_H && y < chrome.page_bottom() {''',
                   '''                    } else if y >= TOP_BAR_H && y < chrome.page_bottom() {
                        redraw |= chrome.mark.is_some() || chrome.typing != Typing::Off;''')
    text = replace(text, '''                        chrome.mark = Some(Mark::down(x, y, t));
                        redraw = true;''', '''                        chrome.mark = Some(Mark::down(x, y, t));
                        mark_down = true;''')
    text = replace(text, '''    fn page_animating(&self, st: &Page, now: u64) -> bool {
        self.mark.is_some_and(|m| m.look(now).is_some()) || Self::placeholder(st)''',
                   '''    fn page_animating(&self, st: &Page, _now: u64) -> bool {
        // Keep one last tick to restore the pixels under an expired mark.
        self.mark.is_some() || Self::placeholder(st)''')
    text = replace(text, '        let frame_due = t.saturating_sub(drawn_at) >= FRAME_MS;',
                   '''        let mark_only = !dirty && !redraw && chrome.mark.is_some();
        let redraw = redraw || mark_down;
        let frame_due = t.saturating_sub(drawn_at) >= FRAME_MS;''')
    text = replace(text, '            if placeholder && !dirty && !redraw && chrome.mark.is_none() {',
                   '''            let damage = if mark_only {
                chrome.update_mark(&mut canvas, &page.borrow(), drawn_at, t)
            } else {
                None
            };
            if let Some(rect) = damage {
                screen.show(&canvas, rect);
            } else if placeholder && !dirty && !redraw && chrome.mark.is_none() {''')
    return replace(text, '''                // One final full repaint clears the last pixels of a faded touch.
                if placeholder && chrome.mark.is_some_and(|m| m.look(t).is_none()) {
                    chrome.mark = None;
                }
            }''', '''            }
            if chrome.mark.is_some_and(|m| m.look(t).is_none()) {
                chrome.mark = None;
            }''')


def generate(text, scale, css_width, diagnostics, dashboard=False, recover_paint=False, pace_animation=False,
             touch_damage=False):
    if scale not in (1, 2) or not 320 <= css_width <= 720:
        raise ValueError("Unsupported raster or viewport")
    text = replace(text, 'const HOME_PAGE: &str = "https://example.com/";',
                   'const HOME_PAGE: &str = "about:blank";')
    text = replace(text, 'mod feedback;', f'''mod feedback;
mod profile;
mod raster;
const DIAGNOSTICS: bool = {str(diagnostics).lower()};
const SCALE: i32 = {scale};
const CSS_WIDTH: u32 = {css_width};''')
    text = replace(text, 'const VIEW_W: u32 = W as u32;', 'const VIEW_W: u32 = W as u32 / SCALE as u32;')
    text = replace(text, 'const VIEW_H: u32 = (H as i32 - TOP_BAR_H) as u32;',
                   'const VIEW_H: u32 = (H as i32 - TOP_BAR_H) as u32 / SCALE as u32;')
    text = replace(text, 'const DEVICE_PIXEL_RATIO: f32 = 2.0;',
                   'const DEVICE_PIXEL_RATIO: f32 = VIEW_W as f32 / CSS_WIDTH as f32;')
    start = text.index('        let rows = ((bottom - TOP_BAR_H)')
    end = text.index('            // Before the first frame:', start)
    text = text[:start] + '''        if !Self::placeholder(st) {
            raster::paint(&mut c.px[TOP_BAR_H as usize * W..bottom as usize * W],
                          W, &st.frame, st.frame_w, SCALE as usize);
        } else {
''' + text[end:]
    text = replace(text, 'violet_webview_resize(view, VIEW_W, h)',
                   'violet_webview_resize(view, VIEW_W, raster::height(h, SCALE as u32))')
    text = replace(text, 'let vy = sy - TOP_BAR_H;', '''let vy = raster::point(sy - TOP_BAR_H, SCALE);
                            let sx = raster::point(sx, SCALE);''')
    text = replace(text, 'ffi::violet_webview_scroll(view, x, y - TOP_BAR_H, 0, -dy)',
                   '''ffi::violet_webview_scroll(view, raster::point(x, SCALE),
                                raster::point(y - TOP_BAR_H, SCALE), 0,
                                raster::point(*last, SCALE) - raster::point(y, SCALE))''')
    text = replace(text, '    let mut screen = match Screen::open()', '''    profile::report("start", now());
    let mut screen = match Screen::open()''')
    text = replace(text, '    let started = {', '''    profile::report("init", now());
    let started = {''')
    text = replace(text, '    if !started {', '''    profile::report("init-return", now());
    if !started {''')
    text = replace(text, '    load(view, &first);', '''    profile::report("view-ready", now());
    load(view, &first);
    let mut sampled_first_paint = false;
    let mut sampled_finish = false;
    let mut next_sample = now() + 5_000;
    let mut samples = 0;''')
    text = replace(text, '        // What Ladybird said since the last pass,', '''        if DIAGNOSTICS && samples < 36 && t >= next_sample {
            profile::report("active", t);
            samples += 1;
            next_sample = t + 5_000;
        }
        // What Ladybird said since the last pass,''')
    for which, flag in [('painted', 'first_paint'), ('finished', 'finish')]:
        text = replace(text, f'                chrome.progress.{which}(t);', f'''                chrome.progress.{which}(t);
                if !sampled_{flag} {{
                    profile::report("{flag}", t);
                    sampled_{flag} = true;
                }}''')
    if dashboard:
        text = as_dashboard(text)
    if recover_paint:
        text = with_paint_recovery(text)
    text = optimize_spinner(text)
    if touch_damage:
        text = with_touch_damage(text)
    return with_animation_pacing(text) if pace_animation else text


def as_dashboard(text):
    """Only the demo's mobile container changes. Keep the guest's 72 px system strip."""
    text = replace(text, 'const TOP_BAR_H: i32 = 152;', 'const TOP_BAR_H: i32 = 72;')
    begin = text.index('    let start = std::env::args()')
    end = text.index('    // The screen first:', begin)
    text = text[:begin] + '''    // Always start the bundled fixture. Ignore command-line and saved browser URLs.
    let first = String::from("http://127.0.0.1:8123/");

''' + text[end:]
    # Keep the page keyboard, touch indicators and native system gestures.
    # Remove hit targets as well as drawing for the old address and toolbar row.
    begin = text.index('                    } else if let Some(b) = button_at(x, y)')
    end = text.index('                    } else if y >= TOP_BAR_H', begin)
    text = text[:begin] + text[end:]
    begin = text.index('    fn draw_toolbar(')
    end = text.index('    /// Whether the page area', begin)
    text = text[:begin] + '''    fn draw_toolbar(&mut self, c: &mut Canvas, _st: &Page, now: u64) {
        c.fill(Rect::new(0, 0, W as i32, TOP_BAR_H), rgb(250, 250, 250));
        progress_bar(c, self.progress.bar(now));
    }

''' + text[end:]
    begin = text.index('            let host = host_of(&st.url);')
    end = text.index('            spinner(c, PLACEHOLDER, now);', begin)
    text = text[:begin] + '''            let title = self.fonts.medium(40.0);
            title.centered(c, "Home Assistant", 0, W as i32, TOP_BAR_H + 148, rgb(27, 42, 55));
            self.fonts.regular(26.0).centered(c, "Offline demo", 0, W as i32, TOP_BAR_H + 204, rgb(71, 85, 100));
''' + text[end:]
    return text
