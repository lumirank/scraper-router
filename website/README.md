# website

Landing page and docs for Scraper Router. Static HTML, CSS, and JS; no build step.

## Layout

```
website/
  index.html              landing page
  docs/index.html         getting started: what, when, why, quickstart
  docs/installation.html  installer, workers, settings, update
  docs/api.html           API reference: every client route, field, reply, error
  assets/css/site.css     tokens, layout, components; light and dark themes
  assets/js/sidebar.js    docs side nav: the links of every docs page, foldable groups
  assets/js/site.js       theme, code tabs, copy, highlight, table of contents
  assets/logo.svg         logo and favicon
```

## Preview

```bash
cd website
python3 -m http.server 8765
```

- Open `http://127.0.0.1:8765`.

## Publish

- `.github/workflows/website.yml` publishes `website/` to GitHub Pages on a push to `main` that touches `website/`.
- Repo settings, Pages: set the source to `GitHub Actions` once.

## Edit

- Pages share the header markup; change it in every page.
- The docs side nav comes from `assets/js/sidebar.js`; change a link there once.
  - `<aside class="sidebar" data-page="...">` names the open page.
  - A group with `fold` can close; the browser keeps the reader's choice across pages.
  - The group of the section in the address always opens; without one, the page's first group.
- Links are relative, so the site works under `/scraper-router/`.
- Code blocks: `<pre data-lang="bash|json|python|js">` gets highlighting and a copy button.
- Language tabs: `.code[data-group]` blocks with the same group switch together.
- `h3` with `data-toc-item` joins the "On this page" list; every `h2` with an `id` joins it.
- API content follows `scraper_manager/docs/api-guide.md`; update both after an API change.
