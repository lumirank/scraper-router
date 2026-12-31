// Entry point: loads the partials, registers stores, pages, directives, and helpers,
// then starts Alpine. Alpine loads last so every name exists before it reads the page.

import { deleteDialog } from './components/delete_dialog.js';
import { badge } from './directives/badge.js';
import { clickable } from './directives/clickable.js';
import { icon } from './directives/icon.js';
import { ago, trunc, url } from './directives/text.js';
import { calls } from './lib/calls.js';
import { copyText } from './lib/clipboard.js';
import { fmt } from './lib/format.js';
import { status } from './lib/status.js';
import { workers } from './lib/workers.js';
import { accessKeysPage } from './pages/access_keys.js';
import { cachePage } from './pages/cache.js';
import { callPage } from './pages/call.js';
import { callsPage } from './pages/calls.js';
import { docsPage } from './pages/docs.js';
import { providerKeysPage } from './pages/provider_keys.js';
import { proxiesPage } from './pages/proxies.js';
import { metricsPage } from './pages/metrics.js';
import { requestPage } from './pages/request.js';
import { settingsPage } from './pages/settings.js';
import { signInPage } from './pages/sign_in.js';
import { workerProxy } from './pages/worker_proxy.js';
import { workerWindow } from './pages/worker_window.js';
import { workersPage } from './pages/workers.js';
import { loadPartials } from './partials.js';
import { appStore } from './stores/app.js';
import { countsStore } from './stores/counts.js';
import { toastsStore } from './stores/toasts.js';

// Time between updates of the "5m ago" texts
const CLOCK_TICK_MS = 15000;

document.addEventListener('alpine:init', () => {
  const Alpine = window.Alpine;

  Alpine.store('app', appStore());
  Alpine.store('toasts', toastsStore());
  Alpine.store('counts', countsStore());
  // The time x-ago counts from
  Alpine.store('clock', { now: Date.now() });
  setInterval(() => {
    Alpine.store('clock').now = Date.now();
  }, CLOCK_TICK_MS);

  Alpine.data('signInPage', signInPage);
  Alpine.data('workersPage', workersPage);
  Alpine.data('workerWindow', workerWindow);
  Alpine.data('workerProxy', workerProxy);
  Alpine.data('metricsPage', metricsPage);
  Alpine.data('callsPage', callsPage);
  Alpine.data('callPage', callPage);
  Alpine.data('accessKeysPage', accessKeysPage);
  Alpine.data('providerKeysPage', providerKeysPage);
  Alpine.data('proxiesPage', proxiesPage);
  Alpine.data('deleteDialog', deleteDialog);
  Alpine.data('cachePage', cachePage);
  Alpine.data('settingsPage', settingsPage);
  Alpine.data('docsPage', docsPage);
  Alpine.data('requestPage', requestPage);

  Alpine.directive('badge', badge);
  Alpine.directive('trunc', trunc);
  Alpine.directive('url', url);
  Alpine.directive('ago', ago);
  Alpine.directive('icon', icon);
  Alpine.directive('clickable', clickable);

  Alpine.magic('fmt', () => fmt);
  Alpine.magic('status', () => status);
  Alpine.magic('call', () => calls);
  Alpine.magic('worker', () => workers);
  // $copy(text): copies, then shows Copied
  Alpine.magic('copy', () => async (text) => {
    try {
      await copyText(text);
      Alpine.store('toasts').show('Copied');
    } catch (error) {
      Alpine.store('app').fail(error);
    }
  });
});

await loadPartials(document.body);

const alpine = document.createElement('script');
alpine.src = 'alpine.min.js';
document.body.append(alpine);
