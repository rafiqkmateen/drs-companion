"""0.4.14: no job uses a link to a DRS run that has gone.

From the audit of 0.4.13: the clips read earlier were kept when only the
render helper was left, and a DRS quit and opened again by hand could be
asked through the old link. A second copy never ends a working link, and
when a copy was not read in full the link stays.
"""

import unittest
from datetime import timedelta

from drs_companion.adapter import readiness as rd
from drs_companion.adapter.resolve_adapter import AdapterError
from tests.fake_world import make_adapter, make_world
from tests.test_0413_helper import MAIN_START, Read

LATER = MAIN_START + timedelta(minutes=5)


class LinkGoneTests(unittest.TestCase):
    def test_only_a_helper_left(self):
        self.assertTrue(rd.link_gone((MAIN_START,), Read([], helpers=1)))
        self.assertTrue(rd.link_gone((), Read([], helpers=1)))

    def test_closed(self):
        self.assertTrue(rd.link_gone((MAIN_START,), Read([])))

    def test_quit_and_opened_again(self):
        self.assertTrue(rd.link_gone((MAIN_START,), Read([LATER])))

    def test_same_run_beside_a_second_copy(self):
        read = Read([MAIN_START, LATER])
        self.assertFalse(rd.link_gone((MAIN_START,), read))

    def test_doubt_keeps_the_link(self):
        self.assertFalse(rd.link_gone((MAIN_START,),
                                      Read([LATER], complete=False)))
        self.assertFalse(rd.link_gone((MAIN_START,), []))
        self.assertFalse(rd.link_gone((), Read([LATER])))


class ClipListTests(unittest.TestCase):
    def test_the_clips_read_before_are_not_asked_again(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        self.assertTrue(adapter.connect().connected)
        facts = adapter.list_clips()
        self.assertTrue(adapter._clips)
        adapter._closed_check = lambda: True
        with self.assertRaises(AdapterError):
            adapter.read_marks([facts[0].uid])
        self.assertEqual(adapter._clips, {})

    def test_the_run_is_noted_at_connect(self):
        resolve, _, _ = make_world()
        adapter, _ = make_adapter(resolve)
        adapter._runs_check = lambda: Read([MAIN_START])
        self.assertTrue(adapter.connect().connected)
        self.assertEqual(adapter._link_runs, (MAIN_START,))


if __name__ == "__main__":
    unittest.main()
