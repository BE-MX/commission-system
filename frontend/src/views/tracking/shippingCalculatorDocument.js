// Keep the colleague's document structure and classic script execution order intact.
// Data URLs give the sandbox its own assets without public URLs or access to Ark.
export function buildCalculatorDocument(files) {
  if (typeof files?.['index.html'] !== 'string') throw new Error('运费计算工具缺少入口文件')
  const calculator = new DOMParser().parseFromString(files['index.html'], 'text/html')
  for (const link of calculator.querySelectorAll('link[rel="manifest"], link[rel~="icon"], link[rel="apple-touch-icon"]')) {
    link.remove()
  }
  const policy = calculator.createElement('meta')
  policy.httpEquiv = 'Content-Security-Policy'
  policy.content = "default-src 'none'; script-src data:; style-src data: 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
  calculator.head.prepend(policy)

  for (const asset of calculator.querySelectorAll('link[rel="stylesheet"][href], script[src]')) {
    const isScript = asset.tagName === 'SCRIPT'
    const attribute = isScript ? 'src' : 'href'
    const name = asset.getAttribute(attribute).replace(/^\.\//, '')
    if (!Object.hasOwn(files, name)) throw new Error(`运费计算工具缺少资源 ${name}`)
    const mime = isScript ? 'text/javascript' : 'text/css'
    asset.setAttribute(attribute, `data:${mime};charset=utf-8,${encodeURIComponent(files[name])}`)
  }
  return `<!doctype html>\n${calculator.documentElement.outerHTML}`
}
