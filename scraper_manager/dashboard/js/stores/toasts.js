// Short note after an action, at the bottom centre; markup reads it as $store.toasts.

// How long a note stays
const TOAST_MS = 1800;

export function toastsStore() {
  return {
    text: '',
    // ok, muted, or bad
    tone: 'ok',
    timer: null,

    show(text, tone = 'ok') {
      this.text = text;
      this.tone = tone;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => {
        this.text = '';
      }, TOAST_MS);
    },
  };
}
