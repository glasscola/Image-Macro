"""P1-08 run result summary: finish, stop, errors, loop rounds, paused time."""
import unittest

from run_summary import Summary, duration, is_retry, kinds_of, ERROR_LIMIT


class Clock:
    def __init__(self, now=100.):
        self.now = now

    def __call__(self):
        return self.now


STEPS = {'a': '이미지 찾기', 'b': '클릭', 'c': '키 입력', 'L': '반복 묶음'}
NUMBERS = {'a': 1, 'b': 2, 'c': 3, 'L': 4}


def make(**kw):
    clock = Clock()
    return Summary(STEPS, clock=clock, numbers=NUMBERS, **kw), clock


class Durations(unittest.TestCase):
    def test_words(self):
        self.assertEqual(duration(0), '0초')
        self.assertEqual(duration(2.5), '2.5초')
        self.assertEqual(duration(12), '12초')
        self.assertEqual(duration(72), '1분 12초')
        self.assertEqual(duration(3723), '1시간 2분 3초')

    def test_retry_lines(self):
        self.assertTrue(is_retry('찾기 · 다시 찾기 1/3'))
        self.assertTrue(is_retry('찾기 · 실패해서 다시 1/2'))
        self.assertFalse(is_retry('찾기 · 이미 입력을 보내 다시 하지 않고 멈춤'))
        self.assertFalse(is_retry('찾기 · 완료'))


class Runs(unittest.TestCase):
    def test_normal_finish(self):
        s, clock = make(kinds={'a': 'image', 'b': 'click', 'c': 'key'})
        for uid in 'abc':
            s.feed('active', uid)
            clock.now += 10
            s.feed('step_done', uid)
            s.feed('log', STEPS[uid] + ' · 완료')
        clock.now += 42
        s.feed('state', '완료')
        s.feed('done', None)
        clock.now += 500                     # reading later does not change it
        r = s.result()
        self.assertEqual(r['state'], '완료')
        self.assertAlmostEqual(r['elapsed'], 72)
        self.assertEqual(r['steps_done'], 3)
        self.assertEqual(r['errors'], [])
        self.assertEqual(r['inputs'], 3)
        self.assertEqual(r['last_step'], '키 입력')
        self.assertEqual(s.text().splitlines()[0], '완료 · 1분 12초 · 단계 3번 실행 · 오류 0')

    def test_stop(self):
        s, clock = make()
        s.feed('active', 'a'); s.feed('step_done', 'a')
        s.feed('active', 'b')
        clock.now += 5
        s.feed('state', '정지됨'); s.feed('done', None)
        r = s.result()
        self.assertEqual(r['state'], '정지됨')
        self.assertEqual(r['steps_done'], 1)
        self.assertIsNone(r['inputs'])
        self.assertIn('마지막 단계: 2. 클릭', s.text())

    def test_done_without_state_is_stopped(self):
        s, _ = make()
        s.feed('done', None)
        self.assertEqual(s.result()['state'], '정지됨')

    def test_running(self):
        s, _ = make()
        self.assertEqual(s.result()['state'], '실행 중')

    def test_errors_and_retries(self):
        s, clock = make()
        s.feed('active', 'a')
        s.feed('log', '이미지 찾기 · 다시 찾기 1/2')
        s.feed('log', '이미지 찾기 · 다시 찾기 2/2')
        s.feed('step_error', ('a', '이미지를 찾지 못했어요'))
        s.feed('log', '이미지 찾기 · 실패해서 다시 1/1')
        s.feed('step_error', ('a', '이미지를 찾지 못했어요'))
        s.feed('log', '실행 · 이미지를 찾지 못했어요')
        s.feed('state', '오류'); s.feed('done', None)
        r = s.result()
        self.assertEqual(r['state'], '오류')
        self.assertEqual(r['retries'], 3)
        self.assertEqual(r['error_count'], 2)
        self.assertEqual(r['errors'][0], ('1. 이미지 찾기', '이미지를 찾지 못했어요'))
        self.assertIsNone(r['fatal'])          # the step errors already tell it
        text = s.text()
        self.assertIn('오류 · 0초 · 단계 0번 실행 · 오류 2', text)
        self.assertIn('1. 이미지 찾기 — 이미지를 찾지 못했어요', text)
        self.assertIn('다시 시도 3', text)

    def test_error_outside_steps(self):
        s, _ = make()
        s.feed('log', '실행 · 캡처할 수 없어요')
        s.feed('state', '오류'); s.feed('done', None)
        self.assertEqual(s.result()['fatal'], '실행 · 캡처할 수 없어요')
        self.assertIn('실행 — 실행 · 캡처할 수 없어요', s.text())

    def test_error_limit(self):
        s, _ = make()
        for i in range(ERROR_LIMIT + 5):
            s.feed('step_error', ('b', f'실패 {i}'))
        s.feed('state', '완료'); s.feed('done', None)
        r = s.result()
        self.assertEqual(len(r['errors']), ERROR_LIMIT)
        self.assertEqual(r['error_count'], ERROR_LIMIT + 5)
        self.assertIn('오류 5건 더', s.text())

    def test_loop_rounds(self):
        s, _ = make()
        s.feed('workflow_iteration', (1, 2))
        for i in range(1, 4):
            s.feed('iteration', ('L', i, 3))
            s.feed('active', 'c'); s.feed('step_done', 'c')
        s.feed('range_iteration', ('a', 2, 5))
        s.feed('workflow_iteration', (2, 2))
        s.feed('iteration', ('L', 1, 3))      # the next pass starts again at 1
        s.feed('state', '완료'); s.feed('done', None)
        r = s.result()
        self.assertEqual(r['rounds_by_id'], {'workflow': 2, 'L': 3, 'a': 2})
        self.assertEqual(r['rounds']['반복 묶음'], 3)
        self.assertEqual(r['steps_done'], 3)
        text = s.text()
        self.assertIn('전체 2회 반복', text)
        self.assertIn('반복 묶음 3회', text)

    def test_paused_time_left_out(self):
        s, clock = make()
        clock.now += 10
        s.feed('paused')
        clock.now += 100
        s.feed('resumed')
        clock.now += 5
        s.feed('state', '완료'); s.feed('done', None)
        self.assertAlmostEqual(s.result()['elapsed'], 15)

    def test_paused_seconds_given(self):
        s, clock = make()
        clock.now += 30
        s.feed('state', '정지됨'); s.feed('done', None)
        self.assertAlmostEqual(s.result(paused_seconds=20)['elapsed'], 10)
        self.assertAlmostEqual(s.result()['elapsed'], 30)

    def test_skipped_and_fail_pause(self):
        s, _ = make()
        s.feed('step_skipped', 'c')
        s.feed('fail_pause', 'a')
        s.feed('transition', ('a', 'c'))
        r = s.result()
        self.assertEqual((r['skipped'], r['fail_pauses'], r['jumps']), (1, 1, 1))

    def test_parallel_tab_events(self):
        s, _ = make()
        s.feed('tab_event', (0, 'step_done', 'a'))
        s.feed('tab_event', (1, 'step_error', ('b', '창이 없어요')))
        s.feed('tab_event', (0, 'state', '완료'))     # one tab's end is not the run's
        self.assertEqual(s.result()['state'], '실행 중')
        s.feed('state', '오류'); s.feed('done', None)
        r = s.result()
        self.assertEqual((r['steps_done'], r['error_count'], r['state']), (1, 1, '오류'))

    def test_an_image_that_leads_to_its_click_is_one_input(self):
        # 12-26: one click was told as two inputs, five as ten.
        steps = [dict(id='a', kind='image', image_action='actions'), dict(id='b', kind='click'), dict(id='c', kind='image', image_action='click')]
        s, _ = make(kinds=kinds_of(steps))
        for uid in 'ab':
            s.feed('step_done', uid)
        self.assertEqual(s.result()['inputs'], 1)
        s.feed('step_done', 'c')                # clicks by itself
        self.assertEqual(s.result()['inputs'], 2)

    def test_unknown_ids_and_tuple_names(self):
        s = Summary({'x': (7, '대기')}, clock=Clock())
        s.feed('step_error', ('x', '시간 초과'))
        s.feed('step_error', ('zz', '모름'))
        self.assertEqual(s.result()['errors'], [('7. 대기', '시간 초과'), ('zz', '모름')])

    def test_events_after_done_ignored(self):
        s, _ = make()
        s.feed('state', '완료'); s.feed('done', None)
        s.feed('step_done', 'a')
        self.assertEqual(s.result()['steps_done'], 0)


if __name__ == '__main__':
    unittest.main()
