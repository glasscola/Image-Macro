"""12-27 (P0): with the user's own mouse a run took it back just as they had come to 일시정지 or 정지. The press
went into another window and the run went on."""
import threading
import time
import unittest

import core
import input_gate
from input_gate import Reach
from test_p0p1 import Base, point


class Hand(Reach):
    """The pointer, what lies under it and the button of the mouse are told."""

    def __init__(self, at=(0, 0), stay=.3):
        self.where, self.down, self.STAY = at, False, stay
        super().__init__(1)

    def pointer(self):
        return self.where

    def over(self, at):
        return at[0] >= 100

    def pressed(self):
        return self.down


class ReachTests(unittest.TestCase):
    def test_only_there_and_only_after_a_move(self):
        hand = Hand((150, 10))              # 실행 was pressed here
        self.assertFalse(hand.here())
        hand.where = (153, 12)              # the hand is never quite still
        self.assertFalse(hand.here())
        hand.where = (20, 10)
        self.assertFalse(hand.here())
        hand.where = (150, 10)              # back to 정지
        self.assertTrue(hand.here())
        time.sleep(.35)
        self.assertFalse(hand.here())       # it only lies there
        hand.where = (170, 10)
        self.assertTrue(hand.here())

    def test_a_press_is_never_cut_off(self):
        hand = Hand((150, 10), stay=.05)
        hand.down = True
        for _ in range(4):
            self.assertTrue(hand.here())
            time.sleep(.04)
        hand.down = False
        self.assertTrue(hand.here())
        time.sleep(.07)
        self.assertFalse(hand.here())


class RunTests(Base):
    def runner(self, steps, hand, sent):
        project = dict(self.p, steps=steps)
        run = core.Runner(project, lambda *a: None, capture=lambda roi: self.frame, output=lambda *a: sent.append(a))
        run.reach = hand
        thread = threading.Thread(target=run.run, daemon=True)
        thread.start()
        self.addCleanup(lambda: (run.cancel.set(), thread.join(3)))
        return run, thread

    def test_nothing_is_sent_while_the_hand_comes_and_a_stop_there_ends_it(self):
        hand, sent = Hand(stay=30.), []
        hand.where = (150, 10)
        run, thread = self.runner([point(1), point(2)], hand, sent)
        time.sleep(.4)
        self.assertEqual(sent, [])
        run.cancel.set()                    # what 정지 does
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(sent, [])

    def test_it_goes_on_when_the_hand_leaves(self):
        hand, sent = Hand(stay=30.), []
        hand.where = (150, 10)
        run, thread = self.runner([point(1), point(2)], hand, sent)
        time.sleep(.3)
        hand.where = (10, 10)
        thread.join(3)
        self.assertEqual([a[1] for a in sent], [1, 2])
        self.assertGreater(run.paused_time, .2)      # no waiting time of the steps

    def test_a_held_key_is_not_let_go_for_it(self):
        hand = Hand(stay=30.)
        hand.where = (150, 10)
        run = core.Runner(dict(self.p, steps=[point(1)]), lambda *a: None, capture=lambda roi: self.frame, output=lambda *a: None)
        run.reach = hand
        self.assertTrue(run.reached())
        run.pressed.append(('key', 'a'))
        self.assertFalse(run.reached())
        run.pressed.clear()
        run.manual = True                   # a mouse of its own never takes the user's
        self.assertFalse(run.reached())

    def test_the_place_is_confirmed_again_after_a_pause(self):
        run = core.Runner(dict(self.p, steps=[point(1)]), lambda *a: None, capture=lambda roi: self.frame, output=lambda *a: None)
        sent = []
        run.output = lambda *a: sent.append(a)
        run.confirmed = run.paused_time
        run.send('configured_click', 5, 5, 'left', 1, 0, revalidate=lambda: (9, 9))
        run.paused_time += 1.               # paused after the place was confirmed
        run.send('configured_click', 5, 5, 'left', 1, 0, revalidate=lambda: (9, 9))
        self.assertEqual([a[1:3] for a in sent], [(5, 5), (9, 9)])

    def test_a_borrowed_mouse_waits_too(self):
        hand = Hand(stay=.4)
        hand.where = (150, 10)
        run = core.Runner(dict(self.p, steps=[point(1)]), lambda *a: None, capture=lambda roi: self.frame, output=lambda *a: None)
        run.reach, run.manual = hand, True
        began = time.monotonic()
        input_gate.wait_for_hand(run)
        self.assertGreater(time.monotonic() - began, .35)


if __name__ == '__main__':
    unittest.main()
