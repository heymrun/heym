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
    const away = box.bottom <= 0 ? -box.bottom : Math.max(0, box.top - innerHeight);
    rows.push({ el, onScreen, away, above: box.bottom <= 0 });
  }
  // A long page has more controls than fit: the nearest ones belong to what is being worked on.
  const onScreenFirst = (a, b) => Number(b.onScreen) - Number(a.onScreen);
  const near = new Set([...rows].sort((a, b) => onScreenFirst(a, b) || a.away - b.away).slice(0, limit));
  const kept = rows.filter((row) => near.has(row)).sort(onScreenFirst);
  const above = rows.filter((row) => row.above && !near.has(row)).length;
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
    if (el.matches('[aria-pressed=true],[aria-selected=true],[aria-checked=true]')) row.chosen = true;
    if (['checkbox', 'radio'].includes(type)) row.checked = el.checked;
    else if (tag === 'select') {
      row.value = clean((el.selectedOptions[0] || {}).text, 60);
      row.options = Array.from(el.options).slice(0, 30).map((o) => clean(o.text, 60));
    } else if ((tag === 'input' || tag === 'textarea') && type !== 'password' && el.value
      && !el.matches('[data-heym-private]')) {
      row.value = clean(el.value, 80);
    }
    if (tag === 'a') row.to = clean(el.getAttribute('href'), 200);
    return row;
  });
  return { els: kept.map((row) => row.el), info, total: rows.length, above };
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

# What scrolls: the page, or in an app that scrolls inside itself its largest scrolling area.
SCROLLER_JS = r"""() => {
  const root = document.scrollingElement || document.documentElement;
  if (!root || root.scrollHeight > innerHeight + 2) return root;
  let found = root;
  let largest = innerWidth * innerHeight * 0.25;
  for (const el of document.querySelectorAll('*')) {
    const size = el.clientWidth * el.clientHeight;
    if (size < largest || el.scrollHeight <= el.clientHeight + 2) continue;
    if (el === root || !/auto|scroll|overlay/.test(getComputedStyle(el).overflowY)) continue;
    found = el;
    largest = size;
  }
  return found;
}"""

SCROLL_TO_END_JS = (
    r"""(top) => {
  const area = ("""
    + SCROLLER_JS
    + r""")();
  if (area) area.scrollTop = top ? 0 : area.scrollHeight;
}"""
)

# Brings a line of the page, given by its place on the screen, into view unless it is there already.
SCROLL_TO_LINE_JS = (
    r"""([top, bottom]) => {
  if (top >= 0 && bottom <= innerHeight) return;
  const area = ("""
    + SCROLLER_JS
    + r""")();
  if (area) area.scrollTop += top - innerHeight / 3;
}"""
)

# The text of a page line by line as it is laid out, with the place of each line. A link that is a line
# of its own, or belongs to an entry of a list, is followed by its address, so that a title or a date
# and where it leads stay together. Menus and footers go without.
LINES_JS = r"""() => {
  const ENTRY = 'article,[role=article],li,tr,[role=row],[role=listitem],h1,h2,h3,h4';
  const FRAME = 'nav,header,footer,aside,[role=navigation],[role=banner],[role=contentinfo]';
  const lines = [];
  const links = [];
  const styles = new Map();
  const styleOf = (el) => {
    if (!styles.has(el)) {
      const { display, whiteSpace } = getComputedStyle(el);
      // Also closed details and panels a page keeps ready are not there for a person.
      const shown = el.checkVisibility({ visibilityProperty: true }) && !el.matches('details:not([open])');
      styles.set(el, { display, whiteSpace, shown });
    }
    return styles.get(el);
  };
  const blockOf = (el) => {
    let at = el;
    while (at.parentElement && /^(inline|contents|ruby)/.test(styleOf(at).display)) at = at.parentElement;
    return at;
  };
  const addressOf = (link) => {
    const raw = link.getAttribute('href') || '';
    if (!raw || raw.startsWith('#')) return '';
    const frame = link.closest(FRAME);
    const entry = link.closest(ENTRY);
    if (frame && !(entry && entry.contains(frame))) return '';
    try {
      const url = new URL(raw, document.baseURI);
      if (!/^https?:$/.test(url.protocol)) return '';
      const to = url.origin === location.origin ? url.pathname + url.search + url.hash : url.href;
      return to.length > 300 ? '' : to.replace(/[()]/g, (sign) => (sign === '(' ? '%28' : '%29'));
    } catch {
      return '';
    }
  };
  let line = null;
  let broken = false;
  let link = null;
  const endLink = () => {
    if (link) links.push({ ...link, line, at: line.text.trimEnd().length });
    link = null;
  };
  const range = document.createRange();
  const kinds = NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT;
  const walker = document.createTreeWalker(document.body || document.documentElement, kinds);
  for (let count = 0; count < 60000 && walker.nextNode(); count += 1) {
    const node = walker.currentNode;
    if (node.nodeType === 1) {
      if (node.tagName === 'BR') broken = true;
      continue;
    }
    const owner = node.parentElement;
    if (!owner || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA|OPTION|TITLE)$/i.test(owner.tagName)) continue;
    const kept = /^(pre|break-spaces)/.test(styleOf(owner).whiteSpace);
    const value = kept ? node.nodeValue : node.nodeValue.replace(/\s+/g, ' ');
    if (!value.trim()) {
      if (line && value) line.text += ' ';
      continue;
    }
    range.selectNodeContents(node);
    const box = range.getBoundingClientRect();
    if (!box.width || !box.height || !styleOf(owner).shown) continue;
    const target = owner.closest('a[href]');
    if (link && link.el !== target) endLink();
    const block = blockOf(owner);
    value.split('\n').forEach((part, index) => {
      const same = line && !broken && index === 0;
      if (same && line.block !== block && styleOf(block).display === 'table-cell'
        && line.block.parentElement === block.parentElement) {
        line.block = block;
        line.text += '\t';
      } else if (!same || line.block !== block) {
        line = { text: '', top: box.top, bottom: box.bottom, block };
        lines.push(line);
      }
      broken = false;
      if (target && !link) link = { el: target, start: line.text.trim().length };
      line.text += part;
      line.bottom = Math.max(line.bottom, box.bottom);
    });
  }
  endLink();
  const told = new Map();
  const shown = links.filter((found) => {
    const to = addressOf(found.el);
    const entry = found.el.closest(ENTRY);
    const alone = found.start === 0 && found.at === found.line.text.trimEnd().length;
    // An entry says an address once, however many of its parts lead there, and one long one.
    const known = told.get(entry || found.el) || new Set();
    const name = to.length > 100 ? 'long' : to;
    if (!to || !(entry || alone) || known.has(name)) return false;
    told.set(entry || found.el, known.add(name));
    found.to = to;
    return true;
  });
  for (const { line: row, at, to } of shown.reverse()) {
    row.text = `${row.text.slice(0, at)} (${to})${row.text.slice(at)}`;
  }
  return lines.map(({ text, top, bottom }) => ({ text: text.replace(/[^\S\t]+/g, ' ').replace(/ ?\t ?/g, '\t').trim(), top, bottom }))
    .filter((row) => row.text);
}"""

READ_JS = f"() => ({LINES_JS})().map((line) => line.text).join('\\n')"

PAGE_JS = (
    r"""(max) => {
  const area = ("""
    + SCROLLER_JS
    + r""")();
  const inner = Boolean(area) && area !== document.scrollingElement && area !== document.documentElement;
  const lines = ("""
    + LINES_JS
    + r""")();
  const sizeOf = (rows) => rows.reduce((sum, row) => sum + row.text.length + 1, 0);
  const textOf = (rows) => rows.map((row) => row.text).join('\n').slice(0, max);
  const state = {
    scroll_y: Math.round(inner ? area.scrollTop : scrollY), page_height: area ? area.scrollHeight : 0,
    view_height: inner ? area.clientHeight : innerHeight, total_chars: sizeOf(lines),
  };
  if (state.total_chars <= max) return { ...state, text: textOf(lines), part: false };
  // A long page has more text than fits: the nearest belongs to what is being worked on.
  const away = (row) => (row.bottom < 0 ? -row.bottom : Math.max(0, row.top - innerHeight));
  const near = new Set();
  let size = 0;
  for (const row of [...lines].sort((a, b) => away(a) - away(b))) {
    if (near.size && size + row.text.length + 1 > max) break;
    near.add(row);
    size += row.text.length + 1;
  }
  const above = sizeOf(lines.filter((row) => !near.has(row) && row.bottom < 0));
  return { ...state, text: textOf(lines.filter((row) => near.has(row))), part: true, chars_above: above };
}"""
)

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

# A field the user is asked to fill in: its label and the kind of secret it takes. Null for a control
# that takes no text.
ASKED_JS = (
    r"""(el) => {
  const type = String(el.type || '').toLowerCase();
  const typed = ['text', 'password', 'email', 'tel', 'number', 'url', 'search'].includes(type);
  if (!(el.tagName === 'INPUT' ? typed : el.tagName === 'TEXTAREA' || el.isContentEditable)) return null;
  if (el.disabled || el.readOnly) return null;
  const by = (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
    .map((id) => (document.getElementById(id) || {}).innerText || '').join(' ');
  const labels = Array.from(el.labels || []).map((label) => label.innerText).join(' ');
  const name = [el.getAttribute('aria-label'), by, labels, el.getAttribute('placeholder'), el.name]
    .find((text) => String(text || '').trim()) || '';
  const words = [name, el.name, el.id, el.getAttribute('placeholder')].join(' ');
  const code = /otp|2fa|mfa|one.?time|verif|passcode|(^|[^a-z])pin([^a-z]|$)/i.test(words)
    || /(?<!(zip|postal|post|country|area|promo|coupon|discount|voucher)[^a-z]?)code/i.test(words);
  const secret = ("""
    + SECRET_JS
    + r""")(el) || (code ? 'code' : '');
  return { name, secret };
}"""
)

# The user's own entry: its value is never listed for the model, and a secret stays out of the live
# picture, also when the page shows what a password field holds.
PRIVATE_JS = """(el, secret) => {
  el.setAttribute('data-heym-private', '');
  if (secret) el.style.setProperty('-webkit-text-security', 'disc', 'important');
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

# What pressing a control inside a filled-in form means: "send" for one that sends it, "press" for a
# button whose script may do anything, "change" for a choice, an opener or a link. The words are for
# buttons that send by script; what they miss is held back when it leaves (see `driver`).
PRESS_JS = r"""(el) => {
  const target = el.closest('button,input,a,[role=button]') || el;
  const role = (target.getAttribute('role') || '').toLowerCase();
  const type = target.tagName === 'A' ? '' : String(target.type || '').toLowerCase();
  if (target.hasAttribute('aria-haspopup') || target.hasAttribute('aria-expanded')) return 'change';
  if (['tab', 'checkbox', 'radio', 'switch', 'option', 'combobox'].includes(role)) return 'change';
  if (target.tagName === 'INPUT' && !['submit', 'image', 'button'].includes(type)) return 'change';
  if (target.tagName === 'A' && role !== 'button'
    && !/^(#|javascript:|$)/i.test(target.getAttribute('href') || '')) return 'change';
  if (!['BUTTON', 'INPUT', 'A'].includes(target.tagName) && role !== 'button'
    && !target.hasAttribute('onclick')) return 'change';
  // A day or a time in a calendar is a toggle, also where its author forgot type="button".
  if (target.hasAttribute('aria-pressed')) return 'press';
  if (['submit', 'image'].includes(type) && target.form) return 'send';
  const words = [target.getAttribute('aria-label'), target.getAttribute('title'), target.innerText,
    target.tagName === 'INPUT' ? target.value : ''].join(' ');
  const SENDS = new RegExp('(?<!\\p{L})(?:submit|send|publish|apply|register|sign ?up|subscribe'
    + '|book|reserve|request|confirm|place order|order now|buy|pay|checkout|purchase|donate|save'
    + '|gönder|onayla|kaydet|kaydol|başvur|randevu al|rezervasyon yap|abone ol|üye ol|satın al|öde'
    + '|senden|absenden|abschicken|bestätigen|buchen|reservieren|registrieren|bewerben|bestellen'
    + '|kaufen|speichern|envoyer|soumettre|confirmer|réserver|valider|commander|acheter|enregistrer'
    + '|enviar|confirmar|reservar|registrarse|suscribirse|comprar|guardar|invia|conferma|prenota'
    + '|iscriviti|acquista|salva|verzenden|versturen|bevestigen|boeken)(?!\\p{L})', 'iu');
  return SENDS.test(words) ? 'send' : 'press';
}"""

# Whether pressing a control acts in the account of a user who is signed in, with nothing filled in:
# it buys, sends, publishes or deletes. Filters and banners must not ask, so the words are fewer than
# for a form. A link that only leads somewhere does not act.
ACTS_JS = (
    r"""(el) => {
  if (("""
    + PRESS_JS
    + r""")(el) === 'change') return false;
  const target = el.closest('button,input,a,[role=button]') || el;
  const words = [target.getAttribute('aria-label'), target.getAttribute('title'), target.innerText,
    target.tagName === 'INPUT' ? target.value : ''].join(' ');
  // "Open menu for post by ..." and "Copy link to post" name a post; neither one posts.
  const name = (target.getAttribute('aria-label') || target.innerText || '').trim();
  if (/^(?:(?:open|show|view)\b[^\n]*\bmenu\b|copy (?:link|url)\b)/i.test(name)) return false;
  const ACTS = new RegExp('(?<!\\p{L})(?:submit|send|publish|post|repost|share now|place order|order now'
    + '|buy|pay|checkout|purchase|donate|transfer|withdraw|refund|confirm|save|approve|merge|deploy'
    + '|delete|remove(?! filter)|erase|deactivate|unsubscribe|unfollow|follow|invite|revoke'
    + '|cancel (?:order|subscription|booking|reservation|plan|membership)|close account'
    + '|gönder|yayınla|paylaş|onayla|kaydet|satın al|sipariş ver|öde|aktar|sil|kaldır|iptal et'
    + '|takip et|davet et|senden|veröffentlichen|bestätigen|bestellen|kaufen|bezahlen|überweisen'
    + '|speichern|löschen|entfernen|kündigen|stornieren|envoyer|publier|confirmer|commander|acheter'
    + '|payer|enregistrer|supprimer|retirer|résilier|enviar|publicar|confirmar|comprar|pagar|guardar'
    + '|eliminar|borrar|invia|pubblica|conferma|acquista|paga|salva|elimina|rimuovi|verzenden'
    + '|plaatsen|bevestigen|bestellen|betalen|opslaan|verwijderen)(?!\\p{L})', 'iu');
  return ACTS.test(words);
}"""
)

# Whether pressing `button` only signs in with `field`: one password with at most one other field, or
# a user name or a code alone. A form that registers, pays, changes or deletes something is none, and
# neither is one with more to fill in. Where it is not clear, the user is asked.
SIGN_IN_JS = (
    r"""(field, button) => {
  const secretOf = """
    + SECRET_JS
    + r""";
  const about = """
    + ASKED_JS
    + r""";
  const acts = """
    + ACTS_JS
    + r""";
  if (!field.isConnected || !button.isConnected) return false;
  const form = field.form || field.closest('form');
  const control = button.closest('button,input,a,[role=button]') || button;
  if ((control.form || control.closest('form') || null) !== (form || null)) return false;
  let root = form;
  if (!root) for (root = field; root && !root.contains(control);) root = root.parentElement;
  if (!root || acts(control)) return false;
  const words = [control.getAttribute('aria-label'), control.getAttribute('title'), control.innerText,
    control.tagName === 'INPUT' ? control.value : ''].join(' ');
  if (new RegExp('(?<!\\p{L})(?:sign ?up|register|create|join|subscribe|enrol|apply|change|update|reset'
    + '|kaydol|kayıt ol|üye ol|oluştur|abone ol|değiştir|güncelle|sıfırla|registrieren|erstellen'
    + '|abonnieren|ändern|zurücksetzen|inscrire|créer|abonner|modifier|registrar|crear|suscrib|cambiar'
    + '|iscriviti|registrati|crea|cambia|modifica|registreren|aanmaken|abonneren|wijzigen)', 'iu')
    .test(words)) return false;
  const seen = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const choices = ['hidden', 'submit', 'button', 'reset', 'image', 'checkbox', 'radio'];
  const inputs = Array.from(root.querySelectorAll('input,textarea,select,[contenteditable=""],'
    + '[contenteditable=true]')).filter((el) => !choices.includes(String(el.type || '').toLowerCase())
    && !el.disabled && seen(el));
  if (!inputs.includes(field) || inputs.some((el) => el.tagName !== 'INPUT')) return false;
  if (inputs.some((el) => secretOf(el) === 'payment'
    || /new-password/i.test(el.getAttribute('autocomplete') || ''))) return false;
  const passwords = inputs.filter((el) => secretOf(el) === 'password');
  if (passwords.length) return passwords.length === 1 && inputs.length <= 2;
  if (inputs.length !== 1) return false;
  return (about(field) || {}).secret === 'code'
    || /(^|\s)username(\s|$)/i.test(field.getAttribute('autocomplete') || '')
    || /(^|[/._-])(log-?in|log-?on|sign-?in|sign-?on|sso|oauth2?|auth|identifier)([/._-]|$)/i
      .test(location.hostname + location.pathname);
}"""
)

# The control the keyboard is on, also inside a web component.
FOCUSED_JS = """() => {
  let active = document.activeElement;
  while (active && active.shadowRoot && active.shadowRoot.activeElement) {
    active = active.shadowRoot.activeElement;
  }
  return active || document.body;
}"""

# What a form holds as it is filled in now, for the person who decides whether it is sent. `root`
# is the form, or one field where the page has no form. Secrets are left out.
FIELDS_JS = (
    r"""(root) => {
  const secret = """
    + SECRET_JS
    + r""";
  const clean = (value, max) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, max);
  const textOf = (ids) => ids.split(/\s+/).filter(Boolean)
    .map((id) => (document.getElementById(id) || {}).innerText || '').join(' ');
  // A label around its list holds the text of every option too.
  const captionOf = (label) => {
    const copy = label.cloneNode(true);
    for (const inner of copy.querySelectorAll('select,textarea,button,script,style')) inner.remove();
    return copy.textContent;
  };
  const labelOf = (el) => clean(el.getAttribute('aria-label')
    || textOf(el.getAttribute('aria-labelledby') || '')
    || (el.labels ? Array.from(el.labels).map(captionOf).join(' ') : '')
    || el.getAttribute('placeholder') || (el.value === undefined ? el.innerText : '')
    || (el.tagName === 'BUTTON' ? el.innerText : '') || el.getAttribute('name'), 120);
  const groupOf = (el) => {
    const box = el.closest('[role=group],[role=radiogroup],[role=grid],[role=listbox],fieldset');
    if (!box) return '';
    const legend = box.tagName === 'FIELDSET' ? box.querySelector('legend') : null;
    return clean(box.getAttribute('aria-label') || textOf(box.getAttribute('aria-labelledby') || '')
      || (legend ? legend.innerText : ''), 120);
  };
  const chosen = '[aria-pressed=true],[aria-selected=true],[aria-checked=true]';
  const found = root.tagName !== 'FORM' ? [root]
    : Array.from(document.querySelectorAll('input,select,textarea,[contenteditable=""],'
      + '[contenteditable=true],' + chosen)).filter((el) => el.form === root || root.contains(el));
  const rows = [];
  for (const el of found) {
    const type = String(el.type || '').toLowerCase();
    if (el.disabled || type === 'hidden' || secret(el) || el.matches('[data-heym-private]')) continue;
    if (el.matches(chosen)) {
      rows.push({ name: groupOf(el), value: labelOf(el) });
    } else if (['checkbox', 'radio'].includes(type)) {
      if (el.checked) rows.push({ name: groupOf(el), value: labelOf(el) || clean(el.value, 120) });
    } else if (el.tagName === 'SELECT') {
      const options = Array.from(el.selectedOptions).map((o) => o.text).join(', ');
      if (options.trim()) rows.push({ name: labelOf(el), value: clean(options, 500) });
    } else if (!['submit', 'button', 'reset', 'image'].includes(type)) {
      const value = el.value === undefined ? el.innerText : el.value;
      if (String(value || '').trim()) {
        rows.push({ name: labelOf(el), value: String(value).trim().slice(0, 500) });
      }
    }
  }
  return rows.slice(0, 40);
}"""
)

NAME_JS = r"""(el) => String(el.getAttribute('aria-label')
  || (el.tagName === 'INPUT' ? el.value : '') || el.innerText || el.getAttribute('title') || '')"""

# The fields that hold one of these texts, such as what a tool of the website was given.
VALUE_JS = "(el) => String(el.value === undefined ? el.innerText : el.value).trim()"
HOLDING_JS = (
    """(texts) => {
  const valueOf = """
    + VALUE_JS
    + """;
  return Array.from(document.querySelectorAll('input:not([type=hidden]),textarea,select,'
    + '[contenteditable=""],[contenteditable=true]')).filter((el) => texts.includes(valueOf(el)))
    .slice(0, 10);
}"""
)

FORM_JS = "(el) => el.form || el.closest('form')"
IN_FORM_JS = "(el) => Boolean(el.form || el.closest('form'))"
SAME_FORM_JS = "(form, el) => (el.form || el.closest('form')) === form || form.contains(el)"
SAME_DOCUMENT_JS = "(doc, el) => el.ownerDocument === doc"

# Nobody can read the sandbox's clipboard, so what a page copies is kept for the click that asked
# for it. The page can write anything here; it is page text like the rest.
COPIED_INIT_JS = r"""(() => {
  const key = Symbol.for('heym.copied');
  const keep = (text) => { window[key] = String(text || '').slice(0, 2000); };
  if (navigator.clipboard) {
    navigator.clipboard.writeText = async (text) => keep(text);
    navigator.clipboard.write = async (items) => {
      for (const item of items) {
        if (item.types.includes('text/plain')) keep(await (await item.getType('text/plain')).text());
      }
    };
  }
  window.addEventListener('copy', (event) => {
    const field = document.activeElement;
    keep(event.clipboardData?.getData('text/plain') || String(getSelection())
      || field?.value?.slice(field.selectionStart, field.selectionEnd));
  });
})();"""

# What was copied since the last look, which also forgets it.
COPIED_JS = r"""() => {
  const key = Symbol.for('heym.copied');
  const text = window[key] || '';
  delete window[key];
  return text;
}"""
