// Proxies page: add and edit form, and the proxy list. The Workers page assigns them.

import { api } from '../api.js';

const BLANK = { name: '', server: '', username: '', password: '' };

export function proxiesPage() {
  return {
    proxies: [],
    form: { ...BLANK },
    // The proxy the form edits, or null when it adds one
    editing: null,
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

    askDelete(proxy) {
      const count = proxy.workers === 1 ? '1 worker uses it and goes' : `${proxy.workers} workers use it and go`;
      window.Alpine.store('app').openDelete({
        id: proxy.id,
        title: `Delete ${proxy.name}?`,
        action: 'Delete proxy',
        toast: () => 'Proxy deleted',
        url: `/admin/proxies/${proxy.id}`,
        effect: proxy.workers
          ? `${count} back to a direct connection: running jobs finish, then the scraper containers restart.`
          : 'No worker uses it.',
        note: 'Requests that send its id get 400.',
        done: async () => {
          if (this.editing && this.editing.id === proxy.id) {
            this.reset();
          }
          await this.refresh();
        },
      });
    },
  };
}
