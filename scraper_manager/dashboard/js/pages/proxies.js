// Proxies page: add and edit form, and the proxy list. The server window assigns them.

import { api } from '../api.js';

const BLANK = { name: '', server: '', username: '', password: '' };

export function proxiesPage() {
  return {
    proxies: [],
    form: { ...BLANK },
    // The proxy the form edits, or null when it adds one
    editing: null,
    // Id of the proxy whose Delete button waits for a second click
    confirmId: null,
    ready: false,
    loading: false,
    saving: false,

    async init() {
      await this.refresh();
    },

    async refresh() {
      this.loading = true;
      try {
        await this.load();
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.loading = false;
        this.ready = true;
      }
    },

    async load() {
      this.proxies = await api('GET', '/admin/proxies');
    },

    edit(proxy) {
      this.editing = proxy;
      this.form = { name: proxy.name, server: proxy.server, username: proxy.username, password: '' };
      this.$nextTick(() => this.$refs.name.focus());
    },

    reset() {
      this.editing = null;
      this.form = { ...BLANK };
    },

    // The address holds a login; the username and password fields then stay out
    hasLogin() {
      return this.form.server.includes('@');
    },

    // An edit with a blank password keeps the old one, unless the username goes too
    body() {
      const { password, ...rest } = this.form;
      if (this.hasLogin()) {
        return { name: rest.name, server: rest.server };
      }
      return this.editing && !password && rest.username ? rest : { ...rest, password };
    },

    passwordHint() {
      return this.editing && this.editing.has_password ? 'unchanged' : 'optional';
    },

    async save() {
      this.saving = true;
      try {
        if (this.editing) {
          await api('PATCH', `/admin/proxies/${this.editing.id}`, this.body());
        } else {
          await api('POST', '/admin/proxies', this.body());
        }
        window.Alpine.store('toasts').show(this.editing ? 'Proxy saved' : 'Proxy added');
        this.reset();
        await this.refresh();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.saving = false;
      }
    },

    // The first click asks, the second deletes
    async remove(proxy) {
      if (this.confirmId !== proxy.id) {
        this.confirmId = proxy.id;
        return;
      }
      this.confirmId = null;
      try {
        await api('DELETE', `/admin/proxies/${proxy.id}`);
        if (this.editing && this.editing.id === proxy.id) {
          this.reset();
        }
        window.Alpine.store('toasts').show('Proxy deleted');
        await this.refresh();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },
  };
}
