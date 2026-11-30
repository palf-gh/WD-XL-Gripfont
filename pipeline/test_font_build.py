"""Integration checks on the actual TrueType output, including vertical text."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fontTools.ttLib import TTFont
import build


class FontBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='gripfont-diacritics-')
        cls.output = Path(cls.temp.name) / 'test.ttf'
        cls.tag = 'test-diacritics-' + str(os.getpid())
        command = [sys.executable, str(Path(build.__file__)), '--only=ÃĂÂ̂~〜～',
                   '--out=' + str(cls.output), '--report-tag=' + cls.tag, '--jobs=1']
        try:
            subprocess.run(command, check=True, capture_output=True, text=True,
                           encoding='utf-8', timeout=120)
            cls.font = TTFont(cls.output)
            build._init()
        except Exception:
            cls.temp.cleanup()
            raise
        finally:
            for prefix in ('report-', 'glyph-log-'):
                (Path(build.__file__).parent / (prefix + cls.tag + '.json')).unlink(missing_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.font.close()
        cls.temp.cleanup()

    def test_standalone_tildes_keep_angular_outline(self):
        cmap = self.font.getBestCmap()
        for cp in (0x007E, 0xFF5E):
            with self.subTest(code=hex(cp)):
                name = cmap[cp]
                glyph = self.font['glyf'][name]
                _, expected, _ = build.convert_glyph(name)
                points = list(map(tuple, glyph.coordinates))
                self.assertEqual(expected[0], points)
                self.assertTrue(all(flag & 1 for flag in glyph.flags))

    def test_wave_dash_has_distinct_horizontal_and_vertical_curves(self):
        cmap = self.font.getBestCmap()
        self.assertNotEqual(cmap[0x301C], cmap[0xFF5E])
        name = cmap[0x301C]
        lookups = self.font['GSUB'].table.LookupList.Lookup
        vertical = [s.mapping[name] for lookup in lookups for s in lookup.SubTable
                    if getattr(s, 'mapping', None) and name in s.mapping]
        self.assertEqual(['uni301C.vert'], vertical)
        for glyph_name in (name, vertical[0]):
            self.assertTrue(any(not (f & 1) for f in self.font['glyf'][glyph_name].flags))

    def test_accent_curves_and_circumflex_are_written(self):
        cmap = self.font.getBestCmap()
        for cp in (0x00C3, 0x0102):
            self.assertTrue(any(not (f & 1) for f in self.font['glyf'][cmap[cp]].flags))
        caret = self.font['glyf'][cmap[0x0302]]
        self.assertEqual(7, len(caret.coordinates))
        self.assertTrue(all(f & 1 for f in caret.flags))


if __name__ == '__main__':
    unittest.main()
