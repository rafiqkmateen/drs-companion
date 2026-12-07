"""0.4.11: the header never hides text (the newer-version notice, the
version, a long project name and the warning note wrap instead of ending in
"..."), every screen scrolls rather than clips when the window is small,
and the version moves to 0.4.11.

The pictures at the smallest and default window sizes are the full proof;
these pins keep the rules that make them true.
"""

import os
import re
import unittest

from drs_companion import __version__
from drs_companion.web.server import STATIC_DIR
from tests.helpers import PROJECT_DIR


def read_static(name):
    with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as handle:
        return handle.read()


def rule(css, selector):
    """Return the body of the first rule for ``selector`` exactly."""
    found = re.findall(r"(?:^|\})" + re.escape(selector) + r"\{([^}]*)\}",
                       css, re.M)
    return found[0] if found else None


class HeaderTextTests(unittest.TestCase):
    def setUp(self):
        self.css = read_static("app.css")

    def test_no_header_text_ends_in_an_ellipsis(self):
        for selector in (".name", ".ctx", ".pill.topnote", ".name .newer",
                         ".name .ver"):
            body = rule(self.css, selector)
            self.assertIsNotNone(body, selector)
            for banned in ("text-overflow:ellipsis", "line-clamp",
                           "overflow:hidden"):
                self.assertNotIn(banned, body, selector)

    def test_name_line_wraps_its_parts(self):
        body = rule(self.css, ".name")
        self.assertIn("display:flex", body)
        self.assertIn("flex-wrap:wrap", body)
        self.assertNotIn("white-space:nowrap", body)

    def test_newer_notice_is_one_whole_clickable_box(self):
        body = rule(self.css, ".name .newer")
        self.assertIn("display:inline-block", body)
        self.assertIn("white-space:normal", body)
        self.assertIn("max-width:100%", body)
        js = read_static("app.js")
        self.assertIn("h('button', { class: 'newer', type: 'button'", js)
        self.assertIn("onclick: () => act('open_newer') }", js)

    def test_project_line_and_note_wrap(self):
        for selector in (".ctx", ".pill.topnote"):
            self.assertIn("overflow-wrap:anywhere", rule(self.css, selector),
                          selector)

    def test_top_row_and_tab_row_wrap_onto_a_new_line(self):
        self.assertIn("flex-wrap:wrap", rule(self.css, ".topbar"))
        self.assertIn("flex-wrap:wrap", rule(self.css, ".tabrow"))
        # The buttons keep to the right when they move to their own line.
        self.assertIn("margin-left:auto", rule(self.css, ".topbtns"))

    def test_note_sits_in_a_box_that_keeps_it_beside_the_tabs(self):
        body = rule(self.css, ".notebox")
        self.assertIsNotNone(body)
        self.assertIn("flex:1 1 0", body)
        self.assertIn("justify-content:flex-end", body)
        js = read_static("app.js")
        self.assertIn("h('div', { class: 'notebox' }, note)", js)


class ScrollNotClipTests(unittest.TestCase):
    def setUp(self):
        self.css = read_static("app.css")

    def test_page_scrolls_below_its_smallest_size(self):
        self.assertIn("overflow:auto", rule(self.css, "body"))
        win = rule(self.css, ".win")
        self.assertIn("min-width:", win)
        self.assertIn("min-height:", win)

    def test_drone_right_column_scrolls(self):
        # Before, only the side columns scrolled: in a short or narrow
        # window the cut table ran under the bottom bar.
        self.assertIn("overflow:auto", rule(self.css, ".main>.col.grow"))

    def test_dialogs_and_cards_fit_the_window(self):
        for selector in (".panel", ".firstpanel"):
            body = rule(self.css, selector)
            self.assertIn("max-width:100%", body, selector)
            self.assertIn("max-height:100%", body, selector)
            self.assertIn("overflow:auto", body, selector)
        self.assertIn("overflow:auto", rule(self.css, ".veil"))

    def test_helper_card_stays_inside_the_window(self):
        body = rule(self.css, ".rescue")
        self.assertIn("max-width:calc(100vw - 32px)", body)
        self.assertIn("overflow:auto", body)

    def test_helper_card_sits_under_the_header_however_tall(self):
        # The card used a fixed top of 118px, made for a one-line header;
        # a wrapped header (narrow window) went under it.
        js = read_static("app.js")
        self.assertIn("function placeRescue()", js)
        body = js.split("function placeRescue()")[1].split("\n}")[0]
        self.assertIn("app.querySelector('.tabrow')", body)
        self.assertIn("window.addEventListener('resize', placeRescue)", js)
        self.assertIn("document.body.appendChild(rescueCard);\n"
                      "  placeRescue();",
                      js)


class ScreenSweepTests(unittest.TestCase):
    """Found by photographing every sample at the smallest and default
    window sizes."""

    def setUp(self):
        self.css, self.js = read_static("app.css"), read_static("app.js")

    def test_show_activity_is_never_pushed_out_by_a_long_line(self):
        # A long last line pushed Show activity out of the bottom bar.
        self.assertIn("h('div', { class: 'logline logrow'", self.js)
        self.assertIn("h('span', { class: 'lt', title:", self.js)
        self.assertIn("flex:none", rule(self.css, ".logrow .logtoggle"))
        self.assertIn("min-width:0", rule(self.css, ".logrow .lt"))

    def test_finished_file_path_shows_whole(self):
        self.assertIn("h('div', { class: 'logline pathline', style: "
                      "'margin-top:4px', title: s.result.path }, "
                      "pathText(s.result.path))", self.js)
        self.assertIn("white-space:normal",
                      rule(self.css, ".logline.pathline"))

    def test_long_transition_names_wrap(self):
        body = rule(self.css, ".checks .tn")
        self.assertNotIn("text-overflow:ellipsis", body)
        self.assertIn("overflow-wrap:anywhere", body)
        self.assertNotIn("white-space:nowrap", rule(self.css, ".checks label"))

    def test_result_title_wraps_in_a_narrow_window(self):
        body = rule(self.css, ".bartitle")
        self.assertNotIn("white-space:nowrap", body)
        self.assertIn("min-width:0", body)

    def test_selected_cut_card_reflows(self):
        self.assertIn("h('div', { class: 'card row insp'", self.js)
        self.assertIn("flex:1 1 240px;max-width:416px;aspect-ratio:16/9",
                      self.js)
        self.assertIn("flex-wrap:wrap", rule(self.css, ".insp"))
        self.assertIn("min-width:min(300px,100%)",
                      rule(self.css, ".insp>.col.grow"))
        self.assertIn("flex-wrap:wrap", rule(self.css, ".wraprow"))
        self.assertEqual(self.js.count("class: 'row wraprow'"), 4)

    def test_activity_panel_sits_above_the_bar_however_tall(self):
        # A wrapped bar (narrow window) went under the panel's fixed
        # bottom of 92px.
        self.assertIn("function placeLog()", self.js)
        body = self.js.split("function placeLog()")[1].split("\n}")[0]
        self.assertIn("app.querySelector('.bar')", body)
        self.assertIn("placeLog();\n  placeRescue();", self.js)

    def test_cut_list_heading_text_is_not_squeezed(self):
        self.assertIn("flex:1 0 100px", rule(self.css, ".wraprow>.mute.grow"))
        self.assertIn("h('div', { class: 'card row insp', style: "
                      "'gap:16px;min-height:150px' }", self.js)

    def test_bottom_bar_buttons_wrap_under_the_text(self):
        self.assertIn(".bar{flex-wrap:wrap}"
                      ".bar>.grow{min-width:min(240px,100%)}",
                      self.css)

    def test_photo_columns_narrow_in_a_narrow_window(self):
        # At 760 wide the photo in the middle was 80px wide, its name cut.
        self.assertIn("h('div', { class: 'col photoleft', "
                      "'data-k': 'photoleft' },",
                      self.js)
        self.assertIn("width:300px", rule(self.css, ".photoleft"))
        narrow = self.css.split("@media (max-width:1000px){")[1].split(
            "}}")[0]
        self.assertIn(".photoleft{width:230px}", narrow)
        self.assertIn(".photoside{width:260px", narrow)


class ScrollKeptTests(unittest.TestCase):
    """The page redraws on every state change (polled twice a second); a
    box that scrolls keeps its place only if it has a data-k name."""

    def setUp(self):
        self.js = read_static("app.js")

    def test_redraw_keeps_both_directions(self):
        body = self.js.split("function render() {")[1].split("\n}")[0]
        self.assertIn("scrolls[e.dataset.k] = [e.scrollTop, e.scrollLeft]",
                      body)
        self.assertIn("e.scrollTop = was[0]; e.scrollLeft = was[1];", body)

    def test_every_new_scrolling_box_has_a_name(self):
        for wanted in ("h('div', { class: 'col grow', "
                       "'data-k': 'droneright' }",
                       "h('div', { class: 'col grow', 'data-k': 'photomid' }",
                       "h('div', { class: 'col photoleft', "
                       "'data-k': 'photoleft' }",
                       "'data-k': 'card-waiting'", "'data-k': 'card-starting'",
                       "'data-k': 'card-disconnected'",
                       "'data-k': 'card-blocked'",
                       "'data-k': 'card-unproven'", "'data-k': 'card-first'",
                       "'data-k': 'card-gone'", "'data-k': 'card-forced'",
                       "'data-k': 'card-stopped'"):
            self.assertIn(wanted, self.js)

    def test_each_dialog_has_its_own_names(self):
        # A different dialog must open at its top, not at the last one's place.
        for name in ("help", "new", "projects"):
            self.assertIn("h('div', { class: 'veil', 'data-k': 'veil-%s' }"
                          % name, self.js)
            self.assertEqual(self.js.count("'data-k': 'dlg-%s'" % name), 1)


class VersionTests(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8") as h:
            return h.read()

    def test_version_is_0411_everywhere(self):
        self.assertEqual(__version__, "0.4.11")
        self.assertIn('#define AppVersion "0.4.11"',
                      self.read("installer", "DRS_Companion.iss"))
        self.assertIn("version: '0.4.11'",
                      self.read("drs_companion", "web", "static", "app.js"))
        for name in ("install-guide.md", "how-to-use.md"):
            self.assertIn("DRS_Companion_Setup_0.4.11.exe",
                          self.read("docs", name))
        readme = self.read("README.md")
        self.assertIn("releases/download/v0.4.11/"
                      "DRS_Companion_Setup_0.4.11.exe", readme)
        self.assertIn("Get-FileHash .\\DRS_Companion_Setup_0.4.11.exe",
                      readme)


if __name__ == "__main__":
    unittest.main()
