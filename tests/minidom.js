// A small DOM for running console.html's code in node (tests/test_notes.py). It parses the HTML the console
// writes into elements, so a test reads what the page would show: textContent, attributes, and what a click does.
// Supported: innerHTML get and set, insertAdjacentHTML, remove, sibling and parent links, querySelector(All) and
// closest with tag, #id, .class and [attr] or [attr="v"] compounds joined by spaces or listed with commas,
// classList, dataset, value for input, textarea and select, and click() bubbling through onclick and listeners.
'use strict';
const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'wbr']);
const RAW = new Set(['textarea', 'script', 'style']);
const decode = s => s.replace(/&(#\d+|#x[0-9a-f]+|amp|lt|gt|quot|apos|nbsp);/gi, (m, e) => {
  const k = e.toLowerCase();
  if (k[0] === '#') return String.fromCodePoint(k[1] === 'x' ? parseInt(k.slice(2), 16) : parseInt(k.slice(1), 10));
  return {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' '}[k];
});
const encodeText = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const encodeAttr = s => encodeText(s).replace(/"/g, '&quot;');

class Text {
  constructor(text) { this.nodeType = 3; this.data = text; this.parentNode = null; }
  get textContent() { return this.data; }
}

class Element {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.attrs = new Map(); this.childNodes = [];
    this.parentNode = null; this.listeners = {}; this.style = {}; this.onclick = null; this._value = undefined;
    this.checked = false; this.disabled = false;
  }
  get localName() { return this.tagName.toLowerCase(); }
  getAttribute(n) { return this.attrs.has(n) ? this.attrs.get(n) : null; }
  setAttribute(n, v) { this.attrs.set(n, String(v)); }
  hasAttribute(n) { return this.attrs.has(n); }
  removeAttribute(n) { this.attrs.delete(n); }
  get id() { return this.getAttribute('id') || ''; }
  get className() { return this.getAttribute('class') || ''; }
  set className(v) { this.setAttribute('class', v); }
  get title() { return this.getAttribute('title') || ''; }
  set title(v) { this.setAttribute('title', v); }
  get hidden() { return this.hasAttribute('hidden'); }
  set hidden(v) { v ? this.setAttribute('hidden', '') : this.removeAttribute('hidden'); }
  get classList() {
    const el = this, list = () => el.className.split(/\s+/).filter(Boolean);
    return {
      contains: c => list().includes(c),
      add: (...cs) => { el.className = [...new Set([...list(), ...cs])].join(' '); },
      remove: (...cs) => { el.className = list().filter(c => !cs.includes(c)).join(' '); },
      toggle: (c, on) => { const has = list().includes(c); const want = on === undefined ? !has : on;
                           want ? el.classList.add(c) : el.classList.remove(c); return want; },
    };
  }
  get dataset() {
    const out = {};
    for (const [k, v] of this.attrs) if (k.startsWith('data-')) out[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = v;
    return out;
  }
  get children() { return this.childNodes.filter(n => n.nodeType === 1); }
  get firstElementChild() { return this.children[0] || null; }
  get nextElementSibling() {
    if (!this.parentNode) return null;
    const sibs = this.parentNode.children; return sibs[sibs.indexOf(this) + 1] || null;
  }
  get previousElementSibling() {
    if (!this.parentNode) return null;
    const sibs = this.parentNode.children; return sibs[sibs.indexOf(this) - 1] || null;
  }
  get textContent() { return this.childNodes.map(n => n.textContent).join(''); }
  set textContent(v) { this.childNodes = []; if (v !== '' && v != null) this.append(new Text(String(v))); }
  get value() {
    if (this._value !== undefined) return this._value;
    if (this.localName === 'textarea') return this.textContent;
    if (this.localName === 'select') {
      const opts = this.querySelectorAll('option');
      const o = opts.find(x => x.hasAttribute('selected')) || opts[0];
      return o ? (o.hasAttribute('value') ? o.getAttribute('value') : o.textContent) : '';
    }
    return this.getAttribute('value') || '';
  }
  set value(v) { this._value = String(v); }
  append(...nodes) { for (const n of nodes) { if (n.parentNode) n.parentNode.removeChild(n); n.parentNode = this; this.childNodes.push(n); } }
  appendChild(n) { this.append(n); return n; }
  removeChild(n) { this.childNodes = this.childNodes.filter(c => c !== n); n.parentNode = null; return n; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  get innerHTML() { return this.childNodes.map(serialize).join(''); }
  set innerHTML(html) {
    for (const n of this.childNodes) n.parentNode = null;
    this.childNodes = []; this._value = undefined;
    for (const n of parse(String(html))) this.append(n);
  }
  get outerHTML() { return serialize(this); }
  insertAdjacentHTML(where, html) {
    const nodes = parse(String(html)), parent = this.parentNode;
    if (where === 'beforeend') nodes.forEach(n => this.append(n));
    else if (where === 'afterbegin') { nodes.forEach(n => { n.parentNode = this; }); this.childNodes.unshift(...nodes); }
    else {
      const at = parent.childNodes.indexOf(this) + (where === 'afterend' ? 1 : 0);
      nodes.forEach(n => { n.parentNode = parent; });
      parent.childNodes.splice(at, 0, ...nodes);
    }
  }
  matches(sel) { return parseList(sel).some(chain => matchChain(this, chain)); }
  closest(sel) { for (let n = this; n && n.nodeType === 1; n = n.parentNode) if (n.matches(sel)) return n; return null; }
  querySelectorAll(sel) {
    const chains = parseList(sel), out = [];
    const walk = el => { for (const c of el.children) { if (chains.some(ch => matchChain(c, ch))) out.push(c); walk(c); } };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); }
  dispatch(type) {
    let stopped = false;
    const event = {type, target: this, preventDefault() {}, stopPropagation() { stopped = true; }};
    for (let n = this; n && !stopped; n = n.parentNode) {
      event.currentTarget = n;
      if (type === 'click' && typeof n.onclick === 'function') n.onclick(event);
      for (const fn of (n.listeners && n.listeners[type]) || []) fn(event);
    }
  }
  click() { this.dispatch('click'); }
  focus() {}
  blur() {}
  getBoundingClientRect() { return {top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0}; }
}

function serialize(n) {
  if (n.nodeType === 3) return encodeText(n.data);
  const attrs = [...n.attrs].map(([k, v]) => v === '' ? ` ${k}` : ` ${k}="${encodeAttr(v)}"`).join('');
  if (VOID.has(n.localName)) return `<${n.localName}${attrs}>`;
  return `<${n.localName}${attrs}>${n.childNodes.map(serialize).join('')}</${n.localName}>`;
}

function parse(html) {
  const root = new Element('#root');
  let cur = root, i = 0;
  while (i < html.length) {
    if (html.startsWith('<!--', i)) { const e = html.indexOf('-->', i); i = e < 0 ? html.length : e + 3; continue; }
    if (html[i] === '<' && html[i + 1] === '/') {
      const e = html.indexOf('>', i), tag = html.slice(i + 2, e).trim().toLowerCase();
      for (let n = cur; n !== root; n = n.parentNode) if (n.localName === tag) { cur = n.parentNode; break; }
      i = e + 1; continue;
    }
    if (html[i] === '<' && /[a-zA-Z]/.test(html[i + 1] || '')) {
      const m = /^<([a-zA-Z][\w-]*)((?:\s+[^\s"'>\/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+))?)*)\s*(\/?)>/.exec(html.slice(i));
      if (!m) throw new Error('minidom cannot read the tag at: ' + html.slice(i, i + 60));
      const el = new Element(m[1]);
      for (const a of m[2].matchAll(/([^\s"'>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g))
        el.setAttribute(a[1].toLowerCase(), decode(a[2] ?? a[3] ?? a[4] ?? ''));
      cur.append(el);
      i += m[0].length;
      if (RAW.has(el.localName)) {
        const e = html.toLowerCase().indexOf(`</${el.localName}`, i);
        const text = html.slice(i, e < 0 ? html.length : e);
        if (text) el.append(new Text(el.localName === 'textarea' ? decode(text) : text));
        i = e < 0 ? html.length : html.indexOf('>', e) + 1;
      } else if (!VOID.has(el.localName) && !m[3]) cur = el;
      continue;
    }
    const e = html.indexOf('<', i + 1), text = html.slice(i, e < 0 ? html.length : e);
    cur.append(new Text(decode(text)));
    i = e < 0 ? html.length : e;
  }
  const nodes = root.childNodes.slice();
  nodes.forEach(n => { n.parentNode = null; });
  return nodes;
}

// A selector list: each entry a chain of compounds, right to left, joined by descendant spaces.
function parseList(sel) {
  return sel.split(',').map(s => s.trim()).filter(Boolean).map(s => {
    const parts = s.match(/(?:[^\s\[]+|\[[^\]]*\])+/g);
    return parts.map(parseCompound).reverse();
  });
}
function parseCompound(text) {
  const c = {tag: null, id: null, classes: [], attrs: []};
  const re = /([a-zA-Z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:([~^$*]?=)["']?([^"'\]]*)["']?)?\]/g;
  let m, end = 0;
  while ((m = re.exec(text))) {
    if (m.index !== end) throw new Error('minidom cannot read the selector ' + text);
    end = re.lastIndex;
    if (m[1]) c.tag = m[1].toUpperCase(); else if (m[2]) c.id = m[2]; else if (m[3]) c.classes.push(m[3]);
    else c.attrs.push({name: m[4].toLowerCase(), op: m[5], value: m[6]});
  }
  if (end !== text.length) throw new Error('minidom cannot read the selector ' + text);
  return c;
}
function matchCompound(el, c) {
  if (c.tag && el.tagName !== c.tag) return false;
  if (c.id && el.id !== c.id) return false;
  if (c.classes.some(k => !el.classList.contains(k))) return false;
  return c.attrs.every(a => {
    if (!el.hasAttribute(a.name)) return false;
    const v = el.getAttribute(a.name);
    return !a.op || (a.op === '=' ? v === a.value : a.op === '^=' ? v.startsWith(a.value) : a.op === '$=' ? v.endsWith(a.value)
                     : a.op === '*=' ? v.includes(a.value) : v.split(/\s+/).includes(a.value));
  });
}
function matchChain(el, chain) {          // as the DOM does: ancestors anywhere above, not only inside the root
  if (!matchCompound(el, chain[0])) return false;
  let n = el.parentNode;
  for (const c of chain.slice(1)) {
    while (n && n.nodeType === 1 && !matchCompound(n, c)) n = n.parentNode;
    if (!n || n.nodeType !== 1) return false;
    n = n.parentNode;
  }
  return true;
}

const body = new Element('body');
const document = {
  body,
  documentElement: new Element('html'),           // where the extension's mark would be: none here (§2.7 part three)
  createElement: tag => new Element(tag),
  createTextNode: text => new Text(text),
  querySelector: sel => body.querySelector(sel),
  querySelectorAll: sel => body.querySelectorAll(sel),
  getElementById: id => body.querySelector('#' + id),
  addEventListener() {}, removeEventListener() {},
};
globalThis.document = document;
globalThis.window = globalThis;
