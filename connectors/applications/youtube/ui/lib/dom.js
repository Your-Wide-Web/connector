// Tiny DOM helpers. Text always goes through text nodes, never innerHTML, so
// titles, descriptions and comments from YouTube cannot inject markup.

/**
 * Create an element: `h('a', {href: '#/'}, 'text', child)`.
 * Attributes starting with `on` are event listeners; `false`, null and
 * undefined attributes and children are skipped; arrays of children are flattened.
 */
export function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (value === null || value === undefined || value === false) {
      continue;
    }
    if (name.startsWith('on')) {
      element.addEventListener(name.slice(2), value);
    } else if (value === true) {
      element.setAttribute(name, '');
    } else {
      element.setAttribute(name, String(value));
    }
  }
  append(element, children);
  return element;
}

function append(element, children) {
  for (const child of children) {
    if (Array.isArray(child)) {
      append(element, child);
    } else if (child !== null && child !== undefined && child !== false && child !== '') {
      element.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
  }
}

/** Replace the content of `parent` with `children`. */
export function show(parent, ...children) {
  parent.replaceChildren();
  append(parent, children);
}
