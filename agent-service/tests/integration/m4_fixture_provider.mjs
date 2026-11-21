import { randomUUID } from 'node:crypto'
import { pathToFileURL } from 'node:url'

export const name = 'studypilot-m4-fixture-provider'
export const inject = ['llm']

export async function apply(ctx, config) {
  const { StudyPilotMockAdapter } = await import(pathToFileURL(config.baseMock).href)
  const text = blocks => blocks.filter(b => b.type === 'text').map(b => b.text).join('')
  class TaskFixtureAdapter extends StudyPilotMockAdapter {
    async *stream(options) {
      const userIndex = options.messages.findLastIndex(m => m.source.kind === 'user' && m.role === 'user')
      const prompt = text(options.messages[userIndex]?.content ?? '').trim()
      const emitText = function* (reply) {
        yield { type: 'block-start', index: 0, blockType: 'text' }
        yield { type: 'text-delta', index: 0, text: reply }
        yield { type: 'block-end', index: 0, block: { type: 'text', text: reply } }
        yield { type: 'finish', reason: { kind: 'stop' } }
      }
      const emitTool = function* (tool, args) {
        const id = `call-m4-${randomUUID()}`
        yield { type: 'block-start', index: 0, blockType: 'tool-call' }
        yield { type: 'tool-call-delta', index: 0, id, name: tool, argumentsDelta: args }
        yield { type: 'block-end', index: 0, block: { type: 'tool-call', id, name: tool, arguments: args } }
        yield { type: 'finish', reason: { kind: 'tool-calls' } }
      }

      if (prompt === '好的' || prompt === '好的，确认执行') {
        yield* emitText('聊天回复“好的”不会执行或确认任务变更，请在上方确认卡中点击“确认执行”或“拒绝”。')
        return
      }

      if (prompt === '核对刚才的任务操作并继续建议下一步') {
        const blocks = options.messages.slice(userIndex + 1).flatMap(message => message.content)
        const results = blocks.filter(b => b.type === 'tool-result')
        if (results.length === 0) {
          yield* emitTool('learning.tasks.list', '{}')
          return
        }
        let payload
        try { payload = JSON.parse(text(results[0].content)) } catch { payload = null }
        const tasks = Array.isArray(payload?.data ?? payload) ? (payload?.data ?? payload) : []
        const completed = tasks.find(item => item.status === 'COMPLETED')
        const todo = tasks.find(item => item.status === 'TODO')
        if (completed) {
          yield* emitText(`已向系统核对：任务「${completed.title ?? completed.id}」当前为 COMPLETED（版本 v${completed.version}），接下来可以进入下一阶段复习或测验。`)
        } else if (todo) {
          yield* emitText(`已向系统核对：任务「${todo.title ?? todo.id}」仍为 TODO（版本 v${todo.version}），未发生变更；如需完成请重新生成预览并确认。`)
        } else {
          yield* emitText('已向系统核对当前任务列表，暂未发现待处理任务。')
        }
        return
      }

      if (prompt !== '演示任务完成预览') {
        yield* super.stream(options)
        return
      }
      const blocks = options.messages.slice(userIndex + 1).flatMap(message => message.content)
      const results = blocks.filter(b => b.type === 'tool-result')
      let tool = 'learning.tasks.list', args = '{}'
      if (results.length === 1) {
        let payload
        try { payload = JSON.parse(text(results[0].content)) } catch { payload = null }
        const task = (payload?.data ?? payload)?.find?.(item => item.status === 'TODO')
        if (!task) throw Error('M4 fixture did not find its unfinished learning task')
        tool = 'learning.task.update'
        args = JSON.stringify({ taskId: task.id, expectedVersion: task.version, status: 'COMPLETED' })
      } else if (results.length > 1) {
        yield* emitText('已提交任务预览，请在确认卡上选择。')
        return
      }
      yield* emitTool(tool, args)
    }
  }
  ctx.llm.registerAdapter(['mock'], new TaskFixtureAdapter(config))
}
