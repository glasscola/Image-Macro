"""Regression checks for the non-blocking watch and local recheck path."""
import threading
import time
import unittest
from unittest.mock import Mock, patch
from itertools import count

from PIL import Image
import core


MATCH=dict(found=True,status='found',reason='발견',point=(10,10),box=(4,4,12,12),score=1.)
MISS=dict(found=False,status='not_found',reason='미검출',point=None,box=None,score=0.)


class TimingTests(unittest.TestCase):
    def runner(self,steps,routes=(),output=None):
        project=core.project()
        project['images']['button']=dict(name='button',data=core.encode_image(Image.new('RGB',(12,12),'blue')))
        project['steps']=steps
        project['routes']=list(routes)
        r=core.Runner(project,lambda *_:None,capture=lambda _:Image.new('RGB',(32,32),'blue'),
                      output=output or (lambda *_:None))
        r.native_capture=True
        return r

    def test_pending_image_search_does_not_block_foreground_click(self):
        foreground=dict(core.step('image'),image='button',image_action='click')
        watch=dict(core.step('image'),image='button',image_action='actions')
        scanning=threading.Event()
        release=threading.Event()
        clicked=threading.Event()
        r=self.runner([foreground,core.step('stop'),watch],[dict(target=watch['id'],scope=None)],
                      lambda *_:clicked.set())
        def probe(step,**options):
            if not options.get('diagnostic',True):
                scanning.set()
                release.wait(3)
                return MISS.copy()
            scanning.wait(1)
            return MATCH.copy()
        r.probe=probe
        r.confirm_target=lambda *_:MATCH['point']
        thread=threading.Thread(target=r.run)
        thread.start()
        try:
            self.assertTrue(scanning.wait(1))
            self.assertTrue(clicked.wait(.4))
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_stability_reconfirms_same_location_without_full_rescan(self):
        step=dict(core.step('image'),image='button',image_action='click',stable=3)
        r=self.runner([step])
        jobs=[]
        def probe(*_,**_options):
            jobs.append('full')
            return MATCH.copy()
        def confirm(*_):
            jobs.append('local')
            return MATCH['point']
        r.probe=probe
        r.confirm_target=confirm
        r.run()
        self.assertEqual(jobs,['full','local','local','local'])

    def test_next_wait_does_not_start_another_precise_worker_while_old_one_exits(self):
        first = dict(core.step('image'), image='button')
        second = dict(core.step('image'), image='button')
        runner = self.runner([first, second])
        runner.probe = Mock(side_effect=([MISS]*3+[MATCH])*2)
        runner.sleep = Mock()
        # One long-lived worker: a pass still running blocks the next submit.
        runner.recovery_pool = Mock()
        runner.recovery_pool.submit.return_value.done.return_value = False
        ticks = count(step=.2)
        with patch('core.time.monotonic', side_effect=lambda: next(ticks)):
            self.assertTrue(runner.wait_image(first)['found'])
            self.assertTrue(runner.wait_image(second)['found'])
        runner.recovery_pool.submit.assert_called_once()
        self.assertTrue(runner.recovery_pool.submit.call_args.args[2].is_set())

    def test_precise_search_reads_its_own_area_under_a_run_scope(self):
        # 12-22: under a run scope last_frame is the scope's crop. Shared as a
        # whole-desktop read it failed the layout check (CaptureError, swallowed),
        # so a target only the precise pass finds was never found.
        for scope, shared in ((None, 'frame'), ({'kind': 'rect', 'roi': [0, 0, 32, 32]}, None)):
            with self.subTest(scope=scope):
                step = dict(core.step('image'), image='button')
                runner = self.runner([step])
                runner.p['run_scope'] = scope
                frame = Image.new('RGB', (32, 32), 'blue')
                # What probe_one records for this project's read (a run scope
                # narrows every read: not the whole desktop).
                runner.native_capture = False      # the test capture: no desktop check
                with patch('core.Runner.scope_limit', return_value=(0, 0, 32, 32) if scope else None):
                    runner.probe_one(step, exact_frame=None)
                runner.native_capture = True
                self.assertEqual(runner.last_whole, scope is None)
                runner.last_frame = frame
                runner.probe = Mock(side_effect=[MISS]*3+[MATCH])
                runner.sleep = Mock()
                runner.recovery_pool = Mock()
                runner.recovery_pool.submit.return_value.done.return_value = False
                ticks = count(step=.2)
                with patch('core.time.monotonic', side_effect=lambda: next(ticks)):
                    self.assertTrue(runner.wait_image(step)['found'])
                runner.recovery_pool.submit.assert_called_once()
                self.assertIs(runner.recovery_pool.submit.call_args.args[4], frame if shared else None)

    def test_time_limit_searches_the_screen_completely_before_deciding(self):
        # 12-22 (since v16): with the precise search aside every poll is quick
        # and stays undecided, and the aside search reports only finds. An
        # absent picture was never proven absent: its "if not found" branch
        # never ran. At the time limit one complete search decides; still
        # undecided, the step stops as before.
        hold = dict(MISS, status='incomplete', reason='빠른 검색 완료 · 새 화면 확인 중')
        for final, expect in ((MISS, 'absent'), (MATCH, 'found'), (dict(hold, reason='후보 검사 한도 도달'), 'stop')):
            with self.subTest(expect=expect):
                step = dict(core.step('image'), image='button', timeout=1.)
                runner = self.runner([step])
                runner.probe = Mock(side_effect=lambda s, **k: dict(hold) if k.get('quick') else dict(final))
                runner.sleep = Mock()
                runner.recovery_pool = Mock()
                runner.recovery_pool.submit.return_value.done.return_value = False
                ticks = count(step=.2)
                with patch('core.time.monotonic', side_effect=lambda: next(ticks)):
                    if expect == 'stop':
                        with self.assertRaises(TimeoutError):
                            runner.wait_image(step)
                    else:
                        r = runner.wait_image(step)
                        self.assertEqual(r['found'], expect == 'found')
                self.assertFalse(runner.probe.call_args_list[-1].kwargs.get('quick', False))
                self.assertEqual(runner.probe.call_args_list[-1].kwargs.get('budget'), core.PROOF_BUDGET)
                self.assertTrue(any(c.kwargs.get('quick') for c in runner.probe.call_args_list))

    def test_a_one_look_check_raises_its_budget_before_it_holds(self):
        # 12-22 tree check: like pictures on screen, budget 1 undecided; every
        # candidate checked (PROOF_BUDGET) absent.
        limit = dict(MISS, status='incomplete', reason='후보 검사 한도 도달')
        for answers, decided in (({1: limit}, True), ({1: limit, core.PROOF_BUDGET: limit}, False)):
            with self.subTest(decided=decided):
                step = dict(core.step('condition'), image='button')
                runner = self.runner([step])
                runner.probe = Mock(side_effect=lambda s, **k: dict(answers.get(k.get('budget', 1), MISS)))
                if decided:
                    self.assertFalse(runner.poll_image(step)['found'])
                else:
                    with self.assertRaises(RuntimeError):
                        runner.poll_image(step)
                budgets = [c.kwargs.get('budget') for c in runner.probe.call_args_list]
                self.assertEqual(budgets[:2], [1, core.PROOF_BUDGET])
                # v69: a real doubt is looked at again for UNDECIDED_LOOK s,
                # always with every candidate; a decided look is the last one.
                self.assertEqual(set(budgets[1:]), {core.PROOF_BUDGET})
                self.assertEqual(len(budgets) == 2, decided)

    def test_a_doubt_that_clears_up_is_decided_and_one_that_stays_stops_in_time(self):
        # v69 (N04): one look at a screen still being drawn stopped the whole board.
        for status in ('ambiguous', 'insufficient', 'incomplete'):
            doubt = dict(MISS, status=status, reason='')
            for last in (MATCH, MISS, None):
                with self.subTest(status=status, last=last and last['found']):
                    step = dict(core.step('condition'), image='button')
                    runner = self.runner([step])
                    looks = []

                    def probe(s, **k):
                        looks.append(k.get('budget', 1))
                        return dict(doubt if last is None or len(looks) < 5 else last)
                    runner.probe = probe
                    began = time.monotonic()
                    if last is None:
                        with self.assertRaises(RuntimeError):
                            runner.poll_image(step)
                        self.assertGreaterEqual(time.monotonic() - began, core.UNDECIDED_LOOK * .9)
                    else:
                        self.assertEqual(runner.poll_image(step)['found'], last['found'])
                        self.assertEqual(len(looks), 5)
                    self.assertLess(time.monotonic() - began, core.UNDECIDED_LOOK + 1.)

    def test_precise_worker_start_failure_falls_back_to_full_search(self):
        step = dict(core.step('image'), image='button')
        runner = self.runner([step])
        runner.probe = Mock(side_effect=[MISS]*3+[MATCH])
        runner.sleep = Mock()
        runner.recovery_pool = Mock()
        runner.recovery_pool.submit.side_effect = RuntimeError('thread unavailable')
        ticks = count(step=.2)
        with patch('core.time.monotonic', side_effect=lambda: next(ticks)):
            self.assertTrue(runner.wait_image(step)['found'])
        self.assertEqual([call.kwargs['quick'] for call in runner.probe.call_args_list],
                         [True, True, True, False])


class GestureTests(unittest.TestCase):
    def test_a_pending_jump_waits_for_the_end_of_a_drag_or_held_key(self):
        # 12-22 (T60): the drag's own waits committed a pending image jump: the
        # button was let go half way. A jump that comes up once the gesture has
        # begun waits for its end (before it, the boundary takes it as always).
        from types import SimpleNamespace
        for kind, args in (('drag', (10, 10, 70, 40, .06)), ('hold', ('a', .06)),
                           ('configured_click', (5, 5, 'left', 2, .03))):
            with self.subTest(kind=kind):
                runner = core.Runner(core.project(), lambda *_: None, capture=lambda _: Image.new('RGB', (8, 8)))
                done = []

                def did(*event):
                    done.append(event)
                    if runner.pending_jump is None and len(done) == 1:
                        runner.pending_jump = ('elsewhere', {}, 'safe', None)   # the image shows up now
                inp = SimpleNamespace(mouse=SimpleNamespace(position=(0, 0)), buttons=SimpleNamespace(left='left'),
                                      move_to=lambda *_: None, mouse_button=lambda b, down: did('button', down),
                                      key=lambda k, down: did('key', down),
                                      click_at=lambda x, y, b: did('click', x, y))
                runner.input = inp
                for name in ('guard_elevated', 'guard_point', 'guard_scope', 'wait_for_pointer_target'):
                    setattr(runner, name, Mock(return_value=False))
                committed = []
                real = runner.commit_route
                runner.commit_route = lambda: (committed.append(runner.atomic) if runner.pending_jump else None, real())
                runner.send_input(kind, *args)
                self.assertEqual(runner.pending_jump[0], 'elsewhere')     # not taken mid-gesture
                self.assertTrue(committed and all(committed), committed)
                self.assertEqual(runner.atomic, 0)
                if kind == 'drag':
                    self.assertEqual(inp.mouse.position, (70, 40))
                    self.assertEqual(done, [('button', True), ('button', False)])
                if kind == 'configured_click':
                    self.assertEqual([d[0] for d in done], ['click', 'click'])

    def test_only_the_pressing_thread_lets_go_and_presses_again_in_a_pause(self):
        # 12-22 (T60): a board's loop thread waits in the same pause. It let go
        # of the input thread's key and pressed it again on resume, after the
        # input thread had already finished with it: a key left down.
        raw = []
        runner = core.Runner(core.project(), lambda *_: None, capture=lambda _: Image.new('RGB', (8, 8)),
                             output=lambda kind, *a: raw.append(a) if kind == 'raw' else None)
        runner.guard_focus = Mock()
        pressed = threading.Event()
        go = threading.Event()

        def input_thread():
            runner.press('key', 'a', True)
            pressed.set()
            go.wait(2)
            runner.check(False)                 # the pause: lets go, presses again
            runner.release_pressed([('key', 'a')])

        worker = threading.Thread(target=input_thread)
        worker.start()
        pressed.wait(2)
        runner.paused.set()
        other = threading.Thread(target=lambda: runner.check(False))   # the loop thread
        other.start()
        threading.Event().wait(.15)
        self.assertEqual(raw, [('key', 'a', True)])                      # the loop thread did nothing
        go.set()
        threading.Event().wait(.15)
        runner.paused.clear()
        worker.join(2); other.join(2)
        self.assertEqual(raw, [('key', 'a', True), ('key', 'a', False), ('key', 'a', True), ('key', 'a', False)])
        self.assertEqual(runner.pressed, [])

    def test_a_stop_just_before_the_send_lets_nothing_out_but_releases(self):
        # 12-22 (T60): a stop between the runner's last check and SendInput let
        # one input out. The input object checks the stop itself.
        import desktop
        inp = desktop.Input.__new__(desktop.Input)
        inp.held, inp.held_buttons, inp.stop = {}, set(), threading.Event()
        inp.keys = Mock()
        inp.buttons = Mock()
        inp.mouse = Mock(position=(0, 0))
        inp._button_events = Mock()
        inp.stop.set()
        for press in (lambda: inp.key('a', True), lambda: inp.mouse_button('left', True),
                      lambda: inp.click_at(0, 0, 'left'), lambda: inp.type('x'), lambda: inp.move_to(5, 5)):
            with self.assertRaises(core.Halt):
                press()
        inp.keys.press.assert_not_called()
        inp.keys.type.assert_not_called()
        inp._button_events.assert_not_called()
        inp.key('a', False)
        inp.mouse_button('left', False)
        inp.keys.release.assert_called_once_with('a')
        inp._button_events.assert_called_once_with('left', (False,))

    def test_another_tabs_input_while_a_card_waits_for_its_turn_checks_again(self):
        # T66: the first-input check was recorded only after the bundle got its
        # turn, so another tab's input meanwhile went unseen (a key-only card
        # typed for an image that had left).
        from contextlib import contextmanager
        sent = []
        card = dict(core.step('image'), image='button', image_action='actions',
                    children=[dict(core.step('key'), key='q')])
        runner = core.Runner(core.project(), lambda *_: None, capture=lambda _: Image.new('RGB', (8, 8)),
                             output=lambda kind, *a: sent.append((kind, a)))
        from contextlib import nullcontext
        gate = Mock(sent=0)
        gate.turn = lambda *a, **k: nullcontext()

        @contextmanager
        def other_tab_first():
            gate.sent += 1          # another tab's bundle ran while this one waited
            yield
        runner.input_gate = gate
        runner.input_bundle = other_tab_first
        runner.confirm_target = Mock(return_value=None)    # the image has left
        runner.wait_image = Mock(return_value=dict(MISS))
        with self.assertRaises(TimeoutError):
            runner.act_on_image(card, dict(MATCH))
        runner.confirm_target.assert_called()
        self.assertEqual(sent, [])

    def test_a_single_sight_at_the_time_limit_is_not_a_steady_one(self):
        # T66: the closing search took one sight for a step that asks for
        # several in a row (stable).
        hold = dict(MISS, status='incomplete', reason='빠른 검색 완료 · 새 화면 확인 중')
        step = dict(core.step('image'), image='button', timeout=1., stable=3)
        runner = TimingTests.runner(self, [step])
        runner.probe = Mock(side_effect=lambda s, **k: dict(hold) if k.get('quick') else dict(MATCH))
        runner.sleep = Mock()
        runner.recovery_pool = Mock()
        runner.recovery_pool.submit.return_value.done.return_value = False
        ticks = count(step=.2)
        with patch('core.time.monotonic', side_effect=lambda: next(ticks)):
            with self.assertRaises(TimeoutError):
                runner.wait_image(step)
