"""Nothing of the window is cleared up in another thread (12-27)."""
import gc
import threading
import unittest
from unittest.mock import patch

import tidy


class Ring:
    where = []

    def __init__(self):
        self.me = self

    def __del__(self):
        Ring.where.append(threading.current_thread() is threading.main_thread())


class Tidying(unittest.TestCase):
    def setUp(self):
        gc.collect()
        Ring.where.clear()
        self.tidy = tidy.Tidy()
        self.addCleanup(self.tidy.end)

    def busy(self):
        def work():
            Ring()
            kept = [[] for _ in range(60000)]       # far more than Python waits for by itself
            del kept
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()

    def test_another_thread_never_clears_up(self):
        self.busy()
        self.assertEqual(Ring.where, [])
        gc.collect()
        self.assertEqual(Ring.where, [True])

    def test_the_windows_turn_does_it(self):
        kept = [Ring() for _ in range(3)] + [[] for _ in range(tidy.ENOUGH + 100)]
        del kept[:3]
        self.tidy.turn()
        self.assertEqual(Ring.where, [True] * 3)

    def test_nothing_is_done_without_need(self):
        gc.collect()
        with patch('tidy.gc.collect') as collect:
            self.tidy.turn()
        collect.assert_not_called()

    def test_everything_is_looked_through_now_and_then(self):
        with patch('tidy.gc.get_count', return_value=(tidy.ENOUGH, 0, 0)), patch('tidy.gc.collect') as collect:
            self.tidy.full -= tidy.FULL_EVERY + 1
            for _ in range(250):
                self.tidy.turn()
        self.assertEqual(sum(not c.args for c in collect.call_args_list), 1)
        self.assertEqual(sum(c.args == (1,) for c in collect.call_args_list), 24)

    def test_the_old_way_comes_back(self):
        self.assertFalse(gc.isenabled())
        self.tidy.end()
        self.assertTrue(gc.isenabled())


if __name__ == '__main__':
    unittest.main()
