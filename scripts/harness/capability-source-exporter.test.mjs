import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

test('Java descriptors export output must exist and be valid', () => {
  const targetPath = 'contracts/agent-capabilities/generated/descriptors.json';
  assert.ok(existsSync(targetPath), `导出的 descriptors.json 必须存在于 ${targetPath}`);
  const content = JSON.parse(readFileSync(targetPath, 'utf8'));
  assert.equal(Array.isArray(content), true, 'descriptors.json 必须是工具描述符数组');
  assert.equal(content.length, 65, `必须包含全部 65 个 Java 真实注册工具，当前: ${content.length}`);
});

test('exported schemas use stable key and required ordering across JVM processes', () => {
  const descriptors = JSON.parse(readFileSync('contracts/agent-capabilities/generated/descriptors.json', 'utf8'));
  function check(value, path) {
    if (Array.isArray(value)) {
      value.forEach((item, i) => check(item, `${path}[${i}]`));
    } else if (value && typeof value === 'object') {
      assert.deepEqual(Object.keys(value), Object.keys(value).sort(), `${path}: object keys must be canonical`);
      for (const [key, child] of Object.entries(value)) {
        if (key === 'required' && Array.isArray(child)) {
          assert.deepEqual(child, [...child].sort(), `${path}.required is an unordered set`);
        }
        check(child, `${path}.${key}`);
      }
    }
  }
  for (const descriptor of descriptors) {
    check(descriptor.inputSchema, `${descriptor.name}.inputSchema`);
    check(descriptor.outputSchema, `${descriptor.name}.outputSchema`);
  }
});
