"""F3 direct key input: collection rules and the events played back."""
import unittest

import key_input as ki


class CollectTest(unittest.TestCase):
    def test_chord_accumulates_after_release(self):
        c = ki.KeyCollector('chord')
        c.press('q'); c.release('q'); c.press('e'); c.release('e')
        self.assertEqual(c.keys, ['q', 'e'])
        self.assertEqual(c.text(), 'Q + E')

    def test_autorepeat_counted_once(self):
        c = ki.KeyCollector('sequence')
        for _ in range(5):
            c.press('q')              # auto-repeat: presses without release
        c.release('q')
        c.press('q'); c.release('q')  # Q -> Q is allowed
        c.press('e'); c.release('e')
        self.assertEqual(c.keys, ['q', 'q', 'e'])
        self.assertEqual(c.text(), 'Q → Q → E')

    def test_chord_ignores_same_key_twice(self):
        c = ki.KeyCollector('chord')
        c.press('q'); c.release('q'); c.press('q')
        self.assertEqual(c.keys, ['q'])

    def test_delete_and_clear(self):
        c = ki.KeyCollector('chord')
        c.press('ctrl'); c.press('s')
        c.delete_last()
        self.assertEqual(c.keys, ['ctrl'])
        c.clear()
        self.assertEqual(c.keys, [])
        self.assertEqual(c.text(), '')

    def test_names(self):
        self.assertEqual(ki.key_name('Q'), 'q')
        self.assertEqual(ki.key_name('Return'), 'enter')
        self.assertEqual(ki.key_name('Control_L'), 'ctrl')
        self.assertEqual(ki.key_name('F5'), 'f5')
        self.assertEqual(ki.key_name('oem_odd', 191), 'vk:191')


class EventsTest(unittest.TestCase):
    def order(self, events):
        return [(e['key'], 'down' if e['down'] else 'up') for e in events]

    def test_q_plus_e(self):
        ev = ki.events_for(['q', 'e'], 'chord', hold=.2)
        self.assertEqual(self.order(ev), [('q', 'down'), ('e', 'down'), ('e', 'up'), ('q', 'up')])
        self.assertEqual(ev[2]['delay'], .2)

    def test_modifiers_first(self):
        ev = ki.events_for(['s', 'ctrl'], 'chord')
        self.assertEqual(self.order(ev), [('ctrl', 'down'), ('s', 'down'), ('s', 'up'), ('ctrl', 'up')])

    def test_sequence_with_gap_and_repeat(self):
        ev = ki.events_for(['q', 'e'], 'sequence', gap=.3, hold=.04, repeat=2, interval=1.)
        self.assertEqual(self.order(ev), [('q', 'down'), ('q', 'up'), ('e', 'down'), ('e', 'up')] * 2)
        self.assertEqual([e['delay'] for e in ev], [0, .04, .3, .04, 1., .04, .3, .04])

    def test_every_down_has_an_up(self):
        for mode in ki.MODES:
            ev = ki.events_for(['ctrl', 'q', 'e'], mode, repeat=3)
            held = set()
            for e in ev:
                (held.add if e['down'] else held.remove)(e['key'])
            self.assertEqual(held, set())

    def test_bad_values(self):
        for kw in (dict(repeat=0), dict(hold=-1), dict(repeat=1.5)):
            with self.assertRaises(ValueError):
                ki.events_for(['q'], 'chord', **kw)
        with self.assertRaises(ValueError):
            ki.events_for([], 'chord')

    def test_events_pass_project_validation(self):
        import core
        p = core.project()
        s = core.step('record')
        s.update(events=ki.events_for(['q', 'e'], 'chord'), name=ki.step_name(['q', 'e'], 'chord'))
        p['steps'] = [s]
        core.validate(p)
        self.assertEqual(s['name'], 'Q + E')

    def test_the_speed_of_a_run_never_changes_how_long_a_key_is_held(self):
        """W held 2 s, three times, at 1.5x: held 2 s each, only the pauses are shorter (12-26: it was 1.33 s)."""
        from unittest.mock import Mock
        import core
        for mode, keys in (('chord', ['w']), ('sequence', ['w', 'a'])):
            runner = core.Runner(dict(core.project(), run_speed=1.5), Mock())
            waits, held = [], []
            runner.sleep = waits.append
            runner.send = lambda kind, e: held.append((e['down'], waits[-1]))
            runner.replay_events(ki.events_for(keys, mode, hold=2., gap=.3, repeat=3, interval=.6))
            self.assertEqual([w for down, w in held if not down], [2.] * 3 * len(keys))
            self.assertEqual({round(w, 6) for down, w in held if down}, {0., .4} | ({.2} if mode == 'sequence' else set()))


class EditorStepTest(unittest.TestCase):
    """QuickInputUI.add_keys / mouse_values without a window."""

    class Fake:
        def __init__(self):
            self.inserted = []

        def insert(self, s, at=None):
            self.inserted.append(s)

    def add(self, keys, mode, **kw):
        from quick_input_ui import QuickInputUI
        fake = self.Fake()
        return QuickInputUI.add_keys(fake, keys, mode, **kw)

    def test_plain_key_stays_key_step(self):
        self.assertEqual(self.add(['q'], 'chord')['kind'], 'key')
        s = self.add(['s', 'ctrl'], 'chord')
        self.assertEqual((s['kind'], s['key']), ('key', 'ctrl+s'))
        s = self.add(['w'], 'chord', hold=2)            # the old '길게 누르기'
        self.assertEqual((s['kind'], s['key'], s['seconds']), ('hold', 'w', 2))

    def test_q_plus_e_is_record(self):
        s = self.add(['q', 'e'], 'chord')
        self.assertEqual(s['kind'], 'record')
        self.assertEqual(s['name'], 'Q + E')
        self.assertEqual([(e['key'], e['down']) for e in s['events']],
                         [('q', True), ('e', True), ('e', False), ('q', False)])
        s = self.add(['q', 'e'], 'sequence', repeat=2)
        self.assertEqual((s['kind'], s['name']), ('record', 'Q → E · 2회'))

    def test_changing_a_step_starts_from_its_keys_and_keeps_its_window(self):
        from quick_input_ui import QuickInputUI, replace_keys
        self.assertEqual(replace_keys(dict(kind='hold', key='ctrl+s', seconds=2.)),
                         dict(mode='chord', keys=['ctrl', 's'], hold=2.))
        recorded = dict(kind='record', events=[
            dict(type='key', key='f5', down=True, delay=0, target=dict(title='메모장')),
            dict(type='key', key='f5', down=False, delay=.05)])
        self.assertEqual(replace_keys(recorded)['keys'], ['f5'])
        changed = {}
        fake = self.Fake()
        fake.change = lambda s, **values: changed.update(values)
        QuickInputUI.add_keys(fake, ['f6'], 'chord', replace=recorded)
        self.assertEqual(changed['kind'], 'record')
        self.assertEqual(changed['events'][0]['target'], dict(title='메모장'))
        self.assertEqual([e['key'] for e in changed['events']], ['f6', 'f6'])

    def test_mouse_values(self):
        from quick_input_ui import mouse_values
        raw = dict(x='10', y='20', count='1', interval='0.1', scroll='-3', x2='50', y2='60')
        v = mouse_values('double', raw)
        self.assertEqual((v['kind'], v['clicks'], v['button']), ('point', 2, 'left'))
        self.assertEqual(mouse_values('right', dict(raw, count='3'))['clicks'], 3)
        self.assertEqual(mouse_values('scroll', raw)['events'][1]['dy'], -3)
        self.assertEqual(mouse_values('drag', raw)['x2'], 50)
        for bad in (dict(raw, x='a'), dict(raw, count='0')):
            with self.assertRaises(ValueError):
                mouse_values('left', bad)
        import core
        p = core.project()
        for kind in ('left', 'double', 'move', 'scroll', 'drag'):
            s = core.step(mouse_values(kind, raw)['kind'])
            s.update(mouse_values(kind, raw))
            p['steps'].append(s)
        core.validate(p)


if __name__ == '__main__':
    unittest.main()
