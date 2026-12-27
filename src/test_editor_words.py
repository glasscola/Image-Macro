"""Short Korean names, the preview's own copy, and the small windows' values."""
import copy
import gc
import os
import tempfile
import time
import tkinter as tk
import types
import unittest
from unittest import mock
from unittest.mock import patch

from PIL import Image

import core
import editor_model as em
import preview_page as pv
import quick_input_ui as qi
import ui_theme as t


def step(kind, uid='x', **kw):
    return dict(core.step(kind), id=uid, **kw)


class NameTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(em.key_words(step('key', key='q')), 'Q 입력')
        self.assertEqual(em.key_words(step('key', key='ctrl+c')), '[ Ctrl ] + [ C ]')
        self.assertEqual(em.key_words(step('hold', key='q', seconds=2.)), '[ Q ] 2초')
        import key_input as ki
        made = lambda mode, keys, repeat=1: step('record', events=ki.events_for(keys, mode, hold=.05, gap=.1, repeat=repeat, interval=.1),
                                                 key_input=dict(mode=mode, keys=keys, hold=.05, gap=.1, repeat=repeat, interval=.1))
        self.assertEqual(em.key_words(made('chord', ['q', 'e'])), '[ Q ] + [ E ]')
        self.assertEqual(em.key_words(made('sequence', ['q', 'e'])), '[ Q ] → [ E ]')
        self.assertEqual(em.key_words(made('chord', ['q'], 5)), '[ Q ] 5회')

    def test_mouse(self):
        for kw, text in ((dict(button='left'), '왼쪽 클릭'), (dict(button='right'), '오른쪽 클릭'), (dict(button='left', clicks=2), '더블 클릭'),
                         (dict(button='right', clicks=3), '오른쪽 클릭 3회')):
            self.assertEqual(em.mouse_words(step('point', **kw)), text)
        self.assertEqual(em.mouse_words(step('drag')), '드래그')
        self.assertEqual(em.mouse_words(step('scroll', scroll=3)), '휠 위로 3칸')
        self.assertEqual(em.mouse_words(step('scroll', scroll=-1)), '휠 아래로')
        self.assertEqual(em.mouse_words(step('delay')), '')

    def test_every_kind_has_a_short_name(self):
        for kind in core.KINDS:
            with self.subTest(kind):
                self.assertTrue(em.short(step(kind)))

    def test_summary_leaves_out_what_is_off(self):
        s = step('image', children=[step('click', 'a'), step('delay', 'b', seconds=.5, enabled=False), step('key', 'c', key='enter')])
        self.assertEqual(em.summary(s), ['왼쪽 클릭', 'Enter 입력'])

    def test_saved_names_are_unchanged(self):
        """The names kept in files are compared with these: only what is shown changed."""
        self.assertEqual((core.KINDS['image'], core.KINDS['delay']), (core.step('image')['name'], core.step('delay')['name']))


class MouseValueTest(unittest.TestCase):
    RAW = dict(x='10', y='20', x2='30', y2='40', scroll='-3', count='1', interval='0.1')

    def test_values(self):
        wheel = qi.mouse_values('scroll', self.RAW)
        self.assertEqual((em.mouse_words(step('record', **{k: v for k, v in wheel.items() if k != 'kind'})), wheel['events'][-1]['dy']), ('휠 아래로 3칸', -3))
        double = qi.mouse_values('double', self.RAW)
        self.assertEqual((double['kind'], double['button'], double['clicks']), ('point', 'left', 2))
        self.assertEqual(qi.mouse_values('drag', self.RAW)['kind'], 'drag')
        for kind, bad in (('left', dict(x='a')), ('left', dict(count='0')), ('scroll', dict(scroll='x'))):
            with self.assertRaises(ValueError):
                qi.mouse_values(kind, dict(self.RAW, **bad))


class SmallWindowTest(unittest.TestCase):
    """The real windows, opened without showing the desktop anything new."""
    @classmethod
    def setUpClass(cls):
        cls.before = os.environ.get('IMAGEMACRO_SETTINGS_DIR')
        os.environ['IMAGEMACRO_SETTINGS_DIR'] = tempfile.mkdtemp(prefix='im-test-')
        from app import App
        from tkinter import messagebox
        import message_box

        def refuse(*said, **_):
            raise AssertionError(f'a message box would wait here: {said}')
        cls.boxes = [patch.object(where, n, refuse) for where in (messagebox, message_box)
                     for n in ('askyesno', 'askyesnocancel', 'showinfo', 'showwarning', 'showerror')]
        for box in cls.boxes:
            box.start()
        cls.app = App()
        cls.app.geometry('1200x760')
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.dirty = False
        cls.app.destroy()
        cls.app = None
        for box in cls.boxes:
            box.stop()
        gc.collect()            # its Tk variables go here, not on another test's thread
        os.environ.pop('IMAGEMACRO_SETTINGS_DIR')
        if cls.before:
            os.environ['IMAGEMACRO_SETTINGS_DIR'] = cls.before

    def fresh(self):
        self.app.dirty = False
        self.app.new()

    def opened(self, fn):
        import tkinter as tk
        before = set(self.app.winfo_children())
        fn()
        self.app.update()
        return next(w for w in self.app.winfo_children() if w not in before and isinstance(w, tk.Toplevel))

    def all(self, root):
        for w in root.winfo_children():
            yield w
            yield from self.all(w)

    def press(self, root, text):
        import tkinter as tk
        next(w for w in self.all(root) if isinstance(w, tk.Button) and w.cget('text') == text).invoke()
        self.app.update()

    def entries(self, root):
        import tkinter as tk
        return [w for w in self.all(root) if isinstance(w, tk.Entry) and w.winfo_manager() and w.master.master.winfo_manager()]

    def test_a_repeat_with_nothing_chosen_says_so(self):
        self.fresh()
        app = self.app
        app.select([])
        app.wrap_repeat()
        self.assertIn('먼저 고르세요', app.status.cget('text'))

    def test_mouse_window(self):
        for name, scroll in (('휠 위로', 3), ('휠 아래로', -3)):
            win = self.opened(self.app.mouse_dialog)
            self.press(win, name)
            self.assertEqual(len(self.entries(win)), 3, 'two places and how far')
            self.press(win, '확인')
            s = self.app.tab_steps[-1]
            self.assertEqual((s['kind'], s['events'][-1]['dy']), ('record', scroll))
            self.assertFalse(win.winfo_exists())

    def test_settings_window(self):
        import settings_window as sw
        menus = []
        with patch.object(self.app, 'popup_menu', lambda anchor, rows: menus.append(rows)):
            def choose(win, now, word):
                self.press(win, now)
                next(row[1] for row in menus[-1] if row[0] == word)()
            win = self.opened(self.app.settings_dialog)
            choose(win, '창 내리기', '창 그대로 두기')
            self.press(win, '저장')
            self.assertTrue(self.app.settings['keep_window'])
            win = self.opened(self.app.settings_dialog)
            choose(win, '창 그대로 두기', '창 내리기')
            self.press(win, '취소')
            self.assertTrue(self.app.settings['keep_window'], 'cancelled: kept')
            win = self.opened(self.app.settings_dialog)
            choose(win, 'F10', 'F9')                # the key that starts a run already
            self.press(win, '저장')
            self.assertTrue(win.winfo_exists(), 'the same key twice is not kept')
            self.press(win, '취소')
        both = dict(keep_window=True, hide_while_running=True, notices=True, notice_sound=True)
        self.assertEqual((sw.window_choice(both), sw.notice_choice(both)), ('hide', 'sound'))
        for window, _ in sw.WINDOW:
            for notice, _ in sw.NOTICE:
                values = {}
                sw.put_choices(values, window, notice)
                self.assertEqual((sw.window_choice(values), sw.notice_choice(values)), (window, notice))

    def test_the_right_side_is_there_for_something_chosen(self):
        a = self.app
        self.fresh()
        uid = a.add_keys(['q'], 'chord')['id']
        a.select([uid])
        a.update()
        self.assertTrue(a.panel_box.winfo_manager())
        a.select([])
        a.update()
        self.assertFalse(a.panel_box.winfo_manager())
        self.assertFalse(a.panel_shown)

    def test_tick_boxes_and_the_one_over_all(self):
        a, view = self.app, self.app.list_view
        self.fresh()
        ids = [a.add_keys([k], 'chord')['id'] for k in 'qwe']
        a.select([])
        a.update()

        def tick(n):
            next(fn for x0, _, fn in view.zones[n] if x0 < t.px(40))()
            a.update()
        rows = [n for n, r in enumerate(view.rows) if r.kind == 'step']
        tick(rows[0])
        tick(rows[2])
        self.assertEqual(a.selected, {ids[0], ids[2]})
        head = next(n for n, r in enumerate(view.rows) if r.kind == 'caption')
        tick(head)
        self.assertEqual(a.selected, set(ids))
        tick(head)
        self.assertEqual(a.selected, set())

    def test_the_line_above_the_list(self):
        a = self.app
        self.fresh()
        a.add_keys(['q'], 'chord')
        self.assertEqual((a.cycle_button.cget('text'), a.speed_button.cget('text')), ('1회', '1배속'))
        a.save_cycles(7)
        a.set_speed(2.)
        self.assertEqual((a.cycle_button.cget('text'), a.speed_button.cget('text')), ('7회', '2배속'))
        a.save_cycles(0)
        self.assertEqual(a.cycle_button.cget('text'), '계속 반복')
        self.assertEqual((a.search_button.winfo_manager(), a.fold_button.winfo_manager()), ('', ''))
        for n in range(21):
            a.insert(core.step('delay'))
        a.update()
        self.assertTrue(a.search_button.winfo_manager())
        for size in ('700x500', '900x600', '1500x800'):       # every button stays inside the window
            a.geometry(size)
            a.update()
            a.fit_head()
            a.update()
            right = a.list_head.winfo_rootx() + a.list_head.winfo_width()
            for b in (a.add_step_button, a.undo_button, a.redo_button, a.cycle_button, a.speed_button, a.search_button):
                self.assertTrue(b.winfo_ismapped() and b.winfo_rootx() + b.winfo_width() <= right + 1, (size, b.cget('text')))
        a.geometry('1200x760')
        a.update()

    def test_how_often_is_set_under_its_button(self):
        a = self.app
        self.fresh()
        a.add_keys(['q'], 'chord')
        undone = len(a.undo_items)

        def opened():
            a.cycle_button.invoke()
            a.update()
            return a.repeat_panel
        panel = opened()
        panel.more.invoke()
        panel.more.invoke()
        self.assertEqual((a.cycle_button.cget('text'), a.tab_options.get('workflow_repeats', 1)), ('3회', 1))
        panel.dismiss()
        self.assertEqual((a.tab_options['workflow_repeats'], len(a.undo_items)), (3, undone + 1))      # one undo for all of it
        panel = opened()
        panel.field.var.set('50')
        panel.field.var.set('5x')                    # not a number: the last good one stays
        panel.dismiss()
        self.assertEqual(a.tab_options['workflow_repeats'], 50)
        panel = opened()
        panel.switches['forever'].invoke()
        self.assertEqual(str(panel.field.entry.cget('state')), 'disabled')
        self.assertNotIn('again', panel.switches)    # each time the image comes back: only for a work that begins with an image
        panel.cancel()
        with patch.object(em, 'begins_with_image', return_value=True):
            panel = opened()
        panel.switches['forever'].invoke()
        panel.switches['again'].invoke()             # and only one of the two
        self.assertEqual((panel.switches['forever'].value, panel.value()), (False, (0, True)))
        panel.cancel()
        self.assertEqual((a.tab_options['workflow_repeats'], a.cycle_button.cget('text')), (50, '50회'))
        panel = opened()
        panel.switches['forever'].invoke()
        panel.dismiss()
        self.assertEqual((a.tab_options['workflow_repeats'], a.cycle_button.cget('text')), (0, '계속 반복'))

    def test_the_keys_come_back_by_themselves(self):
        a = self.app
        self.fresh()
        with mock.patch.object(a, 'start_hotkeys', side_effect=OSError('no')), mock.patch('app_extras.log_error') as log:
            a.hotkeys = None
            a.try_hotkeys()
            a.try_hotkeys(6)
        self.assertEqual((a.hotkey_label.cget('text'), log.call_count), ('단축키 꺼짐', 1))
        self.assertIsNotNone(a.hotkey_job)
        with mock.patch.object(a, 'start_hotkeys', side_effect=lambda: setattr(a, 'hotkeys', mock.Mock())):
            a.try_hotkeys()
        self.assertIsNone(a.hotkey_job)
        self.assertIn('F10', a.hotkey_label.cget('text'))
        a.hotkeys = None

    def test_an_image_work_begins_without_a_capture(self):
        import start_page
        a = self.app
        self.fresh()
        with mock.patch.object(a, 'capture_target') as capture, mock.patch.object(a, 'start_empty') as empty:
            box = tk.Frame(a)
            start_page.draw_start(box, a)
            for card in a.start_cards[:3]:
                card.command()
            box.destroy()
        capture.assert_not_called()
        self.assertEqual([c.args[0] for c in empty.call_args_list], ['keys', 'image', 'nodes'])

    def test_a_card_of_the_first_screen_works_when_the_mouse_is_let_go(self):
        import start_page
        a = self.app
        self.fresh()
        done = []
        card = start_page.Card(a, '노드 매크로', '', 'nodes', lambda: done.append(1), 300, 200)
        card.pack()
        a.update()
        try:
            at = dict(x=20, y=20)
            card.event_generate('<ButtonPress-1>', **at)
            self.assertEqual(done, [])          # the page may not change under a pressed mouse (12-27)
            card.event_generate('<ButtonRelease-1>', **at)
            self.assertEqual(done, [1])
            card.event_generate('<ButtonPress-1>', **at)
            card.event_generate('<ButtonRelease-1>', x=20, y=900)       # moved away first: not meant
            self.assertEqual(done, [1])
        finally:
            card.destroy()

    def test_a_new_capture_only_looks_and_on_the_whole_screen(self):
        from PIL import Image

        import search_scope
        from capture_page import CapturePage
        a = self.app
        self.fresh()
        page = CapturePage(a.page_box, a, Image.effect_noise((60, 30), 80).convert('RGB'), at=(a.tab_steps, 0), roi=(10, 10, 60, 30))
        a.open_page(page)
        self.assertEqual((page.draft['click'], search_scope.mode(page.look)), (False, 'all'))
        page.apply()
        self.assertEqual([(s['kind'], s['children'], search_scope.mode(s)) for s in a.tab_steps], [('image', [], 'all')])

    def test_a_run_is_counted_once_and_says_why_it_stopped(self):
        """12-26, found while the guide was filmed: 2 steps were told as 4, and '움직일 곳 밖' ended with only '오류'."""
        import run_summary
        from types import SimpleNamespace
        a = self.app
        self.fresh()
        uid = a.add_keys(['q'], 'chord')['id']
        kept = getattr(a, 'last_error', ''), a.run_status
        try:
            a.runner, a.last_error, a.failed_at = SimpleNamespace(tab_index=a.active_tab, paused_time=0.), '', None
            a.summary = seen = run_summary.Summary({uid: 'Q'}, kinds={uid: 'key'})
            tell = lambda kind, value: a.event('single_tab_event', (a.active_tab, kind, value))
            tell('active', uid)
            tell('step_done', uid)
            self.assertEqual((seen.steps_done, seen.inputs), (1, 1))
            tell('log', '앞에 있는 창이 움직일 곳 밖이라 키 입력을 멈춤')
            tell('state', '오류')
            with patch.object(a.notices, 'show'):
                a.event('done', None)
            self.assertIn('움직일 곳 밖', a.last_error)
            self.assertIn('움직일 곳 밖', a.status.cget('text'))
            self.assertTrue(any('움직일 곳 밖' in str(w.cget('text')) for w in a.result_bar.winfo_children() if isinstance(w, tk.Label)))
        finally:
            a.runner = a.summary = None
            a.last_error, a.run_status = kept
            a.hide_result()

    def test_a_limit_of_the_work_is_only_shown_where_there_is_one(self):
        """12-27: where to look is chosen for each picture; an older work with a limit still shows it and can lose it."""
        a = self.app
        self.fresh()
        a.update_header()
        self.assertFalse(a.scope_button.winfo_manager())
        a.edit(lambda: a.project.__setitem__('run_scope', dict(kind='rect', roi=[0, 0, 200, 200])))
        a.update()
        self.assertTrue(a.scope_button.winfo_manager())
        self.assertIn('그린 곳 안', a.scope_button.cget('text'))
        next(row for row in a.run_scope_entries() if row[0] == '제한 없음')[1]()
        a.update()
        self.assertFalse(a.scope_button.winfo_manager())

    def test_the_window_while_running_is_chosen_at_the_foot(self):
        import settings_window as sw
        a = self.app
        kept = sw.window_choice(a.settings)
        try:
            with patch.object(a, 'start_tray') as tray:
                for choice, word in (('stay', '그대로'), ('hide', '숨기기'), ('small', '내리기')):
                    next(e for e, key in zip(sw.window_entries(a), sw.WINDOW) if key[0] == choice)[1]()
                    self.assertEqual(sw.window_choice(a.settings), choice)
                    self.assertIn(word, a.window_button.cget('text'))
                    self.assertEqual([e[3] for e in sw.window_entries(a)], [k == choice for k, _ in sw.WINDOW])
                tray.assert_called_once()
        finally:
            sw.put_window(a, kept)

    def test_the_key_box_shows_every_key(self):
        from inspector import key_lines
        wide = lambda word, size: max(size, size * .55 * len(word) + size * .4)
        for words in (['W', 'A', 'S', 'D'], ['Ctrl', 'Shift', 'Esc'], ['Q'], list('ABCDEFGHIJ'), ['Q'] * 32, []):
            size, lines = key_lines(words, wide, 274, 118)
            self.assertEqual([w for line in lines for w in line], words)
            self.assertLessEqual(len(lines) * (size + 8) - 8, 118, words)
        self.assertEqual(len(key_lines(list('WASD'), wide, 274, 118)[1]), 1)

    def test_the_time_a_key_is_held_is_kept(self):
        a = self.app
        self.fresh()
        s = a.add_keys(['q'], 'chord', hold=.2)
        self.assertEqual((s['kind'], s['seconds']), ('hold', .2))
        self.assertEqual(a.add_keys(['q'], 'chord')['kind'], 'key')

    def test_a_low_narrow_window_cuts_nothing_off(self):
        """12-26, seen in the first film of the guide (window 600 px high, settings open): 'look again' was cut off by 취소,
        and the step under a picture had lost its name."""
        from PIL import Image

        from capture_page import CapturePage
        a = self.app
        self.fresh()
        box = tk.Frame(a)
        try:
            for low, wide in ((True, 450), (True, 700), (False, 450), (False, 900)):
                high = 480 if low else 700
                box.place(x=0, y=0, width=t.px(wide), height=t.px(high))
                inner = tk.Frame(box)
                inner.place(x=0, y=0, relwidth=1, relheight=1)
                with patch.object(CapturePage, 'begin'), patch.object(type(box), 'winfo_height', lambda w, h=t.px(high): h):
                    page = CapturePage(inner, a, Image.effect_noise((60, 30), 80).convert('RGB'), at=(a.tab_steps, 0), roi=(10, 10, 60, 30))
                    page.pack(fill='both', expand=True)
                self.assertEqual(page.short, low)
                for said in ('같은 위치에서 찾았어요', '찾아보지 못했어요. 다시 눌러 주세요.'):
                    for working in (False, True):
                        page.doing = {'look': said} if working else {}
                        page.tell(t.INK, said)
                        page.lay_status()
                        a.update()
                        for w in (page.said, page.moving if working else page.again):
                            with self.subTest(low=low, wide=wide, said=said, working=working, what=type(w).__name__):
                                self.assertTrue(w.winfo_ismapped())
                                self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth())
                                right, up = w.winfo_rootx(), w.master
                                while up is not page.master:
                                    self.assertLessEqual(right + w.winfo_width(), up.winfo_rootx() + up.winfo_width())
                                    up = up.master
                inner.destroy()
        finally:
            box.destroy()

    def test_a_narrow_list_keeps_the_name_of_every_step(self):
        from PIL import Image
        from list_view import ListView
        a = self.app
        self.fresh()
        a.project['images']['i'] = dict(name='저장', data=core.encode_image(Image.effect_noise((60, 30), 80).convert('RGB')))
        a.tab_steps.append(step('image', 's', image='i', children=[step('click', 'c', source='i')]))
        box = tk.Frame(a)
        box.place(x=0, y=0, width=t.px(420), height=t.px(400))
        view = ListView(box, a)
        try:
            view.pack(fill='both', expand=True)
            a.tab_view()['open']['s'] = True
            a.states['c'] = ('running', '실행 중')
            for chosen in ({'s'}, {'c'}, set()):
                a.selected.clear()
                a.selected.update(chosen)
                a.update()
                view.refresh()
                a.update()
                texts = [view.canvas.itemcget(i, 'text') for i in view.canvas.find_withtag('all') if view.canvas.type(i) == 'text']
                for word in ('저장', a.caption(a.tab_steps[0]['children'][0])[0], '실행 중'):
                    self.assertIn(word, texts, chosen)
        finally:
            a.states.clear()
            box.destroy()

    def test_every_picture_of_the_library_at_once(self):
        from library_page import Shelf

        class Kept:
            folders = ['그림']

            def listed(self, folder, wanted):
                return [dict(id=k, name=k, size=(9, 9)) for k in 'abc' if wanted in k]

            def small(self, uid):
                return None
        a = self.app
        self.fresh()
        with mock.patch.object(type(a), 'pictures', Kept()):
            shelf = Shelf(a, a, lambda uid: None)
            shelf.refresh()
            self.assertEqual(shelf.shown(), ['a', 'b', 'c'])           # not the folder
            shelf.choose(shelf.shown())
            self.assertEqual((shelf.pictures(), shelf.folders()), (['a', 'b', 'c'], []))
            shelf.find('b')
            self.assertEqual(shelf.shown(), ['b'])
            shelf.destroy()

    def test_hidden_settings_of_a_work_are_shown(self):
        a = self.app
        self.fresh()
        a.add_keys(['q'], 'chord')
        self.assertFalse(a.kept_box.winfo_manager())
        a.save_priority(2)
        self.assertTrue(a.kept_box.winfo_manager())
        self.assertIn('2', a.kept_box.winfo_children()[0].cget('text'))
        a.save_priority(5)
        self.assertFalse(a.kept_box.winfo_manager())

    # -- a window 995 wide (12-26, seen while the manual was filmed) ---------------------------------
    def narrow(self, wide=995):
        a = self.app
        self.addCleanup(lambda: (a.close_page(), a.sides.clear(), a.geometry('1200x760'), a.update()))
        a.geometry(f'{t.px(wide)}x{t.px(700)}')
        a.update()
        return a

    def whole(self, *widgets):
        """Each has all the width it asks for, inside its window and beside the others."""
        for w in widgets:
            if w.winfo_manager():
                said = '' if isinstance(w, tk.Frame) else w.cget('text')
                self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth(), said)
                self.assertLessEqual(w.winfo_x() + w.winfo_width(), w.master.winfo_width() + 1, said)
                box = w.master
                self.assertLessEqual(box.winfo_rootx() + box.winfo_width(), box.master.winfo_rootx() + box.master.winfo_width() + 1)

    def test_what_does_not_fit_ends_with_dots(self):
        a = self.narrow()
        self.fresh()
        a.start_empty('keys')
        long = '조건을 추가했어요. ‘맞을 때 행동’을 이어서 정하세요. ' * 4
        a.say(long)
        a.update()
        self.assertEqual(a.status.cget('text'), long)               # what is told stays whole
        self.assertTrue(a.status.shown().endswith('…'))
        self.assertGreater(len(a.status.shown()), 20)
        a.say('준비')
        self.assertEqual(a.status.shown(), '준비')

    def test_the_note_of_a_box_lies_on_no_button(self):
        # 12-27: at the right edge the note was pushed back over '+ 없으면 할 일'.
        a = self.narrow()
        self.fresh()
        a.start_empty('nodes')
        a.project['images']['pic'] = dict(name='그림', data=core.encode_image(Image.effect_noise((40, 30), 90).convert('RGB')))
        inside = step('image', 'n2', name='둘', image='pic', children=[step('click', 'c2', source='n2')])
        a.edit(lambda: a.tab_steps.append(step('image', 'n1', name='하나', image='pic', children=[step('delay', 'd1'), step('delay', 'd2', box='2'), inside])))
        v = a.flow_view
        for uid in ('n1', 'n2'):
            a.reveal(uid)
            a.select([uid])
            end = time.monotonic() + 3
            while time.monotonic() < end and not v.canvas.find_withtag('brief'):
                a.update()
                time.sleep(.01)
            self.assertTrue(v.canvas.find_withtag('brief'), (uid, list(v.nodes), v.canvas.winfo_width(), v.canvas.winfo_height(), v.winfo_ismapped(), a.page_name(), [(n.x, n.y) for n in v.nodes.values()][:4], v.canvas.canvasx(0), v.canvas.canvasy(0)))
            x0, y0, x1, y1 = (q / v.z for q in v.canvas.bbox('brief'))
            left, top, right, low = v.port_boxes[uid, 'no']
            self.assertFalse(x0 < right - 1 and left < x1 - 1 and y0 < low - 1 and top < y1 - 1, (uid, (x0, y0, x1, y1), v.port_boxes[uid, 'no']))

    def test_node_buttons_without_room_go_into_a_menu(self):
        a = self.narrow()
        self.fresh()
        a.start_empty('nodes')
        s = step('loop', 'k1', keys_to=None, keys_gap=.1, count=1, children=[])
        a.edit(lambda: a.tab_steps.append(s))
        a.select(['k1'])
        a.update()
        v = a.flow_view
        # an empty keyboard node chosen by one click: 수정 is there, and what to do
        self.assertTrue(v.canvas.find_withtag('brief'))
        self.assertEqual({'수정', '메뉴'} & {v.canvas.itemcget(i, 'text') for i in v.canvas.find_withtag('brief') if v.canvas.type(i) == 'text'}, {'수정', '메뉴'})
        self.assertIn(('k1', 'yes'), [q[:2] for q in v.ports])       # and a circle in it to begin at
        said = [v.canvas.itemcget(i, 'text') for i in v.canvas.find_withtag('brief') if v.canvas.type(i) == 'text']
        self.assertTrue(any('키나 글자' in q for q in said), said)
        a.fold_panel(True)
        a.update()
        self.assertTrue(v.bar_more.winfo_manager())
        self.whole(v.capture_button, v.add_row_button, v.band_button, v.bar_undo, v.bar_redo, v.bar_zoom, v.bar_fit, v.bar_align, v.speed, v.bar_more)
        self.assertIn('자동 정렬', [q[0] for q in v.bar_row.entries()])
        a.fold_panel(False)
        a.geometry(f'{t.px(1300)}x{t.px(700)}')
        a.update()
        self.assertFalse(v.bar_more.winfo_manager())                # room again: all are back, where they were
        self.assertEqual(v.bar_align.master.pack_slaves(), [v.speed, v.bar_zoom, v.bar_fit, v.bar_align, v.bar_find])

    def test_a_picture_captured_in_the_node_view_shows_its_settings(self):
        from PIL import Image
        for wide in (995, 1300):
            with self.subTest(wide):
                a = self.narrow(wide)
                self.fresh()
                a.start_empty('nodes')
                a.edit_capture(Image.new('RGB', (80, 40), 'navy'), (10, 10, 90, 50), (a.tab_steps, 0))
                a.update()
                self.assertTrue(a.panel_shown)
                said = [w.cget('text') for w in self.all(a.inspector) if isinstance(w, (tk.Label, tk.Button)) and w.winfo_ismapped()]
                self.assertIn('찾기 설정', said)
                a.close_page()
                a.update()
                self.assertFalse(a.panel_shown)         # the nodes have the whole width again

    def test_the_buttons_of_a_run_do_what_they_say(self):
        # 12-26: 실행 and F9 did nothing at all for an hour, and no test pressed them.
        from unittest import mock
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        a.update()

        for start in (a.run_button.invoke, lambda: a.extra_event('run_request', None)):
            with mock.patch.object(type(a), 'run') as run:
                start()
            run.assert_called_once_with(current_only=True)

    def test_the_top_line_changes_in_one_go(self):
        # 12-26, frame by frame: a square piece of 일시정지 for .15 s, then two 미리보기 side by side for .05 s.
        from PIL import Image, ImageChops

        import at_once
        from at_once import held
        from desktop_capture import capture_rectangle
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        a.lift()
        a.attributes('-topmost', True)
        a.update()
        bar = a.toolbar
        area = bar.winfo_rootx(), bar.winfo_rooty(), bar.winfo_width(), bar.winfo_height()
        seen = lambda: capture_rectangle(*area).convert('RGB')
        same = lambda p, q: ImageChops.difference(p, q).getbbox() is None
        try:
            time.sleep(.1)
            before = seen()
            with held(bar):
                a.run_button.pack_forget()
                a.stop_button.pack(side='right', before=a.preview_button)
                a.update_idletasks()
                time.sleep(.05)
                self.assertTrue(same(before, seen()))      # nothing of it is seen yet
                a.stop_button.pack_forget()
                a.run_button.pack(side='right', padx=(t.px(8), 0), before=a.preview_button)
            a.update()
            time.sleep(.05)
            self.assertTrue(same(before, seen()))          # and all of it is there afterwards
            self.assertEqual(at_once._held, [])
        finally:
            a.attributes('-topmost', False)

    def test_the_window_comes_back_drawn(self):
        import ctypes

        import window_scope
        a = self.narrow()
        a.withdraw()
        a.update()
        a.deiconify()
        hwnd = ctypes.windll.user32.GetAncestor(a.winfo_id(), 2)
        self.assertTrue(window_scope._cloaked(hwnd))            # not seen before it is drawn
        end = time.monotonic() + 1
        while time.monotonic() < end and window_scope._cloaked(hwnd):
            a.update()
            time.sleep(.005)
        self.assertFalse(window_scope._cloaked(hwnd))
        self.assertEqual(a.state(), 'normal')

    def test_the_window_is_seen_even_when_drawing_fails(self):
        import ctypes

        import at_once
        import window_scope
        a = self.narrow()
        hwnd = ctypes.windll.user32.GetAncestor(a.winfo_id(), 2)

        class Broken:
            def winfo_id(self):
                raise RuntimeError('drawing failed')
        at_once._cloak(hwnd, 1)
        self.assertTrue(window_scope._cloaked(hwnd))
        with self.assertRaises(RuntimeError):
            at_once._seen(Broken(), hwnd)
        self.assertFalse(window_scope._cloaked(hwnd))

    def test_the_sides_are_filled_out_of_sight(self):
        # 12-26, frame by frame: the settings were empty for .1 s at every change, the state of a run at every step.
        import at_once
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        a.update()
        held = []
        for name in ('fill',):
            real = getattr(a.inspector, name)
            spy = patch.object(a.inspector, name, lambda *q, real=real: (held.append(list(at_once._held)), real(*q))[1])
            spy.start()
            self.addCleanup(spy.stop)
        a.inspector.refresh(now=True)
        a.render()
        a.update()
        self.assertTrue(held and all(held), held)
        self.assertEqual(at_once._held, [])

    def test_another_menu_stands_there_before_the_first_goes(self):
        import tiles
        a = self.narrow()
        one = [('클릭', '한 곳을 눌러요', 'capture', lambda: None)] * 2
        first = tiles.open_tiles(a, [('마우스', one)], more=[('그 밖에', one)], anchor=a.preview_button)
        a.update()
        there = []
        real = tiles.open_tiles

        def opened(*q, **k):
            w = real(*q, **k)
            there.append((first.winfo_exists(), first.winfo_viewable()))
            return w
        more = next(b for b in self.all(first) if isinstance(b, tiles.Tile) and b.cget('text') == '더 보기')
        with patch.object(tiles, 'open_tiles', opened):
            more.invoke()
        second = a.last_menu
        end = time.monotonic() + 1
        while time.monotonic() < end and first.winfo_exists():
            self.assertTrue(first.winfo_viewable() or float(second.attributes('-alpha')) == 1)      # one of them is seen all the time
            a.update()
            time.sleep(.003)
        self.assertEqual(there, [(1, 1)])
        self.assertFalse(first.winfo_exists())
        self.assertEqual(float(second.attributes('-alpha')), 1.)
        self.assertTrue(second.winfo_viewable())
        self.assertIs(a.grab_current(), second)
        second.focus_force()
        a.update()
        second.event_generate('<Escape>')
        a.update()
        self.assertFalse(second.winfo_exists())
        self.assertIsNone(a.grab_current())

    def test_a_menu_stays_when_nothing_is_in_front_for_a_moment(self):
        # 12-27: once in some 150 presses the menu of '첫 노드 만들기' was gone as it came.
        import editor_menu
        a = self.narrow()
        popup = editor_menu.Popup(a, a.preview_button)
        tk.Label(popup.panel, text='하나').pack()
        with patch.object(editor_menu, 'in_front', lambda: front[0]):
            front = [True]
            w = popup.show()
            w.after_cancel(popup.job)
            for now, stands in ((False, True), (True, True), (False, True), (False, False)):
                front[0] = now
                popup.look(True)
                self.assertEqual(bool(w.winfo_exists()), stands)
                if stands:
                    w.after_cancel(popup.job)

    def test_a_repeat_drawn_anew_does_not_cover_its_boxes(self):
        # 12-26: '반복 1/3' came into the title and the keys under it were gone until each was drawn again.
        import key_node
        a = self.narrow()
        self.fresh()
        node = dict(core.step('loop'), keys_to=dict(handle=1, pid=1, title='메모 창', kind='Edit', exe='test.exe', dx=1, dy=1, dpi=96,
                                                    client_size=[200, 100]), keys_gap=.1, count=3)
        node['children'] = [dict(core.step('key'), key=k) for k in 'ab']
        self.assertTrue(key_node.is_node(node))
        a.start_empty('nodes')
        a.tab_steps[:] = [node]
        a.render()
        a.update()
        v, c = a.view, a.view.canvas
        self.addCleanup(self.fresh)
        first = node['children'][0]['id']
        a.set_state(node['id'], 'running', '반복 1/3')
        v.paint(node['id'])
        order = {item: n for n, item in enumerate(c.find_all())}
        ground = [order[i] for i in c.find_withtag('n:lane:' + node['id']) if 'lanebox' in c.gettags(i)]
        boxes = [order[i] for i in c.find_withtag('n:b:' + first)]
        self.assertTrue(ground and boxes)
        self.assertLess(max(ground), min(boxes))
        a.set_state(first, 'lit', '입력함')          # and its word does not lie on the title
        v.paint(first)
        text = lambda tag: {c.itemcget(i, 'text'): c.bbox(i) for i in c.find_withtag(tag) if c.type(i) == 'text'}
        word = text('n:b:' + first)['실행 중 · 1/2']
        title = next(b for k, b in text('n:lane:' + node['id']).items() if k.startswith('메모 창'))
        self.assertGreaterEqual(word[1], title[3] - t.px(3))
        a.states.clear()

    def test_a_running_repeat_says_repeat_once(self):
        # 12-27: the frame read '반복 반복 1/4' while it ran; a hidden tab said '3 / 0회' for a repeat without a count.
        a = self.narrow()
        self.fresh()
        image, loop = core.step('image'), dict(core.step('loop'), count=4)
        loop['children'] = [dict(core.step('key'), key='p'), core.step('delay')]
        a.start_empty('nodes')
        a.tab_steps[:] = [image, loop]
        a.render()
        a.update()
        v, c = a.view, a.view.canvas
        self.addCleanup(self.fresh)
        for note, want in ((em.round_words(1, 4), '반복 1/4'), (em.round_words(3, 0), '반복 3회째'), ('실행 중', '반복 실행 중')):
            a.set_state(loop['id'], 'running', note)
            v.paint(loop['id'])
            words = [c.itemcget(i, 'text') for i in c.find_all() if c.type(i) == 'text']
            self.assertIn(want, words)
            self.assertFalse([w for w in words if w.count('반복') > 1])
        a.states.clear()

    def test_a_small_window_is_seen_when_it_is_drawn(self):
        a = self.narrow()
        w = a.dialog('시험')
        self.addCleanup(lambda: w.winfo_exists() and w.destroy())
        t.Btn(w, '확인', w.destroy).pack()
        self.assertEqual(float(w.attributes('-alpha')), 0.)
        w.update_idletasks()
        end = time.monotonic() + 1
        while time.monotonic() < end and float(w.attributes('-alpha')) < 1:
            a.update()
            time.sleep(.005)
        self.assertEqual(float(w.attributes('-alpha')), 1.)
        w.destroy()
        a.update()

    def test_the_state_of_a_run_is_told_not_built_anew(self):
        # 12-26, frame by frame: at every second and every step the side was empty for a moment.
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        a.add_keys(['w'], 'chord')
        one, two = (s['id'] for s in a.tab_steps)
        a.runner = mock.Mock(tab_index=0)
        self.addCleanup(lambda: (setattr(a, 'runner', None), a.states.clear(), a.render(), a.update()))
        a.current = one
        a.set_state(one, 'running', '기다리는 중 · 1초')
        a.render()
        a.update()
        i = a.inspector
        words = lambda: [w.cget('text') for w in self.all(i.run_box) if isinstance(w, tk.Label) and w.winfo_ismapped() and w.cget('text')]
        parts = set(self.all(i.run_box))
        self.assertIn('기다리는 중 · 1초', words())
        self.assertNotIn('오류', words())
        a.set_state(one, 'running', '기다리는 중 · 2초')
        i.run_changed()
        a.update()
        self.assertIn('기다리는 중 · 2초', words())
        a.set_state(one, 'done', '완료')
        a.set_state(two, 'error', '누르지 못함')
        a.current = two
        i.run_changed()
        a.update()
        self.assertEqual(words()[:6], ['완료', '1개', '확인 중', '0개', '오류', '1개'])
        self.assertIn('누르지 못함', words())
        self.assertEqual(set(self.all(i.run_box)), parts)          # the same labels all the time
        a.current = None
        i.run_changed()
        a.update()
        self.assertNotIn('현재 단계', words())

    def test_the_end_of_a_run_is_seen_in_one_go(self):
        # 12-26, frame by frame: the left came first, the right was empty, the list and the top line .2 s later.
        import at_once
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        held = []
        for name in ('show_result', 'render_parts', 'update_header'):
            real = getattr(a, name)
            spy = patch.object(a, name, lambda *q, name=name, real=real: (held.append((name, list(at_once._held))), real(*q))[1])
            spy.start()
            self.addCleanup(spy.stop)
        a.run_status = '완료'
        a.event('done', None)
        a.update()
        self.assertTrue(held)
        self.assertTrue(all(on == [str(a)] for name, on in held), held)
        a.hide_result()

    def test_the_time_of_a_run_goes_on_by_itself(self):
        # 12-26: a node was watched for 50 s and the line said 0:06 all along.
        from unittest import mock
        a = self.narrow()
        a.runner, before = object(), a.status.cget('text')
        try:
            with mock.patch.object(type(a), 'run_elapsed', side_effect=[' · 0:06', ' · 0:07', ' · 0:07', ' · 0:07']):
                a.run_says('현재 1. 열기 · 화면을 지켜보는 중')
                self.assertTrue(a.status.cget('text').endswith(' · 0:06'))
                a.tick_run()
                self.assertTrue(a.status.cget('text').endswith(' · 0:07'))
                a.status.configure(text='일시정지')         # something else is said: it stays
                a.tick_run()
                self.assertEqual(a.status.cget('text'), '일시정지')
        finally:
            a.runner = None
            a.status.configure(text=before)

    def test_nothing_on_the_top_line_moves_when_a_run_begins_or_ends(self):
        a = self.narrow()
        self.fresh()
        a.add_keys(['q'], 'chord')
        a.update()
        place = lambda: [(w.winfo_rootx(), w.winfo_width()) for w in (a.file_button, a.works_bar, a.saved_mark, a.preview_button)]
        told = lambda: [a.file_button.cget('text'), a.saved_mark.cget('text'), bool(a.app_name.winfo_manager()), bool(a.help_button.winfo_manager())]
        before, words = place(), told()
        gone = []
        a.preview_button.bind('<Unmap>', lambda _: gone.append(1), add='+')
        a.runner = object()
        try:
            a.place_run_buttons()
            a.fit_top()
            a.update()
            self.assertEqual((place()[:3], told()), (before[:3], words))
            self.whole(a.stop_button, a.pause_button, a.preview_button)
        finally:
            a.runner = None
        a.place_run_buttons()
        a.fit_top()
        a.update()
        self.assertEqual((place(), told(), gone), (before, words, []))

    def test_the_library_and_a_condition_are_whole_beside_both_sides(self):
        from PIL import Image
        a = self.narrow()
        self.fresh()
        a.start_empty('image')
        made = []
        a.edit(lambda: made.append(a.asset(Image.new('RGB', (60, 30), 'navy'), '준비됨·시작', keep=False)))
        group = dict(group=True, match='count', min_count=1, conditions=[dict(image=made[0], state='off')])
        for side in (True, False):
            a.sides.update(side=side, panel=side)
            a.layout(force=True)
            page = a.combo_dialog(preset=[dict(image=made[0], state='on'), group])
            page.seen = {made[0]: 'visible'}
            page.draw()
            a.update()
            self.assertEqual(page.short, side)
            names = [w for w in self.all(page.list.body) if isinstance(w, tk.Label) and w.cget('text') == '준비됨·시작']
            self.assertEqual(len(names), 2)
            for w in names:             # the whole name, and room for it
                room = int(w.tk.call('font', 'measure', tk.Label.cget(w, 'font'), w.cget('text')))
                self.assertEqual(w.shown(), '준비됨·시작')
                self.assertGreaterEqual(w.winfo_width(), room)
            self.whole(*[w for w in self.all(page.list.body) if isinstance(w, tk.Button)])
            a.close_page()
        a.sides.update(side=True, panel=True)
        a.layout(force=True)
        a.open_library()
        a.sides.update(side=True, panel=True)
        a.layout(force=True)
        a.update()
        page = a.page
        self.whole(page.new, page.add, page.field, *([page.all] if page.all.winfo_manager() else []))
        self.assertEqual(page.title.shown(), '이미지 라이브러리')
        a.close_page()

    def test_a_condition_being_made_asks_once_and_lets_go(self):
        # 12-27: leaving was refused until 추가 or 취소 was found
        from PIL import Image
        import condition_page
        a = self.narrow()
        self.fresh()
        a.start_empty('image')
        made = []
        a.edit(lambda: made.append(a.asset(Image.new('RGB', (60, 30), 'navy'), '준비', keep=False)))
        preset = [dict(image=made[0], state='on')]
        for away in (True, False):
            page = a.combo_dialog(preset=copy.deepcopy(preset))
            with mock.patch.object(condition_page.messagebox, 'askyesnocancel', return_value=None) as asked:
                self.assertFalse(a.leave_page(away))
                asked.assert_called_once()
            self.assertIs(a.page, page)
            with mock.patch.object(condition_page.messagebox, 'askyesnocancel', return_value=False):
                self.assertTrue(a.leave_page(away))
            self.assertEqual((a.page, len(a.tab_steps)), (None, 0))
        page = a.combo_dialog(preset=copy.deepcopy(preset))
        with mock.patch.object(condition_page.messagebox, 'askyesnocancel', return_value=True):
            self.assertTrue(a.leave_page())
        self.assertEqual((a.page, [s['kind'] for s in a.tab_steps]), (None, ['combo']))

    def test_a_condition_looks_in_the_window_of_its_pictures(self):
        # 12-27: 'none' took 1.7 s over the whole screen, whatever window the picture came from
        from PIL import Image
        import search_scope
        a = self.narrow()
        one, two = (dict(title=n, cls='Test', exe='test.exe') for n in ('가상 창', '다른 창'))
        around, handles = (0, 0, 400, 300), {'가상 창': 1, '다른 창': 2}

        def taking(page, window, rect=(10, 10, 60, 30)):
            n = len(a.project['images'])

            def screen(app, mode, fn):
                app.last_selection = dict(window=window, window_rect=around, rect=rect, handle=handles.get((window or {}).get('title')))
                fn(Image.new('RGB', rect[2:], (n * 40 % 255, 90, 200 - n * 20)), rect)
                app.last_selection = None
            with patch('screen_ui.select_screen', screen), \
                    patch('window_scope.sure', lambda w: w and (handles[w['title']], around)), \
                    patch.object(a, 'name_of', lambda *k: f'그림 {n}'):
                page.capture(None)
            return search_scope.mode(page.draft), (page.draft['window'] or {}).get('title')

        def page():
            if a.page is not None:
                a.page.cancel()
            self.fresh()
            a.start_empty('image')
            return a.combo_dialog()
        p = page()
        self.assertEqual(taking(p, one), ('window', '가상 창'))
        self.assertEqual(taking(p, one), ('window', '가상 창'))
        p.undo()
        self.assertEqual((len(p.draft['conditions']), search_scope.mode(p.draft)), (1, 'window'))
        p.make()
        s = next(q for q in a.tab_steps if q['kind'] == 'combo')
        self.assertTrue(s['window_scope'] and s['scope_auto'])
        core.validate(a.project)
        p = a.page                                          # kept: a picture from elsewhere widens it
        self.assertEqual(taking(p, two), ('all', None))
        s = next(q for q in a.tab_steps if q['kind'] == 'combo')
        self.assertEqual((search_scope.mode(s), s['window'], len(s['conditions'])), ('all', None, 2))
        self.assertEqual(taking(p, one), ('all', None), 'the other one is still in it')
        a.undo(), a.undo()
        p = page()
        self.assertEqual(taking(p, one, (380, 10, 60, 30)), ('all', None), 'partly outside its window')
        p = page()
        self.assertEqual(taking(p, None), ('all', None))
        self.assertEqual(taking(p, one), ('all', None))
        p = page()
        self.assertEqual(taking(p, one), ('window', '가상 창'))
        made = []
        a.edit(lambda: made.append(a.asset(Image.new('RGB', (50, 20), 'navy'), '파일', keep=False)))
        p.add_image(made[0])                                # a file or the library: its window is not known
        self.assertEqual(search_scope.mode(p.draft), 'all')
        p = page()
        p.set_scope('all')                                  # chosen by hand: stays
        self.assertEqual(taking(p, one)[0], 'all')
        p.cancel()

    def test_the_tab_that_is_on_leads_back_to_its_list(self):
        a = self.narrow()
        self.fresh()
        a.start_empty('image')
        a.open_library()
        self.assertEqual(a.page_name(), 'library')
        a.open_work('image')
        self.assertIsNone(a.page)

    def test_a_window_of_tiles_has_no_empty_room_below(self):
        import tiles
        a = self.narrow()
        self.fresh()
        a.start_empty('keys')
        w = tiles.open_tiles(a, [('마우스', [('클릭', '한 곳을 눌러요', 'capture', lambda: None)] * 3)], anchor=a.preview_button)
        a.update()
        self.assertLess(w.winfo_height(), t.px(tiles.TILE_H + 90))
        self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), a.winfo_rootx() + a.winfo_width() + 1)
        w.destroy()

    def test_several_works_are_opened_from_the_first_screen(self):
        a = self.app
        self.fresh()
        key = lambda: dict(step('key'), key='q')
        a.add_keys(['q'], 'chord')
        a.select([s['id'] for s in a.tab_steps])        # the right side is open
        a.place_run_buttons()
        for b in (a.run_all, a.preview_button):         # as the first screen leaves them
            b.pack_forget()
        a.project['steps'] = [key()]
        a.project['tabs'] = [dict(id='t2', name='작업 2', steps=[key()])]
        a.reset()
        a.update()
        self.assertTrue(a.preview_button.winfo_manager())
        self.assertEqual(len(a.runnable_tabs()), 2)

    def test_a_menu_opens_though_its_button_is_drawn_anew(self):
        import tkinter as tk
        from editor_menu import open_editor_menu
        a, chosen = self.app, []
        button = tk.Button(a, text='고르기')
        button.place(x=40, y=40)
        a.update()
        button.after_idle(button.destroy)       # what a refresh of the panel does
        menu = open_editor_menu(a, button, [('하나', lambda: chosen.append(1), True, False)])
        self.assertFalse(button.winfo_exists())
        a.update()
        menu.winfo_children()[0].winfo_children()[0].winfo_children()[0].invoke()        # its only line
        a.update()
        self.assertEqual((chosen, menu.winfo_exists()), ([1], 0))

    def test_the_name_is_changed_where_it_stands(self):
        a = self.app
        self.fresh()
        a.add_keys(['q'], 'chord')
        for keys, name in (('<Return>', '새 이름'), ('<Escape>', '새 이름')):
            a.name_here(a.head_title if a.side_shown else a.head_tab)     # a small or enlarged screen folds the left side
            field = next(w for w in a.list_head.winfo_children() if isinstance(w, t.Field) and w is not a.search_field)
            field.var.set('새 이름' if keys == '<Return>' else '버릴 이름')
            field.entry.focus_force()
            a.update()
            field.entry.event_generate(keys)
            a.update()
            self.assertEqual(a.tab_title(0), name)

    def test_the_window_a_run_may_use(self):
        a, put = self.app, []
        with patch('app.select_screen', lambda app, mode, fn: fn(None, (0, 0), [(5, 5), (5, 5)])), \
                patch('window_scope.handle_at', lambda x, y: 1), \
                patch('window_scope.describe', lambda h: dict(title='가상 창', cls='Test', exe='test.exe')):
            a.pick_scope_window(put.append)
            self.assertEqual(put, [dict(kind='window', window=dict(title='가상 창', cls='Test', exe='test.exe'))])
            with patch('window_scope.describe', lambda h: dict(title='', cls='Progman', exe='explorer.exe')):
                a.pick_scope_window(put.append)
        self.assertEqual(len(put), 1, 'the desktop is no window')

    def test_schedule_window(self):
        win = self.opened(self.app.schedule_dialog)
        entry = self.entries(win)[0]
        entry.delete(0, 'end')
        entry.insert(0, '25:00')
        self.press(win, '추가')
        entry.delete(0, 'end')
        entry.insert(0, '9:30')
        self.press(win, '추가')
        self.press(win, '간격')
        self.press(win, '추가')
        self.press(win, '열 때')
        self.press(win, '추가')
        self.press(win, '저장')
        self.assertEqual([(q['kind'], q.get('time'), q.get('minutes')) for q in self.app.project['schedules']],
                         [('daily', '09:30', None), ('every', None, 30), ('open', None, None)])
        self.app.undo()
        self.assertFalse(self.app.project.get('schedules'))

    def test_new_capture_can_be_saved_and_run(self):
        """With one monitor the area's empty values made the project unusable."""
        from PIL import Image, ImageDraw
        picture = Image.new('RGB', (80, 40), '#2060C0')
        ImageDraw.Draw(picture).ellipse((10, 8, 34, 32), fill='white')
        one = [dict(rect=(0, 0, 1920, 1080), dpi=96, device='one')]
        with patch('desktop.monitors', lambda: one):
            self.fresh()
            self.app.edit_capture(picture, (100, 100, 80, 40))
            self.app.page.ok.invoke()
            self.app.update()
        self.assertEqual([s['kind'] for s in self.app.tab_steps], ['image'])
        core.validate(copy.deepcopy(self.app.project), ready=True)

    def test_keys_changed_to_a_plain_key(self):
        a = self.app
        self.fresh()
        s = a.add_keys(['q'], 'chord', repeat=2)
        a.add_keys(['q'], 'chord', replace=s)
        now = a.tab_steps[0]
        self.assertEqual((now['kind'], em.key_words(now), now['events']), ('key', 'Q 입력', []))
        a.add_keys(['q', 'e'], 'sequence', replace=now)
        self.assertEqual(em.key_words(a.tab_steps[0]), '[ Q ] → [ E ]')
        a.add_keys(['q'], 'chord', replace=a.tab_steps[0])
        self.assertEqual(qi.replace_keys(a.tab_steps[0])['keys'], ['q'])

    def test_off_group_is_not_switched_on_by_the_common_settings(self):
        a = self.app
        self.fresh()
        ids = [a.add_keys([k], 'chord')['id'] for k in 'qwe']
        a.edit(lambda: em.make_group(a.project, 0, ids[:2], 'A'))
        a.switch_group(a.tab_steps[0]['group'])
        a.inspector.bulk = dict(enabled=True)
        with patch.object(a, 'refuse') as said:
            a.inspector.apply_many(a.tab_steps[:2], [], [])
        self.assertEqual(([s['enabled'] for s in a.tab_steps], said.call_count), ([False, False, True], 1))

    def test_wait_before_several_steps_at_once(self):
        """The side said it could be changed there, and there was no such row (12-27)."""
        a = self.app
        self.fresh()
        ids = [a.add_keys([k], 'chord')['id'] for k in 'qw']
        a.sides['panel'] = True             # (this small window folds it)
        a.layout(force=True)
        self.addCleanup(lambda: (a.sides.pop('panel', None), a.layout(force=True)))
        a.select(ids)
        a.inspector.refresh(now=True)
        a.update()
        self.assertIn('tick before', a.inspector.named)
        a.inspector.bulk = dict(before=.5)
        a.inspector.apply_many(a.tab_steps[:2], [], [])
        self.assertEqual([s['before'] for s in a.tab_steps], [.5, .5])
        a.undo()
        self.assertEqual([s.get('before', 0) for s in a.tab_steps], [0, 0])

    def test_typed_number_is_kept_when_a_switch_is_clicked(self):
        a = self.app
        self.fresh()
        a.select([a.add_keys(['q'], 'chord')['id']])
        # At 200 % the 1200 px window is 'tight' and the panel rightly folds;
        # this test is about the panel's fields, so it opens the panel itself.
        a.sides['panel'] = True
        a.layout(force=True)
        self.addCleanup(lambda: (a.sides.pop('panel', None), a.layout(force=True)))
        a.inspector.refresh(now=True)
        a.update()
        field = next(w for w in self.all(a.inspector) if isinstance(w, t.Field) and w.var.get() in ('0', '0.0'))
        field.var.set('2')
        a.inspector.named['이 단계 실행'].invoke()
        a.update()
        s = a.tab_steps[0]
        self.assertEqual((s['enabled'], s['delay'] if 'delay' in s else s.get('before')), (False, 2))

    def test_mouse_window_is_back_after_esc(self):
        win = self.opened(self.app.mouse_dialog)
        self.entries(win)[0].insert('end', '7')
        with patch('screen_ui.select_screen', lambda app, mode, callback, cancelled: cancelled()):
            self.press(win, '화면에서 고르기')
        self.assertTrue(win.winfo_viewable())
        self.assertEqual(self.entries(win)[0].get(), '07')
        self.press(win, '취소')

    # -- found by reading the whole program (T133, 12-27) --------------------------------------
    def test_a_drag_is_picked_and_the_windows_come_back(self):
        win = self.opened(self.app.mouse_dialog)
        self.press(win, '드래그')
        with patch('screen_ui.select_screen', lambda app, mode, callback, cancelled: callback(None, (0, 0), [(1, 2), (30, 40)], path=[])):
            self.press(win, '화면에서 고르기')
        self.assertTrue(win.winfo_viewable())
        self.assertEqual([e.get() for e in self.entries(win)], ['1', '2', '30', '40'])
        self.press(win, '취소')

    def panel_field(self, now):
        a = self.app
        a.sides['panel'] = True
        a.layout(force=True)
        self.addCleanup(lambda: (a.sides.pop('panel', None), a.layout(force=True)))
        a.inspector.refresh(now=True)
        a.update()
        return next(w for w in self.all(a.inspector) if isinstance(w, t.Field) and w.var.get() == now)

    def test_numbers_typed_before_the_button_of_the_keys(self):
        a = self.app
        self.fresh()
        a.select([a.add_keys(['w'], 'chord', hold=3.)['id']])
        field = self.panel_field('3')
        self.press(a.inspector, '순서대로')
        field.var.set('2')
        self.press(a.inspector, '적용')
        self.assertEqual((a.tab_steps[0]['kind'], a.tab_steps[0]['seconds']), ('hold', 2))

    def test_a_name_typed_before_the_kind_of_file(self):
        a = self.app
        self.fresh()
        a.add_snap_step()
        s = a.tab_steps[0]
        a.select([s['id']])
        self.panel_field(s['snap'].get('name', '')).var.set('결과')
        menus = []
        with patch.object(a, 'popup_menu', lambda anchor, rows: menus.append(rows)):
            a.inspector.commit()
            next(w for w in self.all(a.inspector) if isinstance(w, tk.Button) and w.cget('text') == 'PNG').invoke()
        next(r for r in menus[0] if r[0] == 'JPG')[1]()
        self.assertEqual((a.tab_steps[0]['snap']['name'], a.tab_steps[0]['snap']['fmt']), ('결과', 'jpg'))

    def test_a_speed_chosen_while_it_runs_is_a_change(self):
        a = self.app
        self.fresh()
        a.dirty = False
        a.runner = mock.Mock()
        try:
            a.set_speed(1.5)
        finally:
            a.runner = None
        self.assertEqual((a.dirty, a.project['run_speed']), (True, 1.5))

    def test_between_a_picture_and_what_is_done_there(self):
        a = self.app
        self.fresh()
        node = dict(core.step('value_if'), var='n', children=[dict(core.step('key'), key='q')])
        a.insert(node)
        node = a.tab_steps[0]
        import node_make
        with patch.object(node_make, 'choose') as shown:
            a.add_from(node['id'], 'next', 0, 0, before=node['children'][0]['id'])
            a.add_from(node['id'], 'next', 0, 0)
        first, second = (c.args[1] for c in shown.call_args_list)
        self.assertTrue(first[0] is node['children'] and first[1] == 0)
        self.assertTrue(second[0] is a.tab_steps and second[1] == 1)

    def test_question(self):
        import dialogs
        import tkinter as tk
        seen = []

        def answer():
            win = next(w for w in self.app.winfo_children() if isinstance(w, tk.Toplevel) and w.title() == '나누기')
            entry = self.entries(win)[0]
            for text in ('0', 'x', '30'):
                entry.delete(0, 'end')
                entry.insert(0, text)
                self.press(win, '확인')
                seen.append(bool(win.winfo_exists()))
        self.app.after(50, answer)
        self.assertEqual(dialogs.ask(self.app, '나누기', '몇 %', 50, 1, 99, whole=True), 30)
        self.assertEqual(seen, [True, True, False])


class PreviewCopyTest(unittest.TestCase):
    def project(self):
        p = core.project()
        p['images']['pic'] = dict(name='pic', data='')
        p['steps'] = [step('image', 'i', image='pic', wait_forever=True, repeat_while_visible=True,
                           children=[step('click', 'c', source='i', configured_target=True), step('key', 'k', key='a')]),
                      step('loop', 'l', count=9, children=[step('delay', 'd')]), step('value_if', 'v', children=[step('key', 'w', key='b')])]
        p['workflow_repeats'] = 0
        return p

    def test_whole_preview_ends_and_leaves_the_project(self):
        p = self.project()
        kept = copy.deepcopy(p)
        view = pv.trial(p, 0)
        self.assertEqual(p, kept)
        self.assertEqual(view['workflow_repeats'], 1)
        self.assertFalse(any(s['repeat_while_visible'] for s in core.walk(view['steps'])))

    def test_a_preview_of_nodes_ends_when_each_ran_once(self):
        p = self.project()
        p['images']['pic']['data'] = core.encode_image(Image.effect_noise((40, 20), 60).convert('RGB'))
        p.update(board=True, steps=[step('image', 'i', image='pic'), step('image', 'j', image='pic'), step('image', 'off', image='pic', enabled=False)])
        run = pv.Trial(p, capture=lambda *_: None)
        self.assertEqual(run.over(), '')
        run.emit('step_done', 'i')
        self.assertEqual(run.over(), '')
        run.fresh -= pv.QUIET
        self.assertEqual(run.over(), '2번 노드가 찾는 이미지는 지금 화면에 없어요')
        run.emit('step_done', 'j')
        self.assertIn('노드마다 한 번씩', run.over())
        shown = Image.new('RGB', (300, 200))
        run.runner.latest = types.SimpleNamespace(image=shown, origin=(0, 0))
        run.runner.targets = [types.SimpleNamespace(acted_box=q) for q in (None, (100, 50, 80, 30))]
        run.output('configured_click', 140, 65)
        frame, seen = [run.events.queue[-1][1][n] for n in (3, 5)]
        self.assertIs(frame, shown)
        self.assertEqual(seen, dict(found=True, box=(100, 50, 80, 30)))

    def test_one_step_keeps_what_it_depends_on(self):
        view = pv.trial(self.project(), 0, one='k')
        self.assertEqual([s['id'] for s in core.walk(view['steps'])], ['i', 'k'])
        self.assertFalse(view['steps'][0]['wait_forever'])
        self.assertEqual(pv.trial(self.project(), 0, one='d')['steps'][0]['count'], 1)

    def test_refused(self):
        with self.assertRaises(pv.Refused):
            pv.trial(self.project(), 0, one='w')
        p = self.project()
        p['steps'][0]['enabled'] = False
        with self.assertRaises(pv.Refused):
            pv.trial(p, 0, one='k')

    def test_recorded_events_become_paths_clicks_and_keys(self):
        e = lambda **kw: ('event', kw, 'x')
        marks = [e(type='move', x=1, y=1), e(type='move', x=50, y=9), ('click', (5, 5)),
                 e(type='mouse', x=5, y=5, down=True), e(type='mouse', x=6, y=5, down=False),
                 e(type='key', key='q', down=True), e(type='key', key='e', down=True), e(type='key', key='q', down=False), e(type='key', key='e', down=False),
                 e(type='key', key='q', down=True), e(type='key', key='q', down=False)]
        self.assertEqual(pv.merge_events(marks), [('line', [(1, 1), (50, 9)]), ('click', (5, 5)), ('click', (6, 5)), ('keys', ['q', 'e']), ('keys', ['q'])])


if __name__ == '__main__':
    unittest.main()
