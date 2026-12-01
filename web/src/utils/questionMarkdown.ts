import DOMPurify from 'dompurify'
import { marked } from 'marked'

const FENCED_CODE_RE = /(```[\s\S]*?```)/g

const JAVA_TYPE_HEADER_RE =
  /(?:(?:package\s+[\w.]+;\s*)|(?:import\s+(?:static\s+)?[\w.*]+;\s*))*(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed)\s+)*(?:class|interface|enum|record)\s+[A-Za-z_$][\w$]*[^{;\n]*\{/g

const COMPILER_ERROR_PATTERNS: RegExp[] = [
  /class\s+[A-Za-z_$][\w$]*\s+is\s+public,\s+should\s+be\s+declared\s+in\s+a\s+file\s+named\s+[A-Za-z0-9_$.]+\.java/g,
  /Error:\s+Could not find or load main class\s+[A-Za-z0-9_.$/\\-]+(?:\s+Caused by:\s+[A-Za-z0-9_.$]+:\s+[A-Za-z0-9_.$/\\-]+)?/g,
  /(?:^|\n)[ \t]*(?:[A-Za-z0-9_./\\-]+\.java:\d+:\s*error:[^\n]+|(?:error|javac):\s*[^\n]+|Exception in thread\s+"[^"]+"[^\n]+)/g,
]

const INLINE_BACKTICK_JAVA_RE =
  /`((?:(?:package\s+[\w.]+;\s*)|(?:import\s+(?:static\s+)?[\w.*]+;\s*))*(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed)\s+)*(?:class|interface|enum|record)\s+[A-Za-z_$][\w$]*[\s\S]*?\})`/g

function findMatchingBrace(text: string, openBraceIndex: number): number {
  let depth = 0
  let inSingleQuote = false
  let inDoubleQuote = false
  let escaped = false

  for (let i = openBraceIndex; i < text.length; i++) {
    const ch = text[i]
    const next = text[i + 1]

    if (inSingleQuote || inDoubleQuote) {
      if (escaped) {
        escaped = false
        continue
      }
      if (ch === '\\') {
        escaped = true
        continue
      }
      if (inSingleQuote && ch === "'") inSingleQuote = false
      else if (inDoubleQuote && ch === '"') inDoubleQuote = false
      continue
    }

    if (ch === '/' && next === '/') {
      const newlineIdx = text.indexOf('\n', i + 2)
      if (newlineIdx === -1) break
      i = newlineIdx
      continue
    }

    if (ch === '/' && next === '*') {
      const closeCommentIdx = text.indexOf('*/', i + 2)
      // Only skip block comment if it is actually closed; quiz prompts may include
      // intentionally unclosed /* comments as syntax-error examples.
      if (closeCommentIdx !== -1) {
        i = closeCommentIdx + 1
        continue
      }
    }

    if (ch === '"') {
      inDoubleQuote = true
      continue
    }
    if (ch === "'") {
      inSingleQuote = true
      continue
    }

    if (ch === '{') {
      depth++
    } else if (ch === '}') {
      depth--
      if (depth === 0) return i
    }
  }

  return -1
}

function prettyFormatSingleLineJava(code: string): string {
  const normalized = code.trim().replace(/\s+/g, ' ')
  const lines: string[] = []
  let current = ''
  let indent = 0
  let parenDepth = 0
  let inSingle = false
  let inDouble = false
  let escaped = false

  const pushLine = () => {
    const trimmed = current.trim()
    if (trimmed) {
      lines.push(`${'    '.repeat(indent)}${trimmed}`)
    }
    current = ''
  }

  for (let i = 0; i < normalized.length; i++) {
    const ch = normalized[i]

    if (inSingle || inDouble) {
      current += ch
      if (escaped) {
        escaped = false
        continue
      }
      if (ch === '\\') {
        escaped = true
        continue
      }
      if (inSingle && ch === "'") inSingle = false
      else if (inDouble && ch === '"') inDouble = false
      continue
    }

    if (ch === '"') {
      inDouble = true
      current += ch
      continue
    }
    if (ch === "'") {
      inSingle = true
      current += ch
      continue
    }
    if (ch === '(') parenDepth++
    else if (ch === ')' && parenDepth > 0) parenDepth--

    if (ch === '{') {
      current = `${current.trimEnd()} {`
      pushLine()
      indent++
      continue
    }

    if (ch === '}') {
      pushLine()
      indent = Math.max(0, indent - 1)
      current = '}'
      // Keep trailing semicolon if e.g. anonymous class or array literal
      if (normalized[i + 1] === ';') {
        current += ';'
        i++
      }
      pushLine()
      continue
    }

    if (ch === ';' && parenDepth === 0) {
      current += ';'
      pushLine()
      continue
    }

    current += ch
  }

  pushLine()
  return lines.join('\n')
}

function formatJavaSnippet(snippet: string): string {
  const trimmed = snippet.trim()
  if (trimmed.includes('\n')) {
    return trimmed
      .split('\n')
      .map((line) => line.replace(/\s+$/, ''))
      .join('\n')
  }
  return prettyFormatSingleLineJava(trimmed)
}

function wrapUnfencedJavaBlocks(segment: string): string {
  const matches: Array<{ start: number; end: number; code: string }> = []
  JAVA_TYPE_HEADER_RE.lastIndex = 0
  let match: RegExpExecArray | null

  while ((match = JAVA_TYPE_HEADER_RE.exec(segment)) !== null) {
    const start = match.index
    if (matches.length > 0 && start < matches[matches.length - 1].end) {
      continue
    }
    const openBraceIdx = start + match[0].lastIndexOf('{')
    const closeBraceIdx = findMatchingBrace(segment, openBraceIdx)
    if (closeBraceIdx === -1) continue

    const end = closeBraceIdx + 1
    matches.push({
      start,
      end,
      code: formatJavaSnippet(segment.slice(start, end)),
    })
    JAVA_TYPE_HEADER_RE.lastIndex = end
  }

  if (matches.length === 0) return segment

  let out = ''
  let cursor = 0
  for (const m of matches) {
    out += segment.slice(cursor, m.start)
    out += `\n\n\`\`\`java\n${m.code}\n\`\`\`\n\n`
    cursor = m.end
  }
  out += segment.slice(cursor)
  return out
}

function wrapCompilerErrors(segment: string): string {
  let result = segment
  for (const pattern of COMPILER_ERROR_PATTERNS) {
    result = result.replace(pattern, (rawMatch) => {
      const leadingNewline = rawMatch.startsWith('\n') ? '\n' : ''
      const text = rawMatch.trim().replace(/\s+(Caused by:\s*)/g, '\n$1')
      return `${leadingNewline}\n\n\`\`\`text\n${text}\n\`\`\`\n\n`
    })
  }
  return result
}

export function formatQuestionMarkdown(raw: string): string {
  if (!raw) return ''
  const parts = raw.split(FENCED_CODE_RE)
  const formatted = parts
    .map((part, index) => {
      // Odd indices are existing ```...``` fenced blocks; keep untouched.
      if (index % 2 === 1) return part
      const unwrappedInlineJava = part.replace(INLINE_BACKTICK_JAVA_RE, '$1')
      const withJava = wrapUnfencedJavaBlocks(unwrappedInlineJava)
      // Re-split around newly wrapped ```java blocks before matching error lines.
      return withJava
        .split(FENCED_CODE_RE)
        .map((sub, subIdx) => (subIdx % 2 === 1 ? sub : wrapCompilerErrors(sub)))
        .join('')
    })
    .join('')

  return formatted.replace(/\n{3,}/g, '\n\n').trim()
}

export function renderQuestionMarkdown(raw: string): string {
  const markdown = formatQuestionMarkdown(raw)
  if (!markdown) return ''
  const html = marked.parse(markdown, {
    async: false,
    breaks: true,
    gfm: true,
  }) as string
  return DOMPurify.sanitize(html)
}
