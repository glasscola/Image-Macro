"""Korean endings that follow a name of the user's own ('저장'을, '확인 단추'를): never '을(를)' on the screen."""
import re

DIGIT = (1, 8, 0, 1, 0, 0, 1, 8, 8, 0)          # how 영 일 이 삼 사 오 육 칠 팔 구 end: 0 open, 8 with ㄹ, 1 with another
LETTER = {'l': 8, 'm': 1, 'n': 1, 'r': 8}       # 엘 엠 엔 알; every other letter's name ends open

CANNOT = '실행할 수 없어요'        # how the line below begins when a work is not ready to run


def ending(word):
    """How the word ends when it is said: 0 open, 8 with ㄹ, 1 with another final. None: cannot be told."""
    kept = re.sub(r'\([^()]*\)\s*$', '', str(word))
    last = next((c for c in reversed(kept) if c.isalnum()), '')
    if '가' <= last <= '힣':
        final = (ord(last) - 0xAC00) % 28
        return final if final in (0, 8) else 1
    if last in '0123456789' and last:
        whole = re.search(r'(\d+)\D*$', kept)
        return 1 if last == '0' and whole and len(whole.group(1)) > 1 else DIGIT[int(last)]       # 십, 백, 천, 만
    return LETTER.get(last.lower(), 0) if last.isascii() and last else None


def after(word, closed, open_):
    """The ending after the word: after('저장', '을', '를') -> '을'. '으로' and '로': ㄹ takes '로'."""
    how = ending(word)
    return open_ if how in (0, None) or how == 8 and closed == '으로' else closed
