"""Compare corresponding TTF and OTF outlines, names and layout tables."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from fontTools.ttLib import TTFont,TTCollection
from fontTools.pens.boundsPen import BoundsPen
import numpy as np
from build_variants import EDITIONS

ROOT = Path(__file__).resolve().parent.parent
for _,suffix,_ in EDITIONS.values():
    paths=[ROOT/'fonts'/folder/f'WD-XLGripfont{suffix}-Regular.{extension}' for folder,extension in (('TTF','ttf'),('OTF','otf'))]
    ttf,otf=[TTFont(path) for path in paths]
    assert ttf.getBestCmap()==otf.getBestCmap()
    assert ttf.getGlyphOrder()==otf.getGlyphOrder()
    assert ttf['hmtx'].metrics==otf['hmtx'].metrics
    assert ttf['vmtx'].metrics==otf['vmtx'].metrics
    for name in ('ascent','descent','lineGap'):
        assert getattr(ttf['hhea'],name)==getattr(otf['hhea'],name)
    for tag in ('GSUB','GPOS'):
        assert ttf[tag].compile(ttf)==otf[tag].compile(otf)
    for language in (0x409,0x411,0x404,0x804):
        assert ttf['name'].getName(1,3,1,language).toUnicode()==otf['name'].getName(1,3,1,language).toUnicode()
    images=[]
    for path in paths:
        image=Image.new('L',(1280,190));draw=ImageDraw.Draw(image)
        draw.text((0,100),'永国東愛機闘室酬書調風辺',font=ImageFont.truetype(str(path),65),fill=255,anchor='ls')
        draw.text((0,175),'穰禽隷ぱブ漢語ABC123',font=ImageFont.truetype(str(path),65),fill=255,anchor='ls')
        images.append(np.asarray(image,dtype=np.int16))
    diff=np.abs(images[0]-images[1])
    # Rasterisers differ slightly in antialiasing between CFF and TrueType.
    changed=np.count_nonzero(diff>32)/diff.size
    assert changed<.05,(suffix,changed)
    print(suffix,'TTF/OTF raster difference',round(changed*100,3),'%')
    if suffix=='JPS':
        left,right=ttf.getGlyphSet(),otf.getGlyphSet()
        for name in ttf.getGlyphOrder():
            first,second=BoundsPen(left),BoundsPen(right)
            left[name].draw(first);right[name].draw(second)
            a,b=first.bounds,second.bounds
            assert (a is None and b is None) or (a is not None and b is not None and max(abs(x-y) for x,y in zip(a,b))<=1),name
        print('JPS outline bounds checked for',len(ttf.getGlyphOrder()),'glyphs')
collection=TTCollection(ROOT/'fonts/WD-XLGripfont.ttc')
assert len(collection.fonts)==len(EDITIONS)
print('TTC faces',len(collection.fonts))
