import { execFile } from 'node:child_process'
import { join } from 'node:path'
import { promisify } from 'node:util'

const exec = promisify(execFile)
const personalSource = /^zotero-user-([A-Z0-9]{8})$/
const launchError = '未能打开 Zotero。请确认此电脑已安装 Zotero，或复制链接后重试。'

export const zoteroOpenInput = {
  type: 'object',
  properties: { source_id: { type: 'string', pattern: personalSource.source } },
  required: ['source_id'],
  additionalProperties: false,
}

async function dispatchZotero(uri, signal) {
  const options = { signal, timeout: 8_000, windowsHide: true }
  try {
    if (process.platform === 'win32') {
      const system = join(process.env.SystemRoot || 'C:\\Windows', 'System32')
      await exec(join(system, 'reg.exe'), ['query', 'HKCR\\zotero', '/v', 'URL Protocol'], options)
      await exec(join(system, 'rundll32.exe'), ['url.dll,FileProtocolHandler', uri], options)
    } else if (process.platform === 'darwin') {
      await exec('/usr/bin/open', [uri], options)
    } else if (process.platform === 'linux') {
      await exec('xdg-open', [uri], options)
    } else throw new Error('No protocol handler for this platform')
  } catch {
    signal?.throwIfAborted()
    throw new Error(launchError)
  }
}

export function createZoteroLauncher(runtime, dispatch = dispatchZotero) {
  return async function openZotero(input, signal) {
    const sourceId = input?.source_id
    const match = typeof sourceId === 'string' && personalSource.exec(sourceId)
    if (!match || match[0] !== sourceId || !Object.hasOwn(input, 'source_id') || Object.keys(input).length !== 1) {
      throw new Error('请选择从 Zotero 个人库导入的论文。')
    }
    // Read only one character to verify a registered paper, including pending
    // papers. Neither the caller nor the Zotero handler receives this text.
    const source = await runtime.run('read', { source_id: sourceId, offset: 0, limit: 1 }, signal)
    if (source?.source_id !== sourceId || source.kind !== 'paper') {
      throw new Error('这篇论文已从本机研究经验库移除，或没有对应的 Zotero 条目。')
    }
    signal?.throwIfAborted()
    await dispatch('zotero://select/library/items/' + match[1], signal)
    return { dispatched: true }
  }
}
