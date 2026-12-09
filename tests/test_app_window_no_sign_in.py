"""Faults found while checking the late fixes on real Resolve.

Edge window: the app's own Edge profile signed in to the person's Microsoft
account on its first start and began syncing. The app's window must not
sign in or sync; only its own launch settings change (not Edge's or
Windows' settings).
"""

import unittest

from drs_companion import startup
from drs_companion.web.launch import edge_command


class RealPathShownTests(unittest.TestCase):
    """The real app showed C:\\Users\\you\\... for real folders."""

    def test_real_places_show_the_real_path(self):
        env = {"USERPROFILE": r"C:\Users\someone"}
        places = startup.Places.real(r"C:\app", env=env,
                                     resolver=lambda kind: None)
        path = r"C:\Users\someone\My video work\Davinci"
        self.assertEqual(places.show(path), path)

    def test_sandbox_still_shows_a_neutral_profile(self):
        places = startup.Places.sandbox(r"C:\box")
        shown = places.show(places.profile + r"\Videos")
        self.assertEqual(shown, startup.SHOWN_PROFILE + r"\Videos")


class AppWindowNoSignInTests(unittest.TestCase):
    """The app's own Edge window never signs in or syncs."""

    def setUp(self):
        self.command = edge_command("msedge.exe", "http://x", "C:\\p")

    def test_window_does_not_sync(self):
        self.assertIn("--disable-sync", self.command)

    def test_window_does_not_sign_in_by_itself(self):
        features = [a for a in self.command
                    if a.startswith("--disable-features=")]
        self.assertEqual(len(features), 1, self.command)
        names = features[0].split("=", 1)[1].split(",")
        self.assertIn("msImplicitSignin", names)

    def test_still_its_own_app_window_and_profile(self):
        self.assertIn("--app=http://x", self.command)
        self.assertIn("--user-data-dir=C:\\p", self.command)


if __name__ == "__main__":
    unittest.main()
