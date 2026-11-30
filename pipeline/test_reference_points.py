"""Regression checks for the node placement in the supplied kana references."""

import unittest

import build


class ReferencePointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build._init()
        cmap = build._font.getBestCmap()
        cls.rings = {}
        for char in '\u3091\u3093\u30af\u30b0\u30bf\u30c0\u30de':
            _, rings, _ = build.convert_glyph(cmap[ord(char)])
            cls.rings[char] = rings

    def assert_edge(self, char, first, last):
        edges = {(a, b) for ring in self.rings[char]
                 for a, b in zip(ring, ring[1:] + ring[:1])}
        self.assertTrue((first, last) in edges or (last, first) in edges,
                        f'{char}: missing edge {first}–{last}')

    def test_romanised_we_bottom_has_three_matching_bevels(self):
        for first, last in [((116, -104), (176, -44)),
                            ((309, -39), (374, -104)),
                            ((555, -39), (620, -104))]:
            self.assert_edge('\u3091', first, last)

    def test_n_shoulder_and_lower_terminal(self):
        for first, last in [((258, 415), (411, 478)),
                            ((411, 478), (482, 407)),
                            ((114, -104), (204, -14))]:
            self.assert_edge('\u3093', first, last)

    def test_ku_terminal_bevels(self):
        self.assert_edge('\u30af', (116, 263), (201, 348))
        self.assert_edge('\u30af', (451, -104), (543, -12))
        self.assert_edge('\u30af', (288, 767), (265, 645))

    def test_ma_upper_inner_nodes_align(self):
        self.assert_edge('\u30de', (570, 655), (570, 581))

    def test_related_voiced_ku_keeps_same_slanted_stem(self):
        self.assert_edge('\u30b0', (288, 767), (265, 645))

    def test_ta_and_da_have_parallel_right_stroke_edges(self):
        for char in '\u30bf\u30c0':
            with self.subTest(char=char):
                self.assert_edge(char, (577, 561), (511, 285))
                self.assert_edge(char, (536, -39), (682, 573))
                # Cross product normalised by the edge lengths is < 0.001.
                self.assertLess(abs(66 * 612 - 276 * 146), 0.001 * 284 * 630)

    def test_no_invalid_or_touching_contours(self):
        for char, rings in self.rings.items():
            with self.subTest(char=char):
                self.assertEqual('ok', build.overlap_state(rings))


if __name__ == '__main__':
    unittest.main()
