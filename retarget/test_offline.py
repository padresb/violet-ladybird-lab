"""Fast host checks of the Rust page surface and local VBDL1 transformations."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import relink


class TestOffline(unittest.TestCase):
    def setUp(self):
        self.blob = (relink.LAB/'loader/ldcheck.vbdl').read_bytes()
        self.main = (relink.PORT/'chrome/src/main.rs').read_text()

    def test_paths_and_mode(self):
        for malformed in (b'../bad/file', b'/etc/passwd'):
            self.assertEqual(len(malformed), len(b'bin/ldcheck'))
            bad = self.blob.replace(b'bin/ldcheck',malformed)
            with self.assertRaisesRegex(ValueError, 'Bad member path'):
                relink.unpack(bad, None)
        blob = bytearray(self.blob)
        index = struct.unpack_from('<I',blob,20)[0]
        struct.pack_into('<I',blob,index+4,0o120777)
        with self.assertRaisesRegex(ValueError,'mode'):
            relink.unpack(blob,None)

    def test_members(self):
        name, manifest, members = relink.unpack(self.blob,None)
        self.assertEqual((name,manifest),('bin/ldcheck',''))
        self.assertEqual(set(members),{'bin/ldcheck','libexec/worker','lib/libsample.so'})
        changed = bytearray(self.blob)
        changed[-65536] ^= 1
        self.assertNotEqual(relink.unpack(changed,None)[2],members)

    def test_source(self):
        for scale,width,diag in [(1,393,False),(2,360,True)]:
            source = relink.generate(self.main,scale,width,diag)
            self.assertIn('const HOME_PAGE: &str = "about:blank";',source)
            self.assertIn(f'const SCALE: i32 = {scale};',source)
            self.assertIn(f'const CSS_WIDTH: u32 = {width};',source)
            self.assertIn(f'const DIAGNOSTICS: bool = {str(diag).lower()};',source)
            self.assertNotIn(' -dy) };',source)
        with self.assertRaises(ValueError):
            relink.generate(self.main,3,360,True)
        with self.assertRaises(ValueError):
            relink.generate(self.main,1,0,False)
        with self.assertRaises(ValueError):
            relink.generate(self.main.replace('mod feedback;', 'mod other;'),1,360,True)

    def test_dashboard(self):
        source = relink.generate(self.main,1,360,True,dashboard=True)
        self.assertIn('const TOP_BAR_H: i32 = 72;',source)
        self.assertIn('let first = String::from("http://127.0.0.1:8123/");',source)
        self.assertNotIn('std::env::args()',source)
        self.assertNotIn('if ADDRESS_BOX.contains',source)
        self.assertNotIn('if let Some(b) = button_at',source)
        self.assertIn('else if y >= TOP_BAR_H',source)
        self.assertIn('on_text_input_state',source)
        self.assertIn('Offline demo',source)

    def test_recovery_opt_in(self):
        for dashboard in (False, True):
            base = relink.generate(self.main, 1, 360, True, dashboard=dashboard)
            self.assertNotIn('paint_recovery', base)
            self.assertNotIn('paint-watch:', base)
            source = relink.generate(self.main, 1, 360, True, dashboard=dashboard, recover_paint=True)
            self.assertEqual(source.count('recovery.painted('), 1)
            self.assertIn('if std::mem::take(&mut st.painted) {\n                if let Some(latency) = recovery.painted(', source)
            self.assertIn('if !sent_scroll {', source)
            self.assertIn('if focused && sampled_finish && !st.painted', source)
            self.assertIn('raster::height((chrome.page_bottom() - TOP_BAR_H)', source)
            self.assertIn('recovery.cancel();', source)
            self.assertIn('if DIAGNOSTICS {\n                    log(&format!("paint-watch: {}', source)
            self.assertNotIn('violet_webview_redeliver_frame', source)
            for call in ('violet_webview_reload', 'violet_webview_mouse_down', 'violet_webview_mouse_up',
                         'violet_webview_load', 'violet_webview_set_focus', 'violet_webview_scroll'):
                self.assertEqual(source.count(call), base.count(call))

    def test_recovery_controller(self):
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        relink.TMP.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
            exe = Path(td)/'recovery-tests'
            env = dict(os.environ, TMPDIR=td, SDKROOT=str(kit/'sdk/macosx-tbd'))
            subprocess.run([kit/'bin/rustc','--edition=2021','--test',relink.HERE/'paint_recovery.rs',
                            '-C','linker='+str(kit/'bin/host-cc'),'-o',exe], check=True, env=env)
            subprocess.run([exe], check=True, env=env)

    def test_pacing(self):
        for dashboard in (False, True):
            for recovery in (False, True):
                base = relink.generate(self.main, 1, 360, True, dashboard, recovery)
                self.assertNotIn('pacer.', base)
                source = relink.generate(self.main, 1, 360, True, dashboard, recovery, pace_animation=True)
                self.assertEqual(source.count('pacer.paint('), 1)
                self.assertEqual(source.count('ffi::violet_webview_pump('), 1)
                self.assertEqual(source.count('ffi::violet_webview_resize('), base.count('ffi::violet_webview_resize('))
                self.assertIn('pacer.paint(t, st.loading || !sampled_finish);', source)
                self.assertIn('frame_stats.paint(t, st.callbacks, &st.frame, st.frame_w);', source)
                self.assertLess(source.index('pacer.input(t)'), source.index('pacer.rest_ms('))
                self.assertLess(source.index('pacer.rest_ms('), source.index('ffi::violet_webview_pump('))
                self.assertEqual('paint_recovery::' in source, recovery)
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        relink.TMP.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
            exe = Path(td)/'pacing-tests'
            env = dict(os.environ, TMPDIR=td, SDKROOT=str(kit/'sdk/macosx-tbd'))
            subprocess.run([kit/'bin/rustc','--edition=2021','--test',relink.HERE/'pacing.rs',
                            '-C','linker='+str(kit/'bin/host-cc'),'-o',exe], check=True, env=env)
            subprocess.run([exe], check=True, env=env)

    def test_spinner(self):
        # Execute the emitted repaint decision against a recording screen. Use
        # real Mark/Progress values so that touch expiry follows the port.
        branches = set()
        for dashboard in (False, True):
            for scale in (1, 2):
                source = relink.generate(self.main, scale, 360, True, dashboard=dashboard)
                begin = source.index('        if dirty || redraw || (page_moves && frame_due) {')
                end = source.index('        } else if chrome.progress.animating()', begin)
                branches.add(source[begin:end] + '}')
        self.assertEqual(len(branches), 1)
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        relink.TMP.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
            path = Path(td)
            (path/'draw.rs').write_text(branches.pop())
            (path/'feedback.rs').write_bytes((relink.PORT/'chrome/src/feedback.rs').read_bytes())
            (path/'test.rs').write_bytes((relink.HERE/'spinner_test.rs').read_bytes())
            env = dict(os.environ, TMPDIR=td, SDKROOT=str(kit/'sdk/macosx-tbd'))
            subprocess.run([kit/'bin/rustc','--edition=2021','--test',path/'test.rs',
                            '-C','linker='+str(kit/'bin/host-cc'),'-o',path/'spinner-tests'],
                           check=True, env=env)
            subprocess.run([path/'spinner-tests'], check=True, env=env)

    def test_raster(self):
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        relink.TMP.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
            exe = Path(td)/'raster-tests'
            env = dict(os.environ,TMPDIR=td,SDKROOT=str(kit/'sdk/macosx-tbd'))
            subprocess.run([kit/'bin/rustc','--edition=2021','--test',relink.HERE/'raster.rs',
                            '-C','linker='+str(kit/'bin/host-cc'),'-o',exe],check=True,env=env)
            subprocess.run([exe],check=True,env=env)

    def test_touch_damage(self):
        kit = Path('/Applications/Violet Agent.app/Contents/Resources/toolchain')
        sdk = subprocess.check_output(['git','-C',Path.home()/'Developer/VioletOS','-c','protocol.allow=never',
                                       'show', relink.OS_REV+':apps/lib/violet/src/canvas.rs'])
        feedback = (relink.PORT/'chrome/src/feedback.rs').read_bytes()
        original = self.main[self.main.index('        if let Some((r, a)) = self.mark.and_then('):]
        original = original[:original.index('        if self.typing != Typing::Off {')]
        relink.TMP.mkdir(parents=True, exist_ok=True)
        # Compare a native-size port change against the unchanged reference.
        candidate = os.environ.get('PORT_CHROME')
        for dashboard, scale in ([(False, 1)] if candidate else [(True, 1), (False, 2)]):
            base = relink.generate(self.main, scale, 360, True, dashboard)
            self.assertNotIn('update_mark(', base)
            if candidate:
                source = Path(candidate).read_text()
            else:
                source = relink.generate(self.main, scale, 360, True, dashboard, touch_damage=True)
            self.assertIn('redraw |= chrome.mark.is_some() || chrome.typing != Typing::Off;', source)
            self.assertIn('chrome.mark = None;\n                            redraw = true;', source)
            for call in ('ffi::violet_webview_mouse_', 'ffi::violet_webview_scroll(',
                         'ffi::violet_webview_resize(', 'ffi::violet_webview_pump('):
                self.assertEqual(base.count(call), source.count(call))
            def section(start,end):
                begin = source.index(start)
                return source[begin:source.index(end,begin)]
            methods = section('    fn placeholder(', '    /// The page (or its placeholder)')
            methods += section('    fn page_animating(', '\n}')
            decision = section('        let mark_only =', '        } else if chrome.progress.animating()')
            with tempfile.TemporaryDirectory(dir=relink.TMP) as td:
                path = Path(td)
                (path/'constants.rs').write_text(f'const SCALE: i32 = {scale};\nconst TOP_BAR_H: i32 = {72 if dashboard else 152};')
                (path/'canvas.rs').write_bytes(sdk)
                (path/'feedback.rs').write_bytes(feedback)
                (path/'raster.rs').write_bytes((relink.HERE/'raster.rs').read_bytes())
                (path/'overlay.rs').write_text('impl Chrome {\n' + methods + '\n}')
                (path/'decision.rs').write_text('{\n' + decision + '}\n}')
                (path/'original.rs').write_text(original)
                (path/'test.rs').write_bytes((relink.HERE/'touch_test.rs').read_bytes())
                env = dict(os.environ, TMPDIR=td, SDKROOT=str(kit/'sdk/macosx-tbd'))
                subprocess.run([kit/'bin/rustc','--edition=2021','--test','-O',path/'test.rs',
                                '-C','linker='+str(kit/'bin/host-cc'),'-o',path/'touch-tests'],
                               check=True, env=env)
                subprocess.run([path/'touch-tests'], check=True, env=env)


if __name__=='__main__':
    unittest.main()
