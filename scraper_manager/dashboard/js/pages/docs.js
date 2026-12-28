// Docs page: links to the docs site and the API docs, and a reader for the 2 markdown guides.

import { fetchText } from '../api.js';

// The public docs site, live pages from FastAPI, and docs/ files the server serves at /api-docs/
const DOCS = [
  { title: 'Docs site', href: 'https://lumirank.github.io/scraper-router/', about: 'Setup, workers, and usage guides', icon: 'docs', tone: 'api' },
  { title: 'Swagger UI', href: '/docs', about: 'Every endpoint, with Try it out', icon: 'code', tone: 'scrape' },
  { title: 'ReDoc', href: '/redoc', about: 'The same API as 1 readable page', icon: 'book', tone: 'map' },
  { title: 'API guide', href: '/api-docs/api-guide.md', inline: true, about: 'Keys, routes, routing, errors, examples', icon: 'guide', tone: 'env' },
  { title: 'API reference', href: '/api-docs/api-reference.md', inline: true, about: 'Every endpoint, body, and reply', icon: 'lines', tone: 'search' },
  {
    title: 'Postman collection',
    href: '/api-docs/postman/scraper_manager.postman_collection.json',
    download: true,
    about: 'Download, then import into Postman',
    icon: 'download',
    tone: 'crawl',
  },
];

export function docsPage() {
  return {
    docs: DOCS,
    // The guide open in the reader, and its text
    doc: null,
    text: '',

    // A 2nd click on the open guide closes it
    async open(doc) {
      if (this.doc && this.doc.href === doc.href) {
        this.close();
        return;
      }
      try {
        this.text = await fetchText(doc.href);
        this.doc = doc;
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    close() {
      this.doc = null;
      this.text = '';
    },

    // Reloads the open guide
    async refresh() {
      if (!this.doc) {
        return;
      }
      const doc = this.doc;
      this.doc = null;
      await this.open(doc);
    },

    isOpen(doc) {
      return Boolean(this.doc) && this.doc.href === doc.href;
    },
  };
}
