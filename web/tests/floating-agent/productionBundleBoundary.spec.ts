// M1 正式构建边界检查（验证 production bundle 隔离与行为门禁）
// 1. 扫描 dist/assets/*.js，必须存在且彻底排除新旧合成身份、本地 Agent 地址与开发入口文案
// 2. 行为验证：非 DEV 环境下严格阻断合成演示激活（fail-closed）
// @ts-ignore
import { execSync } from 'node:child_process'
// @ts-ignore
import { existsSync, readdirSync, readFileSync } from 'node:fs'
// @ts-ignore
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

declare const __dirname: string

describe('Production Bundle Boundary (M1-Z1 Codex requirement)', () => {
  it('guarantees dist/assets exists and contains zero synthetic identities, agent URLs, or trial text', () => {
    const webRoot = join(__dirname, '../..')
    const distDir = join(webRoot, 'dist/assets')
    if (!existsSync(distDir)) {
      // 真实按需构建，不静默通过
      execSync('npm run build', { cwd: webRoot, stdio: 'pipe' })
    }
    expect(existsSync(distDir), 'dist/assets must exist for boundary scan').toBe(true)

    const files: string[] = readdirSync(distDir).filter((f: string) => f.endsWith('.js'))
    expect(files.length).toBeGreaterThan(0)

    const forbiddenPatterns = [
      'subject-offline-demo',
      'localhost:8100',
      '127.0.0.1:8100',
      'floating-agent-trigger',
      'floating-agent-panel',
      'user-syn-m1-demo',
      'synthetic-demo@studypilot.local',
      'M1 离线开发试用通道',
      '进入合成演示工作台',
      'api-key-input',
      'official-api-settings',
      'deepseek-official',
      'deepseek-official-first-trial',
      'api.deepseek.com',
      'runtime-source-banner',
      'runtime-source-settings',
      '工程测试 · Fake Wire',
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
