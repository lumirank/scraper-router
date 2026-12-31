# Dashboard Design Guideline

## Files

- `index.html`: the page shell, `data-partial` slots, and the loading screen.
  - A new module or partial gets a preload line in `index.html`; a test checks it.
- `partials/<screen>.html`: 1 file per screen; shared blocks get their own file.
  - `call_details.html` needs `call`, `canClose`, and `closeCall()` in scope.
  - `cache_entries.html` needs `cachePage` in scope.
  - `count_chips.html` needs `counts` in scope.
  - `worker_health.html` and `worker_calls.html` need `worker` in scope, inside `workerWindow`.
  - `request_page.html` needs `page` and `pageKey` in scope, inside `requestPage`.
- `js/pages/<screen>.js`: 1 `Alpine.data` component per screen.
- `js/components/`: logic that 2 or more screens use.
- `js/api.js`: every call to the server's API.
  - `js/partials.js` fetches the dashboard's own partial files itself.
- `css/tokens.css`: every colour, size, radius, and font.
- `css/`, in load order:
  - `base.css`: reset, text helpers, links.
  - `layout.css`: shell, side menu, phone navbar.
  - `page.css`: page header, grids, sign in.
  - `controls.css`: buttons, inputs, tabs, switches.
  - `components.css`: cards, tiles, badges, meters, facts.
  - `feedback.css`: messages, empty and loading states, toast.
  - `modal.css`: the dialogs.
  - `tables.css`: tables, row tints, details panels, tries, column widths.
  - `widgets.css`: key cells, worker cards, doc cards, pager.
  - `charts.css`: Metrics charts and bars.
  - `request.css`: New request form, reply, and page views.
  - `touch.css`: 44px controls and the filter button below 1024px.
- Split a file past 300 lines.

## Colour

- Accent: `--accent` #3048C4, for primary buttons, the active menu link, and links.
- Surfaces: `--bg` page, `--surface` cards, `--border` lines.
- Badge tones come from `js/lib/status.js` through `x-badge`; never pick a tone in markup.
  - Call status: queued gray, running blue, completed green, failed red.
  - Worker state: ready green, busy blue, cooldown amber, unhealthy red, disabled and offline gray.
  - Proxy state: pending gray, applying blue, applied green, failed red.
  - Type: scrape, map, search, and crawl each have their own tone.
- Rows and details panels take the tint of their status.
- No hex values or inline colours in markup or JS.

## Type

- Inter for text; JetBrains Mono for keys, URLs, and code.
- Sizes from `--text-xs` to `--text-2xl`.
- Numbers in tables align right with `.num`.
- A table with row actions ends with a right-aligned `Actions` column; the delete icon is its last item.
  - `.col-actions` keeps it at the right edge while the table scrolls.
- A table fits 1000px; what does not fit goes to the row's details or its own page.

## Layout

- From 1024px: side menu and content in a 1:3 split.
  - Menu between `--menu-min` 200px and `--menu-max` 320px.
  - Content takes the rest, with no max width.
- Below 1024px: a sticky top bar, burger at the left, then the logo.
  - The menu slides in from the left, full width, under the bar.
  - A link click, the X, or Escape closes it.
- Page header: the title, then its actions at the right end, on 1 line, top aligned; the description below.
  - Refresh is always the last action.
  - Phones: a smaller title and action buttons keep the line in 1 row.
- Phone padding: 16px.
- Tile grids: a column count that divides the tile count, so no tile sits alone; 2 per row on phones.
- A dialog sits above the top bar and scrolls inside itself; 1 dialog per task.
  - Its content reads the open worker through a 1-item `x-for`, never the store, so a close updates nothing inside.

## Values

- Render with `x-text`, `x-badge`, `x-trunc`, or `x-url`; never `x-html`.
- A row of the Calls page opens its call in a new browser tab, through `$call.openTab`.
- Rows cut long text with `x-trunc`; the full value shows on hover.
- Details show the full value, wrapped.
- `x-url`: rows drop `https://` and `www.`; details show the full URL.
- `x-url`: an http or https value is a link, `target="_blank"`, `rel="noopener"`.
  - A link click in a row opens the page, not the row's details.
- Dates: time ago in tables and cards, through `x-ago`, with the full date on hover; the full date in details.
- Red marks a failure; a count of 0 stays neutral.
- Tables set column widths with `.c-<percent>`.

## States

- A delete of a key, a proxy, or the whole cache asks first, in `delete_dialog.html`.
  - Keys and proxies: a red trash icon at the end of the row opens it.
  - The dialog says what stops working; Cancel has the focus.
- Every list has a loading, an empty, and an error state.
- A block that shows a value a later action clears reads it through a 1-item `x-for`, not `x-if`.
  - Loading: "Loading..." until the first reply; the empty text waits for it.
- Page load: the loading screen shows from the first paint until the session check answers.
- Empty state: an icon and 1 short line that says what to do.
- Errors show in full in the line at the top of the page.
- Toasts: short past-tense notes, such as Copied or Key added.

## Keyboard and touch

- Clickable rows carry `x-clickable`: Tab reaches them; Enter or Space opens them.
  - `x-clickable="<expression>"` turns it on only while the expression is true.
  - Rows bind `aria-expanded` to their open state.
  - The focus ring sits inside the row, so a scrolling table box does not clip it.
- Dialogs: opening one focuses its first control; Tab and Shift+Tab cycle inside it.
  - Closing it returns focus to the control that opened it.
- Charts: a tap shows the same text as hover.
  - Each chart has a hint line that starts with "Hover or tap".

## Controls

- Height `--control-height` 40px; small `--control-small` 32px.
- Touch targets at least `--touch` 44px below 1024px, from `css/touch.css`.
- Filters: a pick runs at once; text runs on Enter or Apply.
- Switches for enable and disable; icon buttons carry `aria-label` and `title`.
