"""What the testers found when they looked a second time (12-27)."""
import time
import unittest
from unittest.mock import patch

from PIL import Image

import core
import editor_model as em
import test_first_user
from test_key_node import key
from test_to_node import picture


class SecondLook(test_first_user.FirstUser):
    """The same program and helpers; only what is new is tried here."""

    def chosen(self):
        return ''.join(s['id'] for s in self.app.tab_steps if s['id'] in self.app.selected)

    def begin(self, kind, *steps):
        """Once what the test before began behind the window is done: a change is refused until then."""
        until = time.monotonic() + 10
        while not self.app.editable() and time.monotonic() < until:
            self.app.update()
            time.sleep(.01)
        super().begin(kind, *steps)
        self.assertEqual(len(self.app.tab_steps), len(steps), self.app.status.cget('text'))

    def seen(self):
        a = self.app
        return (a.status.cget('text'), a.selected, [s['id'] for s in a.tab_steps], a.view, a.page, a.active_tab, [q.kind for q in getattr(a.view, 'rows', ())],
                [[s['id'] for s in q['steps']] for q in (a.project, *a.project.get('tabs', []))])

    def keys(self, *names):
        self.begin('keys', *(dict(key(q), id=q) for q in names))

    # -- a range with Shift ----------------------------------------------------------------------
    def test_a_range_begins_at_what_is_chosen_now(self):
        a = self.app
        self.keys(*'abcd')
        a.select(['a'])
        a.insert(dict(key('x'), id='x'))
        self.assertEqual(self.chosen(), 'x', self.seen())
        a.select_to('c', [s['id'] for s in a.tab_steps])
        self.assertEqual(self.chosen(), 'xbc', self.seen())
        self.keys(*'abcd')
        a.select(['a'])
        a.remove_steps({'a'}, ask=False)
        a.select(['b'])
        a.select_to('d', [s['id'] for s in a.tab_steps])
        self.assertEqual(self.chosen(), 'bcd')

    def test_a_range_goes_on_from_where_it_began(self):
        a = self.app
        self.keys(*'abcd')
        a.select(['b'])
        ids = [s['id'] for s in a.tab_steps]
        a.select_to('d', ids)
        a.select_to('a', ids)
        self.assertEqual(self.chosen(), 'ab')

    # -- a wrong value ---------------------------------------------------------------------------
    def test_every_tile_keeps_a_wrong_value(self):
        a = self.app
        for tile in ('delay', 'key', 'text', 'loop'):
            with self.subTest(tile=tile):
                self.begin('keys', dict(core.step('delay'), id='d'))
                a.select(['d'])
                entry = self.typed('기다릴 시간', 'abc')
                with patch.object(a, 'new_keys', side_effect=AssertionError('opened')), \
                        patch('dialogs.ask', side_effect=AssertionError('opened')):
                    a.sidebar.adders[tile].invoke()
                self.assertIsNone(a.insert(core.step('delay')))
                self.assertEqual((len(a.tab_steps), entry.get()), (1, 'abc'))
                self.assertIn('먼저 고쳐', a.status.cget('text'))
                a.undo()

    def test_a_text_is_not_emptied_in_the_panel(self):
        a = self.app
        self.begin('keys', dict(core.step('text'), id='t', text='안녕'))
        a.select(['t'])
        a.inspector.refresh(now=True)
        box = a.inspector.named['글자']
        box.delete('1.0', 'end')
        self.assertTrue(a.inspector.commit())
        self.assertEqual((self.step('t')['text'], box.get('1.0', 'end-1c')), ('안녕', '안녕'))
        self.assertIn('비어 있어서', a.status.cget('text'))

    # -- the row of a key in a small window ----------------------------------------------------------
    def test_the_key_is_there_in_every_width(self):
        a = self.app
        s = dict(core.step('key'), id='k', key='a', key_input=dict(keys=['a'], mode='chord', hold=.5, repeat=3))
        for steps in ((s,), (dict(picture(), id='p'), s)):
            self.begin('keys', s)
            view = a.view
            view.pictured = len(steps) > 1
            self.assertTrue([q for q in view.rows if q.kind == 'step'], self.seen())
            r = next(q for q in view.rows if q.kind == 'step' and q.step['id'] == 'k')
            for width in range(330, 1200, 14):
                view.canvas.delete('all')
                caps, at = [], view.draw_keys
                with patch.object(view, 'draw_keys', side_effect=lambda *q: (caps.append(q), at(*q))):
                    view.draw_step(0, r, ('row',), width)
                said = [view.canvas.itemcget(i, 'text') for i in view.canvas.find_all() if view.canvas.type(i) == 'text']
                with self.subTest(width=width, pictures=len(steps) > 1):
                    self.assertNotIn('…', said)                     # the key as a picture did not find room
                    self.assertTrue(caps or any('A' in q for q in said), said)
        a.view.refresh()

    # -- 다시 보일 때마다 ---------------------------------------------------------------------------------
    def test_each_time_it_comes_back_needs_a_picture_first(self):
        self.keys('a')
        p = self.app.project
        p.update(workflow_repeats=0, repeat_on_reappear=True)
        self.assertIn('다시 보일 때마다', em.preflight(p, [0])[0][0][2])
        p['steps'].insert(0, picture())
        self.assertFalse([q for q in em.preflight(p, [0])[0] if '다시 보일' in q[2]])
        p['steps'][0]['enabled'] = False
        self.assertTrue([q for q in em.preflight(p, [0])[0] if '다시 보일' in q[2]])
        p.update(workflow_repeats=2)                # counted: the switch is not seen, nothing is said
        self.assertFalse([q for q in em.preflight(p, [0])[0] if '다시 보일' in q[2]])

    def test_the_switch_is_there_with_a_picture_only(self):
        from repeat_panel import open_repeat
        a = self.app
        self.keys('a')
        panel = open_repeat(a)
        self.assertNotIn('again', panel.switches)
        panel.cancel()
        a.tab_steps.insert(0, picture())
        panel = open_repeat(a)
        self.assertIn('again', panel.switches)
        panel.cancel()
        a.tab_steps.pop(0)

    # -- a capture that is not applied yet --------------------------------------------------------------
    def capture(self):
        a = self.app
        self.begin('image')
        a.edit_capture(Image.effect_noise((60, 40), 90).convert('RGB'))
        a.update()
        return a.page

    def test_a_capture_stays_when_closing_is_called_off(self):
        a = self.app
        page = self.capture()
        a.tab_steps.append(dict(key('a'), id='a'))
        a.dirty = True
        with patch('app.messagebox.askyesnocancel', return_value=None):
            self.assertFalse(a.abandon())
        self.assertIs(a.page, page)
        with patch('app.messagebox.askyesnocancel', return_value=True), patch('app.filedialog.asksaveasfilename', return_value=''):
            self.assertFalse(a.abandon())           # the window for the file is closed again
        self.assertIs(a.page, page)
        with patch('app.messagebox.askyesnocancel', return_value=False):
            self.assertTrue(a.abandon())
        self.assertIsNone(a.page)

    def test_the_background_goes_again_after_undo_and_redo(self):
        a = self.app
        page = self.capture()
        with patch.object(page, 'behind') as behind:
            page.choose('cut')
            page.undo()
            self.assertEqual(page.choice, 'whole')
            page.redo()
            self.assertEqual((page.choice, behind.call_count), ('cut', 2))
        page.cancel()
        a.update()

    # -- the condition page -------------------------------------------------------------------------------
    def test_how_many_stands_over_the_list_when_it_is_narrow(self):
        a = self.app
        self.begin('image')
        a.combo_dialog()
        page = a.page
        page.draft['match'] = 'count'
        for short in (False, True, False, True):
            with patch.object(page, 'room_short', return_value=short):
                page.draw()
            self.assertEqual(page.least.pack_info()['side'], 'top' if short else 'left')
        page.dropped = True
        a.close_page()

    # -- the library ---------------------------------------------------------------------------------------
    def test_a_name_being_typed_is_kept_whatever_is_pressed(self):
        a = self.app
        self.begin('image')
        uid = a.pictures.add(dict(name='처음', data=core.encode_image(Image.effect_noise((40, 24), 90).convert('RGB'))))
        from library_page import LibraryPage
        a.open_page(LibraryPage(a.page_box, a))
        page = a.page
        for n, press in enumerate((page.new_folder, lambda: page.shelf.choose(page.shelf.shown()), page.shelf.refresh)):
            page.shelf.refresh()
            page.shelf.choose({uid})
            page.shelf.rename()
            page.shelf.entry.delete(0, 'end')
            page.shelf.entry.insert(0, f'이름 {n}')
            press()
            self.assertEqual(a.pictures.read()[uid]['name'], f'이름 {n}')
        a.leave_page()


# What FirstUser itself tries runs in its own file.
for name in [q for q in dir(test_first_user.FirstUser) if q.startswith('test_')]:
    if name not in SecondLook.__dict__:
        setattr(SecondLook, name, None)
del name


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(SecondLook)


if __name__ == '__main__':
    unittest.main()
