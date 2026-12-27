"""The user's picture library (12-24): image_library.Store, without a window."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from PIL import Image, ImageDraw

import core
from image_library import Store, clean_name, picture_id


def picture(name, color=(30, 90, 200), mask=False):
    im = Image.new('RGB', (40, 24), color)
    ImageDraw.Draw(im).rectangle((10, 6, 28, 16), fill='white')
    out = dict(name=name, data=core.encode_image(im))
    if mask:
        cut = Image.new('L', im.size, 0)
        ImageDraw.Draw(cut).rectangle((10, 6, 28, 16), fill=255)
        out.update(mask=core.encode_mask(cut), mask_source='manual')
    return out


class LibraryTest(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.folder = Path(box.name) / 'library'
        self.store = Store(self.folder)

    def again(self):
        return Store(self.folder)

    def test_the_same_picture_is_kept_once_and_survives_a_restart(self):
        a = self.store.add(picture('확인'))
        self.assertEqual(self.store.add(picture('다른 이름')), a)
        b = self.store.add(picture('확인', mask=True))
        self.assertNotEqual(a, b)                       # another cut-out is another picture
        now = self.again()
        self.assertEqual(set(now.read()), {a, b})
        self.assertEqual(now.read()[a]['name'], '확인')
        self.assertEqual(picture_id(now.get(b)), b)

    def test_the_same_picture_added_again_brings_its_settings(self):
        # 12-26: it said so, and kept the old ones.
        a = self.store.add(dict(picture('확인'), dpi=96, expected_text='확인'))
        self.assertEqual(self.store.add(dict(picture('다른 이름'), dpi=192)), a)
        now = self.again().get(a)
        self.assertEqual((now['dpi'], now['expected_text'], now['name']), (192, '확인', '확인'))
        (self.folder / f'{a}.json').write_text('{', encoding='utf-8')           # damaged: the picture is there again
        self.store.add(picture('확인'))
        self.assertIsNotNone(self.again().get(a))

    def test_the_library_keeps_its_own_copy(self):
        asset = picture('확인')
        uid = self.store.add(asset)
        self.store.rename(uid, '바꾼 이름')
        self.assertEqual(asset['name'], '확인')
        taken = self.store.get(uid)
        self.assertEqual(taken['name'], '바꾼 이름')
        self.store.remove([uid])
        self.assertEqual(taken['data'], asset['data'])

    def test_a_lost_or_broken_index_is_made_again(self):
        uid = self.store.add(picture('확인'))
        for text in (None, '{', '[]', '{"items": 3}'):
            index = self.folder / 'index.json'
            index.unlink() if text is None else index.write_text(text, encoding='utf-8')
            self.assertEqual(self.again().read()[uid]['name'], '확인')

    def test_a_broken_picture_is_refused_and_the_others_stay(self):
        a, b = self.store.add(picture('하나')), self.store.add(picture('둘', (200, 20, 20)))
        (self.folder / f'{a}.json').write_text('{"asset": {"data": "x"}}', encoding='utf-8')
        now = self.again()
        self.assertIsNone(now.get(a))
        self.assertIsNotNone(now.get(b))

    def test_folders(self):
        uid = self.store.add(picture('확인'))
        one, two = self.store.new_folder('메일'), self.store.new_folder('메일')
        self.assertEqual([one, two], ['메일', '메일 2'])
        self.store.move([uid], one)
        self.assertEqual([q['id'] for q in self.store.listed('메일')], [uid])
        self.assertEqual(self.store.listed(''), [])
        self.assertEqual([q['id'] for q in self.store.listed('', '확')], [uid])     # a search looks everywhere
        self.assertFalse(self.store.rename_folder(one, two))
        self.assertTrue(self.store.rename_folder(one, '업무'))
        self.assertEqual(self.again().read()[uid]['folder'], '업무')
        self.store.drop_folder('업무')
        self.assertEqual([q['id'] for q in self.store.listed('')], [uid])           # its pictures stay

    def test_a_list_that_is_held_for_a_moment_is_never_written_over(self):
        # 12-27: read as empty once, and the next change wrote that: folders and names were gone for good.
        uid = self.store.add(picture('확인'))
        folder = self.store.new_folder('일')
        self.store.move([uid], folder)
        self.store.rename(uid, '내 이름')
        real = Path.read_text

        def held(path, *a, **k):
            if path.name == 'index.json':
                raise PermissionError(13, 'held')
            return real(path, *a, **k)
        now = self.again()
        with patch.object(Path, 'read_text', held):
            self.assertEqual(set(now.read()), {uid})             # the pictures are there all the same
            for change in (lambda: now.new_folder('x'), lambda: now.rename(uid, 'y'), lambda: now.remove([uid])):
                self.assertRaises(OSError, change)
        now.unsure -= 5
        self.assertEqual((now.read()[uid]['name'], now.read()[uid]['folder'], now.folders), ('내 이름', '일', ['일']))
        now.rename(uid, 'z')
        self.assertEqual(self.again().read()[uid]['name'], 'z')
        (self.folder / 'index.json').write_text('{ha', encoding='utf-8')
        self.assertEqual(self.again().read()[uid]['folder'], '일')         # the one before it

    def test_what_the_disk_refuses_did_not_happen(self):
        one, two = self.store.add(picture('하나')), self.store.add(picture('둘', (200, 90, 30)))
        self.store.new_folder('메일')
        self.store.move([one], '메일')
        shown = lambda s: (sorted((q['id'], q['name'], q['folder']) for q in s.read().values()), s.folders, len(s.gone))
        was = shown(self.store)
        for do in (lambda: self.store.rename(one, '새 이름'), lambda: self.store.move([one, two]), lambda: self.store.new_folder(),
                   lambda: self.store.rename_folder('메일', '업무'), lambda: self.store.drop_folder('메일'),
                   lambda: self.store.remove([one, two], ['메일'])):
            with patch('image_library.durable.write_text', side_effect=PermissionError(13, 'no')), self.assertRaises(OSError):
                do()
            self.assertEqual(shown(self.store), was)
            self.assertIsNotNone(self.store.get(one))
        self.assertEqual(shown(self.again()), was)
        self.assertEqual(self.store.remove([one], ['메일']), 1)
        with patch('image_library.durable.write_text', side_effect=PermissionError(13, 'no')), self.assertRaises(OSError):
            self.store.bring_back()
        self.assertEqual(len(self.store.gone), 1)
        self.assertEqual(self.store.bring_back(), 1)
        self.assertEqual(shown(self.store), was)

    def test_folders_come_back_with_their_pictures(self):
        a, b = self.store.add(picture('a')), self.store.add(picture('b', (9, 9, 9)))
        folder = self.store.new_folder('일')
        self.store.move([a, b], folder)
        self.store.remove([a], [folder])
        self.assertEqual((self.store.folders, self.store.read()[b]['folder']), ([], ''))
        self.store.bring_back()
        self.assertEqual((self.store.folders, self.store.read()[a]['folder'], self.store.read()[b]['folder']), (['일'], '일', '일'))

    def test_removed_pictures_come_back_until_the_trash_is_emptied(self):
        a, b = self.store.add(picture('하나')), self.store.add(picture('둘', (200, 20, 20)))
        self.assertEqual(self.store.remove([a, b]), 2)
        self.assertEqual(self.store.read(), {})
        self.assertEqual(self.store.bring_back(), 2)
        self.assertEqual(set(self.again().read()), {a, b})
        self.store.remove([a])
        self.store.empty_trash()
        self.assertEqual(self.store.bring_back(), 0)
        self.assertEqual(list((self.folder / 'trash').glob('*.json')), [])
        self.assertEqual(set(self.again().read()), {b})

    def test_a_file_of_someone_else_in_the_folder_is_left_alone(self):
        self.store.add(picture('확인'))
        other = self.folder / 'notes.json'
        other.write_text(json.dumps(dict(a=1)), encoding='utf-8')
        self.assertEqual(len(self.again().read()), 1)
        self.assertTrue(other.is_file())

    def test_export_never_writes_over_a_file(self):
        uid = self.store.add(picture('확인: 1/2', mask=True))
        with tempfile.TemporaryDirectory() as folder:
            first, second = self.store.export(uid, folder), self.store.export(uid, folder)
            self.assertNotEqual(first, second)
            self.assertEqual(first.name, '확인_ 1_2.png')
            with Image.open(first) as im:
                self.assertEqual(im.mode, 'RGBA')       # without its removed background
                self.assertEqual(im.getpixel((0, 0))[3], 0)

    def test_names(self):
        self.assertEqual(clean_name('  a\n b '), 'a b')
        self.assertEqual(clean_name(''), '이미지')
        self.assertEqual(len(clean_name('가' * 200)), 60)


if __name__ == '__main__':
    unittest.main()
