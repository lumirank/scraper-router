// A dialog over the page, open while $store.app[key] holds an item; it keeps focus inside.
// Spread into a component: { ...dialog(key), ... }. onOpen(item) runs for each new item.

export function dialog(key) {
  return {
    // The element that had focus before the dialog opened; it gets focus back on close
    opener: null,

    init() {
      this.$watch(`$store.app.${key}`, (item, previous) => {
        if (!item) {
          this.giveFocusBack();
          return;
        }
        if (!previous) {
          this.opener = document.activeElement;
          this.$nextTick(() => this.$refs.first && this.$refs.first.focus());
        }
        // A poll swaps in a fresh row of the same item; only a new one reloads
        if (!previous || previous.id !== item.id) {
          this.onOpen(item);
        }
      });
    },

    // The opener may be gone, as a page change also closes the dialog
    giveFocusBack() {
      if (this.opener && this.opener.isConnected) {
        this.opener.focus();
      }
      this.opener = null;
    },

    // Tab and Shift+Tab cycle inside the dialog
    keepFocus(event) {
      const items = [...this.$refs.dialog.querySelectorAll('button, a[href], input, select, [tabindex="0"]')].filter(
        (item) => !item.disabled && item.offsetParent !== null,
      );
      if (items.length === 0) {
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    },

    close() {
      window.Alpine.store('app').closeDialogs();
    },
  };
}
