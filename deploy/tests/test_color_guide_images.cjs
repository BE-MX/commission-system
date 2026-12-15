// Run with node --test after installing colorwork-workbench dependencies.
const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const { mkdtempSync, mkdirSync, copyFileSync, readFileSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const sharp = require(require.resolve('sharp', { paths: [join(__dirname, '../../colorwork-workbench')] }));

test('both shade previews shrink, zoom retains dimensions and source bytes stay intact', async t => {
  const dist = mkdtempSync(join(tmpdir(), 'guide-'));
  t.after(() => rmSync(dist, { recursive: true, force: true }));
  mkdirSync(join(dist, 'assets/colors'), { recursive: true });
  const files = ['shade-39-swatch.jpg', 'shade-39-model.png'].map(name => {
    copyFileSync(join(__dirname, '../color-guide-39', name), join(dist, 'assets/colors', name));
    return 'assets/colors/' + name;
  });
  const originals = files.map(file => readFileSync(join(dist, file)));
  const result = JSON.parse(execFileSync(process.execPath, [join(__dirname, '../color_guide_images.cjs')], {
    input: JSON.stringify({ dist, files }), encoding: 'utf8',
  }));
  for (const [i, file] of files.entries()) {
    const original = originals[i];
    assert.deepEqual(readFileSync(join(dist, file)), original);
    const { width } = await sharp(original).metadata();
    for (const [name, size] of [['small', 384], ['large', 640], ['zoom', width]]) {
      const path = result[file][name];
      const data = readFileSync(join(dist, path));
      const hash = createHash('sha256').update(data).digest('hex').slice(0, 20);
      assert.equal(path, 'assets/guide/' + hash + '.avif');
      assert.ok(data.length < original.length / (name === 'zoom' ? 2 : 10));
      const decoded = await sharp(data).raw().toBuffer({ resolveWithObject: true });
      assert.deepEqual([decoded.info.width, decoded.info.height], [size, size]);
      const reference = await sharp(original).resize(size).raw().toBuffer();
      let squaredError = 0;
      for (let j = 0; j < reference.length; j++) squaredError += (reference[j] - decoded.data[j]) ** 2;
      assert.ok(squaredError / reference.length < 14, 'Check color or detail loss: ' + file + ' ' + name);
    }
  }
});
