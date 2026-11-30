import { readFile, readdir } from 'node:fs/promises'
import { join, resolve, sep } from 'node:path'

export async function bundleNotices(inputs, base) {
  const packages = new Set()
  const marker = sep + 'node_modules' + sep
  for (const input of inputs) {
    const path = resolve(base, input)
    const markerEnd = path.lastIndexOf(marker)
    if (markerEnd < 0) continue
    const first = markerEnd + marker.length
    const parts = path.slice(first).split(sep)
    const packageName = parts[0].startsWith('@') ? join(parts[0], parts[1]) : parts[0]
    packages.add(join(path.slice(0, first), packageName))
  }
  const notices = []
  for (const folder of packages) {
    const { name, version } = JSON.parse(await readFile(join(folder, 'package.json'), 'utf8'))
    const files = (await readdir(folder)).filter(n => /^(license|notice|copying)([-_.]|$)/i.test(n)).sort()
    if (!files.length) throw new Error('Missing license for ' + name + '@' + version)
    for (const file of files) {
      const license = (await readFile(join(folder, file), 'utf8')).replaceAll('\r\n', '\n').trimEnd()
      notices.push(name + ' ' + version + ' — ' + file + '\n\n' + license)
    }
  }
  return notices.sort().join('\n\n') + '\n'
}
