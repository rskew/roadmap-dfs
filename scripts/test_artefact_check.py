"""artefact_check.sh fails a slider that moves nothing but its own number, and does not call a page blank for want of fonts."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SH = Path(__file__).resolve().parent / "artefact_check.sh"

PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<p id="r">%s</p>
<label for="k">How many: <output id="o">3</output></label>
<input id="k" type="range" min="1" max="10" value="3" style="min-height:44px">
<script>
  var k = document.getElementById('k');
  k.addEventListener('input', function () {
    document.getElementById('o').textContent = k.value;%s
  });
</script>"""


class ASliderMustChangeWhatTheReaderSees(unittest.TestCase):
    def run_check(self, page, env=None):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "page.html"
            f.write_text(page)
            r = subprocess.run(["bash", str(SH), str(f), "--out", str(Path(d) / "page.png")],
                               capture_output=True, text=True, timeout=300, env=env)
        out = r.stdout + r.stderr
        if "dfs_artefact_check:" not in out:
            if os.environ.get("DFS_REQUIRE_BROWSER"):
                self.fail("no browser to render with: " + out[-200:])
            self.skipTest("no browser to render with: " + out[-200:])
        return out

    def test_a_slider_that_changes_only_its_own_readout_is_refused(self):
        out = self.run_check(PAGE % ("The work goes ahead.", ""))
        self.assertIn('slider: "k"', out)

    def test_a_slider_that_changes_the_result_is_accepted(self):
        out = self.run_check(PAGE % (
            "With 3 the work goes ahead.",
            "document.getElementById('r').textContent = 'With ' + k.value + ' the work goes ahead.';"))
        self.assertNotIn("slider:", out)

    def test_a_slider_whose_redraw_waits_for_a_frame_or_timer_is_accepted(self):
        out = self.run_check(PAGE % (
            "With 3 the work goes ahead.",
            "setTimeout(function () { requestAnimationFrame(function () { "
            "document.getElementById('r').textContent = 'With ' + k.value + ' the work goes ahead.'; }); }, 30);"))
        self.assertNotIn("slider:", out)

    def test_a_slider_that_sets_a_variable_on_the_root_element_is_accepted(self):
        page = (PAGE % ("The work goes ahead.",
                        "document.documentElement.style.setProperty('--w', k.value * 10 + '%');")
                ).replace("<p id=\"r\">", "<style>#bar{height:20px;background:#07c;width:var(--w,30%)}</style>"
                          "<div id=\"bar\"></div><p id=\"r\">")
        self.assertNotIn("slider:", self.run_check(page))


class AMissingFontConfigIsNotABlankPage(unittest.TestCase):
    TEXT = ('<!doctype html><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>t</title><p>Some words the reader can read.</p>')
    run_check = ASliderMustChangeWhatTheReaderSees.run_check

    def test_a_text_page_is_not_blank_when_no_font_config_is_set(self):
        env = {k: v for k, v in os.environ.items() if k != "FONTCONFIG_FILE"}
        self.assertNotIn("blank", self.run_check(self.TEXT, env))

    def test_a_page_with_no_fonts_to_draw_with_says_so_instead_of_blank(self):
        with tempfile.TemporaryDirectory() as d:
            empty = Path(d) / "fonts.conf"
            empty.write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig></fontconfig>')
            env = dict(os.environ, FONTCONFIG_FILE=str(empty), ARTEFACT_NO_FONTS="1")
            out = self.run_check(self.TEXT, env)
        self.assertIn("no fonts available", out)
        self.assertNotIn("FAIL blank", out)


class ADarkPageMustBeReadableInDark(unittest.TestCase):
    """A page with a `prefers-color-scheme` rule draws in both modes, so its text is held to 4.5:1 in each."""
    run_check = ASliderMustChangeWhatTheReaderSees.run_check
    PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>t</title><style>:root{--bg:#fff;--box:#eee;--ink:#111;color-scheme:light dark}'
            '@media (prefers-color-scheme: dark){:root{--bg:#171a1d;--box:#222;--ink:%s}}'
            'body{background:var(--bg);color:var(--ink);font:16px sans-serif}.b{background:var(--box);padding:10px}</style>'
            '<div class="b" data-node="box">Some words the reader can read.</div>')

    def test_dark_text_on_a_dark_box_is_refused_naming_the_box(self):
        out = self.run_check(self.PAGE % "#2a2e33")
        self.assertRegex(out, r'FAIL \[dark\] contrast: "box" text is [\d.]+:1')
        self.assertNotRegex(out, r"FAIL contrast")

    def test_light_text_on_a_dark_box_is_accepted_and_a_dark_picture_is_written(self):
        out = self.run_check(self.PAGE % "#e9e7e1")
        self.assertNotIn("contrast", out)
        self.assertIn("-dark.png", out)

    def test_a_page_with_no_dark_rule_is_not_held_to_it(self):
        out = self.run_check(self.PAGE.replace("@media (prefers-color-scheme: dark)", "@media print") % "#2a2e33")
        self.assertNotIn("contrast", out)


if __name__ == "__main__":
    unittest.main()
