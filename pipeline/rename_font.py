"""Apply the project name to an already generated WD-XL Gripfont font."""
from pathlib import Path
import sys
from fontTools.ttLib import TTFont

path = Path(sys.argv[1])
font = TTFont(path)
names = {1: 'WD-XL Gripfont JIS90', 2: 'Regular',
         3: 'WD-XL Gripfont JIS90 Regular 0.1',
         4: 'WD-XL Gripfont JIS90 Regular', 6: 'WDXLGripfontJIS90-Regular',
         16: 'WD-XL Gripfont JIS90', 17: 'Regular'}
for record in font['name'].names:
    if record.nameID in names:
        record.string = names[record.nameID].encode(record.getEncoding(), errors='replace')
for lang_id, family in ((0x411, '渋水字'), (0x404, '澀水字'), (0xC04, '澀水字'), (0x804, '涩水字')):
    for name_id, value in {1: family+' JIS90', 4: family+' JIS90 Regular', 16: family+' JIS90'}.items():
        font['name'].setName(value, name_id, 3, 1, lang_id)
font.save(path)
