// x-trunc: text cut with "..." on 1 line; the full value shows on hover.
// x-url: the same for a URL or query; an http or https value opens in a new tab.
// Both write text nodes only, never HTML: values come from clients.

import { linkable } from '../lib/format.js';

export function trunc(el, { expression }, { evaluateLater, effect }) {
  el.classList.add('trunc');
  const read = evaluateLater(expression);
  effect(() => {
    read((value) => {
      const text = value === null || value === undefined ? '' : String(value);
      el.textContent = text;
      el.title = text;
    });
  });
}

// x-url.wrap shows the full value on several lines, for details
export function url(el, { expression, modifiers }, { evaluateLater, effect }) {
  el.classList.add(modifiers.includes('wrap') ? 'wrap' : 'trunc');
  const read = evaluateLater(expression);
  effect(() => {
    read((value) => {
      const text = value === null || value === undefined ? '' : String(value);
      el.title = text;
      if (!linkable(text)) {
        el.textContent = text;
        return;
      }
      const link = document.createElement('a');
      link.href = text.trim();
      link.target = '_blank';
      link.rel = 'noopener';
      link.className = 'url-link';
      link.textContent = text;
      // A link inside a clickable row opens the page, not the row's details
      link.addEventListener('click', (event) => event.stopPropagation());
      el.replaceChildren(link);
    });
  });
}
