"""Tests for real quadratic accents and source-supported circumflexes."""

import unittest

import build
from diacritic_curves import CurvedMarks, sample, wave_contour


class DiacriticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build._init()
        cls.font = build._font
        cls.cmap = cls.font.getBestCmap()
        cls.glyphs = cls.font.getGlyphSet()
        cls.engine = CurvedMarks(cls.font, build.Segments, build.clean_source)

    def contours_and_rings(self, code):
        name = self.cmap[code]
        pen = build.Segments(self.glyphs)
        self.glyphs[name].draw(pen)
        contours = [build.clean_source(c) for c in pen.contours if c]
        _, rings, log = build.convert_glyph(name)
        return contours, rings, log

    def test_accent_tilde_and_breve_have_true_quadratic_segments(self):
        for code in (0x00C3, 0x00E3, 0x0102, 0x0103):
            with self.subTest(code=hex(code)):
                contours, rings, _ = self.contours_and_rings(code)
                replacements = self.engine.replacements(contours, rings)
                self.assertTrue(replacements)
                for segments in replacements.values():
                    self.assertTrue(any(s[0] == 'Q' for s in segments))
                    self.assertTrue(any(s[0] == 'L' and
                                        (abs(s[1][0] - s[-1][0]) < .01 or
                                         abs(s[1][1] - s[-1][1]) < .01)
                                        for s in segments))
                trial = [sample(replacements[i]) if i in replacements else r
                         for i, r in enumerate(rings)]
                self.assertEqual('ok', build.overlap_state(trial))

    def test_wave_has_curves_and_flat_caps_in_both_directions(self):
        horizontal = self.cmap[0xFF5E]
        lookups = self.font['GSUB'].table.LookupList.Lookup
        vertical = next(s.mapping[horizontal] for lookup in lookups
                        for s in lookup.SubTable
                        if getattr(s, 'mapping', None) and horizontal in s.mapping)
        for name, rotated in ((horizontal, False), (vertical, True)):
            with self.subTest(glyph=name):
                pen = build.Segments(self.glyphs)
                self.glyphs[name].draw(pen)
                contours = [build.clean_source(c) for c in pen.contours if c]
                _, rings, _ = build.convert_glyph(name)
                result = wave_contour(contours[0], rings[0], vertical=rotated)
                self.assertTrue(any(s[0] == 'Q' for s in result))
                axis = 1 if rotated else 0
                self.assertGreaterEqual(sum(s[0] == 'L' and
                    abs(s[1][axis] - s[-1][axis]) < .01 for s in result), 2)
                self.assertEqual('ok', build.overlap_state([sample(result)]))

    def test_ring_accents_retain_both_curved_contours(self):
        for code in (0x00C5, 0x00E5):
            with self.subTest(code=hex(code)):
                contours, rings, _ = self.contours_and_rings(code)
                replacements = self.engine.replacements(contours, rings)
                self.assertEqual(2, len(replacements))
                self.assertTrue(all(any(s[0] == 'Q' for s in c)
                                    for c in replacements.values()))
                trial = [sample(replacements[i]) if i in replacements else r
                         for i, r in enumerate(rings)]
                self.assertEqual('ok', build.overlap_state(trial))

    def test_circumflex_is_a_balanced_seven_point_mark(self):
        for code in (0x00C2, 0x00E2, 0x00CE, 0x00EE, 0x02C6, 0x0302):
            with self.subTest(code=hex(code)):
                _, rings, log = self.contours_and_rings(code)
                self.assertEqual(1, log.get('circumflex'))
                self.assertTrue(any(len(r) == 7 for r in rings))
                self.assertEqual('ok', build.overlap_state(rings))

    def test_regular_unmarked_letter_is_not_a_curved_mark(self):
        contours, rings, _ = self.contours_and_rings(0x0041)
        self.assertFalse(self.engine.replacements(contours, rings))


if __name__ == '__main__':
    unittest.main()
