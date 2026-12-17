// x-badge: sets a badge's text and colour from js/lib/status.js.
// Value: [group, value] or [group, value, text], or { tone, text } for custom text.
// The element keeps its own classes (.pill, .tag, .chip); do not add :class to it.

import { label, tone } from '../lib/status.js';

function resolve(value) {
  if (Array.isArray(value)) {
    const [group, key, text] = value;
    return { toneName: tone(group, key), text: text ?? label(group, key) };
  }
  return { toneName: value.tone || 'neutral', text: value.text };
}

export function badge(el, { expression }, { evaluateLater, effect }) {
  const baseClass = el.className;
  const read = evaluateLater(expression);
  effect(() => {
    read((value) => {
      const { toneName, text } = resolve(value);
      el.className = `${baseClass} tone-${toneName}`;
      el.textContent = text ?? '';
      el.title = text ?? '';
    });
  });
}
