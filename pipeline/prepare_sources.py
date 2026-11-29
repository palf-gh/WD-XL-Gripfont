"""Obtain pinned upstream fonts as disposable build inputs."""
from pathlib import Path
import hashlib
import urllib.request
import argparse
import shutil

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / '.upstream-cache/fonts'
REVISION = '4db65d808c17cf74ff8f07a2c39b664746e9d6a2'
SOURCE_HASHES = {
    'WD-XLLubrifont-jp04.ttf': 'cdbf11faa33e9678d7a1e5f4e2b828245c3da575faccb3a67eb8e9b4adaa801e',
    'WD-XLLubrifont-jp83.ttf': '88ae9472018edc9dc0e6c8c9663dc5176e0adbb1d9f0e4b253dfcfb1c12a6bdd',
    'WD-XLLubrifont-jp90.ttf': '8b1afb9685a5e9811e15d58aae8ea564645766e5527d6ebc329190c00ab1b69e',
    'WD-XLLubrifont-Regular.ttf': '5843aed1333cbb92b3d0730ddc2f03d71121d3fb5cbdb9415e98ee70247d7440',
    'WD-XLLubrifont-Trad.ttf': 'c63e99f7515242d6ccb5772110f809da0921e5e22232df7535345d7a59732bf3',
}
HASHES = {
    'OTF/WD-XLLubrifontJPN-Regular.otf': 'af423b4bdb53b73f445aabe7a9d1db2f5e3020322b88e1c0535d84ef22055539',
    'OTF/WD-XLLubrifontJPS-Regular.otf': '00eb1d702306737e25532f90aeebb400b4a7373bdeaa32ed84a80564d380fe48',
    'OTF/WD-XLLubrifontSC-Regular.otf': '47e31f0e30ca527918e18b2e6e80d4bf84aa79880b4d916198da6e80929f65d8',
    'OTF/WD-XLLubrifontTC-Regular.otf': '51c179e927526a9acd88b7722909e44c958133733ca316e824f812a28713768b',
    'TTF/WD-XLLubrifontJPN-Regular.ttf': '92f3effa20229420d0969386d96a33f093aa6e264d8b33640e624d775425faa7',
    'TTF/WD-XLLubrifontJPS-Regular.ttf': '1cec995c75096062538af66e0e2ddee29cebd2fb0c8ce3e8351e1023049970a2',
    'TTF/WD-XLLubrifontSC-Regular.ttf': '4ac6ed4ff68672535b18204b0ae4d39550b4dad1a2a78b92c45613a252bc6022',
    'TTF/WD-XLLubrifontTC-Regular.ttf': '36dd48911ac51802d04ef60a66df436d4078b46f1f8a85f21bdc20d8b4b5e276',
}

def fetch(group, relative, expected, destination):
    target = destination / relative
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f'https://raw.githubusercontent.com/NightFurySL2001/WD-XL-font/{REVISION}/{group}/{relative}'
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Upstream checksum mismatch: {relative}')
    target.write_bytes(data)
    print('Fetched', relative)

def prepare(source_files=False):
    for relative, expected in HASHES.items():
        fetch('fonts',relative,expected,CACHE)
    if source_files:
        staging = ROOT/'.upstream-cache/upstream-build/sources'
        shutil.copytree(ROOT/'sources',staging,dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('*.ttf','__pycache__'))
        for relative, expected in SOURCE_HASHES.items():
            fetch('sources',relative,expected,staging)
        print('Upstream build working directory:', staging)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-files', action='store_true',
                        help='Also stage source fonts and upstream build scripts')
    prepare(parser.parse_args().source_files)
