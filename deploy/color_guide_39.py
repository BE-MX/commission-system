"""Build the 39-shade site from the reviewed 38-shade static release."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from color_guide_site import DOMAIN
from static_sync import manifest

INPUTS = Path(__file__).with_name('color-guide-39')
BASE_CATALOG = 'catalog-d99aae9a6110.js'
BASE_APP = 'app-7a0bd0c8b102.js'
BASE_STYLE = 'styles-99ee71f0ab36.css'
LOGO = 'assets/brand/leshine-logo-black.png'
BACKGROUNDS = ['assets/background/color-ring-048a8464-' + size + '.jpg' for size in ('desktop', 'mobile')]
BASE_ZIP = 'LeShine-38-Color-Images.zip'
UPDATED_ZIP = 'LeShine-39-Color-Images.zip'
CATALOG_PREFIX = 'window.LESHINE_CATALOG = '
SHADE = {
    'id': 'shade-39',
    'category': 'piano_color',
    'categoryName': 'Piano Color',
    'code': '#P1B/2',
    'name': 'Natural Black / Dark Brown Piano',
    'brief': 'Natural black with subtle dark brown ribbons.',
    'details': 'Fine dark brown ribbons blend into a natural black base, adding depth and movement without a high-contrast look.',
    'bestFor': 'Clients with natural black or very dark brown hair who want a little dimension while keeping the overall look dark.',
    'swatch': 'assets/colors/shade-39-swatch.jpg',
    'model': 'assets/colors/shade-39-model.png',
}


def replace_once(content, old, new):
    if content.count(old) != 1:
        raise ValueError(f'Expected one occurrence of {old!r} in the base release')
    return content.replace(old, new)


def replace_asset(dist, old, content):
    data = content.encode('utf-8')
    label = old.split('-')[0]
    filename = f'{label}-{hashlib.sha256(data).hexdigest()[:12]}{Path(old).suffix}'
    (dist / filename).write_bytes(data)
    (dist / old).unlink()
    return filename


def add_shade(dist):
    raw = (dist / BASE_CATALOG).read_text(encoding='utf-8')
    catalog = json.loads(raw.removeprefix(CATALOG_PREFIX).strip().removesuffix(';'))
    shades = catalog['shades']
    position = next(i for i, shade in enumerate(shades) if shade['code'] == '#P2/8')
    shades.insert(position, SHADE.copy())
    for category in catalog['categories']:
        category['count'] = sum(shade['category'] == category['id'] for shade in shades)
    return catalog


def browser_assets(dist, catalog):
    paths = [shade[kind] for shade in catalog['shades'] for kind in ('swatch', 'model')]
    result = subprocess.run(
        ['node', str(INPUTS.parent / 'color_guide_images.cjs')],
        input=json.dumps({'dist': str(dist), 'files': [LOGO, *BACKGROUNDS, *paths]}),
        capture_output=True, text=True, encoding='utf-8', timeout=600,
    )
    if result.returncode:
        raise RuntimeError('Color guide preview encoding failed: ' + result.stderr[-2000:])
    images = json.loads(result.stdout)
    for shade in catalog['shades']:
        for kind in ('swatch', 'model'):
            shade[kind] = images[shade[kind]]
    content = CATALOG_PREFIX + json.dumps(catalog, ensure_ascii=False, separators=(',', ':')) + ';\n'
    style = (dist / BASE_STYLE).read_text(encoding='utf-8')
    for path in BACKGROUNDS:
        style = replace_once(style, path, images[path])
    return (replace_asset(dist, BASE_CATALOG, content), replace_asset(dist, BASE_STYLE, style), images[LOGO])


def preview_app(app):
    helpers = (INPUTS / 'preview.js').read_text(encoding='utf-8')
    for old, new in (
        ('  function cardImage(s,picked) {', helpers + '\n  function cardImage(s,picked,index) {'),
        ('shades.map(s => {', 'shades.map((s,index) => {'),
        ('cardImage(s,picked)', 'cardImage(s,picked,index)'),
        ('src="${s[kind]}"', 'sizes="${cardSizes}" srcset="${candidates(s[kind])}" src="${s[kind].small}"'),
        ('loading="lazy"', '''${index < 2 ? 'loading="eager" fetchpriority="high"' : 'loading="lazy"'}'''),
        ('src="${s.swatch}"', 'src="${s.swatch.small}"'),
        ('img.src=s[kind];', 'setPreview(img,s[kind],detailSizes);'),
        ('img.src=shade[kind];', 'setPreview(img,shade[kind],cardSizes);'),
        ("$('enlarged-image').src=source?.src||shade[kind];", 'setZoom(shade[kind],source);'),
        ("'close',()=>{if(imageInvoker", "'close',()=>{$('enlarged-image').removeAttribute('src');if(imageInvoker"),
    ):
        app = replace_once(app, old, new)
    return app


def update_images(dist):
    images = {
        '#P1B-2 - Natural Black-Dark Brown Piano - Swatch.jpg': SHADE['swatch'],
        '#P1B-2 - Natural Black-Dark Brown Piano - Model.png': SHADE['model'],
    }
    for relative in images.values():
        shutil.copyfile(INPUTS / Path(relative).name, dist / relative)
    with ZipFile(dist / BASE_ZIP) as previous, ZipFile(dist / UPDATED_ZIP, 'w') as updated:
        members = previous.infolist()
        position = next(i for i, member in enumerate(members) if member.filename.startswith('#P2-8 - '))
        for member in members[:position]:
            updated.writestr(member, previous.read(member))
        for name, relative in images.items():
            updated.writestr(ZipInfo(name), (dist / relative).read_bytes(), compress_type=ZIP_DEFLATED)
        for member in members[position:]:
            updated.writestr(member, previous.read(member))


def build(source, target):
    source, target = source.resolve(), target.resolve()
    if target.exists() or target.is_relative_to(source):
        raise ValueError('Choose a new output directory outside the source directory')
    baseline = json.loads((INPUTS / 'base-manifest.json').read_text(encoding='utf-8'))
    if manifest(source) != baseline:
        raise ValueError('Input must match the reviewed 38-shade release manifest')

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='color-guide-39-', dir=target.parent) as temporary:
        staging = Path(temporary) / 'candidate'
        dist = staging / 'dist'
        shutil.copytree(source, dist)
        data = add_shade(dist)
        count = len(data['shades'])
        update_images(dist)
        catalog, style, logo = browser_assets(dist, data)
        app = (dist / BASE_APP).read_text(encoding='utf-8')
        app = replace_once(app, "name:'All colors',count:38", "name:'All colors',count:catalog.shades.length")
        app = replace_once(app, 'of 38 shades', 'of ${catalog.shades.length} shades')
        app_file = replace_asset(dist, BASE_APP, preview_app(app))

        index = dist / 'index.html'
        html = index.read_text(encoding='utf-8')
        for old, new in (
            ('Explore 38 LeShine', f'Explore {count} LeShine'),
            ('38 shades <span', f'{count} shades <span'),
            ('Download all 76 images', f'Download all {count * 2} images'),
            (BASE_ZIP, UPDATED_ZIP),
            (BASE_CATALOG, catalog),
            (BASE_APP, app_file),
            (BASE_STYLE, style),
            (LOGO, logo),
        ):
            html = replace_once(html, old, new)
        html = html.replace('38 Popular Colors in Stock', f'{count} Popular Colors in Stock')
        index.write_bytes(html.encode('utf-8'))
        plan = {'source': str(target / 'dist'), 'domain': DOMAIN, 'files': manifest(dist)}
        (staging / 'input.json').write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
        staging.rename(target)
    return target / 'input.json'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Verified 38-shade dist directory with the image ZIP')
    parser.add_argument('target', type=Path, help='New output directory for dist and input.json')
    args = parser.parse_args()
    print(build(args.source, args.target))
