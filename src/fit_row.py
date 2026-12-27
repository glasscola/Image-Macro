"""A line of words and buttons in the room there is (12-26: in a window 995 wide,
with the settings open, buttons ended in the middle of a letter).

Words: one line that ends with '…' when it does not fit.
GiveWay: the buttons that do not fit go into a '더 보기' menu, in the order given."""
import tkinter as tk

import ui_theme as t


def pad_of(how):
    pad = how['padx']
    return sum(pad) if isinstance(pad, tuple) else 2 * int(pad)


def needs(box):
    """The width what is packed in a frame asks for now, before Tk has laid it out."""
    parts = box.pack_slaves()
    if not parts:
        return box.winfo_reqwidth()
    sizes, across = [], False
    for w in parts:
        how = w.pack_info()
        sizes.append(needs(w) + pad_of(how))
        across = across or how['side'] in ('left', 'right')
    return sum(sizes) if across else max(sizes)


def cut(text, room, width):
    """The text, or as much of it as fits before '…'. width(text): its pixels."""
    if width(text) <= room:
        return text
    lo, hi = 0, len(text)
    while lo < hi:                      # the longest beginning that fits
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if width(text[:mid].rstrip() + '…') <= room else (lo, mid - 1)
    return text[:lo].rstrip() + '…' if lo else '…'


class Words(tk.Label):
    """One line of words as wide as its place. cget('text') is always the whole of
    it; when it is cut, the whole is also told under the mouse."""

    def __init__(self, parent, text='', **look):
        self.whole = str(text)
        super().__init__(parent, **{'anchor': 'w', 'width': 1, 'text': self.line(), **look})
        self.bind('<Configure>', lambda _: self.fit(), add='+')
        t.Tip(self, lambda: self.whole if self.shown() != self.line() else '')

    def line(self):
        return ' '.join(self.whole.split('\n'))

    def shown(self):
        return super().cget('text')

    def cget(self, key):
        return self.whole if key == 'text' and hasattr(self, 'whole') else super().cget(key)
    __getitem__ = cget

    def configure(self, cnf=None, **kw):
        if 'text' in kw:
            self.whole = str(kw.pop('text'))
            self.fit()
        return super().configure(cnf, **kw) if cnf is not None or kw else None
    config = configure

    def fit(self):
        room, font = self.winfo_width() - t.px(4), super().cget('font')
        text = self.line()
        if room > t.px(8):              # it has its place already
            text = cut(text, room, lambda s: int(self.tk.call('font', 'measure', font, '-displayof', self._w, s)))
        if text != self.shown():
            super().configure(text=text)


class GiveWay:
    """order: which of the packed buttons goes first when there is no room.
    more: the packed '더 보기' button that then opens the menu of them."""

    def __init__(self, app, bar, order, more):
        self.app, self.bar, self.order, self.more, self.out = app, bar, order, more, []
        masters = {w.master for w in (*order, more)}
        self.beside = {m: m.pack_slaves() for m in masters}
        self.how = {w: w.pack_info() for w in (*order, more)}
        more.configure(command=lambda: app.popup_menu(more, self.entries()))
        self.show(more, False)

    def wide(self, w):
        return w.winfo_reqwidth() + pad_of(self.how[w])

    def fit(self, room):
        parts = (*self.order, self.more)
        need = needs(self.bar) + sum(-self.wide(w) if w.winfo_manager() else 0 for w in parts) + sum(self.wide(w) for w in self.order)
        out = []
        if need > room:
            need += self.wide(self.more)
            for w in self.order:
                if need <= room:
                    break
                out.append(w)
                need -= self.wide(w)
        self.out = out
        for w in self.order:
            self.show(w, w not in out)
        self.show(self.more, bool(out))

    def show(self, w, on):
        if on == bool(w.winfo_manager()):
            return
        if not on:
            w.pack_forget()
            return
        line = self.beside[w.master]
        after = next((q for q in line[line.index(w) + 1:] if q.winfo_exists() and q.winfo_manager()), None)
        w.pack(**self.how[w], **(dict(before=after) if after else {}))

    def entries(self):
        return [(w.cget('text'), w.run, str(w.cget('state')) == 'normal', False) for w in reversed(self.out)]
