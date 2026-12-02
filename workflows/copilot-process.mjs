import { execFile } from 'node:child_process'

export function controller(helper, args, { input, signal } = {}) {
  return new Promise((resolve, reject) => {
    const child = execFile('python3', [helper, ...args], {
      signal, timeout: 30000, maxBuffer: 64 * 1024 * 1024
    }, (error, stdout, stderr) => {
      let result
      try {
        result = JSON.parse(stdout)
      } catch {
        reject(error ?? new Error(`Controller returned no JSON: ${stderr}`))
        return
      }
      if (error || result.ok === false) {
        reject(new Error(result.error ?? stderr ?? String(error)))
        return
      }
      resolve(result)
    })
    child.stdin.on('error', () => {})
    child.stdin.end(input === undefined ? undefined : JSON.stringify(input))
  })
}
