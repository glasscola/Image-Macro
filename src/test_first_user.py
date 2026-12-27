"""What someone does who uses it for the first time, found by testers (12-27): a value typed and another button
pressed, a button pressed twice, a node dropped somewhere, a window left half way."""
import gc
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import core
import dialogs
import editor_model as em
from test_key_node import key
from test_to_node import picture


class FirstUser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = os.environ.get('IMAGEMACRO_SETTINGS_DIR')
        os.environ['IMAGEMACRO_SETTINGS_DIR'] = tempfile.mkdtemp(prefix='im-test-')
        from app import App
        cls.app = App()
        cls.app.geometry('1200x760')
        cls.app.sides['panel'] = True           # at 200 % it folds, and its fields are what is tried here
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.making, cls.app.dirty = None, False
        cls.app.destroy()
        cls.app = None
        gc.collect()
        os.environ.pop('IMAGEMACRO_SETTINGS_DIR')
        if cls.before:
            os.environ['IMAGEMACRO_SETTINGS_DIR'] = cls.before

    def begin(self, kind, *steps):
        a = self.app
        a.making, a.dirty = None, False
        a.sides['panel'] = True                 # another test folded it
        a.new()
        a.start_empty(kind)
        for s in steps:
            a.insert(s)
        a.update()

    def typed(self, words, text):
        """Into the field of the panel with these words before it, and not left."""
        panel = self.app.inspector
        panel.refresh(now=True)
        field = panel.named[words]
        entry = getattr(field, 'entry', field)
        entry.delete(0, 'end')
        entry.insert(0, text)
        return entry

    def within(self, w):
        for q in w.winfo_children():
            yield q
            yield from self.within(q)

    def key_box(self):
        from inspector import KeyBox
        return next(q.__self__ for _, q in self.app.inspector.fields if isinstance(getattr(q, '__self__', None), KeyBox))

    def step(self, uid):
        return self.app.step_of(uid)[1]

    # -- a value that was typed -----------------------------------------------------------------
    def test_what_was_typed_is_taken_over_when_a_tile_is_pressed(self):
        a = self.app
        for tile in ('delay', 'loop'):
            self.begin('keys', dict(core.step('delay'), id='d'))
            a.select(['d'])
            self.typed('기다릴 시간', '7')
            a.sidebar.adders[tile].invoke()
            a.update()
            self.assertEqual((self.step('d')['seconds'], len(a.tab_steps)), (7, 2))

    def test_a_wrong_value_is_told_and_nothing_is_lost(self):
        a = self.app
        self.begin('keys', dict(core.step('delay'), id='d'))
        a.select(['d'])
        entry = self.typed('기다릴 시간', 'abc')
        a.sidebar.adders['delay'].invoke()
        a.update()
        self.assertEqual((len(a.tab_steps), entry.winfo_exists(), entry.get()), (1, 1, 'abc'))
        self.assertIn('먼저 고쳐', a.status.cget('text'))
        a.undo()                                                                     # takes back the typing, not a step
        a.update()
        self.assertEqual((len(a.tab_steps), a.inspector.named['기다릴 시간'].get()), (1, '1'))

    def test_keys_typed_into_the_panel_are_not_dropped(self):
        a = self.app
        self.begin('keys', dict(key('a'), id='a'), dict(key('b'), id='b'))
        a.select(['a'])
        a.inspector.refresh(now=True)
        box = self.key_box()
        box.press(SimpleNamespace(keysym='q', keycode=81))
        a.select(['b'])
        a.update()
        self.assertEqual((self.step('a')['key'], self.step('b')['key']), ('q', 'b'))
        a.select(['a'])
        a.inspector.refresh(now=True)
        self.key_box().restart()                                  # taken away and nothing pressed: as it was
        a.select(['b'])
        self.assertEqual(self.step('a')['key'], 'q')

    # -- windows -----------------------------------------------------------------------------------
    def test_an_empty_text_makes_no_step(self):
        a = self.app
        self.begin('keys')
        for said, count in (('', 0), (None, 0), (' ', 1)):
            with patch.object(dialogs, 'ask', lambda *_, **k: said):
                a.text_dialog()
            self.assertEqual(len(a.tab_steps), count)
        with patch.object(dialogs, 'ask', lambda *_, **k: ''):
            a.text_dialog(replace=a.tab_steps[0])
        self.assertEqual(a.tab_steps[0]['text'], ' ')
        self.assertIn('적지 않아', a.status.cget('text'))

    def test_keys_after_a_time_was_typed(self):
        a = self.app
        self.begin('keys')
        win, collector = a.key_dialog()
        try:
            next(w for w in self.within(win) if w.winfo_class() == 'Button' and '반복 정하기' in w.cget('text')).invoke()
            fields = [w for w in self.within(win) if w.winfo_class() == 'Entry']
            win.update()
            win.focus_force()
            win.event_generate('<KeyPress>', keysym='q')
            win.event_generate('<KeyRelease>', keysym='q')
            entry = fields[0]
            entry.focus_force()
            win.update()
            before = entry.get()
            entry.event_generate('<KeyPress>', keysym='e')
            win.update()
            self.assertEqual((collector[0].keys, entry.get()), (['q', 'e'], before))
            entry.focus_force()
            win.update()
            entry.event_generate('<KeyPress>', keysym='5')
            self.assertEqual((len(collector[0].keys), len(entry.get())), (2, len(before) + 1))
        finally:
            win.destroy()

    def test_both_ways_of_keys_and_back_keep_a_key_that_is_there_twice(self):
        a = self.app
        self.begin('keys')
        win, collector = a.key_dialog()
        try:
            import ui_theme as t
            seg = next(w for w in self.within(win) if isinstance(w, t.Segment))
            seg.buttons['sequence'].invoke()
            for k in 'aab':
                collector[0].press(k)
                collector[0].release(k)
            seg.buttons['chord'].invoke()
            self.assertEqual(collector[0].keys, ['a', 'b'])
            seg.buttons['sequence'].invoke()
            self.assertEqual(collector[0].keys, ['a', 'a', 'b'])
        finally:
            win.destroy()

    # -- names -----------------------------------------------------------------------------------------
    def test_the_name_of_a_click_follows_its_button_and_count(self):
        from quick_input_ui import mouse_values
        a = self.app
        s = core.step('point')
        s.update(mouse_values('left', dict(x='5', y='5', count='1', interval='.1')), id='p')
        self.begin('keys', s)
        a.select(['p'])
        self.assertEqual(a.caption(self.step('p'))[0], '왼쪽 클릭')
        self.typed('클릭 횟수', '3')
        a.select([])
        self.assertEqual(a.caption(self.step('p'))[0], '왼쪽 클릭 3회')

    def test_the_wait_before_a_recorded_click_is_said_once(self):
        a = self.app
        s = dict(core.step('record'), id='r', before=2., events=[dict(type='mouse', x=1, y=1, button='left', down=d, delay=0.) for d in (True, False)])
        self.begin('keys', s)
        note = a.list_view.notes(self.step('r'), '', a.caption(self.step('r'))[1])
        self.assertEqual(note.count('2초'), 1)

    # -- the run ----------------------------------------------------------------------------------------
    def test_a_double_click_on_the_run_button_starts_once(self):
        a, did = self.app, []
        self.begin('keys', dict(key('a'), id='a'))
        a.run_pressed = None
        a.pressed_once(run := (lambda: did.append('run')))
        a.pressed_once(stop := (lambda: did.append('stop')))                         # the second press lies on 정지
        self.assertEqual(did, ['run'])
        a.run_pressed = run, a.run_pressed[1] - 1
        a.pressed_once(stop)
        a.pressed_once(run)
        self.assertEqual(did, ['run', 'stop'])

    def test_a_macro_that_repeats_goes_on_with_its_first_step(self):
        a = self.app
        self.begin('keys', dict(key('a'), id='a'), dict(key('b'), id='b'))
        self.assertIn('끝', a.next_caption('b'))
        a.project['workflow_repeats'] = 0
        self.assertIn('다음 반복이면', a.next_caption('b'))

    # -- where nodes stand -----------------------------------------------------------------------------
    def nodes(self):
        self.begin('nodes')
        for uid, color in (('a', 'navy'), ('b', 'red')):
            self.app.insert(dict(picture(self.app.asset(Image.new('RGB', (40, 20), color), uid)), id=uid), (self.app.tab_steps, len(self.app.tab_steps)))
        self.assertEqual(len(self.app.tab_steps), 2)
        self.app.use_view('flow')
        self.app.view.refresh()
        self.app.update()
        return self.app

    def test_a_node_that_was_moved_is_kept_and_taken_back(self):
        a = self.nodes()
        a.dirty = False
        n = len(a.undo_items)
        view = a.tab_view()
        a.arrange(lambda: view['pos'].update(b=(900, 700)))
        self.assertEqual((a.dirty, len(a.undo_items)), (True, n + 1))
        self.assertEqual(a.kept_view()[a.tab_key()]['pos'], {'b': [900, 700]})
        a.undo()
        self.assertEqual((len(a.tab_steps), a.tab_view()['pos']), (2, {}))            # the place, not a step
        a.redo()
        self.assertEqual(a.tab_view()['pos'], {'b': (900, 700)})
        a.view.align()
        self.assertEqual(a.tab_view()['pos'], {})
        a.undo()
        self.assertEqual(a.tab_view()['pos'], {'b': (900, 700)})
        self.assertNotIn('places', a.project)
        core.validate(a.project)

    def test_a_line_dropped_on_the_number_of_a_node(self):
        a = self.nodes()
        v = a.view
        v.refresh()
        number = next(n for n in v.nodes.values() if n.kind == 'number' and n.step['id'] == 'b')
        x, y = number.x + number.w / 2, number.y + number.h / 2
        with patch.object(v, 'at', lambda e: (x, y)):
            v.press, v.drag = dict(what='line', port=('a', 'row')), 'line'
            v.up(SimpleNamespace(x=0, y=0, x_root=0, y_root=0, state=0))
        self.assertEqual(self.step('a').get('then'), 'b')

    def test_a_step_is_only_moved_to_a_work_that_can_hold_it(self):
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.project['tabs'][0].setdefault('name', 'n')
        boards = [i for i in range(1, len(a.project['tabs']) + 1) if em.options(a.project, i).get('board')]
        self.assertEqual(len(boards), 1)
        self.assertEqual([r[0] for r in a.tab_entries(self.step('a'))], ['새 작업'])

    # -- found by testers 1 and 4 -----------------------------------------------------------------------
    def test_nothing_changed_is_no_change(self):
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.dirty = False
        n = len(a.undo_items)
        a.change(self.step('a'), enabled=True)
        a.select([])
        a.duplicate_steps()
        self.assertEqual((a.dirty, len(a.undo_items), len(a.tab_steps)), (False, n, 1))
        self.assertIn('복제할 단계', a.status.cget('text'))

    def test_undo_goes_where_the_change_was(self):
        a = self.app
        self.begin('keys', dict(core.step('text'), id='t', text='x'))
        a.open_work('image')                                                         # an empty one, only looked at
        a.open_work('keys')
        a.undo()
        self.assertEqual(a.tab_steps, [])                                             # not only the empty work went
        a.redo()
        self.assertEqual([s['id'] for s in a.tab_steps], ['t'])
        a.redo()
        self.begin('keys', dict(key('a'), id='a'))
        first = a.tab_key()
        a.add_tab('keys')
        made = a.tab_key()
        a.undo()
        self.assertEqual(a.tab_key(), first)
        a.redo()
        self.assertEqual(a.tab_key(), made)
        a.insert(dict(key('b'), id='b'))
        a.select_tab(0)
        a.undo()                                                                     # done over there: shown there
        self.assertEqual((a.tab_key(), a.tab_steps), (made, []))
        self.assertFalse({'places', 'shown'} & set(a.project))

    def test_an_empty_work_that_becomes_another_kind_says_nothing_of_a_picture(self):
        a = self.app
        self.begin('keys')
        a.open_work('image')
        a.update()
        self.assertNotIn('옮겼어요', a.status.cget('text'))

    def test_all_works_run_each_step_once(self):
        import work_node
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        self.assertEqual(len(a.runnable_tabs()), 2)
        project, indices = work_node.once(a.project, a.runnable_tabs())
        self.assertEqual(indices, [0])
        self.assertTrue(all(s['enabled'] for s in a.project['tabs'][0]['steps']))      # the work itself is not changed
        a.insert(dict(picture(a.asset(Image.new('RGB', (40, 20), 'red'), 'b')), id='own'), (a.project['tabs'][0]['steps'], 1))
        project, indices = work_node.once(a.project, a.runnable_tabs())
        self.assertEqual((indices, [s['enabled'] for s in project['tabs'][0]['steps']]), ([0, 1], [False, True]))

    def test_saving_again_keeps_the_earlier_versions(self):
        from pathlib import Path
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.path = path = Path(tempfile.mkdtemp(prefix='im-test-')) / 'w.imacro.json'
        self.assertTrue(a.save())
        a.change(self.step('a'), key='b')
        for _ in range(4):
            a.tab_view()['scroll'] = a.tab_view().get('scroll', 0) + 5                # only what is shown is different
            self.assertTrue(a.save())
        old = core.backups(path)
        self.assertEqual([core.load(q)['steps'][0]['key'] for q in old], ['a'])

    def test_the_folder_of_the_file_is_gone(self):
        import shutil
        from pathlib import Path
        import app as program
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        folder = Path(tempfile.mkdtemp(prefix='im-test-'))
        a.path = folder / 'w.imacro.json'
        self.assertTrue(a.save())
        shutil.rmtree(folder)
        other = Path(tempfile.mkdtemp(prefix='im-test-'))
        with patch.object(program.messagebox, 'askyesno', lambda *_, **k: True), \
                patch.object(program.filedialog, 'asksaveasfilename', lambda **k: str(other / '메모.txt')):
            self.assertTrue(a.save())
        self.assertEqual(a.path.name, '메모.txt.imacro.json')
        self.assertTrue(a.path.is_file())

    def test_a_file_this_program_cannot_read_is_told(self):
        from pathlib import Path
        import app as program
        a, told = self.app, []
        self.begin('keys')
        for text in ('[]', '{"version": 1, "steps": [{"kind": "teleport"}], "images": {}}', 'x'):
            path = Path(tempfile.mkdtemp(prefix='im-test-')) / 'w.imacro.json'
            path.write_text(text, encoding='utf-8')
            with patch.object(program.messagebox, 'showerror', lambda title, words, **k: told.append(words)):
                a.read(path)
        self.assertEqual(len(told), 3)
        self.assertFalse([w for w in told if '다시 시도' in w], told)

    def test_a_full_disk_is_told_as_that(self):
        import errno
        from error_report import public_message
        self.assertIn('남은 공간', public_message(OSError(errno.ENOSPC, 'x')))

    def test_a_window_is_opened_with_its_x_in_sight(self):
        import app_extras
        import desktop
        with patch.object(desktop, 'monitors', lambda: [dict(rect=(0, 0, 2880, 1800))]):
            self.assertEqual(app_extras.within_screen('1200x800+100+50'), '1200x800+100+50')
            for text in ('2600x1500+600+200', '5000x3000+0+0', '1200x800+2700+100'):
                w, h, x, y = map(int, app_extras.within_screen(text).replace('x', '+').split('+'))
                self.assertTrue(x >= 0 and y >= 0 and x + w <= 2880 and y + h <= 1800, (text, w, h, x, y))

    def test_a_schedule_typed_and_not_added_is_meant(self):
        import schedules
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.dirty = False
        w = schedules.ScheduleWindow(a)
        w.done()                                                                     # nothing was set
        self.assertEqual((a.dirty, a.project.get('schedules')), (False, None))
        w = schedules.ScheduleWindow(a)
        w.at.var.set('7:30')
        w.done()
        self.assertEqual([q['time'] for q in a.project['schedules']], ['07:30'])
        w = schedules.ScheduleWindow(a)
        w.at.var.set('99')
        w.done()
        self.assertTrue(w.win.winfo_exists() and w.note.cget('text'))
        w.win.destroy()
        a.project['schedules'] = []

    def test_a_macro_and_its_node_are_one_place_of_a_picture(self):
        import editor_edit
        a = self.app
        self.begin('image')
        s = dict(picture(a.asset(Image.new('RGB', (40, 20), 'red'), 'b')), id='p')
        a.insert(s)
        a.update()
        with patch.object(editor_edit.messagebox, 'askyesnocancel', lambda *_, **k: self.fail('asked')):
            a.share_image(self.step('p'), lambda entry: entry.update(name='new'))
        self.assertEqual({q['name'] for q in a.project['images'].values()}, {'new'})

    def test_it_opens_where_it_was_left(self):
        from pathlib import Path
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.open_work('nodes')
        a.path = path = Path(tempfile.mkdtemp(prefix='im-test-')) / 'w.imacro.json'
        self.assertTrue(a.save())
        a.new()
        a.read(path)
        a.update()
        self.assertEqual(a.work_kind(), 'nodes')
        self.assertNotIn('shown', a.project)

    # -- pictures and places (tester 2, 12-27)
    def page(self, image=None, window=None, step=None):
        from capture_page import CapturePage
        a = self.app
        image = image or Image.effect_noise((60, 40), 80).convert('RGB')
        frame = Image.new('RGB', (400, 300), 'white')
        frame.paste(image, (100, 100))
        selection = dict(frame=frame, origin=(0, 0), displays=[], rect=(100, 100, *image.size), window=window, window_rect=(50, 50, 200, 200))
        with patch.object(CapturePage, 'begin'):
            page = CapturePage(a.page_box, a, image, step=step, at=None if step else (a.tab_steps, 0), roi=selection['rect'], selection=selection)
            a.open_page(page)
            a.update()
        return page

    def until(self, ready, seconds=20):
        import time
        end = time.monotonic() + seconds
        while time.monotonic() < end and not ready():
            self.app.update()
            time.sleep(.01)
        self.assertTrue(ready())

    def masked(self, page, box=(10, 10, 50, 30)):
        mask = Image.new('L', page.image.size, 0)
        mask.paste(255, box)
        return mask

    def test_another_file_keeps_the_place_it_is_looked_for(self):
        import search_scope
        a = self.app
        self.begin('image')
        window = dict(title='w', cls='c', exe='e.exe')
        a.insert(dict(picture(a.asset(Image.new('RGB', (40, 20), 'red'), 'b')), id='p', window=window, window_scope=True, uia=dict(name='old')))
        a.add_images([dict(image=Image.new('RGB', (30, 30), 'blue'), name='new')], replace=self.step('p'))
        s = self.step('p')
        self.assertEqual((search_scope.mode(s), s['window'], s['uia']), ('window', window, None))
        a.edit(lambda: search_scope.apply(self.step('p'), 'rect', roi=[60, 60, 90, 90], window_rect=(50, 50, 200, 200)))
        a.add_images([dict(image=Image.new('RGB', (30, 30), 'green'), name='new 2')], replace=self.step('p'))
        s = self.step('p')
        self.assertEqual((s['roi'], s['roi_rel'], s['window']), ([60, 60, 90, 90], [10, 10, 90, 90], window))

    def test_what_is_shown_is_what_is_saved(self):
        import masks
        self.begin('image')
        page = self.page()
        with patch.object(masks, 'cut', lambda *_: self.masked(page)), patch.object(masks, 'closer', lambda m, crop=True: ((0, 0, *m.size), m)):
            page.modes.pick('cut')
            self.until(lambda: page.mask is not None)
        cut = page.mask.tobytes()
        page.modes.pick('whole')
        self.assertIsNone(page.mask)
        page.undo()                                  # the way comes back with its picture
        self.assertEqual((page.choice, page.modes.value, page.mask.tobytes()), ('cut', 'cut', cut))
        page.undo()
        self.assertEqual((page.choice, page.modes.value, page.mask), ('whole', 'whole', None))
        page.redo()
        self.assertEqual((page.choice, page.mask.tobytes()), ('cut', cut))
        page.cancel()

    def test_two_quick_choices_wait_for_the_last_answer(self):
        import threading
        import masks
        self.begin('image')
        page = self.page()
        first, second, calls = threading.Event(), threading.Event(), []

        def slow(*_):
            calls.append(1)
            (first if len(calls) == 1 else second).wait(10)
            return self.masked(page)
        with patch.object(masks, 'cut', slow), patch.object(masks, 'closer', lambda m, crop=True: ((0, 0, *m.size), m)):
            page.choose('cut')
            page.choose('whole')
            self.assertNotIn('cut', page.doing)
            page.choose('cut')
            first.set()
            for _ in range(20):
                self.app.update()
                self.app.after(5)
            self.assertIn('cut', page.doing)
            page.apply()                                # refused: what is to be saved is not there yet
            self.assertIs(self.app.page, page)
            second.set()
            self.until(lambda: page.mask is not None and 'cut' not in page.doing)
        page.cancel()

    def test_a_wide_capture_is_whole_again(self):
        import masks
        self.begin('image')
        page = self.page()
        with patch.object(masks, 'cut', lambda *_: self.masked(page)), \
                patch.object(masks, 'closer', lambda m, crop=True: ((10, 10, 50, 30), m.crop((10, 10, 50, 30)))):
            page.choose('cut')
            self.until(lambda: page.mask is not None)
        self.assertEqual((page.image.size, tuple(page.roi)), ((40, 20), (110, 110, 40, 20)))
        page.choose('whole')
        self.assertEqual((page.image.size, tuple(page.roi), page.selection['rect']), ((60, 40), (100, 100, 60, 40), (100, 100, 60, 40)))
        page.choose('cut')
        self.assertEqual((page.image.size, page.mask.size), ((40, 20), (40, 20)))
        page.cancel()

    def test_a_new_capture_never_goes_without_a_word(self):
        import capture_page
        a = self.app
        self.begin('image')
        a.insert(dict(picture(a.asset(Image.new('RGB', (40, 20), 'red'), 'b')), id='p'))
        page = self.page(step=self.step('p'))
        with patch.object(capture_page.messagebox, 'askyesnocancel', return_value=None) as asked:
            self.assertFalse(a.leave_page())
            self.assertFalse(page.leave(away=True))
            self.assertEqual(asked.call_count, 2)
        old = self.step('p')['image']
        with patch.object(capture_page.messagebox, 'askyesnocancel', return_value=True):
            self.assertTrue(a.leave_page())
        self.assertNotEqual(self.step('p')['image'], old)

    def test_a_picture_outside_the_place_is_told_at_once(self):
        import capture_page
        self.begin('image')
        page = self.page()
        self.assertIs(page.within(), page.screen[0])
        page.set_scope('rect', roi=[0, 0, 90, 90])
        self.assertEqual(page.within().size, (90, 90))
        page.check()
        self.until(lambda: not page.doing)
        self.assertEqual(page.said.cget('text'), capture_page.NOT_INSIDE)
        page.set_scope('rect', roi=[80, 80, 120, 120])
        page.check()
        self.until(lambda: not page.doing and page.said.cget('text') != capture_page.NOT_INSIDE)
        self.assertIn('찾았어요', page.said.cget('text'))
        page.cancel()

    def test_a_window_that_moved_takes_its_picture_along(self):
        import window_scope
        a = self.app
        self.begin('image')
        page = self.page(window=dict(title='w', cls='c', exe='e.exe'))
        page.apply()
        s = a.tab_steps[0]
        self.assertEqual(a.project['images'][s['image']]['capture_window'], [50, 50, 200, 200])
        core.validate(a.project, ready=False)
        with patch.object(window_scope, 'window_rect', lambda spec: (350, 50, 200, 200)):
            self.assertEqual(a.apply_scope([s], 'window'), 0)
            self.assertEqual(a.apply_scope([s], 'rect', roi=[390, 90, 100, 100]), 0)      # around it, where it is now
            self.assertEqual(a.apply_scope([s], 'rect', roi=[90, 90, 100, 100]), 1)       # where it was

    def test_the_pictures_stay_when_the_window_becomes_low(self):
        import ui_theme as t
        a = self.app
        self.begin('image')
        before = a.geometry()
        page = self.page()
        page.choice = 'cut'
        page.show_choice()
        try:
            for w, h in ((680, 480), (850, 550), (1200, 760)):
                a.geometry(f'{t.px(w)}x{t.px(h)}')
                for _ in range(6):
                    a.update()
                for c in page.panes:
                    self.assertGreaterEqual(c.winfo_height(), t.px(60), (w, h, page.laid))
                    self.assertTrue(c.winfo_ismapped())
                box = page.tool_box
                self.assertGreaterEqual(box.winfo_height(), box.winfo_reqheight(), (w, h))
        finally:
            page.cancel()
            a.geometry(before)
            a.update()

    def test_one_wrong_file_does_not_keep_the_others_out(self):
        from pathlib import Path
        import app
        a = self.app
        self.begin('image')
        folder = Path(tempfile.mkdtemp(prefix='im-test-'))
        for name, size in (('good', (30, 30)), ('tiny', (2, 2)), ('fine', (20, 40))):
            Image.effect_noise(size, 80).convert('RGB').save(folder / f'{name}.png')
        with patch.object(app.messagebox, 'showerror') as told:
            a.image_files([str(folder / f'{n}.png') for n in ('good', 'tiny', 'fine')])
        self.assertEqual([a.image_name(s['image']) for s in a.tab_steps], ['good', 'fine'])
        self.assertEqual(told.call_count, 1)
        self.assertIn('tiny.png', told.call_args.args[1])

    def test_a_new_folder_while_something_is_searched_for(self):
        a = self.app
        self.begin('image')
        a.pictures.add(dict(name='x', data=core.encode_image(Image.effect_noise((20, 20), 90).convert('RGB'))))
        held = len(a.pictures.read())           # with what other tests left there
        a.open_library()
        page = a.page
        page.field.var.set('x')
        page.new_folder()
        shelf = page.shelf
        self.assertEqual((shelf.wanted, len(shelf.folders())), ('', 1))
        self.assertIsNotNone(shelf.entry)
        name = shelf.folders()[0]
        with patch.object(shelf.canvas, 'focus_set', side_effect=AssertionError('taken away')):
            shelf.close_entry(True, False)
        shelf.choose({name, *shelf.shown()})
        page.move_button.pack_forget()
        with patch.object(dialogs, 'confirm', return_value=True) as asked:
            page.remove()
        self.assertIn('폴더 1개', asked.call_args.args[2])
        self.assertEqual((list(a.pictures.folders), len(a.pictures.read())), ([], 0))
        page.undo()
        self.assertEqual((list(a.pictures.folders), len(a.pictures.read())), ([name], held))
        a.leave_page()

    def test_the_keys_come_back_when_the_button_of_a_menu_is_gone(self):
        import tkinter as tk
        import editor_menu
        a = self.app
        self.begin('image')
        b = tk.Button(a, text='x')
        b.pack()
        a.update()
        menu = editor_menu.open_editor_menu(a, b, [('one', lambda: None, True, False)])
        a.update()
        b.pack_forget()
        a.update_idletasks()
        with patch.object(tk.Button, 'focus_force', side_effect=AssertionError('hidden')):
            a.last_menu.destroy() if menu is None and not a.last_menu.winfo_exists() else None
            a.last_menu.event_generate('<Escape>') if a.last_menu.winfo_exists() else None
            a.update()
        b.destroy()

    def test_ctrl_z_in_the_page_of_a_condition(self):
        a = self.app
        self.begin('image')
        made = []
        a.edit(lambda: made.extend(a.asset(Image.new('RGB', (30, 20 + n), 'red'), f'c{n}') for n in range(2)))
        a.combo_dialog()
        page = a.page
        for uid in made:
            page.add_image(uid)
        page.undo()
        self.assertEqual([c['image'] for c in page.draft['conditions']], made[:1])
        page.redo()
        self.assertEqual([c['image'] for c in page.draft['conditions']], made)
        page.make()
        if a.page is not page:
            a.combo_dialog(replace=a.tab_steps[0])
            page = a.page
        page.set_match('any')
        self.assertEqual(a.tab_steps[0].get('match', 'all'), 'any')
        page.undo()
        self.assertEqual((a.tab_steps[0].get('match', 'all'), page.draft['match']), ('all', 'all'))
        a.leave_page()

    def test_what_could_not_run_is_not_said_for_good(self):
        a = self.app
        self.begin('keys', dict(key('a'), id='a'))
        a.refuse('실행할 수 없어요 · x')
        a.edit(lambda: self.step('a').update(name='other'))
        self.assertNotIn('실행할 수 없어요', a.status.cget('text'))


if __name__ == '__main__':
    unittest.main()
