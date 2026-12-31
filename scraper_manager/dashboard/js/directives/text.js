// x-trunc: text cut with "..." on 1 line; the full value shows on hover.
// x-url: the same for a URL or query; an http or https value opens in a new tab.
// x-ago: a date as time ago; the full date shows on hover. A value that is no date shows as is.
// All write text nodes only, never HTML: values come from clients.

import { ago as agoText, linkable, when } from '../lib/format.js';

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

// $store.clock.now ticks, so an open page keeps its times right
export function ago(el, { expression }, { evaluateLater, effect }) {
  el.classList.add('trunc');
  const read = evaluateLater(expression);
  effect(() => {
    const now = window.Alpine.store('clock').now;
    read((value) => {
      const isDate = Boolean(value) && !Number.isNaN(Date.parse(value));
      el.textContent = isDate ? agoText(value, now) : value || '';
      el.title = isDate ? when(value) : '';
    });
  });
}

// x-url.wrap shows the full value on several lines, for details; a row drops https://
export function url(el, { expression, modifiers }, { evaluateLater, effect }) {
  const wrap = modifiers.includes('wrap');
  el.classList.add(wrap ? 'wrap' : 'trunc');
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
      link.textContent = wrap ? text : text.trim().replace(/^https?:\/\/(www\.)?/i, '');
      // A link inside a clickable row opens the page, not the row's details
      link.addEventListener('click', (event) => event.stopPropagation());
      el.replaceChildren(link);
    });
  });
}
