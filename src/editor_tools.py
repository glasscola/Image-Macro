"""What the settings panel, the pages and the menus ask of the app: reading
the screen without the editor in it, search areas, cut-outs, the picture
picker, how a tab runs (mixed into App)."""
import copy
import threading
import tkinter as tk

import numpy as np

import combo
import core
import desktop
import editor_model as em
import loop_end
import masks
import message_box as messagebox
import search_scope as scope
import tiles
import ui_theme as t
import word_reader
from editor_menu import open_editor_menu
from error_report import report
from macro_tabs import tab_count, tab_steps
from screen_ui import exclude, hide, select_screen
from words import CANNOT, after


class EditorTools:
    busy = ''
    busy_stop = None          # ends what keeps the editor busy

    # -- the screen without this window -------------------------------------------------
    def keep_out(self, on):
        """Keep the editor out of screen captures. False: Windows cannot."""
        try:
            return exclude(self, on)
        except (OSError, tk.TclError):
            return False

    def set_busy(self, note, stop=None):
        before, self.busy, self.busy_stop = self.busy, note, stop
        if note:
            self.status.configure(text=note)
            if not self.moving.winfo_manager():
                self.moving.pack(side='left', padx=(t.px(22), 0), before=self.status)
            self.moving.start()
        else:
            self.moving.stop()
            self.moving.pack_forget()
            if before and self.status.cget('text') == before:
                self.status.configure(text='준비')
        self.update_header()
        self.paint_bar()

    def off_screen(self, work, done, note='화면을 확인하는 중'):
        """work() on another thread while the editor is not in captures (it
        stays in place, or hides where Windows cannot leave it out), then
        done(result, error) here."""
        if not self.editable():
            return False
        hidden = not self.keep_out(True)
        if hidden:
            hide(self)
        self.set_busy(note)
        out = {}

        def run():
            try:
                out['result'] = work()
            except Exception as error:
                out['error'] = error
        worker = threading.Thread(target=run, daemon=True, name='Image Macro screen check')

        def wait():
            if worker.is_alive():
                self.after(40, wait)
                return
            self.keep_out(False)
            if hidden:
                self.deiconify()
            self.set_busy('')
            done(out.get('result'), out.get('error'))

        def start():
            worker.start()
            wait()
        self.after(250 if hidden else 90, start)
        return True

    def read_screen(self):
        """(picture, origin) of every monitor. Not on the window's thread
        while the editor is visible."""
        runner = core.Runner(core.project(), lambda *_: None, output=lambda *_: None)
        return runner.capture(None), desktop.bounds()[:2]

    def test_step(self, s):
        """Search the screen once for this step's image and show where."""
        import time
        project = copy.deepcopy(self.project)
        s = copy.deepcopy(s)

        def work():
            runner = core.Runner(project, lambda *_: None, output=lambda *_: None, validated=True)
            began = time.perf_counter()
            result = runner.probe(s, budget=8)
            return dict(result=result, ms=round((time.perf_counter() - began) * 1000), frame=runner.last_frame, origin=runner.last_origin)
        self.off_screen(work, lambda out, error: self.show_test_result(dict(error=error) if error else out))

    # -- menus and pickers ---------------------------------------------------------------
    def popup_menu(self, anchor, entries):
        return open_editor_menu(self, anchor, entries)

    def new_keys(self, at=None):
        self.key_dialog(at=at)

    def choose_asset(self, s, field):
        self.library_pick('이미지 선택', lambda uid: self.change(s, **{field: uid}))

    def start_empty(self, kind=None):
        """The editor instead of the first screen; kind: what is begun
        ('keys', 'image', 'nodes'; start_page.WORKS)."""
        self.at_start = False
        if kind and not self.tab_steps:
            for key in ('board', 'card_failure'):
                self.tab_options.pop(key, None)
            if kind == 'nodes':
                self.tab_options.update(board=True, card_failure='skip_run')
            self.make_kind(self.tab_key(), kind)
        self.render()

    # -- where to look --------------------------------------------------------------------
    def scope_choices(self, rows, choose):
        """Menu lines; choose(name, values of search_scope.apply)."""
        try:
            displays = desktop.monitors()
        except Exception:
            displays = []
        now = (scope.mode(rows[0]), rows[0].get('monitor')) if rows else (None, None)
        out = [('전체 화면', lambda: choose('전체 화면', dict(kind='all')), True, now[0] == 'all')]
        if len(displays) > 1:
            for m in scope.ordered(displays):
                name = scope.monitor_name(m['device'])
                out.append((f'{name} · {m["rect"][2]}×{m["rect"][3]}',
                            lambda d=m['device'], n=name: choose(n, dict(kind='monitor', monitor=d)), True, now == ('monitor', m['device'])))
        if any(s.get('window') for s in rows):
            out.append(('캡처한 창 안', lambda: choose('창 안', dict(kind='window')), True, now[0] == 'window'))
        out.append(('찾을 곳 직접 그리기…', lambda: select_screen(
            self, 'image', lambda _, roi: choose('그린 곳', dict(kind='rect', roi=list(roi)))), True, now[0] == 'rect'))
        return out

    def scope_entries(self, steps, tab=False):
        ids = [s['id'] for s in steps]
        if tab:
            chosen = self.tab_options.get('search_scope') or {}
            found = [s for s in core.walk(self.tab_steps) if s['kind'] in scope.SEARCH_KINDS]
            look = dict(window=next((s['window'] for s in found if s.get('window')), None), monitor=chosen.get('monitor'),
                        roi=chosen.get('roi'), window_scope=chosen.get('kind') == 'window')
            return self.scope_choices([look], lambda _, v: self.set_scope([], tab=True, **v))

        def choose(_, values):
            entries = em.index(self.tab_steps)
            self.set_scope([entries[u].step for u in ids if u in entries], **values)
        rows = self.scope_choices(steps, choose)
        if len(steps) == 1 and scope.mode(steps[0]) != 'all':
            rows.append(('범위 보기 (1초)', lambda: self.show_scope(steps[0]), True, False))
        return rows

    def choose_scope(self, steps, tab=False):
        open_editor_menu(self, self.focus_get() or self, self.scope_entries(steps, tab))

    def show_scope(self, s):
        from scope_ui import flash
        try:
            rect = self.scope_rect(s)
        except Exception:
            rect = None
        if rect:
            flash(self, rect)
        else:
            self.refuse('지금 화면에서 범위를 찾을 수 없어요. 창이 열려 있는지 확인하세요.')

    def set_scope(self, steps, kind, *, monitor=None, roi=None, tab=False):
        outside = [0]
        ids = [s['id'] for s in steps]

        def fn():
            if tab:
                rows = [s for s in core.walk(self.tab_steps) if s['kind'] in scope.SEARCH_KINDS]
                self.tab_options['search_scope'] = dict(kind=kind, monitor=monitor, roi=roi)
            else:
                entries = em.index(self.tab_steps)
                rows = [entries[u].step for u in ids]
            outside[0] = self.apply_scope(rows, kind, monitor, roi)
        if self.edit(fn) and outside[0]:
            messagebox.showwarning('찾을 범위', f'등록한 이미지 {outside[0]}개가 이 범위 밖에 있어요.\n'
                                   '그 화면에서는 찾지 못할 수 있으니 범위를 다시 확인하세요.', parent=self)

    def apply_scope(self, steps, kind, monitor=None, roi=None):
        """Returns how many pictures were captured outside the new area."""
        from window_scope import window_rect
        outside = 0
        for s in steps:
            if kind == 'window' and not s.get('window'):
                scope.apply(s, 'all')
                continue
            now = window_rect(s['window']) if s.get('window') else None
            scope.apply(s, kind, monitor=monitor, roi=roi, window_rect=now)
            entry = self.project['images'].get(s.get('image'), {})
            capture, was = entry.get('capture_rect'), entry.get('capture_window')
            if kind == 'window':            # it was captured in that window, wherever that is now
                continue
            if capture and was and now:     # the window went elsewhere since, and the picture with it (12-27)
                capture = [capture[0] + now[0] - was[0], capture[1] + now[1] - was[1], *capture[2:]]
            try:
                rect = self.scope_rect(s)
            except Exception:
                rect = None
            outside += bool(capture and rect is not None and not scope.contains(rect, capture))
        return outside

    # -- background removed ------------------------------------------------------------------
    CUT = ('mask', 'mask_source', 'alpha')

    def behind(self, work, note):
        """The result of work(), done on another thread while the window stays
        alive: the note and the moving bar show, nothing can be changed."""
        out, ready = {}, tk.BooleanVar(self, False)

        def run():
            try:
                out['result'] = work()
            except Exception as error:
                out['error'] = error
        worker = threading.Thread(target=run, daemon=True, name='Image Macro work')

        def wait():
            if worker.is_alive():
                self.after(40, wait)
            else:
                ready.set(True)
        self.set_busy(note)
        worker.start()
        self.after(20, wait)
        self.waits_for = ready
        try:
            self.wait_variable(ready)
        finally:
            self.waits_for = None
        if self.destroying:
            raise SystemExit            # closed meanwhile: nothing is shown any more
        self.set_busy('')
        if 'error' in out:
            raise out['error']
        return out['result']

    def cut_fields(self, uid, on, made=None):
        """The entry's fields with its background removed or not. A cut-out
        made by hand comes back as it was when switched on again."""
        asset = self.project['images'][uid]
        kept = self.__dict__.setdefault('kept_cuts', {})
        key = hash(asset['data'])
        if not on:
            if asset.get('mask') or asset.get('alpha'):
                kept[key] = {k: asset[k] for k in self.CUT if k in asset}
            return {}
        if asset.get('mask') or asset.get('alpha'):
            return {k: asset[k] for k in self.CUT if k in asset}
        if key in kept:
            return kept[key]
        mask = made[key] if made and key in made else masks.cut(core.decode_image(asset['data']))
        mask = mask and masks.closer(mask, crop=False)[1]
        return dict(mask=core.encode_mask(mask), mask_source='manual') if mask is not None and not masks.problem(mask) else None

    def put_cut(self, asset, fields):
        for k in self.CUT:
            asset.pop(k, None)
        asset.update(fields)
        core.describe_asset(asset)

    def prepare_cutouts(self, steps, on):
        images = self.project['images']
        uids = {s['image'] for s in steps if s['image'] in images}
        kept, made = self.__dict__.setdefault('kept_cuts', {}), {}
        todo = {hash(images[u]['data']): images[u]['data'] for u in uids if on and not images[u].get('mask') and not images[u].get('alpha')}
        todo = {key: data for key, data in todo.items() if key not in kept}
        if todo:
            made = self.behind(lambda: {key: masks.cut(core.decode_image(data)) for key, data in todo.items()},
                               f'이미지 {len(todo)}개의 배경을 지우는 중')
        out = {u: self.cut_fields(u, on, made) for u in uids}
        if on and any(v is None for v in out.values()):
            n = sum(v is None for v in out.values())
            if not messagebox.askyesno('배경 지우기', f'이미지 {n}개에서는 지울 배경을 찾지 못했어요.\n나머지에만 적용할까요?', parent=self, yes='나머지에 적용'):
                return None
        return {u: v for u, v in out.items() if v is not None}

    def apply_cutouts(self, steps, made, _on):
        """Pictures other steps also use are copied: those stay as they are."""
        chosen = {s['id'] for s in steps}
        for uid, fields in made.items():
            mine = [s for s in steps if s['image'] == uid]
            asset = self.project['images'][uid]
            if {k: asset[k] for k in self.CUT if k in asset} == fields:
                continue
            if any(u['id'] not in chosen for _, u, _ in em.usage(self.project, uid)):
                copied = em.own_image(self.project, mine[0])
                for s in mine[1:]:
                    s['image'] = copied
                uid = copied
            self.put_cut(self.project['images'][uid], fields)

    def set_strict(self, s, on):
        def fn(asset):
            asset.pop('strict', None)
            if on:
                asset['strict'] = True
        if not self.share_image(s, fn):
            self.inspector.refresh()

    def similar_pairs(self, ids, done):
        """Pairs of these pictures that look alike; checked once for each set
        in the background, done() is called when it is known."""
        kept = self.__dict__.setdefault('pairs_known', {})
        images = self.project['images']
        key = frozenset((u, hash(images[u]['data'])) for u in ids)
        if key in kept:
            return kept[key] or ()
        if len(kept) > 60:
            kept.clear()
        kept[key] = None

        def known(found):
            kept[key] = found
            if found:
                done()
        self.look_alikes(ids, known)
        return ()

    def look_alikes(self, ids, done, only=None):
        """done([(image, image)]) of these that look alike, found on another thread."""
        import image_advice
        images = self.project['images']
        part = dict(core.project(), images={u: images[u] for u in ids},
                    steps=[dict(core.step('image'), image=u) for u in ids])
        out = {}

        def work():
            try:
                out['found'] = [(a['a'], a['b']) for a in image_advice.conflicts(part, only=only)]
            except Exception:
                out['found'] = []
        worker = threading.Thread(target=work, daemon=True, name='Image Macro look-alikes')
        worker.start()

        def wait():
            if worker.is_alive():
                self.after(80, wait)
                return
            done(out['found'])
        self.after(60, wait)

    def warn_alike(self, uid):
        """12-24: a new picture that another one of this work looks like is told
        right away; nobody has to look for a check in a menu."""
        images = self.project['images']
        ids = sorted({s['image'] for s in core.walk(self.tab_steps) if s.get('image') in images})[:80]
        if uid not in images or not ids or ids == [uid]:
            return

        def done(found):
            if found and uid in self.project['images'] and not self.runner:
                other = next(u for u in found[0] if u != uid)
                a, b = self.image_name(uid), self.image_name(other)
                self.refuse(f'‘{a}’{after(a, "은", "는")} ‘{b}’{after(b, "과", "와")} 비슷해서 헷갈릴 수 있어요. '
                            '옆의 글자까지 넓게 캡처하면 좋아요.')
        self.look_alikes(sorted({uid, *ids}), done, only=uid)

    # -- one step, more ways ------------------------------------------------------------------
    def capture_watch(self, s):
        """One more picture that ends the repeat."""
        def picked(image, roi):
            name = self.name_of(image, '반복을 끝낼 이미지')
            self.edit(lambda: self.put_watch(s, self.asset(image, name, roi)))
        select_screen(self, 'image', picked)

    def name_of(self, image, instead):
        """What is written in a picture that was just captured, else these words; with a number where another has it."""
        name = self.behind(lambda: word_reader.name(np.asarray(image.convert('RGB'))), '그림의 글자를 읽는 중')
        return word_reader.not_taken(name or instead, {a.get('name') for a in self.project['images'].values()})

    def put_watch(self, s, uid):
        """(inside an edit)"""
        step = self.step_of(s['id'])[1]
        kind, pictures, match = loop_end.read(step) or ('appear', [], 'all')
        if uid in pictures:
            raise ValueError('이미 넣은 이미지예요.')
        if len(pictures) >= combo.MAX_CONDITIONS:
            raise ValueError(f'이미지는 {combo.MAX_CONDITIONS}개까지 넣을 수 있어요.')
        loop_end.write(step, kind if kind in loop_end.STATES else 'appear', pictures + [uid], match)

    def add_watch(self, s, anchor):
        """Where the next picture that ends the repeat comes from."""
        def put(uid):
            return self.edit(lambda: self.put_watch(s, uid))

        def files():
            old = set(self.project['images'])
            self.register_images_only()
            for uid in [u for u in self.project['images'] if u not in old]:
                put(uid)
        rows = [('이미지 캡처', '화면에서 볼 부분을 둘러싸요', 'capture', lambda: self.capture_watch(s)),
                ('이미지 파일 열기', '저장해 둔 그림을 불러와요', 'file', files)]
        if self.has_pictures():
            rows.append(('저장된 이미지', '작업이나 라이브러리에서 골라요', 'library', lambda: self.library_pick('반복을 끝낼 이미지', put)))
        tiles.open_tiles(self, [('반복을 끝낼 이미지', rows)], anchor=anchor)

    def set_loop_end(self, s, kind, pictures=None, match=None):
        """Another ending, or other pictures for it."""
        def fn():
            step = self.step_of(s['id'])[1]
            said = loop_end.read(step)
            kept = said[1] if said else loop_end.images(step)
            loop_end.write(step, kind, kept if pictures is None else pictures, match or (said[2] if said else 'all'))
        self.edit(fn)

    def click_by_image(self, s):
        """A recorded click becomes: find this picture, click it."""
        def picked(image, roi):
            def fn():
                step = self.step_of(s['id'])[1]
                button = next((e['button'] for e in step['events'] if e['type'] == 'mouse'), 'left')
                step.update(kind='image', name=core.KINDS['image'], image=self.asset(image, '클릭할 대상', roi), wait_forever=True,
                            image_action='click', button=button, events=[])
                step.pop('preview', None)
                core.expand_image_clicks(self.project)
            self.edit(fn)
        select_screen(self, 'image', picked)

    def pick_place(self, s):
        select_screen(self, 'point', lambda _f, _o, points, *_: self.change(s, x=int(points[0][0]), y=int(points[0][1])))

    def record_again(self, uid):
        """New input in the place of this step; the old one goes when
        something was recorded."""
        e = em.index(self.tab_steps).get(uid)
        if e and self.editable():
            self.record_instead = uid
            self.toggle_record((e.items, e.pos + 1))

    def test_one(self, uid):
        self.open_preview(one=uid)

    def toggle_preview(self):
        if self.page_name() == 'preview':
            self.leave_page()
        else:
            self.open_preview()

    def open_preview(self, ids=None, one=None):
        """The whole tab, some steps, or one step, without any input."""
        from preview_page import PreviewPage
        if not self.editable() or not self.inspector.commit():
            return
        if self.page_name() == 'preview':
            self.page.start(ids, one)
            return
        if self.leave_page():
            page = PreviewPage(self.page_box, self)
            self.open_page(page)
            page.start(ids, one)

    # -- how a tab runs ----------------------------------------------------------------------------
    def save_cycles(self, count, reappear=False):
        self.edit(lambda: self.tab_options.update(workflow_repeats=count, repeat_on_reappear=reappear))

    def save_priority(self, value):
        def fn():
            self.tab_options.pop('input_priority', None)
            if value != 5:
                self.tab_options['input_priority'] = value
        self.edit(fn)

    # -- checks before a run -------------------------------------------------------------------------
    def ready_to_run(self, tabs, project=None):
        """False (and shows the step) when something in it cannot run."""
        project = self.project if project is None else project
        bad, notices = em.preflight(project, tabs)
        if not bad and self.settings.get('mouse_mode') == 'manual':
            # v69: a step the nodes' own mice cannot do is told before the
            # run, not in the middle of it.
            import node_mouse
            for index in tabs:
                found = node_mouse.first_impossible(tab_steps(project, index))
                if found is not None:
                    bad = [(index, *found)]
                    break
        if not bad:
            for _, _, text in notices[:5]:
                self.event('log', '실행 전 안내 · ' + text)
            return True
        tab, uid, text = bad[0]
        if uid is not None:
            self.go_to(tab, uid)
        more = f' (외 {len(bad) - 1}개)' if len(bad) > 1 else ''
        self.refuse(f'{CANNOT} · {text}{more}')
        return False

    def drop_changes(self, where, error):
        messagebox.showerror(where, report(where, error), parent=self)

    def count_steps(self):
        return sum(len(list(core.walk(tab_steps(self.project, i)))) for i in range(tab_count(self.project)))
