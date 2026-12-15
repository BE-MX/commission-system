// Encode browser assets only. Neither the source tree nor the ZIP files are modified.
const { createHash } = require('node:crypto');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const { join } = require('node:path');
const sharp = require(require.resolve('sharp', { paths: [join(__dirname, '../colorwork-workbench')] }));

async function encode(dist, files) {
  const folder = 'assets/guide';
  await mkdir(join(dist, folder), { recursive: true });
  async function save(data, extension = 'avif') {
    const hash = createHash('sha256').update(data).digest('hex').slice(0, 20);
    const path = folder + '/' + hash + '.' + extension;
    await writeFile(join(dist, path), data);
    return path;
  }
  const output = {};
  async function processImage(path) {
    const bytes = await readFile(join(dist, path));
    const input = sharp(bytes);
    if (path.startsWith('assets/brand/')) {
      output[path] = await save(await input.resize(600).webp({ lossless: true }).toBuffer(), 'webp');
      return;
    }
    const avif = async (width, quality) => {
      const pipeline = input.clone().removeAlpha();
      if (width) pipeline.resize(width, null, { withoutEnlargement: true });
      return save(await pipeline.avif({ quality, chromaSubsampling: '4:4:4', effort: 4 }).toBuffer());
    };
    if (path.startsWith('assets/background/')) {
      output[path] = await avif(null, 65);
      return;
    }
    const { width, height, hasAlpha } = await input.metadata();
    if (width !== height || width < 640 || (hasAlpha && !(await input.stats()).isOpaque)) {
      throw new Error('Expected a square opaque shade image at least 640px wide: ' + path);
    }
    // Small JPEG swatches are already suitable for full-size viewing.
    output[path] = {
      small: await avif(384, 76),
      large: await avif(640, 78),
      zoom: bytes.length <= 200 * 1024 ? path : await avif(null, 84),
    };
  }
  for (let i = 0; i < files.length; i += 4) {
    await Promise.all(files.slice(i, i + 4).map(processImage));
  }
  return output;
}

async function main() {
  let input = '';
  for await (const chunk of process.stdin) input += chunk;
  const { dist, files } = JSON.parse(input);
  process.stdout.write(JSON.stringify(await encode(dist, files)));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
