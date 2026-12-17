// x-clickable: a clickable row also opens from the keyboard, with Tab then Enter or Space.
// x-clickable="kind === 'client'" turns it on only while the expression is true.

export function clickable(el, { expression }, { evaluateLater, effect, cleanup }) {
  const read = expression ? evaluateLater(expression) : null;
  let on = !read;

  // Only a key pressed on the row itself; a button or switch inside keeps its own keys
  const press = (event) => {
    if (!on || event.target !== el || (event.key !== 'Enter' && event.key !== ' ')) {
      return;
    }
    event.preventDefault();
    el.click();
  };
  el.addEventListener('keydown', press);
  cleanup(() => el.removeEventListener('keydown', press));

  const apply = () => {
    if (on) {
      el.setAttribute('tabindex', '0');
    } else {
      el.removeAttribute('tabindex');
    }
  };
  if (!read) {
    apply();
    return;
  }
  effect(() => {
    read((value) => {
      on = Boolean(value);
      apply();
    });
  });
}
