"""Run independent workflows over one desktop capture session and input gate."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from time import monotonic
import weakref

import core
import watch_board
from desktop import bounds
from macro_tabs import tab_project
from runtime_capture import RuntimeCapture
from error_report import report


from input_gate import InputGate, WindowGates  # noqa: E402  (moved, 12-22)


class SharedCapture:
    def __init__(self, common_roi=None):
        self.capture = RuntimeCapture()
        self.common_roi = common_roi
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Image Macro capture')
        self.rect = self.frame = None
        self.crops = {}
        self.sampled = float('-inf')

    def read(self, roi, fallback):
        return self.worker.submit(self._read, roi, fallback).result()

    def _read(self, roi, fallback):
        # For projects that all watch one region, keep the native ROI fast path.
        scope = self.common_roi if roi is not None and tuple(roi) == self.common_roi else None
        layout = bounds()
        rect = scope or layout
        if rect != self.rect or monotonic() - self.sampled >= .012:
            frame = self.capture.read(scope, fallback)
            if frame.size != tuple(rect[2:]) or bounds() != layout:
                raise core.CaptureError('화면 배치 변경 중 · 캡처를 다시 확인해요')
            if self.frame is not frame or self.rect != rect:
                self.crops.clear()
            self.rect, self.frame, self.sampled = rect, frame, monotonic()
        if roi is None or scope is not None:
            return self.frame
        key = tuple(roi)
        if key not in self.crops:
            x, y, width, height = key
            left, top = x - rect[0], y - rect[1]
            if len(self.crops) >= 8:
                self.crops.clear()
            crop = self.frame.crop((left, top, left + width, top + height))
            self.crops[key] = crop
        return self.crops[key]

    def confirm(self, roi, fallback):
        return self.worker.submit(self.capture.confirm, roi, fallback).result()

    def close(self):
        try:
            self.worker.submit(self.capture.close).result()
        finally:
            self.worker.shutdown()
            self.frame = None
            self.crops.clear()


class StopAll(Event):
    """The stop of every tab. Each tab has its own besides: a node work that ended with an error set the shared one, and
    the other tabs stopped with it (T131)."""

    def __init__(self):
        super().__init__()
        self.tabs = []

    def one(self):
        self.tabs.append(Event())
        return self.tabs[-1]

    def set(self):
        super().set()
        for tab in self.tabs:
            tab.set()


class ParallelRun:
    def __init__(self, project, indices, emit, *, editor_at,
                 capture=None, output=None, manual=False):
        core.validate(project)
        self.emit = emit
        self.cancel = StopAll()
        self.paused = Event()
        self.states = {}
        self.runners = {}
        views = {index: tab_project(project, index) for index in indices}
        scopes = {tuple(step['roi']) if step['roi'] else None
                  for view in views.values() for step in core.walk(view['steps'])
                  if step['image'] or step['watch']}
        common_roi = next(iter(scopes)) if len(scopes) == 1 else None
        self.capture = SharedCapture(common_roi) if capture is None else None
        manual = manual and output is None
        gate = WindowGates() if manual else InputGate()      # v69: a line per window, or one for the real mouse
        # The tabs reach this run through a weak reference (12-22, T70): with
        # a plain closure each tab's emit held the run and the run held its
        # tabs, so a finished two-tab run and both tabs' screens stayed until
        # Python's full collection ran (piled up over stops and starts).
        me = weakref.ref(self)

        def emit_for(index):
            def emit(kind, value):
                run = me()
                if run is not None:
                    run.event(index, kind, value)
            return emit
        try:
            for index, view in views.items():
                keys = {key for step in core.walk(view['steps']) for key in core.step_images(step)}
                view['images'] = {key: value for key, value in project['images'].items() if key in keys}
                runner = watch_board.make_runner(view, emit_for(index),
                                     capture, output, editor_at=editor_at,
                                     shared_capture=self.capture, input_gate=gate, validated=True, manual=manual)
                runner.cancel = self.cancel.one()
                runner.paused = self.paused
                self.runners[index] = runner
                if manual:
                    runner.mouse_tag = f'{index + 1}-'
                    runner.input.label = runner.mouse_tag + '1'
            self.join_boards()
        except Exception:
            if self.capture is not None:
                self.capture.close()
            raise

    def join_boards(self):
        """v69: the watch boards of all tabs know each other's places and
        clicks: one button is clicked by the first node to take it, whatever
        tab it is in, and a place one node works on is nobody else's."""
        boards = [r for r in self.runners.values() if isinstance(r, watch_board.BoardRunner)]
        if len(boards) < 2:
            return
        lock, places, starts, clicked, waits, places_lock = Lock(), {}, {}, {}, {}, Lock()
        for board in boards:
            board.take_lock = lock
            board.places, board.starts, board.clicked, board.waits, board.places_lock = places, starts, clicked, waits, places_lock
            board.peers = [weakref.proxy(b) for b in boards if b is not board]

    def set_speed(self, speed):
        for runner in self.runners.values():
            runner.set_speed(speed)

    def event(self, index, kind, value):
        if kind == 'state':
            self.states[index] = value
        if kind != 'done':
            self.emit('tab_event', (index, kind, value))

    def run(self):
        failed = False
        try:
            with ThreadPoolExecutor(max_workers=len(self.runners), thread_name_prefix='Image Macro tab') as workers:
                futures = []
                try:
                    for runner in self.runners.values():
                        futures.append(workers.submit(runner.run))
                    for future in futures:
                        future.result()
                except Exception:
                    self.cancel.set()
                    raise
        except Exception as error:
            self.emit('log', f'탭 실행 오류 · {report("탭 실행", error)}')
            failed = True
        finally:
            self.close()
            state = ('오류' if failed or '오류' in self.states.values() else
                     '정지됨' if self.cancel.is_set() or '정지됨' in self.states.values() else '완료')
            self.emit('state', state)
            self.emit('done', None)

    def close(self):
        if self.capture is not None:
            try:
                self.capture.close()
            except Exception as error:
                self.emit('log', f'공유 캡처 정리 오류 · {report("공유 캡처 정리", error)}')
            finally:
                self.capture = None
