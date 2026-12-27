"""The screen as Windows composes it, straight from the graphics card (DXGI desktop duplication).

A copy of the screen by BitBlt takes 35 to 60 ms on a 2880 x 1800 laptop; here a
new picture is there .3 ms after it is shown and read in about 5 ms, and when
nothing was drawn since the last reading that is known without reading at all
(12-25). Windows allows one per monitor and program: SCREENS, shared by all.

Anything this PC cannot do (a turned monitor, one of another kind of driver, a
remote session, colours that differ from the plain copy) raises OSError and the
plain copy is used as before (runtime_capture).
"""
import ctypes as C
import itertools
import threading
import time
import uuid
from ctypes import wintypes as W

import cv2
import numpy as np

P = C.c_void_p
NOT_FOUND, NOTHING_NEW = 0x887A0002, 0x887A0027
BGRA = 87
AGAIN, AT_MOST = 2., 60.     # s until it is tried again after it failed; twice as long each time
ALIKE = .5          # share of the screen that must look as the plain copy does


class Texture(C.Structure):
    _fields_ = [(n, W.UINT) for n in 'width height mips count format samples quality usage bind cpu misc'.split()]


class Mapped(C.Structure):
    _fields_ = [('data', P), ('row', W.UINT), ('depth', W.UINT)]


class FrameInfo(C.Structure):
    _fields_ = [('presented', C.c_longlong), ('mouse', C.c_longlong), ('accumulated', W.UINT), ('coalesced', W.BOOL),
                ('protected', W.BOOL), ('x', W.LONG), ('y', W.LONG), ('visible', W.BOOL), ('meta', W.UINT),
                ('shape', W.UINT)]


class OutputInfo(C.Structure):
    _fields_ = [('name', W.WCHAR * 32), ('rect', W.RECT), ('attached', W.BOOL), ('rotation', W.UINT), ('monitor', P)]


class DuplicationInfo(C.Structure):
    _fields_ = [('width', W.UINT), ('height', W.UINT), ('rate', W.UINT * 2), ('format', W.UINT), ('order', W.UINT),
                ('scaling', W.UINT), ('rotation', W.UINT), ('in_memory', W.BOOL)]


def guid(text):
    return (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


FACTORY = guid('770aae78-f26f-4dba-a829-253c83d1b387')
OUTPUT1 = guid('00cddea8-939b-4b83-a340-a685226666cc')
TEXTURE = guid('6f15aaf2-d208-4e89-9ab4-489535d34f9c')


def method(place, *types, result=C.c_long):
    """Method number `place` of a COM object, called as f(object, ...)."""
    kind = C.WINFUNCTYPE(result, P, *types)

    def f(thing, *args, ok=()):
        code = kind(C.cast(thing, C.POINTER(C.POINTER(P)))[0][place])(thing, *args)
        if result is C.c_long and code < 0 and code & 0xffffffff not in ok:
            raise OSError(f'screen copy {place}: {code & 0xffffffff:#x}')
        return code if code is None else code & 0xffffffff
    return f


query, release = method(0, P, P), method(2, result=W.ULONG)
adapter_at = method(12, W.UINT, P)                      # IDXGIFactory1
output_at = method(7, W.UINT, P)                        # IDXGIAdapter
describe = method(7, P)                                 # IDXGIOutput
duplicate = method(22, P, P)                            # IDXGIOutput1
kind_of, next_frame = method(7, P, result=None), method(8, W.UINT, P, P)    # IDXGIOutputDuplication
release_frame = method(14)
create_texture = method(5, P, P, P)                     # ID3D11Device
map_texture, unmap = method(14, P, W.UINT, W.UINT, W.UINT, P), method(15, P, W.UINT, result=None)
copy = method(47, P, P, result=None)                    # ID3D11DeviceContext


def each(get, parent):
    """What `parent` holds, one after another; the caller releases them."""
    n = 0
    while True:
        thing = P()
        if get(parent, n, C.byref(thing), ok=(NOT_FOUND,)) == NOT_FOUND:
            return
        yield thing
        n += 1


SERIAL = itertools.count()


class Output:
    """One monitor: `kept` is a copy of its newest picture the program can read."""
    def __init__(self, adapter, output, rect):
        self.rect, self.count, self.things, self.serial = rect, 0, [], next(SERIAL)
        try:
            device, self.context, first, self.source, self.kept = (P() for _ in range(5))
            create = C.WinDLL('d3d11').D3D11CreateDevice
            create.argtypes = [P, C.c_uint, P, C.c_uint, P, C.c_uint, C.c_uint, P, P, P]
            create.restype = C.c_long
            if create(adapter, 0, None, 0x20, None, 0, 7, C.byref(device), None, C.byref(self.context)) < 0:
                raise OSError('screen copy: no device')
            self.things += [device, self.context]
            query(output, OUTPUT1, C.byref(first))
            self.things.append(first)
            duplicate(first, device, C.byref(self.source))
            self.things.append(self.source)
            info = DuplicationInfo()
            kind_of(self.source, C.byref(info))
            self.size = rect[2] - rect[0], rect[3] - rect[1]
            if info.format != BGRA or info.rotation > 1 or (info.width, info.height) != self.size:
                raise OSError('screen copy: another kind of monitor')
            wanted = Texture(*self.size, 1, 1, BGRA, 1, 0, 3, 0, 0x20000, 0)
            create_texture(device, C.byref(wanted), None, C.byref(self.kept))
            self.things.append(self.kept)
        except OSError:
            self.close()
            raise

    def newest(self, wait=0):
        """Takes over what was drawn since the last time; count tells whether anything was."""
        info, thing = FrameInfo(), P()
        if next_frame(self.source, wait, C.byref(info), C.byref(thing), ok=(NOTHING_NEW,)) == NOTHING_NEW:
            return
        picture = P()
        try:
            if info.presented or not self.count:        # (else only the mouse pointer moved)
                query(thing, TEXTURE, C.byref(picture))
                copy(self.context, self.kept, picture)
                self.count += 1
        finally:
            for t in (picture, thing):
                if t:
                    release(t)
            release_frame(self.source)

    def put(self, rgb, left, top):
        """Its part of the area that begins at left, top."""
        x, y, x2, y2 = self.rect
        a, b, c, d = max(x, left), max(y, top), min(x2, left + rgb.shape[1]), min(y2, top + rgb.shape[0])
        if a >= c or b >= d:
            return
        at = Mapped()
        map_texture(self.context, self.kept, 0, 1, 0, C.byref(at))
        try:
            rows = np.ctypeslib.as_array(C.cast(at.data, C.POINTER(C.c_ubyte)), (self.size[1], at.row))
            part = rows[b - y:d - y, (a - x) * 4:(c - x) * 4]
            part = np.lib.stride_tricks.as_strided(part, (d - b, c - a, 4), (at.row, 4, 1))
            target = rgb[b - top:d - top, a - left:c - left]
            if target.shape == rgb.shape:
                cv2.cvtColor(part, cv2.COLOR_BGRA2RGB, dst=rgb)
            else:
                target[:] = cv2.cvtColor(part, cv2.COLOR_BGRA2RGB)
        finally:
            unmap(self.context, self.kept, 0)

    def close(self):
        while self.things:
            release(self.things.pop())


def layout():
    """Where the monitors are, and how many: another answer, and everything is opened anew."""
    ask = C.windll.user32.GetSystemMetrics
    return tuple(ask(n) for n in (76, 77, 78, 79, 80))


class Screens:
    def __init__(self):
        self.lock = threading.RLock()
        self.outputs, self.at, self.users = [], None, 0
        self.again, self.pause = 0., AGAIN

    def join(self):
        with self.lock:
            self.users += 1

    def leave(self):
        with self.lock:
            self.users -= 1
            if self.users <= 0:
                self.users = 0
                self._close()

    def _close(self):
        while self.outputs:
            self.outputs.pop().close()

    def _open(self):
        self.at = layout()
        factory = P()
        make = C.WinDLL('dxgi').CreateDXGIFactory1
        make.argtypes, make.restype = [P, P], C.c_long
        if make(FACTORY, C.byref(factory)) < 0:
            raise OSError('screen copy: no factory')
        try:
            for adapter in each(adapter_at, factory):
                try:
                    for output in each(output_at, adapter):
                        try:
                            info = OutputInfo()
                            describe(output, C.byref(info))
                            r = info.rect
                            if info.attached:
                                self.outputs.append(Output(adapter, output, (r.left, r.top, r.right, r.bottom)))
                        finally:
                            release(output)
                finally:
                    release(adapter)
        finally:
            release(factory)
        if len(self.outputs) != self.at[4]:
            raise OSError('screen copy: a monitor is missing')
        for output in self.outputs:
            self._check(output)

    def _check(self, output):
        """The first picture must be there and look as the plain copy does (not so with HDR colours)."""
        from desktop_capture import capture_rectangle
        x, y, x2, y2 = output.rect
        for _ in range(4):
            output.newest(100)
            if output.count:
                plain = capture_rectangle(x, y, x2 - x, y2 - y, include_layered=False).pixels[::8, ::8].astype(int)
                rgb = np.zeros((y2 - y, x2 - x, 3), np.uint8)
                output.put(rgb, x, y)
                if (np.abs(rgb[::8, ::8] - plain).max(2) <= 6).mean() >= ALIKE:
                    return
        raise OSError('screen copy: not the colours of the screen')

    def read(self, rect, known=None, spare=None):
        """(mark, pixels): the area as it is now; pixels None when nothing was
        drawn since the reading that gave the mark `known`."""
        x, y, width, height = rect
        if width <= 0 or height <= 0:
            raise ValueError('캡처 크기가 올바르지 않아요.')
        with self.lock:
            if time.monotonic() < self.again:
                raise OSError('screen copy: not now')
            try:
                if self.outputs and self.at != layout():
                    self._close()
                if not self.outputs:
                    self._open()
                    self.pause = AGAIN
                mine = [o for o in self.outputs if o.rect[0] < x + width and o.rect[2] > x
                        and o.rect[1] < y + height and o.rect[3] > y]
                for output in mine:
                    output.newest()
                mark = (rect, *((o.serial, o.count) for o in mine))
                if mark == known:
                    return mark, None
                if spare is None or spare.shape != (height, width, 3):
                    spare = np.zeros((height, width, 3), np.uint8)
                elif len(mine) != 1:
                    spare[:] = 0
                for output in mine:
                    output.put(spare, x, y)
                return mark, spare
            except OSError:
                self._close()
                self.again, self.pause = time.monotonic() + self.pause, min(AT_MOST, self.pause * 2)
                raise


SCREENS = Screens()


class ScreenReader:
    """One reader's last picture: the very same image object again as long as its area looks the same."""
    def __init__(self):
        self.mark = self.image = self.spare = None
        self.joined = False

    def read(self, rect):
        from screen_image import ScreenImage
        if not self.joined:
            self.joined = True
            SCREENS.join()
        spare, self.spare = self.spare, None
        mark, rgb = SCREENS.read(rect, self.mark, spare)
        same = self.mark is not None and self.mark[0] == mark[0] and self.image.pixels is not None
        self.mark = mark
        if rgb is None:
            self.spare = spare
            return self.image
        if same and np.array_equal(rgb[::64], self.image.pixels[::64]) and np.array_equal(rgb, self.image.pixels):
            self.spare = rgb
            return self.image
        self.image = ScreenImage(rgb)
        return self.image

    def close(self):
        self.mark = self.image = self.spare = None
        if self.joined:
            self.joined = False
            SCREENS.leave()
