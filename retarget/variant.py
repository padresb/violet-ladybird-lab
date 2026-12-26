"""Small, audited substitutions on a private copy of the pinned Rust chrome."""
def replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError("Unexpected port source near " + before[:60])
    return text.replace(before, after)


def generate(text, scale, css_width, diagnostics):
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
    return text
