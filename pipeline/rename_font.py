"""Apply the project name to an already generated WD-XL Square font."""
from pathlib import Path
import sys
from fontTools.ttLib import TTFont

path = Path(sys.argv[1])
font = TTFont(path)
names = {1: 'WD-XL Square JIS90', 2: 'Regular',
         3: 'WD-XL Square JIS90 Regular 0.1',
         4: 'WD-XL Square JIS90 Regular', 6: 'WDXLSquareJIS90-Regular',
         16: 'WD-XL Square JIS90', 17: 'Regular'}
for record in font['name'].names:
    if record.nameID in names:
        record.string = names[record.nameID].encode(record.getEncoding(), errors='replace')
font.save(path)
