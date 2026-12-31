// Confirm dialog of every delete; pages open it with $store.app.openDelete(item).
// item: { id, title, action, effect, note, url, toast(reply), done() }

import { api } from '../api.js';
import { dialog } from './dialog.js';

export function deleteDialog() {
  return {
    ...dialog('toDelete'),
    deleting: false,
    // Why the last try failed; the page's error line sits under the dialog
    error: '',

    onOpen() {
      this.error = '';
    },

    async confirm(item) {
      this.deleting = true;
      this.error = '';
      let reply;
      try {
        reply = await api('DELETE', item.url);
      } catch (error) {
        this.error = error.message;
        return;
      } finally {
        this.deleting = false;
      }
      window.Alpine.store('toasts').show(item.toast(reply));
      this.close();
      await item.done().catch((error) => window.Alpine.store('app').fail(error));
    },
  };
}
