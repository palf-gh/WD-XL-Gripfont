"""Create locale variants from the shared, already transformed outlines."""
from pathlib import Path
import argparse
import copy
import hashlib
import json
import os
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / 'fonts/TTF'
EDITIONS = {
    'JP83': ('JPN', 'JP83', 'JP 83'),
    'JPS': ('JPS', 'JPS', 'JP S'),
    'JPN': ('JPN', 'JPN', 'JP N'),
    'SC': ('SC', 'SC', 'SC'),
    'TC': ('TC', 'TC', 'TC'),
}

def apply_names(font, suffix, family_suffix):
    english = f'WD-XL Gripfont {family_suffix}'
    postscript = f'WD-XLGripfont{suffix}-Regular'
    fields = {1: english, 2: 'Regular', 3: f'{english} Regular 0.1',
              4: english, 6: postscript, 16: english, 17: 'Regular'}
    for record in font['name'].names:
        if record.nameID in fields:
            record.string = fields[record.nameID].encode(record.getEncoding(), errors='replace')
    for lang_id, family in ((0x411, 'WD-XL 摩油字'), (0x404, 'WD-XL 摩油字'), (0xC04, 'WD-XL 摩油字'), (0x804, 'WD-XL 摩油字')):
        local = f'{family} {family_suffix}'
        for name_id, value in ((1, local), (4, local), (16, local)):
            font['name'].setName(value, name_id, 3, 1, lang_id)

def jis83_map(font):
    table = font['GSUB'].table
    indices = {i for rec in table.FeatureList.FeatureRecord if rec.FeatureTag == 'jp83'
               for i in rec.Feature.LookupListIndex}
    if not indices:
        raise ValueError('The original font does not contain the jp83 feature')
    mapping = {}
    for index in sorted(indices):
        lookup = table.LookupList.Lookup[index]
        if lookup.LookupType != 1:
            raise ValueError('Unexpected jp83 lookup type')
        for subtable in lookup.SubTable:
            mapping.update(subtable.mapping)
    return mapping

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT/'pipeline/candidate.ttf')
    parser.add_argument('--source-dir', type=Path, default=Path(os.environ.get('GRIPFONT_UPSTREAM_DIR', ROOT/'.upstream-cache/fonts')),
                        help='Directory containing upstream TTF and OTF subdirectories')
    args = parser.parse_args()
    transformed = TTFont(args.input)
    jps = TTFont(args.source_dir/'TTF/WD-XLLubrifontJPS-Regular.ttf')
    output = {}
    for label, (source_label, suffix, family_suffix) in EDITIONS.items():
        source_path = args.source_dir/'TTF'/f'WD-XLLubrifont{source_label}-Regular.ttf'
        font = TTFont(source_path)
        expected_order = font.getGlyphOrder() + [
            name for name in transformed.getGlyphOrder() if name not in font.getGlyphOrder()]
        if expected_order != transformed.getGlyphOrder():
            raise ValueError(f'{label}: glyph order differs from transformed font')
        if font.reader['glyf'] != jps.reader['glyf']:
            raise ValueError(f'{label}: source outlines differ from JPS')
        if font['hmtx'].metrics != jps['hmtx'].metrics or font['vmtx'].metrics != jps['vmtx'].metrics:
            raise ValueError(f'{label}: source metrics differ from JPS')
        original_map = dict(font.getBestCmap())
        substitutions = jis83_map(font) if label == 'JP83' else {}
        if substitutions:
            for table in font['cmap'].tables:
                if table.isUnicode() and table.format != 14:
                    table.cmap = {code: substitutions.get(glyph, glyph) for code, glyph in table.cmap.items()}
        expected_map = {code: substitutions.get(glyph, glyph) for code, glyph in original_map.items()}
        for tag in ('glyf', 'hmtx', 'vmtx'):
            font[tag] = copy.deepcopy(transformed[tag])
        source_order = font.getGlyphOrder()
        if transformed.getGlyphOrder() != source_order:
            font.setGlyphOrder(transformed.getGlyphOrder())
        cids = [int(name[3:]) for name in source_order
                if name.startswith('cid') and name[3:].isdigit()]
        next_cid = max(cids) + 1 if cids else 0
        added = {}
        for glyph in transformed.getGlyphOrder():
            if glyph in source_order:
                continue
            while f'cid{next_cid:05d}' in source_order or f'cid{next_cid:05d}' in added.values():
                next_cid += 1
            added[glyph] = f'cid{next_cid:05d}'
            next_cid += 1
        if added:
            order = [added.get(name, name) for name in transformed.getGlyphOrder()]
            glyphs = font['glyf'].glyphs
            metrics = {tag: dict(font[tag].metrics) for tag in ('hmtx', 'vmtx')}
            font['glyf'].glyphs = {added.get(n, n): glyphs[n] for n in transformed.getGlyphOrder()}
            for tag in ('hmtx', 'vmtx'):
                font[tag].metrics = {added.get(n, n): metrics[tag][n] for n in transformed.getGlyphOrder()}
            font.setGlyphOrder(order)
        for code, glyph in transformed.getBestCmap().items():
            if code not in expected_map:
                expected_map[code] = added.get(glyph, glyph)
                for table in font['cmap'].tables:
                    if table.isUnicode() and table.format in (4, 12):
                        table.cmap[code] = expected_map[code]
        for lookup, source_lookup in zip(font['GSUB'].table.LookupList.Lookup,
                                         transformed['GSUB'].table.LookupList.Lookup):
            for subtable, source_table in zip(lookup.SubTable, source_lookup.SubTable):
                target = getattr(subtable, 'mapping', None)
                origin = getattr(source_table, 'mapping', None)
                if target is None or origin is None:
                    continue
                for key, value in origin.items():
                    mapped_key = added.get(key, key)
                    if isinstance(value, str):
                        mapped = added.get(value, value)
                    elif isinstance(value, (list, tuple)):
                        mapped = type(value)(added.get(item, item) for item in value)
                    else:
                        continue
                    if mapped_key not in target:
                        target[mapped_key] = mapped
        apply_names(font, suffix, family_suffix)
        destination = FONT_DIR/f'WD-XLGripfont{suffix}-Regular.ttf'
        temporary = destination.with_suffix('.tmp')
        font.save(temporary)
        check = TTFont(temporary)
        if check.getBestCmap() != expected_map:
            raise ValueError(f'{label}: generated cmap does not match expected mapping')
        for tag in ('GSUB', 'GPOS'):
            if check[tag].compile(check) != font[tag].compile(font):
                raise ValueError(f'{label}: {tag} changed')
        temporary.replace(destination)
        output[label] = {'filename': destination.name, 'glyphs': len(check.getGlyphOrder()),
                         'characters': len(expected_map),
                         'jis83_default_changes': sum(original_map[c] != g for c, g in expected_map.items()
                                                      if c in original_map),
                         'sha256': hashlib.sha256(destination.read_bytes()).hexdigest()}
        print(label, output[label]['characters'], output[label]['jis83_default_changes'])
    (ROOT/'pipeline/variants-report.json').write_text(json.dumps(output, indent=2), encoding='utf-8')

if __name__ == '__main__':
    main()
