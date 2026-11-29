"""Generate the README comparison from the original and derived fonts."""
from pathlib import Path
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(os.environ.get('GRIPFONT_UPSTREAM_DIR', ROOT/'.upstream-cache/fonts'))/'TTF/WD-XLLubrifontJPS-Regular.ttf'
SQUARE = ROOT / 'fonts/TTF/WD-XLGripfontJPS-Regular.ttf'
DESTINATION = ROOT / 'docs/comparison.png'
CHARACTERS = '永国東愛機闘室酬書調風辺'
size, cell = 130, 165
image = Image.new('RGB', (cell * len(CHARACTERS), 380), 'white')
draw = ImageDraw.Draw(image)
label = ImageFont.truetype('DejaVuSans.ttf', 19)
for row, (title, path) in enumerate((('WD-XL Lubrifont JP S', SOURCE), ('WD-XL Gripfont JP S', SQUARE))):
    y = row * 190
    font = ImageFont.truetype(str(path), size)
    draw.text((8, y + 3), title, font=label, fill='#333333')
    for index, char in enumerate(CHARACTERS):
        draw.text((index * cell + 5, y + 20), char, font=font, fill='black')
DESTINATION.parent.mkdir(parents=True, exist_ok=True)
image.save(DESTINATION)
