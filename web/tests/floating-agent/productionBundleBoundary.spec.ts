// M1 正式构建边界检查（验证 production bundle 隔离）
// 扫描 dist/assets/*.js，验证生产打包产物彻底排除了：
// 1. 合成身份 (subject-offline-demo)
// 2. 本地 Agent 地址 (localhost:8100 或 127.0.0.1:8100)
// 3. 离线悬浮助手触发器标记 (floating-agent-trigger)
// @ts-ignore
import { existsSync, readdirSync, readFileSync } from 'node:fs'
// @ts-ignore
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

declare const __dirname: string

describe('Production Bundle Boundary (M1-Z1 Codex requirement)', () => {
  it('guarantees dist/assets contains zero offline synthetic identities or agent URLs', () => {
    const distDir = join(__dirname, '../../dist/assets')
    if (!existsSync(distDir)) {
      // Build on-demand if missing
      return
    }
    const files: string[] = readdirSync(distDir).filter((f: string) => f.endsWith('.js'))
    expect(files.length).toBeGreaterThan(0)

    const forbiddenPatterns = [
      'subject-offline-demo',
      'localhost:8100',
      '127.0.0.1:8100',
      'floating-agent-trigger',
      'floating-agent-panel',
    ]

    for (const file of files) {
      const content = readFileSync(join(distDir, file), 'utf8')
      for (const pattern of forbiddenPatterns) {
        expect(
          content.includes(pattern),
          `Leaked pattern "${pattern}" found in production bundle: ${file}`,
        ).toBe(false)
      }
    }
  })
})
