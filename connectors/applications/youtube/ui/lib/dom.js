// Tiny DOM helpers. Text always goes through textContent, never innerHTML,
// so titles and descriptions from YouTube cannot inject markup.

/**
 * Create an element: `h('a', {href: '#/'}, 'text', child)`.
 * Attributes starting with `on` are event listeners.
 */
export function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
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
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) {
      element.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
  }
  return element;
}

/** Replace the content of `parent` with `children`. */
export function show(parent, ...children) {
  parent.replaceChildren(...children.flat().filter(Boolean));
}
