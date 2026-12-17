// x-icon: draws a stroke icon from js/lib/icons.js; x-icon.20 sets the size in px.

import { ICONS } from '../lib/icons.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
const DEFAULT_SIZE = 18;

export function icon(el, { expression, modifiers }, { evaluateLater, effect }) {
  const sizeModifier = modifiers.find((modifier) => /^\d+$/.test(modifier));
  const size = sizeModifier ? Number(sizeModifier) : DEFAULT_SIZE;
  const read = evaluateLater(expression);
  effect(() => {
    read((name) => {
      const svg = document.createElementNS(SVG_NS, 'svg');
      svg.setAttribute('width', size);
      svg.setAttribute('height', size);
      svg.setAttribute('viewBox', '0 0 24 24');
      svg.setAttribute('fill', 'none');
      svg.setAttribute('stroke', 'currentColor');
      svg.setAttribute('stroke-width', '2');
      svg.setAttribute('stroke-linecap', 'round');
      svg.setAttribute('stroke-linejoin', 'round');
      svg.setAttribute('aria-hidden', 'true');
      const path = document.createElementNS(SVG_NS, 'path');
      path.setAttribute('d', ICONS[name] || '');
      svg.append(path);
      el.replaceChildren(svg);
    });
  });
}
