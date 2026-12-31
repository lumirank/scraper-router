// App store: session, the page from the URL hash, the phone menu, the error line,
// the open call, and the worker open in a dialog. Markup reads it as $store.app.

import { api } from '../api.js';

// Side menu groups and links; each page is #/<page> in the URL
export const NAV = [
  {
    group: 'Run',
    links: [{ page: 'request', label: 'New request', icon: 'send' }],
  },
  {
    group: 'Monitor',
    links: [
      { page: 'workers', label: 'Workers', icon: 'workers' },
      { page: 'metrics', label: 'Metrics', icon: 'metrics' },
      { page: 'calls', label: 'Calls', icon: 'calls' },
    ],
  },
  {
    group: 'Manage',
    links: [
      { page: 'access', label: 'Access keys', icon: 'keys' },
      { page: 'provider-keys', label: 'Provider keys', icon: 'cloud' },
      { page: 'proxies', label: 'Proxies', icon: 'proxy' },
      { page: 'cache', label: 'Cache', icon: 'cache' },
      { page: 'settings', label: 'Settings', icon: 'settings' },
      { page: 'docs', label: 'Docs', icon: 'docs' },
    ],
  },
];

const LINKS = NAV.flatMap((group) => group.links);
// Old page names that links and bookmarks still use
const RENAMED = { servers: 'workers' };
// Width where the side menu replaces the phone navbar; matches css/layout.css
const DESKTOP_QUERY = '(min-width: 1024px)';

// #/<page>, or #/calls/<id> for 1 call
function readHash() {
  const [name, id] = window.location.hash.replace(/^#\/?/, '').split('/');
  const page = RENAMED[name] || name;
  const known = LINKS.some((link) => link.page === page);
  return {
    page: known ? page : 'workers',
    callId: page === 'calls' && /^\d+$/.test(id || '') ? Number(id) : null,
  };
}

// The browser tab's title
function setTitle({ page, callId }) {
  const name = callId ? `Call #${callId}` : LINKS.find((link) => link.page === page).label;
  document.title = `${name} - Scraper Router`;
}

export function appStore() {
  return {
    nav: NAV,
    user: '',
    // The first session check finished
    checked: false,
    // page, and callId: the call of the Call page, or null
    ...readHash(),
    menuOpen: false,
    error: '',
    // Worker in the details window, and worker in the proxy dialog, or null
    worker: null,
    proxyWorker: null,
    // What the delete dialog asks about, or null; fields in js/components/delete_dialog.js
    toDelete: null,

    async init() {
      setTitle(this);
      window.addEventListener('hashchange', () => this.route());
      window.matchMedia(DESKTOP_QUERY).addEventListener('change', (event) => {
        if (event.matches) {
          this.menuOpen = false;
        }
      });
      document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') {
          this.menuOpen = false;
        }
      });
      try {
        const me = await api('GET', '/admin/me');
        this.user = me.username;
      } catch {
        this.user = '';
      } finally {
        this.checked = true;
      }
    },

    // A page change, back button included, also closes the dialogs
    route() {
      Object.assign(this, readHash());
      setTitle(this);
      this.menuOpen = false;
      this.closeDialogs();
      this.error = '';
    },

    signedIn(username) {
      this.user = username;
      this.error = '';
    },

    // Signing out unmounts every page, which stops their refresh and forgets shown keys
    signedOut() {
      this.user = '';
      this.closeDialogs();
      this.menuOpen = false;
    },

    async signOut() {
      await api('POST', '/auth/logout').catch(() => {});
      this.signedOut();
      window.Alpine.store('toasts').show('Signed out', 'muted');
    },

    fail(error) {
      this.error = error.message;
    },

    clearError() {
      this.error = '';
    },

    toggleMenu() {
      this.menuOpen = !this.menuOpen;
    },

    openWorker(worker) {
      this.worker = worker;
    },

    openProxy(worker) {
      this.proxyWorker = worker;
    },

    openDelete(item) {
      this.toDelete = item;
    },

    closeDialogs() {
      this.worker = null;
      this.proxyWorker = null;
      this.toDelete = null;
    },

    // A fresh row of a worker: an open dialog shows it
    workerChanged(fresh) {
      for (const key of ['worker', 'proxyWorker']) {
        if (this[key] && this[key].id === fresh.id) {
          this[key] = fresh;
        }
      }
    },
  };
}
