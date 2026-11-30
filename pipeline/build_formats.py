"""Put transformed outlines into upstream AFDKO OTF templates and make a TTC."""
from pathlib import Path
import copy
import os
from fontTools.ttLib import TTFont, TTCollection
from fontTools.pens.qu2cuPen import Qu2CuPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from build_variants import EDITIONS

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT/'fonts'
UPSTREAM = Path(os.environ.get('GRIPFONT_UPSTREAM_DIR', ROOT/'.upstream-cache/fonts'))/'OTF'

def make_otf(source_label, suffix):
    ttf = TTFont(FONT_DIR/'TTF'/f'WD-XLGripfont{suffix}-Regular.ttf')
    otf = TTFont(UPSTREAM/f'WD-XLLubrifont{source_label}-Regular.otf')
    missing = [name for name in ttf.getGlyphOrder() if name not in otf.getGlyphOrder()]
    if missing:
        if any(not name.startswith('cid') for name in missing):
            raise ValueError(f'{suffix}: added glyphs must use CID names')
        top = otf['CFF '].cff.topDictIndex[0]
        chars = top.CharStrings
        source = otf.getGlyphOrder()[1] if len(otf.getGlyphOrder()) > 1 else otf.getGlyphOrder()[0]
        otf.setGlyphOrder(otf.getGlyphOrder() + missing)
        top.charset.extend(missing)
        for name in missing:
            chars.charStrings[name] = len(chars.charStringsIndex)
            chars.charStringsIndex.append(copy.deepcopy(chars[source]))
            chars.charStringsIndex.fdSelect.gidArray.append(0)
    if otf.getGlyphOrder() != ttf.getGlyphOrder():
        raise ValueError(f'{suffix}: upstream OTF and transformed TTF glyph orders differ')
    glyphs = ttf.getGlyphSet()
    cff = otf['CFF '].cff
    top = cff.topDictIndex[0]
    chars = top.CharStrings
    for name in ttf.getGlyphOrder():
        _, fd_index = chars.getItemAndSelector(name)
        private = top.FDArray[fd_index or 0].Private
        advance = ttf['hmtx'][name][0]
        width = None if advance == private.defaultWidthX else advance-private.nominalWidthX
        pen = T2CharStringPen(width, glyphs)
        glyphs[name].draw(Qu2CuPen(pen, max_err=1, all_cubic=True, reverse_direction=True))
        chars[name] = pen.getCharString(private=private, globalSubrs=cff.GlobalSubrs)
    for fd in top.FDArray:
        if hasattr(fd.Private, 'Subrs'):
            del fd.Private.Subrs
    cff.fontNames = [ttf['name'].getDebugName(6)]
    top.FullName = ttf['name'].getDebugName(4)
    top.FamilyName = ttf['name'].getDebugName(1)
    top.FontBBox = [ttf['head'].xMin,ttf['head'].yMin,ttf['head'].xMax,ttf['head'].yMax]
    for tag in ('name','cmap','hmtx','vmtx','hhea','vhea','OS/2','GSUB','GPOS'):
        otf[tag] = copy.deepcopy(ttf[tag])
    if missing:
        otf['maxp'].numGlyphs = len(otf.getGlyphOrder())
    destination=FONT_DIR/'OTF'/f'WD-XLGripfont{suffix}-Regular.otf'
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporary=destination.with_suffix('.tmp')
    otf.save(temporary)
    check=TTFont(temporary)
    if check.sfntVersion != 'OTTO' or 'CFF ' not in check or check.getBestCmap() != ttf.getBestCmap():
        raise ValueError(f'{suffix}: OTF validation failed')
    if check.getGlyphOrder() != ttf.getGlyphOrder() or check['hmtx'].metrics != ttf['hmtx'].metrics:
        raise ValueError(f'{suffix}: OTF glyphs or metrics differ')
    for tag in ('GSUB','GPOS'):
        if check[tag].compile(check) != ttf[tag].compile(ttf):
            raise ValueError(f'{suffix}: OTF {tag} differs')
    temporary.replace(destination)
    print('Built',destination.name,flush=True)
    return destination

def main():
    paths=[make_otf(source,suffix) for source,suffix,_ in EDITIONS.values()]
    collection=TTCollection()
    collection.fonts=[TTFont(p) for p in paths]
    destination=FONT_DIR/'WD-XLGripfont.ttc'
    temporary=destination.with_suffix('.tmp')
    collection.save(temporary,shareTables=True)
    check=TTCollection(temporary)
    if len(check.fonts) != len(paths):
        raise ValueError('TTC face count does not match the generated fonts')
    for member,path in zip(check.fonts,paths):
        standalone=TTFont(path)
        if member.getBestCmap() != standalone.getBestCmap() or member['name'].getDebugName(1) != standalone['name'].getDebugName(1):
            raise ValueError(f'TTC face does not match {path.name}')
    temporary.replace(destination)
    print('Built',destination.name,flush=True)

if __name__ == '__main__':
    main()
