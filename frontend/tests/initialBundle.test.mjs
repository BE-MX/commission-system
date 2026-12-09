import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build, loadConfigFromFile } from 'vite'

const root = fileURLToPath(new URL('../', import.meta.url))
const packageOf = id => id.replaceAll('\\', '/').split('/node_modules/').at(-1)
const editorPackage = /^(?:@tiptap\/|prosemirror-)/
const markdownPackage = /^marked\//

test('built entry and common routes exclude editor code and retain lazy consumers', async () => {
  const { config } = await loadConfigFromFile({ command: 'build', mode: 'production' }, root + 'vite.config.js')
  const { output } = await build({
    ...config,
    root,
    configFile: false,
    logLevel: 'error',
    plugins: config.plugins.filter(plugin => plugin.name !== 'ark-nav-manifest'),
    build: { ...config.build, manifest: true, write: false },
  })
  const files = new Map(output.map(file => [file.fileName, file]))
  const manifest = JSON.parse(files.get('.vite/manifest.json').source)
  const entry = key => {
    assert.ok(manifest[key], `Build lost expected entry ${key}`)
    return manifest[key].file
  }
  function staticChunks(roots) {
    const found = new Set()
    for (const file of roots) {
      const chunk = files.get(file)
      assert.equal(chunk?.type, 'chunk', file)
      if (found.has(chunk)) continue
      found.add(chunk)
      roots.push(...chunk.imports)
    }
    return [...found]
  }
  const packages = chunks => chunks.flatMap(chunk => Object.entries(chunk.modules)
    .filter(([, info]) => info.renderedLength > 0)
    .map(([id]) => packageOf(id)))
  const html = files.get('index.html').source
  const initialFiles = [...html.matchAll(/(?:src|href)="\/([^"]+\.js)"/g)]
    .map(match => match[1])
    .filter(file => files.has(file)) // Standalone public scripts are copied, not Rollup chunks.
  assert.ok(initialFiles.includes(entry('index.html')))
  const firstRender = staticChunks([...initialFiles, ...[
    'src/views/auth/LoginPage.vue',
    'src/views/layout/MainLayout.vue',
    'src/views/dashboard/Dashboard.vue',
    'src/views/shipping/ShippingScan.vue',
    'src/views/announcement/AnnouncementList.vue',
  ].map(entry)])
  assert.deepEqual(packages(firstRender).filter(name => editorPackage.test(name) || markdownPackage.test(name)), [])

  const editor = entry('src/views/announcement/AnnouncementEditor.vue')
  const list = staticChunks([entry('src/views/announcement/AnnouncementList.vue')])
  assert.ok(list.some(chunk => chunk.dynamicImports.includes(editor)), 'Announcement list must load its editor on demand')
  for (const file of [
    editor,
    entry('src/components/announcement/AnnouncementDialog.vue'),
    entry('src/views/knowledge/KnowledgeWorkbench.vue'),
  ]) {
    assert.ok(packages(staticChunks([file])).some(name => editorPackage.test(name)), `Editor dependency missing in ${file}`)
  }
  const markdown = entry('src/views/product_sales/ProductRadar.vue')
  assert.ok(packages(staticChunks([markdown])).some(name => markdownPackage.test(name)))
})
