"""Windows' reader has no answer now and then (a PC under full load, 12-26 23:00). That is no picture without a word: it is
asked again the next time, and until then the comparison of the pixels tells another word."""
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import core
import text_ocr
from recognition import Model
from recognition_label import template_label
from recognition_text import stable_text, template_text
from test_crowded import look
from test_one_changed import button, on
from word_there import says_another


class Busy(unittest.TestCase):
    def setUp(self):
        if not text_ocr.available():
            self.skipTest('no OCR')

    def test_no_answer_is_not_kept(self):
        model = Model(Image.fromarray(button('Mail')))
        with mock.patch.object(text_ocr, 'read_text', return_value=None):
            self.assertEqual(('', '', ''), (template_text(model), stable_text(model), template_label(model, 110, 44)))
            says_another(on(button('Mall')), model, (200, 150, 100, 40))
        self.assertEqual('mail', template_text(model))
        self.assertEqual('mail', stable_text(model))
        self.assertTrue(template_label(model, 110, 44))
        self.assertTrue(all(v for v in model.__dict__.get('_word_reads', {'': 'x'}).values()))

    def test_another_word_is_refused_without_an_answer(self):
        for name in ('segoeui.ttf', 'malgun.ttf'):
            with self.subTest(name=name), mock.patch.object(text_ocr, 'read_text', return_value=None), mock.patch.object(
                    text_ocr, 'read_lines', return_value=None):
                picture = Image.fromarray(button('Mail', name))
                self.assertFalse(look(on(button('Mall', name)), picture)['found'])
                self.assertTrue(look(on(button('Mail', name)), picture)['found'])

    def test_stored_only_when_it_was_read(self):
        data = core.encode_image(Image.fromarray(button('Mail'))) if hasattr(core, 'encode_image') else None
        if data is None:
            self.skipTest('no encoder')
        with mock.patch.object(text_ocr, 'read_text', return_value=None):
            self.assertNotIn('text', core.describe_asset(dict(data=data)))
        self.assertEqual('mail', core.describe_asset(dict(data=data))['text'])


if __name__ == '__main__':
    unittest.main()
