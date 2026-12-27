import os
import tempfile
import unittest

import numpy as np
from PIL import Image

import batch_test
import core


def pattern(seed, size=(48, 36)):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), np.uint8))


def project():
    p = core.project()
    for key, seed in (('a', 21), ('b', 22), ('c', 23)):
        p['images'][key] = dict(name=key, data=core.encode_image(pattern(seed)))
    a = dict(core.step('image'), image='a', name='A')
    b = dict(core.step('image'), image='b', name='B')
    c = dict(core.step('image'), image='c', name='C')
    p['steps'] = [a, b]
    p['tabs'] = [dict(name='탭 2', steps=[c])]
    return p


def screen(*placed):
    im = Image.new('RGB', (400, 300), (240, 242, 245))
    for seed, at in placed:
        im.paste(pattern(seed), at)
    return im


class BatchTest(unittest.TestCase):
    def test_scopes(self):
        p = project()
        ids = lambda chosen: [s['image'] for _, s in chosen]
        self.assertEqual(ids(batch_test.targets(p, 'tab', 0)), ['a', 'b'])
        self.assertEqual(ids(batch_test.targets(p, 'tab', 1)), ['c'])
        self.assertEqual(ids(batch_test.targets(p, 'all')), ['a', 'b', 'c'])
        b = p['steps'][1]['id']
        self.assertEqual(ids(batch_test.targets(p, 'selected', selected={b})), ['b'])
        self.assertEqual(ids(batch_test.targets(p, 'retry', retry={b})), ['b'])

    def test_found_missed_and_nothing_clicked(self):
        p = project()
        sent = []
        init = core.Runner.__init__

        def watched(runner, *args, **options):
            init(runner, *args, **options)
            # Every input of a run goes through output: record any.
            runner.output = lambda *a: sent.append(a)
        core.Runner.__init__ = watched
        try:
            rows = batch_test.run(p, batch_test.targets(p, 'all'),
                                  [('one', screen((21, (40, 50)), (23, (250, 180))), 'file')])
        finally:
            core.Runner.__init__ = init
        by = {r['image']: r for r in rows}
        self.assertEqual(by['a']['outcome'], 'found')
        self.assertEqual(by['a']['point'], (40 + 24, 50 + 18))
        self.assertEqual(by['a']['count'], 1)
        self.assertEqual(by['b']['outcome'], 'missed')
        self.assertEqual(by['b']['count'], 0)
        self.assertEqual(by['c']['outcome'], 'found')
        self.assertEqual(by['c']['tab_name'], '탭 2')
        self.assertEqual(sent, [])
        self.assertEqual(batch_test.retry_ids(rows), {p['steps'][1]['id']})
        s = batch_test.summary(rows)
        self.assertEqual((s['total'], s['found'], s['missed'], s['held']), (3, 2, 1, 0))
        self.assertEqual(rows[0]['reason'], '')          # no reasons outside developer mode

    def test_several_screens_progress_cancel_and_csv(self):
        p = project()
        seen = []
        screens = [('s1', screen((21, (10, 10))), 'file'), ('s2', screen((22, (100, 100))), 'file')]
        rows = batch_test.run(p, batch_test.targets(p, 'tab', 0), screens,
                              progress=lambda done, total: seen.append((done, total)), developer=True)
        self.assertEqual(seen[-1], (4, 4))
        self.assertEqual([(r['screen'], r['image'], r['outcome']) for r in rows],
                         [('s1', 'a', 'found'), ('s1', 'b', 'missed'), ('s2', 'a', 'missed'), ('s2', 'b', 'found')])
        self.assertTrue(rows[1]['reason'])
        with self.assertRaises(batch_test.Cancelled):
            batch_test.run(p, batch_test.targets(p, 'all'), screens, cancel=lambda: True)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'r.csv')
            batch_test.save_csv(rows, path)
            with open(path, encoding='utf-8-sig') as f:
                lines = f.read().splitlines()
            self.assertEqual(len(lines), 5)
            self.assertTrue(lines[0].startswith('화면,탭,이름,결과'))
            self.assertNotIn('사유', lines[0])
            im = batch_test.annotate(screens[0][1], [r for r in rows if r['screen'] == 's1'])
            self.assertEqual(im.size, (400, 300))
            Image.new('RGB', (4, 4)).save(os.path.join(folder, 'x.png'))
            self.assertEqual([os.path.basename(f) for f in batch_test.screen_files(folder)], ['x.png'])


if __name__ == '__main__':
    unittest.main()
