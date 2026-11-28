import { fork } from 'node:child_process'
import { createHash, createHmac, randomBytes } from 'node:crypto'
import { link, mkdir, readFile, realpath, unlink, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { dirname, isAbsolute, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const daemon = fileURLToPath(new URL('./browser-daemon.mjs', import.meta.url))
const starting = new Map()

function userState() {
  if (process.platform === 'win32') return process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
  if (process.platform === 'darwin') return join(homedir(), 'Library', 'Application Support')
  return process.env.XDG_STATE_HOME || join(homedir(), '.local', 'state')
}

async function viewKey(directory, id) {
  await mkdir(directory, { recursive: true, mode: 0o700 })
  const path = join(directory, id + '.key')
  try {
    const saved = await readFile(path, 'utf8')
    if (!/^[0-9a-f]{64}$/.test(saved)) throw new Error('Invalid local browser state.')
    return saved
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
  // Publish a complete private file just once, including when several MCP hosts open together.
  const key = randomBytes(32).toString('hex')
  const temporary = path + '.' + randomBytes(8).toString('hex') + '.tmp'
  await writeFile(temporary, key, { mode: 0o600, flag: 'wx' })
  try {
    await link(temporary, path)
    return key
  } catch (error) {
    if (error.code !== 'EEXIST') throw error
    return await viewKey(directory, id)
  } finally {
    await unlink(temporary)
  }
}

async function active(origin, key, fingerprint) {
  const nonce = randomBytes(16).toString('hex')
  try {
    const response = await fetch(origin + '/health/' + nonce, {
      redirect: 'error', signal: AbortSignal.timeout(800),
    })
    // Do not send the key or follow redirects to a different local service occupying this port.
    const valid = response.ok && response.headers.get('x-wiki-proof') ===
      createHmac('sha256', key).update(fingerprint + nonce).digest('hex')
    await response.body?.cancel()
    return valid
  } catch { return false }
}

function launch(options) {
  return new Promise((accept, reject) => {
    const child = fork(daemon, [], {
      detached: true, windowsHide: true, stdio: ['ignore', 'ignore', 'ignore', 'ipc'], execArgv: [],
    })
    const timeout = setTimeout(() => {
      child.kill()
      reject(new Error('The local research library browser did not start in time.'))
    }, 10_000)
    const done = () => {
      clearTimeout(timeout)
      if (child.connected) child.disconnect()
      child.unref()
    }
    child.once('error', error => { done(); reject(error) })
    child.once('exit', () => { done(); reject(new Error('The local research library browser could not start.')) })
    child.once('message', message => {
      done()
      if (message === 'ready' || message === 'occupied') accept(message)
      else reject(new Error('The local research library browser could not load its files.'))
    })
    child.send(options, error => { if (error) { done(); reject(error) } })
  })
}

async function start(dbPath, stateDir) {
  const canonical = async path => {
    const value = await realpath(path).catch(error => {
      if (error.code === 'ENOENT') return resolve(path)
      throw error
    })
    return process.platform === 'win32' ? value.toLowerCase() : value
  }
  const identity = [await canonical(dbPath), await canonical(dirname(daemon))]
  const id = createHash('sha256').update(JSON.stringify(identity)).digest('hex')
  const key = await viewKey(stateDir, id)
  const assets = await Promise.all([daemon, join(dirname(daemon), 'browser.html')].map(path => readFile(path)))
  const fingerprint = assets.reduce((digest, asset) => digest.update(asset), createHash('sha256')).digest('hex')
  const first = 18000 + (Number.parseInt(id.slice(0, 8), 16) % 26000)
  for (let port = first; port < first + 20; port++) {
    const origin = 'http://127.0.0.1:' + port
    if (await active(origin, key, fingerprint) ||
        await launch({ dbPath, key, port, keyPath: join(stateDir, id + '.key'), fingerprint }) === 'ready' ||
        await active(origin, key, fingerprint)) {
      return origin + '/#key=' + key
    }
  }
  throw new Error('No local port is available for the research library browser.')
}

export async function ensureLocalBrowser({ dbPath, stateDir = join(userState(), 'DeepSeekHarness', 'research-wiki-browser') }) {
  if (!isAbsolute(dbPath) || !isAbsolute(stateDir)) throw new Error('The wiki database and browser state require absolute paths.')
  const id = JSON.stringify([dbPath, stateDir])
  if (!starting.has(id)) starting.set(id, start(dbPath, stateDir).finally(() => starting.delete(id)))
  return starting.get(id)
}
