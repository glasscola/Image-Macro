"""v69 (12-23) regression tests: product stabilisation round (P0/P1).

Each test names the defect it guards. They reuse the board harness of
test_v67 (simulated screens and outputs, no real input).
"""
import threading
import time
import unittest
from unittest import mock

import core
import watch_board
from input_gate import InputGate
import test_v67
from test_v67 import pattern, screen


class CardActivation(unittest.TestCase):
    """P0-06 (N08 in the 20-node check): a card's state from its last
    activation must not change what it does when its image appears again."""
    run_board = test_v67.Board.run_board      # the harness only, not test_v67's tests
    card = test_v67.Board.card

    def test_a_group_inside_a_card_acts_on_every_appearance(self):
        # Card 'a' appears, leaves, appears again. Inside it a group (a shown,
        # b absent) holds both times. Before 12-23 the group's latch from the
        # first appearance stayed fired (no 'false' read in between, because
        # nothing looked while the card was idle): the second time it waited
        # out its time and the card did nothing.
        only_a = screen()
        only_a.paste(pattern(11), (40, 40))
        empty = screen()
        key = dict(core.step('key'), key='f5')
        group = dict(core.step('combo'), conditions=[dict(image='a', state='on'), dict(image='b', state='off')],
                     children=[key], timeout=1.0, failure='skip')
        frames = [empty] + [only_a] * 4 + [empty] * 3 + [only_a] * 6
        out = []
        self.run_board(frames, [self.card('a', children=[group])], seconds=3.4, outputs=out)
        keys = [c for c in out if c[1] == 'key']
        self.assertEqual(len(keys), 2, out)


def board_runner():
    p = core.project()
    p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
    p['steps'] = [dict(core.step('image'), image='a', image_action='click')]
    p['board'] = True
    return watch_board.BoardRunner(p, lambda *_: None, capture=lambda roi: screen(),
                                   output=lambda *_: None)


def match(box, score=.99, scale=1.0):
    return dict(found=True, status='found', box=box, score=score, scale=scale, method='image')


class CardPlaces(unittest.TestCase):
    """P0-01/P0-03: where a card works. Two cards with the same field image
    (N06, N18) must not take each other's; a far, unsure match at another
    size is not a card's own target (N04's red mark read on N17's timer)."""

    def setUp(self):
        self.board = board_runner()
        self.one = watch_board.CardRun.of(self.board)
        self.two = watch_board.CardRun.of(self.board)
        self.step = dict(core.step('image'), image='a')

    def probe_with(self, run, result):
        with mock.patch.object(watch_board.BoardRunner, 'probe', create=True, return_value=dict(result)):
            return run.probe(self.step)

    def test_a_card_never_takes_the_place_another_card_works_at(self):
        self.one.start_places((100, 100, 40, 28))
        r = self.probe_with(self.two, match((100, 100, 40, 28)))
        self.assertFalse(r['found'])
        self.assertEqual(r['code'], 'rival')
        # The card's own place stays its own.
        self.assertTrue(self.probe_with(self.one, match((100, 100, 40, 28)))['found'])
        # A place elsewhere is free.
        self.assertTrue(self.probe_with(self.two, match((250, 200, 40, 28)))['found'])

    def test_another_cards_place_is_undecided_not_gone(self):
        # T103: never read as 'gone' by a repeat-while-shown or a condition
        self.one.start_places((100, 100, 40, 28))
        self.assertEqual(self.probe_with(self.two, match((100, 100, 40, 28)))['status'], 'ambiguous')

    def test_a_size_known_on_this_screen_is_not_held_for_distance(self):
        # T103: a screen at 125 % shows every picture larger; a sure find
        # there taught the size, so a far match at that size is its own.
        self.one.start_places((40, 40, 50, 35))
        self.one.image_sizes[('a', None)] = 1.25
        self.assertTrue(self.probe_with(self.one, match((330, 250, 50, 35), .95, 1.26))['found'])

    def test_a_place_is_free_again_shortly_after_the_card_ended(self):
        self.one.start_places((100, 100, 40, 28))
        with mock.patch.object(watch_board, 'PLACE_KEEP', 0.05):
            self.one.release_places()
            self.assertFalse(self.probe_with(self.two, match((100, 100, 40, 28)))['found'])
            time.sleep(.1)
            self.assertTrue(self.probe_with(self.two, match((100, 100, 40, 28)))['found'])

    def test_a_far_unsure_rescaled_match_is_held_but_not_a_near_or_sure_one(self):
        self.one.start_places((40, 40, 40, 28))         # the card's own image
        far = (330, 250, 50, 35)
        self.assertFalse(self.probe_with(self.one, match(far, .943, 1.26))['found'])     # N04
        self.assertTrue(self.probe_with(self.one, match((90, 60, 50, 35), .943, 1.26))['found'])  # near
        self.assertTrue(self.probe_with(self.one, match(far, .99, 1.26))['found'])       # sure (N20)
        self.assertTrue(self.probe_with(self.one, match(far, .943, 1.0))['found'])       # same size
        # A card step outside a card (no places yet) is never held for distance.
        self.assertTrue(self.probe_with(self.two, match(far, .943, 1.26))['found'])

    def test_a_refused_place_is_told_once_not_at_every_look(self):
        # 12-24: 192 equal lines in 10 s in the run's record.
        self.one.start_places((40, 40, 40, 28))
        said = []
        with mock.patch.object(self.one, 'emit', lambda kind, value: said.append(value)):
            for box in ((330, 250, 50, 35), (330, 250, 50, 35), (300, 200, 50, 35), (330, 250, 50, 35)):
                self.assertFalse(self.probe_with(self.one, match(box, .943, 1.26))['found'])
        self.assertEqual(len(said), 2, said)

    def test_a_far_look_alike_on_another_cards_place_is_not_there(self):
        # sim8 97.58 s (short-20261223-1535, repro1): N04's 'warning?' matched
        # N15's red timer t15 at 126 % (0.943) inside N15's place. busy_place
        # answered 'ambiguous', the condition waited and N04 stopped with
        # '대상이 여러 개예요'. A far unsure match at another size is not this
        # card's picture wherever it lies: read it as not there.
        self.one.start_places((40, 40, 40, 28))
        self.two.start_places((330, 250, 50, 35))
        r = self.probe_with(self.one, match((330, 250, 50, 35), .943, 1.26))
        self.assertFalse(r['found'])
        self.assertEqual(r['status'], 'not_found')

    def test_a_size_refusal_far_from_the_work_place_is_marked_far(self):
        # v69 fix 2: core's size rule refuses before the card sees it; the
        # card marks how far it was, for the condition's proof of absence.
        self.one.start_places((40, 40, 40, 28))
        rival = dict(found=False, status='not_found', code='rival', score=.943, scale=1.26)
        self.assertTrue(self.probe_with(self.one, dict(rival, box=(330, 250, 50, 35))).get('far'))
        self.assertFalse(self.probe_with(self.one, dict(rival, box=(90, 60, 50, 35))).get('far'))
        self.assertFalse(self.probe_with(self.two, dict(rival, box=(330, 250, 50, 35))).get('far'))

    def test_the_same_picture_on_another_cards_place_is_still_held(self):
        # A real copy of the picture (same size, sure) in another card's place
        # stays undecided: neither taken nor read as gone.
        self.one.start_places((40, 40, 40, 28))
        self.two.start_places((330, 250, 50, 35))
        for score, scale in ((.99, 1.0), (.943, 1.0), (.99, 1.26)):
            r = self.probe_with(self.one, match((330, 250, 50, 35), score, scale))
            self.assertFalse(r['found'])
            self.assertEqual(r['status'], 'ambiguous', (score, scale))


class TriggerSize(unittest.TestCase):
    """P0-04 (N01): a card's trigger found by the board's detector goes
    through the same size rule as a search. Before 12-23 a trigger found by
    the detector never taught its size, so its decoy at 80 % (0.91, the real
    one not shown) was clicked."""

    def setUp(self):
        self.board = board_runner()           # a card refers back to it weakly
        self.run = watch_board.CardRun.of(self.board)
        self.step = dict(core.step('image'), image='a', image_action='click')
        self.ran = []

    def act(self, score, scale):
        found = dict(match((40, 40, 40, 28), score, scale), point=(60, 54), monitor='m', image='a')
        with mock.patch.object(watch_board.CardRun, 'proved', return_value=True), \
                mock.patch.object(watch_board.CardRun, 'confirm_target', return_value=(60, 54)), \
                mock.patch.object(watch_board.CardRun, 'execute', side_effect=lambda items: self.ran.append(1)):
            return self.run.act(self.step, found)

    def test_a_sure_trigger_teaches_its_size_and_a_weak_other_size_is_held(self):
        self.act(.99, 1.0)
        self.assertEqual(self.run.image_sizes.get(('a', 'm')), 1.0)
        self.assertEqual(len(self.ran), 1)
        self.assertFalse(self.act(.914, .8))           # the decoy at 80 %
        self.assertEqual(len(self.ran), 1)

    def test_the_size_is_kept_under_the_name_searches_use(self):
        # N01 (sim 300 s, 284.5 s): the detector's find has no region name;
        # its size was kept under ('t01', None) while searches looked it up
        # under ('t01', '지정 영역'), and the decoy at 80 % was clicked again.
        self.board.p['run_scope'] = dict(kind='rect', roi=[0, 0, 400, 300])
        found = dict(match((40, 40, 40, 28), .99, 1.0), point=(60, 54), image='a')
        with mock.patch.object(watch_board.CardRun, 'proved', return_value=True), \
                mock.patch.object(watch_board.CardRun, 'confirm_target', return_value=(60, 54)), \
                mock.patch.object(watch_board.CardRun, 'execute', side_effect=lambda items: self.ran.append(1)):
            self.run.act(self.step, found)
        self.assertEqual(self.run.image_sizes.get(('a', '지정 영역')), 1.0)

    def test_a_picture_really_shown_at_another_size_still_acts(self):
        self.act(.99, 1.2)                            # N20: drawn at 120 %
        self.act(.95, 1.2)
        self.assertEqual(len(self.ran), 2)


class WaitInsideALoop(unittest.TestCase):
    """P0-07 (N04): a card waiting inside a loop that may break gives the
    input turn away when both ways go on with a click that finds its place.
    Before 12-23 a 'break' (and an empty 'otherwise') counted as 'cannot be
    told': N04 held the turn for all its 8 rounds while 19 cards waited."""

    def setUp(self):
        self.board = board_runner()
        self.ctx = watch_board.CardRun.of(self.board)

    def frames(self, after_loop):
        step = core.step
        full = dict(step('condition'), image='a', children=[step('break')])
        plus = dict(step('image'), image='a', image_action='click')
        warn = dict(step('condition'), image='a', children=[dict(step('key'), key='esc')])
        body = [full, plus, warn]
        loop = dict(step('loop'), children=body)
        self.ctx.frames = [[[loop, after_loop], 1, False], [body, 1, True]]
        return full, warn

    def test_the_wait_before_break_or_a_click_gives_way(self):
        full, warn = self.frames(dict(core.step('image'), image='a', image_action='click'))
        self.assertTrue(self.ctx.may_give_way(full))
        self.assertFalse(self.ctx.may_give_way(warn))        # Esc after it: keeps the turn

    def test_a_wait_before_a_click_inside_a_loop_with_a_key_after_it_keeps_the_turn(self):
        # T103: the loop may end at any step (its time, a watch): its F4 next
        step = core.step
        body = [dict(step('delay'), seconds=.3), dict(step('image'), image='a', image_action='click')]
        loop = dict(step('loop'), children=body)
        self.ctx.frames = [[[loop, dict(step('key'), key='f4')], 1, False], [body, 1, True]]
        self.assertFalse(self.ctx.may_give_way(body[0]))

    def test_a_key_after_the_loop_keeps_the_turn(self):
        full, _ = self.frames(dict(core.step('key'), key='f4'))   # N14: F4 after its loop
        self.assertFalse(self.ctx.may_give_way(full))


class ReclaimKeepsPlace(unittest.TestCase):
    """P0-07 (N12, N19): a card that gave way during its wait takes its turn
    back in the place its actions began, not behind every later card."""

    def test_a_card_back_from_its_wait_goes_before_a_later_card(self):
        g, cancel, order = InputGate(), threading.Event(), []
        a, b, c = object(), object(), object()
        release_b = threading.Event()
        with g.bundle(cancel, 5, a):
            def run_b():
                with g.bundle(cancel, 5, b):
                    order.append('b')
                    release_b.wait(2)
            tb = threading.Thread(target=run_b)
            tb.start()
            time.sleep(.1)
            self.assertTrue(g.give_way(a))        # a waits (a delay); b goes
            time.sleep(.1)

            def run_c():
                with g.bundle(cancel, 5, c):
                    order.append('c')
            tc = threading.Thread(target=run_c)
            tc.start()                            # c asks after a began
            time.sleep(.1)
            release_b.set()
            g.reclaim(cancel, 5, a)
            order.append('a')
        tb.join(2)
        tc.join(2)
        self.assertEqual(order, ['b', 'a', 'c'])


class OcrBounded(unittest.TestCase):
    """P1-03: the OCR results kept stay bounded (512), whatever is read.
    A short check for FAST; the fault injection M11 (no bound) failed no
    check before 12-23."""
    LIMIT = 512          # may only be lowered

    def test_the_results_kept_stay_at_most_512(self):
        import numpy as np
        import text_ocr

        class Result:
            lines = []

        async def fake(bitmap):
            return Result()
        text_ocr._cache.clear()
        try:
            with mock.patch('text_ocr._load', return_value=True), mock.patch('text_ocr._recognize', fake), \
                    mock.patch('text_ocr._bitmap', return_value=None):
                for i in range(self.LIMIT + 40):
                    patch_ = np.full((30, 60, 3), 200, np.uint8)
                    patch_[0, 0] = (i % 256, i // 256, 7)
                    text_ocr.read_lines(patch_)
            self.assertLessEqual(len(text_ocr._cache), self.LIMIT)
            self.assertGreater(len(text_ocr._cache), 0)
        finally:
            text_ocr._cache.clear()


if __name__ == '__main__':
    unittest.main()


class StagePauseTime(unittest.TestCase):
    """Test tool (complex20 stage): an episode's 25 s limit must not run while
    the run is paused. held_total grew only on resume, so a pause in progress
    counted against the limit and a lane could time out during the pause."""

    def setUp(self):
        import os, sys
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'benchmarks', 'app', 'complex20')
        if here not in sys.path:
            sys.path.insert(0, here)
        import stage
        self.stage = stage.Stage.__new__(stage.Stage)
        self.stage.held, self.stage.held_total, self.stage.held_at = False, 0., None
        lane = stage.Lane.__new__(stage.Lane)
        lane.stage, lane.ep = self.stage, dict(start=0., held=0.)
        lane.ends = []
        lane.timeout = lambda t: lane.ends.append(t)
        lane.step = lambda t: None
        self.lane = lane

    def test_a_pause_in_progress_does_not_count(self):
        self.stage.hold(True, 20.)
        self.lane.tick(30.)                     # 10 s run + 10 s paused: not over 25 s
        self.assertEqual(self.lane.ends, [])

    def test_the_limit_still_ends_an_episode(self):
        self.stage.hold(True, 20.)
        self.stage.hold(False, 24.)
        self.lane.tick(28.)                     # 24 s counted
        self.assertEqual(self.lane.ends, [])
        self.lane.tick(29.5)                    # 25.5 s counted
        self.assertEqual(self.lane.ends, [29.5])


class ConditionOtherwise(unittest.TestCase):
    """v69 fix 2 (N03 'no' while the lamp was on: real20 100.28 s, sim 300 s
    252.26 s). A condition ran its 'otherwise' on a 'not found' that only said
    its best candidate was refused as a look-alike ('rival', e.g. the size
    rule): the screen was not searched to the end, nothing proved the
    picture absent (engine log repro2: '경고? · 조건 판정 · not_found rival').
    'otherwise' now runs only on a proven absence; undecided sends nothing."""

    def run_condition(self, result, runner_class=None):
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        cond = dict(core.step('condition'), image='a', timeout=.3,
                    children=[dict(core.step('key'), key='f1')], otherwise=[dict(core.step('key'), key='f2')])
        p['steps'] = [cond]
        sent, errors = [], []
        runner = (runner_class or core.Runner)(
            p, lambda kind, value=None: kind in ('error', 'step_error') and errors.append(value),
            capture=lambda roi: screen(), output=lambda kind, *a: kind == 'key' and sent.append(a[0]))
        result = dict(result, point=result.get('point'))
        if result.get('found') and result['point'] is None:
            x, y, w, h = result['box']
            result['point'] = (x + w // 2, y + h // 2)
        with mock.patch.object(type(runner), 'probe', return_value=dict(result)):
            runner.run()
        return sent, errors

    def test_a_refused_look_alike_is_not_a_proof_of_absence(self):
        rival = dict(found=False, status='not_found', reason='크기가 다른 닮은꼴', code='rival',
                     box=(40, 40, 40, 28), score=.9, scale=1.2, refused_boxes=[(40, 40, 40, 28)])
        sent, errors = self.run_condition(rival)
        self.assertEqual(sent, [])
        self.assertTrue(errors)

    def test_a_proven_absence_still_runs_otherwise(self):
        for code, reason in (('none', '일치하는 이미지 없음'), ('color', '모양은 같지만 색이 다름')):
            sent, _ = self.run_condition(dict(found=False, status='not_found', reason=reason, code=code,
                                              box=None, score=0.))
            self.assertEqual(sent, ['f2'], code)

    def test_found_still_runs_its_steps(self):
        sent, _ = self.run_condition(match((40, 40, 40, 28)))
        self.assertEqual(sent, ['f1'])


class MaskedAbsence(unittest.TestCase):
    """v69 fix 2: a look-alike far from the card's work place (N04 'warning?'
    on N15's timer) is covered on the same screen read and that screen is
    searched to the end: only nothing else found proves the picture absent."""

    def setUp(self):
        from PIL import Image
        self.tpl = pattern(11)
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(self.tpl))
        p['steps'] = [dict(core.step('condition'), image='a')]
        self.runner = core.Runner(p, lambda *_: None, capture=lambda roi: None, output=lambda *_: None)
        self.s = p['steps'][0]
        self.frame = Image.new('RGB', (400, 300), '#e8e8e8')
        self.frame.paste(self.tpl, (40, 40))
        w, h = self.tpl.size
        self.box = (40, 40, w, h)
        self.rival = dict(found=False, status='not_found', code='rival', far=True, box=self.box,
                          refused_boxes=[self.box], score=.94, scale=1.26)

    def proven(self):
        self.runner.last_frame, self.runner.last_origin = self.frame, (0, 0)
        return self.runner.absent_proven(self.s, self.rival)

    def test_nothing_else_on_the_screen_is_a_proof(self):
        self.assertTrue(self.proven())

    def test_another_copy_elsewhere_is_not(self):
        self.frame.paste(self.tpl, (250, 180))
        self.assertFalse(self.proven())

    def test_a_near_refused_look_alike_is_never_a_proof(self):
        self.rival.pop('far')
        self.assertFalse(self.proven())


class ReviewT104(unittest.TestCase):
    """Counter-examples of review T104 on the v69 fixes."""

    RIVAL = dict(found=False, status='not_found', reason='크기가 다른 닮은꼴', code='rival', point=None,
                 box=(40, 40, 40, 28), score=.9, scale=1.2, refused_boxes=[(40, 40, 40, 28)])

    def run_steps(self, steps, result):
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        p['steps'] = steps
        sent = []
        runner = core.Runner(p, lambda *_: None, capture=lambda roi: screen(),
                             output=lambda kind, *a: kind == 'key' and sent.append(a[0]))
        with mock.patch.object(core.Runner, 'probe', return_value=dict(result)):
            runner.run()
        return sent

    def test_3_a_condition_without_otherwise_lets_the_run_go_on(self):
        cond = dict(core.step('condition'), image='a', children=[dict(core.step('key'), key='f1')])
        self.assertEqual(self.run_steps([cond, dict(core.step('key'), key='f3')], self.RIVAL), ['f3'])

    def test_4_an_image_steps_otherwise_needs_a_proof_too(self):
        img = dict(core.step('image'), image='a', timeout=.2, image_mode='once',
                   otherwise=[dict(core.step('key'), key='f2')])
        self.assertEqual(self.run_steps([img], self.RIVAL), [])
        none = dict(self.RIVAL, reason='일치하는 이미지 없음', code='none', refused_boxes=[])
        self.assertEqual(self.run_steps([img], none), ['f2'])

    def test_5_a_search_that_could_not_run_is_no_proof(self):
        for code in ('too_small', 'too_big'):
            self.assertIn(code, core.UNPROVEN_CODES)

    def test_2_one_near_box_among_the_refused_ones_is_no_proof(self):
        board = board_runner()
        one = watch_board.CardRun.of(board)
        one.start_places((40, 40, 40, 28))
        far = dict(self.RIVAL, box=(330, 250, 50, 35), refused_boxes=[(330, 250, 50, 35)])
        with mock.patch.object(watch_board.BoardRunner, 'probe', create=True, return_value=far):
            self.assertTrue(one.probe(dict(core.step('image'), image='a')).get('far'))
        mixed = dict(far, refused_boxes=[(330, 250, 50, 35), (90, 60, 50, 35)])
        with mock.patch.object(watch_board.BoardRunner, 'probe', create=True, return_value=mixed):
            self.assertFalse(one.probe(dict(core.step('image'), image='a')).get('far'))


class FoundUnderTheLookAlike(unittest.TestCase):
    """Run a (8 cards, 300 s, 245.29 s): N04's real warning was on screen, its
    one-candidate search returned N15's timer (far look-alike), the covered
    re-check found the warning and the condition still did not hold: '+' was
    clicked 6 times while the warning was shown. Found after covering is the
    condition's answer."""

    def test_the_real_picture_found_after_covering_runs_the_steps(self):
        from PIL import Image
        tpl = pattern(11)
        frame = Image.new('RGB', (400, 300), '#e8e8e8')
        frame.paste(tpl, (40, 40))           # the look-alike read first (refused, far)
        frame.paste(tpl, (250, 180))         # the real one
        w, h = tpl.size
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(tpl))
        cond = dict(core.step('condition'), image='a', children=[dict(core.step('key'), key='esc')])
        p['steps'] = [cond, dict(core.step('key'), key='f3')]
        sent = []
        runner = core.Runner(p, lambda *_: None, capture=lambda roi: frame,
                             output=lambda kind, *a: kind == 'key' and sent.append(a[0]))
        rival = dict(found=False, status='not_found', code='rival', far=True, point=None,
                     box=(40, 40, w, h), refused_boxes=[(40, 40, w, h)], score=.94, scale=1.26)

        def probe(s, *a, **k):
            runner.last_frame, runner.last_origin = frame, (0, 0)
            return dict(rival)
        with mock.patch.object(core.Runner, 'probe', side_effect=probe):
            runner.run()
        self.assertEqual(sent, ['esc', 'f3'])


class GoneWhileRunning(unittest.TestCase):
    """Fix A (a2-sim8-300: N04 at 70.03 s, N08 at 175.02 s): the image left
    while its card was still running and came back 0.19 / 0.53 s after the
    card ended, in the same place. The board never re-armed it (the change
    of its place was seen, but no look could count while it ran) and it was
    missed for 25 s."""
    RUN = 1.6          # the card's own steps after its click (a wait)

    def timeline(self, gone_for, back_after_end, busy=False):
        """gone_for: None = never leaves; else it leaves .3 s after the click
        for that long (while the card runs) and comes back back_after_end s
        after the card's run ends."""
        import threading, time
        import core
        from watch_board import BoardRunner
        from test_stabilize import pattern, scene, P, CENTRE_P
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(pattern(11)))
        card = dict(core.step('image'), image='a', image_action='click', rearm='disappear',
                    children=[dict(core.step('delay'), seconds=self.RUN)])
        p['steps'], p['board'], p['workflow_repeats'] = [card], True, 1
        clicks, started, reads = [], time.monotonic(), [0]

        def shown(now):
            if now < .3:
                return False
            if gone_for is None or not clicks:
                return True
            first = clicks[0][0]
            if now < first + .3:
                return True
            back = first + self.RUN + back_after_end
            return now >= back

        def capture(roi):
            now = time.monotonic() - started
            reads[0] += 1
            frame = scene(*(((11, P),) if shown(now) else ()), noise=reads[0] if busy else None)
            return frame if roi is None else frame.crop((roi[0], roi[1], roi[0] + roi[2], roi[1] + roi[3]))
        r = BoardRunner(p, lambda *_: None, capture=capture,
                        output=lambda kind, *a: clicks.append((time.monotonic() - started, kind)) if kind == 'configured_click' else None)
        thread = threading.Thread(target=r.run)
        thread.start()
        time.sleep(.3 + self.RUN + 3.)
        r.cancel.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        return clicks

    def test_left_during_the_run_and_back_right_after_is_clicked_again(self):
        # -.1 / 0: back as the card ends (the board saw no gap after the run;
        # on the stage 0.19 s under 8 busy cards was the same); .2 / .5 asked.
        for back in (-.1, 0., .2, .5):
            with self.subTest(back=back):
                self.assertEqual(len(self.timeline(gone_for=True, back_after_end=back)), 2)

    def test_staying_during_the_run_is_clicked_once(self):
        self.assertEqual(len(self.timeline(gone_for=None, back_after_end=0)), 1)

    def test_staying_on_a_busy_screen_is_clicked_once(self):
        # Everything around it changes on every read; it never leaves.
        self.assertEqual(len(self.timeline(gone_for=None, back_after_end=0, busy=True)), 1)


    def test_a_short_change_during_the_run_is_not_leaving(self):
        # Gone 0.4 s right after its click (a pressed look, a redraw) and back
        # while the card still runs: not a new appearance.
        self.assertEqual(len(self.timeline(gone_for=True, back_after_end=.7 - self.RUN)), 1)


class KnownSizeLook(unittest.TestCase):
    """Fix B (a2-sim8-300: N03 at 114.41, 149.54, 192.72 s): the lamp, shown
    at 100 % in (870, 130, 40, 40) (score 1.000 on that same screen), was
    read by the one-candidate search at 120 % (866, 125, 48, 48), 0.900,
    and refused by the size rule; the card held and its run was lost. A
    refused box near the card's work place is looked at once more on the
    same screen at the size remembered for the picture; only SIZE_PROOF
    there is accepted, anything else is held as before."""

    def run_condition(self, frame, near=True, known=1.0, remembered=None):
        from PIL import Image
        tpl = pattern(11)
        w, h = tpl.size
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(tpl))
        cond = dict(core.step('condition'), image='a', timeout=.3,
                    children=[dict(core.step('key'), key='f1')], otherwise=[dict(core.step('key'), key='f2')])
        p['steps'] = [cond]
        sent, errors = [], []

        class Card(core.Runner):
            def near_own(self, box):
                return near
        runner = Card(p, lambda kind, value=None: kind in ('error', 'step_error') and errors.append(value),
                      capture=lambda roi: frame, output=lambda kind, *a: kind == 'key' and sent.append(a[0]))
        runner.__dict__.setdefault('image_sizes', {})[('a', None)] = known
        if remembered:
            runner.scale_memory['a'] = remembered
            runner.scale_memory[core.SCREEN_SCALE] = (remembered, time.monotonic())
        big = (40 - w // 10, 40 - h // 10, int(w * 1.2), int(h * 1.2))
        rival = dict(found=False, status='not_found', reason='크기가 다른 닮은꼴', code='rival', point=None,
                     box=big, refused_boxes=[big], score=.9, scale=1.2)

        def probe(s, *a, **k):
            runner.last_frame, runner.last_origin = frame, (0, 0)
            return dict(rival)
        with mock.patch.object(core.Runner, 'probe', side_effect=probe):
            runner.run()
        return sent, errors

    def frame_with(self, picture):
        from PIL import Image
        frame = Image.new('RGB', (400, 300), '#e8e8e8')
        if picture is not None:
            frame.paste(picture, (40, 40))
        return frame

    def test_the_real_picture_at_its_known_size_holds_the_condition(self):
        sent, errors = self.run_condition(self.frame_with(pattern(11)))
        self.assertEqual(sent, ['f1'])
        self.assertEqual(errors, [])

    def test_a_picture_really_shown_at_another_size_is_still_held(self):
        tpl = pattern(11)
        sent, errors = self.run_condition(self.frame_with(tpl.resize((int(tpl.width * 1.2), int(tpl.height * 1.2)))))
        self.assertEqual(sent, [])
        self.assertTrue(errors)

    def test_a_look_alike_there_is_still_held(self):
        # another picture (the red timer for the red mark): not this one
        sent, errors = self.run_condition(self.frame_with(pattern(12)))
        self.assertEqual(sent, [])
        self.assertTrue(errors)

    def test_far_from_the_work_place_it_is_not_looked_at_again(self):
        sent, errors = self.run_condition(self.frame_with(pattern(11)), near=False)
        self.assertEqual(sent, [])
        self.assertTrue(errors)

    def test_b1_a_remembered_other_size_does_not_lead_the_second_look(self):
        sent, errors = self.run_condition(self.frame_with(pattern(11)), remembered=1.2)
        self.assertEqual(sent, ['f1'])

    def test_b2_the_picture_beside_the_refused_place_is_not_taken(self):
        from PIL import Image
        tpl = pattern(11)
        frame = Image.new('RGB', (400, 300), '#e8e8e8')
        frame.paste(tpl, (40 + int(tpl.width * 1.2) + 6, 40))     # inside the crop, not at the place
        sent, errors = self.run_condition(frame)
        self.assertEqual(sent, [])

    def test_b2_no_click_source(self):
        tpl = pattern(11)
        p = core.project()
        p['images']['a'] = dict(name='a', data=core.encode_image(tpl))
        cond = dict(core.step('condition'), image='a', children=[dict(core.step('key'), key='f1')])
        p['steps'] = [cond, dict(core.step('click'), source=cond['id'])]
        sent, errors = [], []
        runner = core.Runner(p, lambda kind, value=None: kind in ('error', 'step_error') and errors.append(value),
                             capture=lambda roi: screen(), output=lambda kind, *a: sent.append(kind))
        rival = dict(found=False, status='not_found', code='rival', point=None, box=(34, 37, 48, 33),
                     refused_boxes=[(34, 37, 48, 33)], score=.9, scale=1.2)
        confirmed = dict(match((40, 40, tpl.width, tpl.height)), point=(60, 54), known_look=True)
        with mock.patch.object(core.Runner, 'probe', return_value=dict(rival)), \
                mock.patch.object(core.Runner, 'settle_rival', return_value=confirmed):
            runner.run()
        self.assertIn('key', sent)                 # the condition held: its step ran
        self.assertFalse([k for k in sent if 'click' in k], sent)   # the click step had no source
        self.assertTrue(errors)

    def test_a_card_knows_its_work_place(self):
        board = board_runner()
        one = watch_board.CardRun.of(board)
        self.assertFalse(one.near_own((40, 40, 40, 28)))          # no place yet
        one.start_places((40, 40, 40, 28))
        self.assertTrue(one.near_own((90, 60, 40, 28)))
        self.assertFalse(one.near_own((330, 250, 50, 35)))


class GoneWhileRunningReview(unittest.TestCase):
    """Review T105 on fix A: A1 the time it was gone is the screen read times,
    not when a late search was collected; A2 an image its own card changed
    back is not a new appearance."""

    def target(self):
        board = board_runner()
        t = watch_board.Target(board.top_steps[0], 0)
        board.targets, board.contexts = [t], {}
        t.armed, t.running = False, True
        t.acted_box, t.acted_seq, t.still_seq, t.left_seq = (40, 40, 40, 28), 1, 1, 2
        return board, t

    gone = dict(found=False, status='not_found', code='none')

    def test_a1_a_late_collected_return_after_a_short_absence_does_not_arm(self):
        board, t = self.target()
        board.update(t, dict(self.gone), now=10.0, seq=3, read_at=10.0)
        # read 0.2 s later on the screen, collected 1.5 s later
        board.update(t, dict(match((40, 40, 40, 28)), point=(60, 54)), now=11.5, seq=4, read_at=10.2)
        self.assertFalse(t.armed)

    def test_a1_b_a_found_from_before_it_left_proves_nothing(self):
        board, t = self.target()
        board.update(t, dict(self.gone), now=10.0, seq=5, read_at=10.0)
        board.update(t, dict(match((40, 40, 40, 28)), point=(60, 54)), now=11.5, seq=4, read_at=9.9)
        self.assertFalse(t.armed)
        self.assertIsNotNone(t.gone_in_run)

    def test_gone_a_second_by_the_screens_arms(self):
        board, t = self.target()
        board.update(t, dict(self.gone), now=10.0, seq=3, read_at=10.0)
        board.update(t, dict(match((40, 40, 40, 28)), point=(60, 54)), now=11.3, seq=4, read_at=11.2)
        self.assertTrue(t.armed)

    def test_a2_back_right_after_its_own_cards_input_does_not_arm(self):
        board, t = self.target()
        board.update(t, dict(self.gone), now=10.0, seq=3, read_at=10.0)
        ctx = board.card_context(t.step['id'])
        ctx.input_at = 11.0                     # the card's own click brought it back
        board.update(t, dict(match((40, 40, 40, 28)), point=(60, 54)), now=11.3, seq=4, read_at=11.2)
        self.assertFalse(t.armed)

