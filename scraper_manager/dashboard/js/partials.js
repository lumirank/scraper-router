// Fills each <div data-partial="partials/x.html"> with that file, before Alpine starts.
// Partials are this dashboard's own static files; client values never pass through here.

const cache = new Map();

async function fetchPartial(path) {
  if (!cache.has(path)) {
    cache.set(
      path,
      fetch(path).then((response) => {
        if (!response.ok) {
          throw new Error(`Partial ${path}: HTTP ${response.status}`);
        }
        return response.text();
      }),
    );
  }
  return cache.get(path);
}

// Replaces every placeholder under root, inside <template> content too, at any depth
export async function loadPartials(root) {
  const placeholders = [...root.querySelectorAll('[data-partial]')];
  await Promise.all(
    placeholders.map(async (placeholder) => {
      const holder = document.createElement('template');
      holder.innerHTML = await fetchPartial(placeholder.dataset.partial);
      await loadPartials(holder.content);
      placeholder.replaceWith(holder.content);
    }),
  );
  const templates = [...root.querySelectorAll('template')];
  await Promise.all(templates.map((template) => loadPartials(template.content)));
}
