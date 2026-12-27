"""What follows a name: the right ending, and no sentence of the screen with two of them or in the stiff way."""
import re
import tokenize
import unittest
from pathlib import Path

from words import after


class Endings(unittest.TestCase):
    def test_after_a_name(self):
        for word, object_, to in (('저장', '을', '으로'), ('확인 단추', '를', '로'), ('연필', '을', '로'), ('저장 2', '를', '로'), ('저장 3', '을', '으로'),
                                  ('저장 10', '을', '으로'), ('Mail', '을', '로'), ('OK', '를', '로'), ('파일 (복사)', '을', '로'), ('100', '을', '으로'), ('…', '를', '로')):
            self.assertEqual((after(word, '을', '를'), after(word, '으로', '로')), (object_, to), word)

    def test_one_way_of_speaking(self):
        """12-27: '추가했습니다' stood beside '넣었어요'. Every sentence of the program ends the same way."""
        bad = []
        for path in Path(__file__).parent.glob('*.py'):
            if path.name.startswith('test_'):
                continue
            with open(path, encoding='utf-8') as f:
                for tok in tokenize.generate_tokens(f.readline):
                    if tok.type in (tokenize.STRING, getattr(tokenize, 'FSTRING_MIDDLE', -1)) and '"""' not in tok.string and re.search(r'니다|[을은이와과]\([를는가와과]\)|\(으\)로', tok.string):
                        bad.append(f'{path.name}:{tok.start[0]} {tok.string[:60]}')
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
