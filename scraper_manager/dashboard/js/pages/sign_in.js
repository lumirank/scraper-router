// Sign in form: username and password against /auth/login.

import { api } from '../api.js';

export function signInPage() {
  return {
    username: '',
    password: '',
    error: '',
    busy: false,

    async submit() {
      this.busy = true;
      try {
        const data = await api('POST', '/auth/login', { username: this.username, password: this.password });
        this.password = '';
        this.error = '';
        window.Alpine.store('app').signedIn(data.username);
      } catch (error) {
        this.error = error.message;
      } finally {
        this.busy = false;
      }
    },
  };
}
