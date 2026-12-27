"""Boxes of keys in the node view (12-27): what is divided stays so, whatever is changed beside it."""
import copy
import random
import unittest

import boxes
import core


def step(uid, kind='key'):
    return dict(core.step(kind), id=str(uid))


def ids(items):
    return [[s['id'] for s in part] for part in boxes.parts(items)]


class Boxes(unittest.TestCase):
    def test_what_follows_each_other_is_one_box(self):
        items = [step('a'), step('b', 'delay'), step('p', 'image'), step('c'), step('k', 'break'), step('d', 'record')]
        self.assertEqual(ids(items), [['a', 'b'], ['p'], ['c'], ['k'], ['d']])
        boxes.settle(items)
        self.assertEqual(ids(items), [['a', 'b'], ['p'], ['c'], ['k'], ['d']])
        self.assertEqual(len({s['box'] for s in items if 'box' in s}), 3)
        self.assertNotIn('box', items[2])
        self.assertEqual(boxes.whole(items, {'b', 'c'}), {'a', 'b', 'c'})

    def test_divide_take_apart_and_join(self):
        items = [step(n) for n in range(6)]
        boxes.settle(items)
        boxes.cut(items, '1')
        self.assertEqual(ids(items), [['0', '1'], ['2', '3', '4', '5']])
        boxes.take_apart(items, {'3', '4'})
        self.assertEqual(ids(items), [['0', '1'], ['2'], ['3', '4'], ['5']])
        boxes.join(items, '3')
        self.assertEqual(ids(items), [['0', '1'], ['2', '3', '4'], ['5']])
        with self.assertRaises(ValueError):
            boxes.join(items, '0')

    def test_a_picture_put_in_between_and_taken_away_leaves_two(self):
        items = [step(n) for n in range(4)]
        boxes.settle(items)
        items.insert(2, step('p', 'image'))
        boxes.settle(items)
        del items[2]
        boxes.settle(items)
        self.assertEqual(ids(items), [['0', '1'], ['2', '3']])

    def test_a_step_put_there_belongs_to_what_it_stands_beside(self):
        items = [step('a'), step('b')]
        boxes.settle(items)
        boxes.cut(items, 'a')
        for at, uid in ((1, 'x'), (0, 'first')):
            items.insert(at, step(uid))
            boxes.settle(items)
        self.assertEqual(ids(items), [['first', 'a', 'x'], ['b']])

    def test_nothing_else_changes_in_any_order_of_changes(self):
        for seed in range(400):
            r = random.Random(seed)
            items, n = [step(k) for k in range(r.randint(3, 20))], 100
            boxes.settle(items)
            for _ in range(40):
                was, i = [set(p) for p in ids(items)], r.randrange(len(items)) if items else 0
                order = [s['id'] for s in items]
                op = r.choice(('cut', 'join', 'delete', 'add', 'picture'))
                n += 1
                if op == 'cut' and items and boxes.fits(items[i]):
                    boxes.cut(items, items[i]['id'])
                elif op == 'join' and items:
                    rows, k = boxes.part_of(items, items[i]['id'])
                    if boxes.before(rows, k):
                        boxes.join(items, items[i]['id'])
                elif op == 'delete' and items:
                    gone = items.pop(i)['id']
                    boxes.settle(items)
                    self.assertEqual([set(p) for p in ids(items)], [q for q in (b - {gone} for b in was) if q], seed)
                    continue
                elif op in ('add', 'picture'):
                    items.insert(i + 1 if items else 0, step(n, 'key' if op == 'add' else 'image'))
                    boxes.settle(items)
                    continue
                boxes.settle(items)
                self.assertEqual([s['id'] for s in items], order)
                self.assertEqual([u for p in ids(items) for u in p], order)

    def test_odd_numbers_in_a_file_do_no_harm(self):
        items = [dict(step('a'), box=[1]), dict(step('b'), box=7), dict(step('c'), box='x')]
        boxes.settle(items)
        self.assertEqual(ids(items), [['a', 'b', 'c']])

    def test_copies_stay_apart_or_join(self):
        items = [step('a'), step('b')]
        boxes.settle(items)
        copies = [dict(copy.deepcopy(s), id=s['id'] + '2') for s in items]
        boxes.apart(copies)
        self.assertEqual(ids(items + copies), [['a', 'b'], ['a2', 'b2']])
        boxes.loose(copies)
        self.assertEqual(ids(items + copies), [['a', 'b', 'a2', 'b2']])

    def test_what_is_told_while_it_runs(self):
        part = [step(n) for n in range(3)]
        told = lambda runs=True, **states: boxes.state_of(part, {k[1:]: (v, '') for k, v in states.items()}, runs)
        self.assertEqual(told(_0='done', _1='running'), ('running', '2/3'))
        self.assertEqual(told(_0='done'), ('running', '1/3'))
        self.assertEqual(told(False, _0='done'), ('', ''))
        self.assertEqual(told(_0='done', _1='error'), ('error', '2번째 ‘Enter’'))
        self.assertEqual(told(_0='done', _1='done', _2='done'), ('done', ''))
        self.assertEqual(told(), ('', ''))
        self.assertEqual(boxes.word(dict(core.step('text'), text='안녕하세요 반갑습니다')), '“안녕하세요 반갑…”')


if __name__ == '__main__':
    unittest.main()
