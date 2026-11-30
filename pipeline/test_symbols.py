"""Regression checks for punctuation, enclosure and symbol geometry."""

import unittest

import build
from diacritic_curves import sample
from punctuation_repairs import repair
from symbol_curves import SymbolCurves


class SymbolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build._init()
        cls.font = build._font
        cls.cmap = cls.font.getBestCmap()
        cls.glyphs = cls.font.getGlyphSet()
        cls.symbols = SymbolCurves(cls.font, build.Segments, build.clean_source)
        cls.geometry = {}

    def contours_and_rings(self, char):
        name = self.cmap[ord(char)]
        pen = build.Segments(self.glyphs)
        self.glyphs[name].draw(pen)
        contours = [build.clean_source(c) for c in pen.contours if c]
        _, rings, _ = build.convert_glyph(name)
        return contours, rings

    def replacements(self, char):
        contours, rings = self.contours_and_rings(char)
        return self.symbols.replacements(contours, rings), rings

    def test_round_brackets_keep_curve_segments(self):
        for char in '\uff08\uff09\u3010\u3011\ufe35\ufe36\ufe3b\ufe3c':
            with self.subTest(char=char):
                replacements, _ = self.replacements(char)
                self.assertEqual(1, len(replacements))
                self.assertTrue(any(s[0] == 'Q' for s in next(iter(replacements.values()))))

    def test_enclosures_and_enclosed_numbers_keep_their_circles(self):
        for char in '\u25cb\u25ce\u25cf\u3007\u2460\u2461':
            with self.subTest(char=char):
                replacements, rings = self.replacements(char)
                self.assertTrue(replacements)
                self.assertTrue(all(any(s[0] == 'Q' for s in v)
                                    for v in replacements.values()))
                trial = [sample(replacements[i]) if i in replacements else r
                         for i, r in enumerate(rings)]
                self.assertEqual('ok', build.overlap_state(trial))

    def test_parenthesised_numbers_keep_the_angular_outline(self):
        # The fused digit and its brackets stay a single converted polygon.
        for char in '\u2474\u247d\u2487':
            with self.subTest(char=char):
                replacements, _ = self.replacements(char)
                self.assertFalse(replacements)

    def test_standalone_halfwidth_marks_keep_their_circles(self):
        for char in '\u309c\uff9f':
            with self.subTest(char=char):
                replacements, rings = self.replacements(char)
                self.assertEqual(2, len(replacements))
                trial = [sample(replacements[i]) if i in replacements else r
                         for i, r in enumerate(rings)]
                self.assertEqual('ok', build.overlap_state(trial))

    def test_period_has_lower_right_chamfer(self):
        for char in '\u3002\uff61':
            with self.subTest(char=char):
                _, rings = self.contours_and_rings(char)
                outline = max(rings, key=len)
                edges = [(b[0] - a[0], b[1] - a[1])
                         for a, b in zip(outline, outline[1:] + outline[:1])]
                chamfers = [(dx, dy) for dx, dy in edges
                            if dx > 0 and dy > 0 and abs(abs(dx) - abs(dy)) <= 2
                            and dx >= 20]
                self.assertEqual(1, len(chamfers), f'{char}: expected one lower-right chamfer')

    def test_ordinary_letters_keep_converted_geometry(self):
        for char in 'A\u3042\u6c38':
            with self.subTest(char=char):
                replacements, _ = self.replacements(char)
                self.assertFalse(replacements)


if __name__ == '__main__':
    unittest.main()
