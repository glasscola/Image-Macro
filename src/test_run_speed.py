from unittest import TestCase
from unittest.mock import patch

import run_speed


class FullSpeedTests(TestCase):
    def test_asked_once_for_runs_beside_each_other_and_given_back_at_the_end(self):
        with patch.object(run_speed, '_ask') as ask:
            with run_speed.FullSpeed():
                with run_speed.FullSpeed():
                    self.assertEqual([c.args for c in ask.call_args_list], [(True,)])
                self.assertEqual(ask.call_count, 1)
            self.assertEqual([c.args for c in ask.call_args_list], [(True,), (False,)])

    def test_given_back_after_an_error(self):
        with patch.object(run_speed, '_ask') as ask:
            with self.assertRaises(ValueError), run_speed.FullSpeed():
                raise ValueError
            self.assertEqual(ask.call_args.args, (False,))

    def test_windows_takes_it(self):
        self.assertIsInstance(run_speed._ask(False), bool)
