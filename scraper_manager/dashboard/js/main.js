// Entry point: loads the partials, registers stores, pages, directives, and helpers,
// then starts Alpine. Alpine loads last so every name exists before it reads the page.

import { badge } from './directives/badge.js';
import { clickable } from './directives/clickable.js';
import { icon } from './directives/icon.js';
import { trunc, url } from './directives/text.js';
import { calls } from './lib/calls.js';
import { copyText } from './lib/clipboard.js';
import { fmt } from './lib/format.js';
import { status } from './lib/status.js';
import { workers } from './lib/workers.js';
import { accessKeysPage } from './pages/access_keys.js';
import { cachePage } from './pages/cache.js';
import { callsPage } from './pages/calls.js';
import { docsPage } from './pages/docs.js';
import { providerKeysPage } from './pages/provider_keys.js';
import { proxiesPage } from './pages/proxies.js';
import { metricsPage } from './pages/metrics.js';
import { requestPage } from './pages/request.js';
import { serverWindow } from './pages/server_window.js';
import { serversPage } from './pages/servers.js';
import { settingsPage } from './pages/settings.js';
import { signInPage } from './pages/sign_in.js';
import { loadPartials } from './partials.js';
import { appStore } from './stores/app.js';
import { countsStore } from './stores/counts.js';
import { toastsStore } from './stores/toasts.js';

document.addEventListener('alpine:init', () => {
  const Alpine = window.Alpine;

  Alpine.store('app', appStore());
  Alpine.store('toasts', toastsStore());
  Alpine.store('counts', countsStore());

  Alpine.data('signInPage', signInPage);
  Alpine.data('serversPage', serversPage);
  Alpine.data('serverWindow', serverWindow);
  Alpine.data('metricsPage', metricsPage);
  Alpine.data('callsPage', callsPage);
  Alpine.data('accessKeysPage', accessKeysPage);
  Alpine.data('providerKeysPage', providerKeysPage);
  Alpine.data('proxiesPage', proxiesPage);
  Alpine.data('cachePage', cachePage);
  Alpine.data('settingsPage', settingsPage);
  Alpine.data('docsPage', docsPage);
  Alpine.data('requestPage', requestPage);

  Alpine.directive('badge', badge);
  Alpine.directive('trunc', trunc);
  Alpine.directive('url', url);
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
