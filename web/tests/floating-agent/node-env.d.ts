// Minimal ambient types for Node-based test runners when @types/node is not in web devDependencies.
declare var process: any
declare var Buffer: any
declare var __dirname: string

declare module 'node:readline' {
  const value: any
  export = value
}

declare module 'node:http' {
  const value: any
  export = value
}

declare module 'node:child_process' {
  const value: any
  export = value
}

declare module 'node:path' {
  const value: any
  export = value
}
