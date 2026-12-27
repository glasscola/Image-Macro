"""12-24: nodes never reach into each other. Each has numbers of its own, and
in a work of nodes a new picture is looked for in the window it was taken from."""
import types
import unittest

import core
import search_scope
from test_complex import capture, image_card
from test_release import project


class OwnNumbers(unittest.TestCase):
    def test_a_number_of_one_node_is_not_seen_by_another(self):
        from watch_board import BoardRunner, CardRun
        board = BoardRunner(project([image_card('a'), image_card('b')]), lambda *_: None, capture=capture, output=lambda *_: None)
        one, two = CardRun.of(board), CardRun.of(board)
        one.values['횟수'] = 3
        self.assertEqual(two.values, {})
        self.assertEqual(board.values, {})
        self.assertIsNot(one.values_lock, two.values_lock)


class OwnWindow(unittest.TestCase):
    WINDOW = dict(title='A', cls='B', exe='c.exe')

    def scope(self, **options):
        from app import App
        s = dict(core.step('image'), window=dict(self.WINDOW))
        App.default_scope(types.SimpleNamespace(tab_options=options), s)
        return search_scope.mode(s)

    def test_a_node_looks_in_its_own_window(self):
        self.assertEqual(self.scope(board=True), 'window')

    def test_a_chosen_scope_and_other_works_stay(self):
        self.assertEqual(self.scope(board=True, search_scope=dict(kind='all')), 'all')
        self.assertEqual(self.scope(), 'all')


if __name__ == '__main__':
    unittest.main()
