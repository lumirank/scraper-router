// App store: session, the page from the URL hash, the phone menu, the error line,
// and the worker open in the server window. Markup reads it as $store.app.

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
      { page: 'servers', label: 'Servers', icon: 'servers' },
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

const PAGES = NAV.flatMap((group) => group.links.map((link) => link.page));
// Width where the side menu replaces the phone navbar; matches css/layout.css
const DESKTOP_QUERY = '(min-width: 1024px)';

function pageFromHash() {
  const page = window.location.hash.replace(/^#\/?/, '');
  return PAGES.includes(page) ? page : 'servers';
}

export function appStore() {
  return {
    nav: NAV,
    user: '',
    // The first session check finished
    checked: false,
    page: pageFromHash(),
    menuOpen: false,
    error: '',
    // Worker shown in the server window, or null
    server: null,

    async init() {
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

    // A page change, back button included, also closes the server window
    route() {
      this.page = pageFromHash();
      this.menuOpen = false;
      this.server = null;
      this.error = '';
    },

    signedIn(username) {
      this.user = username;
      this.error = '';
    },

    // Signing out unmounts every page, which stops their refresh and forgets shown keys
    signedOut() {
      this.user = '';
      this.server = null;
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

    openServer(worker) {
      this.server = worker;
    },

    closeServer() {
      this.server = null;
    },
  };
}
