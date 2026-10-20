// This verifier accepts only flat record factories with a single direct construction.
function tokenize(source) {
  const tokens = [];
  let i = 0;
  while (i < source.length) {
    const rest = source.slice(i);
    if (/^\s/.test(rest)) { i++; continue; }
    if (rest.startsWith('//')) {
      i += 2;
      while (i < source.length && source[i] !== '\n' && source[i] !== '\r') i++;
      continue;
    }
    if (rest.startsWith('/*')) {
      const end = source.indexOf('*/', i + 2);
      if (end < 0) throw new Error('Unterminated comment');
      i = end + 2;
      continue;
    }
    if (rest[0] === '"' || rest[0] === "'") {
      const quote = source[i++];
      let closed = false;
      while (i < source.length) {
        const ch = source[i++];
        if (ch === '\\') { i++; continue; }
        if (ch === quote) { closed = true; break; }
        if (ch === '\n' || ch === '\r') break;
      }
      if (!closed) throw new Error('Unterminated literal');
      tokens.push('#literal');
      continue;
    }
    const identifier = rest.match(/^[A-Za-z_$][A-Za-z0-9_$]*/);
    if (identifier) {
      tokens.push(identifier[0]);
      i += identifier[0].length;
    } else {
      tokens.push(source[i++]);
    }
  }
  return tokens;
}

function closing(tokens, start) {
  const pairs = { '(': ')', '{': '}', '[': ']' };
  const stack = [];
  for (let i = start; i < tokens.length; i++) {
    const token = tokens[i];
    if (pairs[token]) stack.push(pairs[token]);
    else if ([')', '}', ']'].includes(token)) {
      if (stack.pop() !== token) throw new Error('Mismatched delimiters');
      if (!stack.length) return i;
    }
  }
  throw new Error('Unclosed delimiter');
}

export function validateFactorySource(dtoClass, methodName, source) {
  const fail = (code, detail) => ({ ok: false, reason: `${code}: ${dtoClass}.${methodName}: ${detail}` });
  const identifier = /^[A-Za-z_$][A-Za-z0-9_$]*$/;
  try {
    // Java translates Unicode escapes before lexing; that syntax is outside this subset.
    if (/\\u/.test(source)) return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Unicode escapes are not supported');
    const tokens = tokenize(source);
    const records = tokens.flatMap((token, i) => token === 'record' && tokens[i + 1] === dtoClass ? [i] : []);
    if (records.length !== 1) return fail('ERR_UNPROVEN_FACTORY_RECORD', 'Expected one unambiguous record declaration');
    const record = records[0];
    // Only package/import declarations may precede the public record.
    let header = 0;
    while (['package', 'import'].includes(tokens[header])) {
      const end = tokens.indexOf(';', header);
      if (end < 0 || !tokens.slice(header + 1, end).every(t => identifier.test(t) || t === '.' || t === '*')) {
        return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Unsupported package/import declaration');
      }
      header = end + 1;
    }
    if (tokens[header] === 'public') header++;
    if (header !== record || tokens[record + 2] !== '(') {
      return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Unsupported record declaration context');
    }
    const fieldsEnd = closing(tokens, record + 2);
    const fieldTokens = tokens.slice(record + 3, fieldsEnd);
    const fields = [];
    for (let i = 0; i < fieldTokens.length; i += 3) {
      if (!identifier.test(fieldTokens[i] || '') || !identifier.test(fieldTokens[i + 1] || '') ||
          (i + 2 < fieldTokens.length && fieldTokens[i + 2] !== ',')) {
        return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Only simple typed record components are supported');
      }
      fields.push(fieldTokens[i + 1]);
    }
    if (!fields.length || new Set(fields).size !== fields.length || fieldTokens.at(-1) === ',') {
      return fail('ERR_UNPROVEN_FACTORY_RECORD', 'Record components are empty or ambiguous');
    }
    const recordOpen = fieldsEnd + 1;
    if (tokens[recordOpen] !== '{') return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Expected record body');
    const recordEnd = closing(tokens, recordOpen);
    if (recordEnd !== tokens.length - 1) return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Unexpected content after record');
    const members = tokens.slice(recordOpen + 1, recordEnd);
    const prefix = ['public', 'static', dtoClass, methodName, '('];
    if (!prefix.every((token, i) => members[i] === token)) {
      const exists = members.some((token, i) => token === methodName && members[i + 1] === '(');
      return fail(exists ? 'ERR_UNSUPPORTED_FACTORY_SYNTAX' : 'ERR_NONEXISTENT_FACTORY_METHOD',
        'Expected one public static factory with the declared DTO return type');
    }
    const paramsEnd = closing(members, 4);
    const params = members.slice(5, paramsEnd);
    if (params[0] === 'final') params.shift();
    if (params.length !== 2 || !params.every(token => identifier.test(token))) {
      return fail('ERR_UNPROVEN_FACTORY_METHOD', 'Expected exactly one simple source parameter');
    }
    const sourceName = params[1];
    const methodOpen = paramsEnd + 1;
    if (members[methodOpen] !== '{') return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Expected factory body');
    const methodEnd = closing(members, methodOpen);
    if (methodEnd !== members.length - 1) return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Extra record members or constructors are not proven');
    const body = members.slice(methodOpen + 1, methodEnd);
    if (body.filter(token => token === 'return').length !== 1) {
      return fail('ERR_UNSUPPORTED_FACTORY_CONTROL_FLOW', 'Expected exactly one return in the complete factory body');
    }
    if (body[0] !== 'return' || body[1] !== 'new' || body[2] !== dtoClass || body[3] !== '(') {
      return fail('ERR_FACTORY_DISCARDS_SOURCE', 'Only a single direct DTO constructor return is proven');
    }
    const argsEnd = closing(body, 3);
    if (argsEnd !== body.length - 2 || body.at(-1) !== ';') {
      return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', 'Wrapper, extra statements, or trailing expressions are not proven');
    }
    const args = body.slice(4, argsEnd);
    let cursor = 0;
    for (const field of fields) {
      const cap = field[0].toUpperCase() + field.slice(1);
      const accessors = [field, `get${cap}`, `is${cap}`];
      if (args[cursor] !== sourceName || args[cursor + 1] !== '.' || !accessors.includes(args[cursor + 2]) ||
          args[cursor + 3] !== '(' || args[cursor + 4] !== ')') {
        return fail('ERR_FACTORY_DISCARDS_SOURCE', `Component '${field}' must map directly from ${sourceName}.${field}()/get${cap}()/is${cap}()`);
      }
      cursor += 5;
      if (field !== fields.at(-1)) {
        if (args[cursor++] !== ',') return fail('ERR_UNPROVEN_FACTORY_FIELDS', `Missing separator after '${field}'`);
      }
    }
    if (cursor !== args.length) return fail('ERR_UNPROVEN_FACTORY_FIELDS', 'Constructor arity or field expressions are not proven');
    return { ok: true };
  } catch (error) {
    return fail('ERR_UNSUPPORTED_FACTORY_SYNTAX', error.message);
  }
}
