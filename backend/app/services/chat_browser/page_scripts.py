"""Scripts the browser driver evaluates in a page (runs inside the sandbox, see ``driver``)."""

COLLECT_JS = r"""(limit) => {
  const SELECTOR = 'a[href],button,input:not([type=hidden]),textarea,select,summary,'
    + '[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],'
    + '[role=option],[role=switch],[role=combobox],[role=textbox],[role=searchbox],'
    + '[contenteditable=""],[contenteditable=true],[onclick]';
  const clean = (value, max) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, max);
  const found = [];
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.matches(SELECTOR)) found.push(el);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
  const rows = [];
  for (const el of found) {
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    const onScreen = box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth;
    rows.push({ el, onScreen });
  }
  rows.sort((a, b) => Number(b.onScreen) - Number(a.onScreen));
  const kept = rows.slice(0, limit);
  const nameOf = (el) => {
    const by = (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
      .map((id) => (document.getElementById(id) || {}).innerText || '').join(' ');
    const labels = el.labels ? Array.from(el.labels).map((l) => l.innerText).join(' ') : '';
    const button = ['submit', 'button', 'reset'].includes(el.type) && el.tagName === 'INPUT';
    const image = el.querySelector ? el.querySelector('img[alt]') : null;
    return clean(el.getAttribute('aria-label') || by || labels || el.getAttribute('placeholder')
      || (button ? el.value : '') || el.innerText || el.getAttribute('title')
      || (image ? image.alt : '') || el.getAttribute('name'), 100);
  };
  const info = kept.map(({ el, onScreen }) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const row = { role: el.getAttribute('role') || (tag === 'a' ? 'link' : tag), name: nameOf(el) };
    if (tag === 'input') row.type = type || 'text';
    if (!onScreen) row.off_screen = true;
    if (el.disabled) row.disabled = true;
    if (['checkbox', 'radio'].includes(type)) row.checked = el.checked;
    else if (tag === 'select') {
      row.value = clean((el.selectedOptions[0] || {}).text, 60);
      row.options = Array.from(el.options).slice(0, 30).map((o) => clean(o.text, 60));
    } else if ((tag === 'input' || tag === 'textarea') && type !== 'password' && el.value) {
      row.value = clean(el.value, 80);
    }
    if (tag === 'a') row.to = clean(el.getAttribute('href'), 120);
    return row;
  });
  return { els: kept.map((row) => row.el), info, total: rows.length };
}"""

# The pictures of a page in its own order, so "the first image" means what people see. An inline
# <svg> or <canvas> has no address and is left out.
IMAGES_JS = r"""(limit) => {
  const clean = (value, max) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, max);
  const seen = new Set();
  const found = [];
  const all = document.querySelectorAll('*');
  for (let at = 0; at < all.length && at < 6000; at += 1) {
    const el = all[at];
    const box = el.getBoundingClientRect();
    let src = '';
    if (el.tagName === 'IMG') src = el.currentSrc || el.src;
    else if (box.width >= 100 && box.height >= 60) {
      const drawn = /url\("(.+?)"\)/.exec(getComputedStyle(el).backgroundImage);
      src = drawn ? drawn[1] : '';
    }
    if (!src || seen.has(src) || (el.tagName === 'IMG' && el.naturalWidth === 1)) continue;
    seen.add(src);
    const area = el.closest('header,nav,footer,aside');
    found.push({ el, info: {
      role: 'image', name: clean(el.getAttribute('alt') || el.getAttribute('aria-label'), 100),
      to: /^data:/.test(src) ? clean(src, 40) : clean(src, 300),
      size: `${Math.round(el.naturalWidth || box.width)}x${Math.round(el.naturalHeight || box.height)}`,
      area: area ? area.tagName.toLowerCase() : '',
      off_screen: !(box.bottom > 0 && box.top < innerHeight),
    } });
  }
  const kept = found.slice(0, limit);
  return { els: kept.map((row) => row.el), info: kept.map((row) => row.info), total: found.length };
}"""

# The hosts this page links to: addresses the browser may open without the task naming them.
HOSTS_JS = """() => Array.from(new Set(Array.from(document.links).map((a) => a.hostname)))
  .filter(Boolean).slice(0, 400)"""

# What `download` gets for a control: a picture's or a link's address, or "" for a button.
SOURCE_JS = r"""(el) => {
  if (el.tagName === 'IMG') return { url: el.currentSrc || el.src };
  const link = el.closest('a[href]');
  if (link && /^(https?|data|blob):/.test(link.href) && !/^#/.test(link.getAttribute('href'))) {
    return { url: link.href, name: link.getAttribute('download') || '', named: link.hasAttribute('download') };
  }
  const drawn = /url\("(.+?)"\)/.exec(getComputedStyle(el).backgroundImage);
  return { url: drawn ? drawn[1] : '' };
}"""

# Content that lives in the page itself; the page's own fetch may be forbidden by its CSP.
BLOB_JS = """async ([url, limit]) => {
  const blob = await (await fetch(url)).blob();
  if (blob.size > limit) throw new Error('The file is too large.');
  const reader = new FileReader();
  return new Promise((resolve, reject) => {
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('The file could not be read.'));
    reader.readAsDataURL(blob);
  });
}"""

PAGE_JS = r"""(max) => {
  const root = document.scrollingElement || document.documentElement;
  const whole = document.body ? document.body.innerText || '' : '';
  const state = {
    scroll_y: Math.round(scrollY), page_height: root ? root.scrollHeight : 0,
    view_height: innerHeight, total_chars: whole.length,
  };
  if (whole.length <= max) return { ...state, text: whole, part: false };
  const lines = [];
  let size = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  while (size < max && walker.nextNode()) {
    const value = walker.currentNode.nodeValue.replace(/\s+/g, ' ').trim();
    if (!value) continue;
    range.selectNodeContents(walker.currentNode);
    const box = range.getBoundingClientRect();
    if (!box.width || !box.height || box.bottom < 0 || box.top > innerHeight) continue;
    const owner = walker.currentNode.parentElement;
    if (owner && getComputedStyle(owner).visibility === 'hidden') continue;
    lines.push(value);
    size += value.length + 1;
  }
  return { ...state, text: lines.join('\n').slice(0, max), part: true };
}"""

# What kind of secret a field takes, or "".
SECRET_JS = r"""(el) => {
  const type = (el.type || '').toLowerCase();
  const auto = (el.getAttribute('autocomplete') || '').toLowerCase();
  const labels = el.labels ? Array.from(el.labels).map((l) => l.innerText).join(' ') : '';
  const text = [el.name, el.id, el.getAttribute('placeholder'), el.getAttribute('aria-label'), labels]
    .join(' ').toLowerCase();
  if (type === 'password' || /(current|new)-password/.test(auto) || /password|passcode/.test(text)) {
    return 'password';
  }
  if (/one-time-code/.test(auto)) return 'code';
  if (/(^|\s)cc-/.test(auto)
    || /card.?(number|no\b)|\bcvv|\bcvc|security.?code|\biban\b/.test(text)) return 'payment';
  return '';
}"""

# A search box or a form that only reads (method="get") can be submitted without asking.
SEARCH_JS = r"""(el) => {
  const form = el.form || el.closest('form');
  return (el.type || '').toLowerCase() === 'search'
    || (el.getAttribute('role') || '').toLowerCase() === 'searchbox'
    || Boolean(el.closest('[role=search],search'))
    || /^(q|query|search|s|keywords?)$/i.test(el.getAttribute('name') || '')
    || Boolean(form && (form.getAttribute('method') || '').toLowerCase() === 'get');
}"""

# Whether clicking `el` can send something: a button, or a link that only runs a script.
BUTTON_JS = r"""(el) => {
  const target = el.closest('button,input,a,[role=button]') || el;
  const role = (target.getAttribute('role') || '').toLowerCase();
  if (target.hasAttribute('aria-haspopup') || target.hasAttribute('aria-expanded')) return false;
  if (['tab', 'checkbox', 'radio', 'switch', 'option', 'combobox'].includes(role)) return false;
  if (target.tagName === 'INPUT') return ['submit', 'image', 'button'].includes(target.type);
  if (target.tagName === 'A') {
    return role === 'button' || /^(#|javascript:|$)/i.test(target.getAttribute('href') || '');
  }
  return target.tagName === 'BUTTON' || role === 'button' || target.hasAttribute('onclick');
}"""

FORM_JS = "(el) => el.form || el.closest('form')"
IN_FORM_JS = "(el) => Boolean(el.form || el.closest('form'))"
SAME_FORM_JS = "(form, el) => (el.form || el.closest('form')) === form || form.contains(el)"
SAME_DOCUMENT_JS = "(doc, el) => el.ownerDocument === doc"
