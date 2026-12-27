"""The edits both views share: order, branches, groups, connections."""
import copy
import random
import unittest

import core
import editor_model as em


def key(name):
    return dict(core.step('key'), id=name, key='a')


def image(name, children=(), otherwise=()):
    s = core.step('image')
    click = dict(core.step('click'), id='c' + name, source=name, configured_target=True)
    s.update(id=name, image='pic', image_action='actions', wait_forever=True,
             children=[click, *children], otherwise=list(otherwise))
    return s


def project(*steps):
    p = core.project()
    p['images']['pic'] = dict(name='pic', data='')
    p['steps'] = list(steps)
    return p


def tree(steps):
    """Readable shape: ids with their branches, loops as their count."""
    out = []
    for s in steps:
        name = f'loop{s["count"]}' if s['kind'] == 'loop' else s['id']
        out.append((name, tree(s['children']), tree(s['otherwise'])) if s['children'] or s['otherwise'] else name)
    return out


def ids(p, tab=0):
    return [s['id'] for s in em.tab_steps(p, tab)]


class MoveTest(unittest.TestCase):
    def test_move_keeps_order_and_refuses_itself(self):
        p = project(key('a'), image('b', [key('b1')]), key('c'), key('d'))
        em.move(p, 0, ['d', 'a'], p['steps'], 2)
        self.assertEqual(ids(p), ['b', 'a', 'd', 'c'])
        b = p['steps'][0]
        em.move(p, 0, ['c'], b['children'], 1)
        self.assertEqual([s['id'] for s in b['children']], ['cb', 'c', 'b1'])
        with self.assertRaises(ValueError):
            em.move(p, 0, ['b'], b['children'], 0)
        self.assertEqual(ids(p), ['b', 'a', 'd'])

    def test_moving_parent_and_child_moves_the_parent_once(self):
        p = project(image('b', [key('b1')]), key('c'))
        em.move(p, 0, ['b', 'b1'], p['steps'], 2)
        self.assertEqual(ids(p), ['c', 'b'])
        self.assertEqual([s['id'] for s in p['steps'][1]['children']], ['cb', 'b1'])

    def test_random_moves_lose_nothing(self):
        rng = random.Random(3)
        p = project(*[image(f'i{n}', [key(f'k{n}')], [key(f'o{n}')]) for n in range(8)])
        p['steps'][5]['enabled'] = False
        on = {s['id']: s['enabled'] for s in core.walk(p['steps'])}
        g = em.make_group(p, 0, ['i2', 'i3', 'i4'], '묶음')
        em.set_group(p, 0, g['id'], False)
        for _ in range(400):
            entries = em.index(p['steps'])
            uid = rng.choice(list(entries))
            lists = [p['steps']] + [e.step[b] for e in entries.values() if e.step['kind'] == 'image' for b in em.BRANCHES]
            items = rng.choice(lists)
            try:
                em.move(p, 0, [uid], items, rng.randint(0, len(items)))
            except ValueError:
                pass
            self.assertEqual({s['id'] for s in core.walk(p['steps'])}, set(on))
            last, closed = None, set()
            for s in p['steps']:
                if s.get('group') != last:
                    self.assertNotIn(s.get('group') or 0, closed)
                    closed.add(last)
                    last = s.get('group')
            # Whatever moved in or out, ungrouping brings back each setting.
            q = copy.deepcopy(p)
            for group in list(em.groups_of(q, 0)):
                em.ungroup(q, 0, group)
            self.assertEqual({s['id']: s['enabled'] for s in core.walk(q['steps'])}, on)

    def test_duplicate_gets_new_ids_and_its_own_source(self):
        p = project(image('b', [key('b1')]), key('c'))
        made = em.duplicate(p, 0, ['b'])[0]
        self.assertIs(p['steps'][1], made)
        self.assertEqual(made['children'][0]['source'], made['id'])
        self.assertNotEqual(made['id'], 'b')
        self.assertFalse(em.problems(p))


class ProblemTest(unittest.TestCase):
    def texts(self, p):
        return {uid for uid, _ in em.problems(p)}

    def test_broken_references(self):
        def make():
            return project(image('a'), dict(key('x'), kind='click', source='a'))
        p = make()
        self.assertFalse(em.problems(p))
        em.move(p, 0, ['x'], p['steps'], 0)
        self.assertEqual(self.texts(p), {'x'})                # before it was found
        em.move(p, 0, ['x'], p['steps'][1]['otherwise'], 0)
        self.assertEqual(self.texts(p), {'x'})                # when it was not found
        p = make()
        em.remove(p, 0, ['a'])
        self.assertEqual(self.texts(p), {'x'})

    def test_loops_boards_and_rules(self):
        self.assertEqual(self.texts(project(dict(key('b'), kind='break'))), {'b'})
        p = project(image('a'), key('k'))
        p['board'] = True
        self.assertEqual(self.texts(p), {'k'})
        p = project(image('a'), image('b'))
        p['routes'] = [dict(id='r', target='b')]
        self.assertFalse(em.problems(p))
        em.remove(p, 0, ['b'])
        self.assertEqual(self.texts(p), {'flow'})

    def test_run_problems_skip_switched_off_steps(self):
        p = project(dict(image('a'), enabled=False), dict(key('x'), kind='click', source='a'))
        self.assertEqual([(t, u) for t, u, _ in em.run_problems(p, [0])], [(0, 'x')])
        p['steps'][1]['enabled'] = False
        self.assertEqual(em.run_problems(p, [0]), [])


class GroupTest(unittest.TestCase):
    def make(self):
        p = project(*[key(c) for c in 'abcdef'])
        p['steps'][1]['enabled'] = False
        g = em.make_group(p, 0, ['a', 'b', 'c'], '앞')
        return p, g['id']

    def test_off_and_on_again_keeps_each_setting(self):
        p, g = self.make()
        em.set_group(p, 0, g, False)
        self.assertEqual([s['enabled'] for s in p['steps']], [False] * 3 + [True] * 3)
        em.set_group(p, 0, g, False)
        em.set_group(p, 0, g, True)
        self.assertEqual([s['enabled'] for s in p['steps']], [True, False, True, True, True, True])

    def test_leaving_a_switched_off_group(self):
        p, g = self.make()
        em.set_group(p, 0, g, False)
        em.move(p, 0, ['a'], p['steps'], 6)
        self.assertEqual([(s['id'], s.get('group'), s['enabled']) for s in p['steps']][-1], ('a', None, True))
        em.move(p, 0, ['d'], p['steps'], 1)                    # in between: it joins, switched off
        self.assertEqual([(s['id'], s['enabled']) for s in p['steps'][:3]], [('b', False), ('d', False), ('c', False)])
        em.ungroup(p, 0, g)
        self.assertEqual({s['id']: s['enabled'] for s in p['steps']},
                         dict(a=True, b=False, c=True, d=True, e=True, f=True))
        self.assertNotIn('view_groups', p)

    def test_grouping_apart_steps_is_announced(self):
        p = project(*[key(c) for c in 'abcde'])
        self.assertTrue(em.group_moves(p, 0, ['a', 'd']))
        self.assertFalse(em.group_moves(p, 0, ['b', 'c']))
        em.make_group(p, 0, ['a', 'd'], '둘')
        self.assertEqual(ids(p), ['a', 'd', 'b', 'c', 'e'])
        other = em.make_group(p, 0, ['d'], '하나')
        self.assertEqual([len(steps) for _, steps in em.blocks(p, 0)][:2], [1, 1])
        self.assertEqual(em.members(p, 0, other['id'])[0]['id'], 'd')

    def test_copy_and_move_group(self):
        p, g = self.make()
        em.set_group(p, 0, g, False)
        twin = em.copy_group(p, 0, g)
        self.assertEqual(len(em.members(p, 0, twin['id'])), 3)
        em.set_group(p, 0, twin['id'], True)
        self.assertEqual([s['enabled'] for s in em.members(p, 0, twin['id'])], [True, False, True])
        self.assertEqual([s['enabled'] for s in em.members(p, 0, g)], [False] * 3)
        self.assertEqual(len({s['id'] for s in p['steps']}), 9)
        em.move_group(p, 0, g, 5)                              # into the middle of the copy: after it
        self.assertEqual([len(steps) for _, steps in em.blocks(p, 0)], [3, 3, 1, 1, 1])
        self.assertEqual(ids(p)[3:], ['a', 'b', 'c', 'd', 'e', 'f'])

    def test_groups_are_plain_data_for_the_engine(self):
        p, g = self.make()
        p['images'].clear()
        before = copy.deepcopy(p)
        core.validate(p, ready=False)
        self.assertEqual(p, before)


class MoveAndGroupTest(unittest.TestCase):
    def made(self, off=False):
        p = project(*[key(n) for n in ('x', 'a1', 'a2', 'a3', 'y')])
        em.make_group(p, 0, ['a1', 'a2', 'a3'], 'A')
        gid = p['steps'][1]['group']
        if off:
            em.set_group(p, 0, gid, False)
        return p, gid

    def look(self, p):
        return [(s['id'], bool(s.get('group')), s['enabled']) for s in p['steps']]

    def test_out_of_a_switched_off_group(self):
        """The neighbour joined the group, and was switched off with it."""
        p, _ = self.made(off=True)
        em.move(p, 0, ['a1'], p['steps'], 0, group=None)
        self.assertEqual(self.look(p), [('a1', False, True), ('x', False, True), ('a2', True, False), ('a3', True, False), ('y', False, True)])
        p, _ = self.made(off=True)
        em.move(p, 0, ['a3'], p['steps'], 5, group=None)
        self.assertEqual([q for q in self.look(p) if q[1]], [('a1', True, False), ('a2', True, False)])

    def test_two_of_three_leave(self):
        """The one that stayed lost its group and ran again."""
        p, gid = self.made(off=True)
        em.move(p, 0, ['a1', 'a2'], p['steps'], 5, group=None)
        self.assertEqual(self.look(p), [('x', False, True), ('a3', True, False), ('y', False, True), ('a1', False, True), ('a2', False, True)])
        em.move(p, 0, ['x'], p['steps'], 2, group=gid)
        self.assertEqual(self.look(p)[:2], [('a3', True, False), ('x', True, False)])

    def test_a_switched_off_loop_taken_apart_stays_off(self):
        p = project(dict(core.step('loop'), id='l', enabled=False, children=[key('a'), key('b')]), key('c'))
        em.unwrap(p, 0, 'l')
        self.assertEqual(self.look(p), [('a', False, False), ('b', False, False), ('c', False, True)])


class ConnectTest(unittest.TestCase):
    def test_order_and_branches(self):
        p = project(image('a'), key('b'), key('c'))
        em.connect(p, 0, 'a', 'yes', 'c')
        em.connect(p, 0, 'a', 'no', 'b')
        self.assertEqual(tree(p['steps']), [('a', ['ca', 'c'], ['b'])])
        em.connect(p, 0, 'a', 'next', 'b')
        self.assertEqual(tree(p['steps']), [('a', ['ca', 'c'], []), 'b'])
        em.move(p, 0, ['b'], p['steps'][0]['otherwise'], 0)
        em.disconnect(p, 0, 'a', 'no')
        self.assertEqual(tree(p['steps']), [('a', ['ca', 'c'], []), 'b'])
        em.disconnect(p, 0, 'a', 'yes')
        self.assertEqual(tree(p['steps']), ['a', 'ca', 'c', 'b'])
        self.assertFalse(em.problems(p))

    def test_back_makes_a_loop_and_back_off_removes_it(self):
        p = project(key('a'), key('b'), key('c'), key('d'))
        loop = em.connect(p, 0, 'c', 'next', 'b')
        self.assertEqual(tree(p['steps']), ['a', ('loop3', ['b', 'c'], []), 'd'])
        em.disconnect(p, 0, loop, 'back')
        self.assertEqual(ids(p), ['a', 'b', 'c', 'd'])

    def test_refused(self):
        p = project(image('a', [key('a1')]), key('b'), dict(key('x'), kind='break'))
        for a, port, b in (('a', 'next', 'a'), ('a', 'yes', 'a'), ('a1', 'next', 'a'), ('b', 'yes', 'a'),
                           ('b', 'no', 'a'), ('a', 'cross', 'b')):
            shape = tree(p['steps'])
            with self.assertRaises(ValueError, msg=(a, port, b)):
                em.connect(p, 0, a, port, b)
            self.assertEqual(tree(p['steps']), shape)
        with self.assertRaises(ValueError):
            em.repeat(p, 0, 'b', 'x')
        p['board'] = True
        with self.assertRaises(ValueError):
            em.connect(p, 0, 'a', 'next', 'b')

    def test_look_again(self):
        for a, port in (('a', 'no'), ('w', 'next')):
            p = project(image('a', otherwise=[key('w')]))
            em.connect(p, 0, a, port, 'a')
            s = p['steps'][0]
            self.assertEqual((s['retry_count'], s['retry_wait'], s['wait_forever']), (3, 1., False))
            self.assertTrue(core.needs_v2(p))
            em.disconnect(p, 0, 'a', 'again')
            self.assertFalse(core.needs_v2(p))


class LetterTest(unittest.TestCase):
    def test_no_stroke_is_lost_on_a_button(self):
        """The upright stroke of 닫 and 받 was missing at every size."""
        import numpy as np
        from PIL import Image
        import ui_theme as t
        for text in '닫받':
            for size in (12, 14, 15, 18, 21, 23, 28, 30):
                im = Image.new('RGBA', (60, 60), '#FFFFFF')
                t.put_text(im, (10, 30), text, size, fill='#000000')
                ink = 255 - np.asarray(im.convert('L'), int)
                ys, xs = np.nonzero(ink > 60)
                top, left = ys.min(), xs.min()
                part = ink[top:top + round((np.ptp(ys) + 1) * .45), left + np.ptp(xs) // 2:]
                self.assertGreater(part.sum(0).max() / part.shape[0], 90, (text, size))


class WordTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(em.keys_of(dict(core.step('key'), key='ctrl+s')), (['ctrl', 's'], 'chord'))

        def down(k, d):
            return dict(type='key', key=k, down=d, delay=0)

        def rec(*e):
            return dict(core.step('record'), events=list(e))
        self.assertEqual(em.keys_of(rec(down('q', 1), down('e', 1), down('q', 0), down('e', 0)))[1], 'chord')
        self.assertEqual(em.keys_of(rec(down('q', 1), down('q', 0), down('e', 1), down('e', 0)))[1], 'sequence')
        self.assertEqual(em.keys_of(rec(down('q', 1), down('q', 0), down('q', 1), down('q', 0))), (['q', 'q'], 'sequence'))
        self.assertIsNone(em.keys_of(core.step('delay')))

    def test_usage_and_library(self):
        p = project(image('a'), image('b'))
        p['images'].update(mark={}, free={})
        p['steps'][0]['anchor'] = dict(image='mark')
        self.assertEqual([s['id'] for _, s, _ in em.usage(p, 'pic')], ['a', 'b'])
        self.assertEqual(em.library(p), ['pic', 'free'])
        uid = em.own_image(p, p['steps'][0])
        self.assertEqual([s['id'] for _, s, _ in em.usage(p, 'pic')], ['b'])
        p['images'][uid]['name'] = 'mine'
        self.assertEqual(p['images']['pic']['name'], 'pic')


class JumpTargets(unittest.TestCase):
    def test_the_steps_beside_it_come_first_then_the_tabs_own(self):
        # 12-24: choosing 'go to another step' on failure broke the panel ('int' object is not iterable).
        made = lambda uid, **kw: dict(core.step('image'), id=uid, **kw)
        inner = [made('b1'), made('b2')]
        steps = [made('a'), made('b', children=inner), made('c')]
        ids = lambda uid: [s['id'] for s in em.jump_targets(steps, uid)]
        self.assertEqual(ids('b1'), ['b2', 'a', 'b', 'c'])
        self.assertEqual(ids('a'), ['b', 'c'])
        self.assertEqual(ids('gone'), ['a', 'b', 'c'])

    def test_the_panel_draws_that_choice(self):
        from types import SimpleNamespace
        from inspector import Inspector
        steps = [dict(core.step('image'), id='a', failure='goto', fail_target='b'), dict(core.step('image'), id='b')]
        app = SimpleNamespace(tab_steps=steps, stage_numbers={'b': 2}, caption=lambda s: ('둘째',), step_of=lambda uid: (0, steps[0]))
        menus = []
        panel = SimpleNamespace(app=app, menu=lambda *a, **k: menus.append(a), label=lambda *a, **k: None)
        Inspector.failure(panel, steps[0], '실패하면')
        self.assertEqual(menus[1][:2], ('갈 단계', '2. 둘째'))
        self.assertEqual([m[0] for m in menus[1][2]()], ['2. 둘째'])


if __name__ == '__main__':
    unittest.main()
