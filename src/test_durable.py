"""Saving: the old file or the new one, never a broken one (12-22, T72)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core
import durable


class DurableWrite(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / 'a.imacro.json'

    def test_data_reaches_the_disk_before_the_name_is_swapped(self):
        order = []
        real_fsync, real_replace = os.fsync, os.replace
        with mock.patch('durable.os.fsync', side_effect=lambda fd: (order.append('fsync'), real_fsync(fd))), \
                mock.patch('durable.os.replace', side_effect=lambda a, b: (order.append('replace'), real_replace(a, b))):
            durable.write_text(self.file, 'new')
        self.assertEqual(order, ['fsync', 'replace'])
        self.assertEqual(self.file.read_text(encoding='utf-8'), 'new')

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp_file(self):
        self.file.write_text('old', encoding='utf-8')
        with mock.patch('durable.os.fsync', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):
                durable.write_text(self.file, 'new')
        self.assertEqual(self.file.read_text(encoding='utf-8'), 'old')
        self.assertEqual(sorted(os.listdir(self.dir)), ['a.imacro.json'])

    def test_a_project_save_that_fails_keeps_the_project_readable(self):
        p = core.project()
        core.save(p, self.file)
        before = self.file.read_bytes()
        p['steps'] = [core.step('delay')]
        with mock.patch('durable.os.replace', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):
                core.save(p, self.file)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(core.load(self.file)['steps'], [])
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith('.tmp')])

    def test_a_save_that_cannot_write_turns_no_backup(self):
        p = core.project()
        for n in range(4):                      # file + bak1..bak3, each different
            p['steps'] = [core.step('delay') for _ in range(n)]
            core.save(p, self.file)
        names = ['a.imacro.json'] + [f'a.imacro.json.bak{i}' for i in (1, 2, 3)]
        before = {n: (self.dir / n).read_bytes() for n in names}
        p['steps'] = [core.step('delay') for _ in range(9)]
        with mock.patch('durable.os.fsync', side_effect=OSError(28, 'No space left on device')):
            with self.assertRaises(OSError):
                core.save(p, self.file)
        self.assertEqual({n: (self.dir / n).read_bytes() for n in names}, before)

    def test_a_good_save_still_turns_the_backups(self):
        p = core.project()
        core.save(p, self.file)
        first = self.file.read_bytes()
        p['steps'] = [core.step('delay')]
        core.save(p, self.file)
        self.assertEqual((self.dir / 'a.imacro.json.bak1').read_bytes(), first)
        self.assertEqual(core.load(self.file)['steps'][0]['kind'], 'delay')

    def test_a_file_that_was_read_only_is_saved_again_once_it_may_be(self):
        a, b, c = (dict(core.project(), first_tab_name=name) for name in ('one', 'two', 'three'))
        core.save(a, self.file)
        self.file.chmod(0o400)
        for _ in range(2):
            with self.assertRaises(OSError):
                core.save(b, self.file)
        self.assertEqual(core.load(self.file)['first_tab_name'], 'one')
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [self.file.name])
        self.file.chmod(0o600)
        core.save(b, self.file)
        core.backups(self.file)[0].chmod(0o400)      # one left so by the program before
        left = self.file.with_name(self.file.name + '.bak.tmp')
        left.write_text('{}')
        left.chmod(0o400)
        core.save(c, self.file)
        core.save(a, self.file)
        self.assertEqual([core.load(p)['first_tab_name'] for p in [self.file, *core.backups(self.file)]], ['one', 'three', 'two', 'one'])
        self.assertFalse(left.exists())

    def test_settings_are_saved_the_same_way(self):
        import settings
        with mock.patch('settings.path', return_value=self.dir / 'settings.json'), \
                mock.patch('durable.os.fsync') as fsync:
            settings.save(settings._clean(None))
        self.assertTrue(fsync.called)
        json.loads((self.dir / 'settings.json').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
