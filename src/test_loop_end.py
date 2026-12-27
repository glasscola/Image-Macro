"""What ends a repeat (12-24): one or several pictures in the panel, the old
'condition' of an older work, and what went wrong with it."""
import copy
import unittest

from PIL import Image

import core
import editor_model as em
import loop_end


def project_with(loop):
    p = core.project()
    p['images'] = {k: dict(name=k, data=core.encode_image(Image.new('RGB', (20, 20), color)))
                   for k, color in (('a', 'red'), ('b', 'green'), ('c', 'blue'))}
    p['steps'] = [loop]
    return p


def loop(**values):
    s = core.step('loop')
    s['children'] = [core.step('delay')]
    s.update(values)
    return s


class LoopEndTest(unittest.TestCase):
    def test_one_picture_is_the_watch_image_of_before(self):
        s = loop()
        loop_end.write(s, 'appear', ['a'])
        self.assertEqual((s['end'], s['watch'], 'end_group' in s), ('appear', 'a', False))
        self.assertEqual(loop_end.read(s), ('appear', ['a'], 'all'))

    def test_several_pictures(self):
        for kind, state in (('appear', 'on'), ('disappear', 'off')):
            for match in ('all', 'any'):
                s = loop(roi=[1, 2, 30, 40])
                loop_end.write(s, kind, ['a', 'b'], match)
                self.assertEqual((s['end'], s['watch']), ('combo', ''))
                self.assertEqual({c['state'] for c in s['end_group']['conditions']}, {state})
                self.assertEqual(s['end_group']['roi'], [1, 2, 30, 40])
                self.assertEqual(loop_end.read(s), (kind, ['a', 'b'], match))
                core.validate(project_with(s))

    def test_down_to_one_and_away(self):
        s = loop()
        loop_end.write(s, 'appear', ['a', 'b'], 'any')
        loop_end.write(s, 'appear', ['b'])
        self.assertEqual((s['end'], s['watch'], 'end_group' in s), ('appear', 'b', False))
        loop_end.write(s, 'forever', ['b'])
        self.assertEqual((s['end'], s['watch']), ('forever', ''))       # nothing hidden ends it any more

    def test_an_older_condition_that_says_more_stays_as_it_is(self):
        rows = [dict(image='a', state='on'), dict(image='b', state='off')]
        for group in (dict(conditions=rows), dict(conditions=rows[:1], timing='hold', hold_seconds=2.),
                      dict(conditions=[dict(r, state='on') for r in rows], match='count', min_count=1),
                      dict(conditions=[dict(group=True, conditions=rows)])):
            s = loop(end='combo', end_group=group)
            before = copy.deepcopy(s)
            self.assertIsNone(loop_end.read(s))
            self.assertEqual(s, before)
            self.assertTrue(loop_end.words(s, str))

    def test_an_unfinished_end_can_be_saved_but_not_run(self):
        """12-24: '조건이 맞으면' without conditions made saving, the
        autosave and the recovery copy fail."""
        for s in (loop(end='combo'), loop(end='combo', end_group={}), loop(end='combo', end_group=dict(conditions=[])), loop(end='appear')):
            p = project_with(s)
            core.validate(copy.deepcopy(p), ready=False)
            with self.assertRaises(ValueError):
                core.validate(copy.deepcopy(p), ready=True)
            self.assertTrue(em.preflight(p, [0])[0])
            self.assertEqual(em.problems(p), set())

    def test_its_pictures_belong_to_the_step(self):
        """12-24: they were left out, so a run of several works lost them and
        a picture in use could be deleted."""
        s = loop()
        loop_end.write(s, 'disappear', ['a', 'b'])
        self.assertEqual(core.step_images(s), {'a', 'b'})
        p = project_with(s)
        self.assertEqual([role for _, _, role in em.usage(p, 'b')], ['반복을 끝낼 때 볼 이미지'])
        self.assertEqual(em.usage(p, 'c'), [])

    def test_words(self):
        s = loop()
        self.assertEqual(loop_end.words(s, str), '')
        loop_end.write(s, 'appear', ['a'])
        self.assertIn('보이면', loop_end.words(s, str))
        loop_end.write(s, 'disappear', ['a', 'b', 'c'], 'any')
        self.assertIn('외 2개가 하나라도 사라지면', loop_end.words(s, str))


if __name__ == '__main__':
    unittest.main()
