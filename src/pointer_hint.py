"""What to do now, said right beside the pointer while a place on the screen is
being chosen (screen_ui.select_screen): that is where the eye is. It follows
the pointer, turns to the other side at the edge of a screen and is gone while
the button is held. The picture of the screen was taken before, so it never
gets into a capture."""
import ui_theme as t

END = 'Esc 취소'
LET_GO = '놓으면 끝나요 · ' + END
WORDS = {                   # select_screen's mode: (what to do, how it ends)
    'image': ('찾을 부분을 끌어서 둘러싸세요', END),
    'point': ('누를 곳을 한 번 클릭하세요', END),
    'field': ('키를 받을 글자 칸을 한 번 클릭하세요', '칸이 없으면 빈 곳 · ' + END),
    'drag': ('왼쪽 버튼을 누른 채 끌어 옮기세요', LET_GO),
    'path': ('왼쪽 버튼을 누른 채 길을 그리세요', LET_GO),
    'spot': ('휠을 굴릴 곳을 한 번 클릭하세요', END),
    'window': ('쓸 창을 한 번 클릭하세요', END)}
AWAY = 22                   # from the pointer to the bubble


def place(at, size, screens, away):
    """The bubble's upper left corner: below right of the pointer, or on the
    other side where the screen the pointer is on would end."""
    (x, y), (w, h) = at, size
    x0, y0, x1, y1 = next((s for s in screens if s[0] <= x < s[2] and s[1] <= y < s[3]), screens[0])
    left = x + away if x + away + w <= x1 else x - away - w
    top = y + away if y + away + h <= y1 else y - away - h
    return max(x0, min(left, x1 - w)), max(y0, min(top, y1 - h))


class Hint:
    def __init__(self, canvas, mode, screens):
        """screens: (x0, y0, x1, y1) of each, as the canvas counts."""
        self.canvas, self.screens = canvas, screens
        p, (first, second) = t.px, WORDS[mode]
        self.text = canvas.create_text(p(14), p(10), text=first, anchor='nw', font=t.font(15, True), fill=t.ON_DARK, tags='hint')
        below = canvas.bbox(self.text)[3] + p(3)
        canvas.create_text(p(14), below, text=second, anchor='nw', font=t.font(13), fill=t.ON_DARK, tags='hint')
        x0, y0, x1, y1 = canvas.bbox('hint')
        self.size = x1 - x0 + p(28), y1 - y0 + p(20)
        self.picture = t.round_rect(*self.size, 8, t.NOTE_BG, back=None)
        self.ground = canvas.create_image(0, 0, anchor='nw', image=self.picture, tags='hint')
        canvas.tag_lower(self.ground, self.text)
        self.at = 0, 0

    def follow(self, x, y):
        left, top = place((x, y), self.size, self.screens, t.px(AWAY))
        self.canvas.move('hint', left - self.at[0], top - self.at[1])
        self.at = left, top
        self.canvas.itemconfigure('hint', state='normal')
        self.canvas.tag_raise('hint')

    def hide(self):
        self.canvas.itemconfigure('hint', state='hidden')
