import test from 'node:test'
import assert from 'node:assert/strict'
import { mediaFor, selectMedia, videoFor } from '../src/state/productMedia.mjs'
import { productImageSource } from '../src/state/productImage.mjs'

const catalog = '/api/portal/v1/catalog'
const uuid = '12345678-1234-4123-8123-123456789abc'
const base = `${catalog}/videos/${uuid}`
const photo = `${catalog}/${uuid}/image?version=1`
const swatch = `${catalog}/swatches/${uuid}/image?version=1&size=thumb`
const variant = {
  grade: 'standard', length: '18', color_key: '8', image_url: photo, swatch_url: swatch,
  video_url: base + '?version=2', video_poster_url: base + '/poster?version=2', video_key: 'a'.repeat(24),
}
const borrowed = {
  ...variant, grade: 'super', video_url: variant.video_url.replace('12345678-', '87654321-'),
  video_poster_url: variant.video_poster_url.replace('12345678-', '87654321-'),
}
const separate = { ...borrowed, video_key: 'b'.repeat(24) }
const missing = { ...variant, grade: 'ultra', video_url: null, video_poster_url: null, video_key: null }

test('photo comes first and preserves the swatch fallback, with or without a video', () => {
  const list = mediaFor(variant)
  assert.deepEqual(list, [
    { kind: 'photo', src: photo, fallback: swatch },
    { kind: 'video', src: variant.video_url, poster: variant.video_poster_url + '&size=full', key: variant.video_key },
  ])
  assert.deepEqual(mediaFor(missing), [list[0]])
  assert.deepEqual(mediaFor({ image_url: null, swatch_url: swatch }), [{ kind: 'photo', src: null, fallback: swatch }])
  assert.equal(mediaFor({})[0].kind, 'photo')
  assert.equal(selectMedia(list, 'photo'), list[0])
})

test('video preference survives a photo-only grade or color until the customer picks a photo', () => {
  const video = selectMedia(mediaFor(variant), 'video')
  const otherColor = mediaFor({ ...separate, grade: 'standard', color_key: '2b' })
  const switched = selectMedia(otherColor, 'video', video)
  assert.equal(switched.src, separate.video_url)
  const temporary = selectMedia(mediaFor(missing), 'video', switched)
  assert.equal(temporary.kind, 'photo')
  assert.equal(selectMedia(otherColor, 'video', temporary), switched)
  assert.equal(selectMedia(otherColor, 'photo', switched).kind, 'photo')
  assert.equal(selectMedia(mediaFor(variant), 'photo', temporary).kind, 'photo')
})

test('a length change or borrowed recording retains the original source and player identity', () => {
  const playing = selectMedia(mediaFor(variant), 'video')
  const longer = { ...variant, length: '22', image_url: null }
  assert.equal(selectMedia(mediaFor(longer), 'video', playing), playing)
  assert.equal(selectMedia(mediaFor(borrowed), 'video', playing), playing)
  assert.equal(playing.src, variant.video_url)
  assert.equal(selectMedia(mediaFor(separate), 'video', playing).src, separate.video_url)
  assert.notEqual(selectMedia(mediaFor({ ...variant, video_key: separate.video_key }), 'video', playing), playing)
})

test('when either key is missing only the same URL can continue playing', () => {
  const legacy = videoFor({ ...variant, video_key: undefined })
  const playing = videoFor(variant)
  assert.equal(selectMedia(mediaFor(variant), 'video', legacy), legacy)
  assert.equal(selectMedia(mediaFor({ ...variant, video_key: null }), 'video', playing), playing)
  assert.notEqual(selectMedia(mediaFor(borrowed), 'video', legacy), legacy)
  assert.notEqual(selectMedia(mediaFor({ ...borrowed, video_key: null }), 'video', legacy), legacy)
})

test('only a versioned portal video and its matching poster can populate a video slot', () => {
  for (const bad of [null, undefined, [variant.video_url], photo, variant.video_poster_url, base,
    'https://example.com' + variant.video_url, '/' + variant.video_url, variant.video_url + '&size=full',
    variant.video_url + '#x', variant.video_url + '\n', variant.video_url.replace(uuid, '-'.repeat(36)),
    base + '?version=0', base + '?version=-1', base + '?version=2&version=1']) {
    assert.equal(mediaFor({ ...variant, video_url: bad }).length, 1, String(bad))
  }
  for (const bad of [null, photo, swatch, variant.video_url, borrowed.video_poster_url, base + '/poster?version=3']) {
    assert.equal(videoFor({ ...variant, video_poster_url: bad }), null)
  }
})

test('poster sizing replaces an existing size and rejects non-portal or malformed paths', () => {
  const poster = variant.video_poster_url
  assert.equal(productImageSource(poster), poster)
  assert.equal(productImageSource(poster + '&size=thumb', 'full'), poster + '&size=full')
  assert.equal(productImageSource(poster + '&size=full', 'thumb'), poster + '&size=thumb')
  for (const bad of [variant.video_url, [poster], 'https://example.com' + poster, '/' + poster,
    poster.replace(uuid, 'bad-id'), base + '/poster?version=0', poster + '#x', poster + '&size=large',
    poster + '&size=thumb&size=full', poster + '&other=1']) {
    assert.equal(productImageSource(bad, 'thumb'), null, String(bad))
  }
})
