// Only flag a direct callback index on a call with no visible per-item inputs.
// An external binding may still be mutable. This is a review hint, never a fix.
const methods = new Set(['every', 'some', 'map', 'flatMap', 'filter', 'forEach',
  'find', 'findIndex', 'findLast', 'findLastIndex']);

function smallTable(node) {
  return node.type === 'ArrayExpression' && node.elements.length <= 3 &&
    !node.elements.some(item => item?.type === 'SpreadElement');
}

function candidate(node) {
  if (!node.computed || node.property.type !== 'Identifier' ||
      node.object.type !== 'CallExpression') return;
  let fn = node.parent;
  while (fn && !['ArrowFunctionExpression', 'FunctionExpression', 'FunctionDeclaration'].includes(fn.type)) {
    fn = fn.parent;
  }
  const loop = fn?.parent;
  if (loop?.type !== 'CallExpression' || loop.arguments[0] !== fn ||
      loop.callee.type !== 'MemberExpression' || loop.callee.computed ||
      !methods.has(loop.callee.property.name) || smallTable(loop.callee.object)) return;
  const index = fn.params[1];
  if (index?.type === 'Identifier' && index.name === node.property.name) return fn;
}

function simple(node, external) {
  switch (node.type) {
    case 'Identifier': return external(node);
    case 'Literal': return true;
    case 'MemberExpression':
      return simple(node.object, external) && (!node.computed || simple(node.property, external));
    default: return false;
  }
}

export default {
  meta: {
    type: 'suggestion',
    schema: [],
    messages: {
      review: '逐項回呼以索引讀取呼叫結果，可能每項都重算整批。先查成本與副作用，確認結果不變才移到迴圈外。',
    },
  },
  create(context) {
    const { sourceCode } = context;
    return {
      MemberExpression(node) {
        const fn = candidate(node);
        if (!fn) return;
        const scope = sourceCode.getScope(node);
        const callback = sourceCode.getScope(fn);
        // A block may shadow the index. Resolve the actual parameter by identity.
        const binding = scope.references.find(ref => ref.identifier === node.property)?.resolved;
        if (!binding || !binding.identifiers.includes(fn.params[1])) return;
        const external = id => callback.through.some(ref => ref.identifier === id);
        const call = node.object;
        if (simple(call.callee, external) && call.arguments.every(arg => simple(arg, external))) {
          context.report({ node: call, messageId: 'review' });
        }
      },
    };
  },
};
