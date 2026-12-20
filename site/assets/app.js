/* BTC News Radar dashboard. Static, no dependencies, no trackers, no external calls.
 * All feed-derived text is inserted as plain text nodes (textContent), never parsed as markup. */
(function (root) {
  'use strict';

  var DATA_FILES = {
    latest: 'latest_news.json',
    archive: 'news_archive.json',
    status: 'collector_status.json',
    health: 'source_health.json'
  };
  var WINDOWS = { '24h': 24 * 3600e3, '7d': 7 * 86400e3, '30d': 30 * 86400e3, 'all': Infinity };
  var CATEGORY_LABELS = {
    BTC_MARKET: 'BTC market', ETF_INSTITUTIONAL: 'ETF / institutional', MACRO_POLICY: 'Macro policy',
    MACRO_DATA_RELEASE: 'Macro data release', REGULATION_LEGAL: 'Regulation / legal',
    EXCHANGE_COUNTERPARTY: 'Exchange / counterparty', STABLECOIN_LIQUIDITY: 'Stablecoin / liquidity',
    CUSTODY_CYBERSECURITY: 'Custody / cybersecurity', PROTOCOL_QUANTUM_SECURITY: 'Protocol / quantum security',
    WHALE_TREASURY_FLOWS: 'Whale / treasury flows', GEOPOLITICAL_SYSTEMIC: 'Geopolitical / systemic',
    CRYPTO_INDUSTRY: 'Crypto industry', GENERAL_UNCLASSIFIED: 'Unclassified'
  };
  var TIER_LABELS = { T1: 'T1 official', T2: 'T2 publisher', T3: 'T3 discovery' };
  var PAGE_SIZE = 100;

  /* ---------- pure logic (unit-tested under Node) ---------- */

  // Relative path so the site works under https://<owner>.github.io/<repo>/ (never a root-absolute path).
  function resolveDataUrl(name, base) {
    return new URL('data/' + name, base).href;
  }

  function itemTime(item) {
    var t = item.published_at_utc || item.first_seen_at_utc;
    return t ? Date.parse(t) : NaN;
  }

  function defaultFilters() {
    return { category: 'ALL', tier: 'ALL', source: 'ALL', window: 'all', style: 'all', query: '' };
  }

  function applyFilters(items, f, nowMs) {
    f = Object.assign(defaultFilters(), f || {});
    var terms = String(f.query || '').toLowerCase().split(/\s+/).filter(Boolean);
    var span = WINDOWS[f.window] === undefined ? Infinity : WINDOWS[f.window];
    return items.filter(function (it) {
      if (f.category !== 'ALL' && (it.category_candidates || []).indexOf(f.category) === -1) return false;
      if (f.tier !== 'ALL' && (it.source || {}).tier !== f.tier) return false;
      if (f.source !== 'ALL' && (it.source || {}).source_id !== f.source) return false;
      if (f.style === 'hide_commentary' && it.is_commentary_like === true) return false;
      if (f.style === 'only_commentary' && it.is_commentary_like !== true) return false;
      if (span !== Infinity) {
        var t = itemTime(it);
        if (isNaN(t) || nowMs - t > span) return false;
      }
      if (terms.length) {
        var hay = ((it.title || '') + ' ' + (it.summary || '')).toLowerCase();
        for (var i = 0; i < terms.length; i++) if (hay.indexOf(terms[i]) === -1) return false;
      }
      return true;
    });
  }

  // Freshness describes the collector's own refresh, not each publisher's feed.
  function freshness(status, nowMs) {
    var th = (status && status.freshness_thresholds_minutes) || { fresh: 30, stale: 60 };
    var last = status && status.last_successful_cycle_at_utc ? Date.parse(status.last_successful_cycle_at_utc) : NaN;
    if (!status || status.overall_status === 'FAILED' || isNaN(last)) {
      return { level: 'failed', label: 'FAILED', ageMinutes: isNaN(last) ? null : (nowMs - last) / 60000 };
    }
    var age = (nowMs - last) / 60000;
    if (age <= th.fresh) return { level: 'fresh', label: 'Fresh', ageMinutes: age };
    if (age <= th.stale) return { level: 'delayed', label: 'Delayed', ageMinutes: age };
    return { level: 'stale', label: 'Stale', ageMinutes: age };
  }

  function formatMYT(iso) {
    if (!iso) return null;
    var d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    var parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Kuala_Lumpur', day: '2-digit', month: 'short', year: 'numeric',
      hour: '2-digit', minute: '2-digit', hour12: false
    }).format(d);
    return parts.replace(',', '') + ' MYT';
  }

  function formatUTC(iso) {
    if (!iso) return null;
    var d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    return d.toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
  }

  function relativeAge(iso, nowMs) {
    var t = iso ? Date.parse(iso) : NaN;
    if (isNaN(t)) return null;
    var m = Math.max(0, Math.round((nowMs - t) / 60000));
    if (m < 1) return 'just now';
    if (m < 90) return m + ' min ago';
    var h = Math.round(m / 60);
    if (h < 48) return h + ' h ago';
    return Math.round(h / 24) + ' d ago';
  }

  function safeHref(url) {
    try {
      var u = new URL(url);
      return (u.protocol === 'https:' || u.protocol === 'http:') ? u.href : null;
    } catch (e) { return null; }
  }

  // Drop anything that is not a usable record and repair optional fields, so one bad record
  // can never break the page. Returns null if the container itself is not a list.
  function sanitizeItems(list) {
    if (!Array.isArray(list)) return null;
    var out = [];
    list.forEach(function (it) {
      if (!it || typeof it !== 'object' || Array.isArray(it)) return;
      if (typeof it.title !== 'string' && typeof it.original_url !== 'string' && typeof it.canonical_url !== 'string') return;
      var c = Object.assign({}, it);
      c.source = (it.source && typeof it.source === 'object') ? it.source : {};
      c.category_candidates = Array.isArray(it.category_candidates) ? it.category_candidates.filter(function (x) { return typeof x === 'string'; }) : [];
      c.summary = typeof it.summary === 'string' ? it.summary : null;
      c.title = typeof it.title === 'string' ? it.title : null;
      out.push(c);
    });
    return out;
  }

  function sanitizeSources(list) {
    if (!Array.isArray(list)) return null;
    return list.filter(function (s) { return s && typeof s === 'object' && typeof s.source_id === 'string'; })
      .map(function (s) {
        return Object.assign({ name: s.source_id, tier: '?', status: 'UNKNOWN', enabled: true,
                               items_fetched: 0, new_items: 0 }, s);
      });
  }

  var api = {
    sanitizeItems: sanitizeItems, sanitizeSources: sanitizeSources,
    resolveDataUrl: resolveDataUrl, applyFilters: applyFilters, defaultFilters: defaultFilters,
    freshness: freshness, formatMYT: formatMYT, formatUTC: formatUTC, relativeAge: relativeAge,
    safeHref: safeHref, itemTime: itemTime, DATA_FILES: DATA_FILES, CATEGORY_LABELS: CATEGORY_LABELS
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  /* ---------- browser UI ---------- */

  var state = { latest: null, archive: null, status: null, health: null, view: 'latest',
                filters: defaultFilters(), shown: PAGE_SIZE, errors: [] };

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }

  function fetchJson(name) {
    var url = resolveDataUrl(name, document.baseURI) + '?t=' + Date.now();
    return fetch(url, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(name + ': HTTP ' + r.status);
      return r.json();
    });
  }

  function loadAll() {
    var jobs = [['status', DATA_FILES.status], ['health', DATA_FILES.health], ['latest', DATA_FILES.latest]];
    state.errors = [];
    return Promise.all(jobs.map(function (j) {
      return fetchJson(j[1]).then(function (d) {
        if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error(j[1] + ': invalid format');
        if (j[0] === 'latest') {
          d.items = sanitizeItems(d.items);
          if (d.items === null) throw new Error(j[1] + ': invalid format (items is not a list)');
        }
        if (j[0] === 'health') {
          d.sources = sanitizeSources(d.sources);
          if (d.sources === null) throw new Error(j[1] + ': invalid format (sources is not a list)');
        }
        state[j[0]] = d;
      })
        .catch(function (e) { state.errors.push(String(e.message || e)); });
    })).then(function () {
      state.archive = null; // archive is loaded lazily when its tab is opened
      renderAll();
      if (state.view === 'archive') return ensureArchive();
    });
  }

  function ensureArchive() {
    if (state.archive) return Promise.resolve();
    $('list-note').textContent = 'Loading archive…';
    state.archiveFailed = false;
    return fetchJson(DATA_FILES.archive).then(function (d) {
      var items = d && typeof d === 'object' ? sanitizeItems(d.items) : null;
      if (items === null) throw new Error(DATA_FILES.archive + ': invalid format');
      d.items = items; state.archive = d; renderAll();
    })
      .catch(function (e) { state.archiveFailed = true; state.errors.push(String(e.message || e)); renderAll(); });
  }

  function badge(text, cls) { return el('span', 'badge ' + (cls || ''), text); }

  function statusClass(s) {
    if (s === 'HEALTHY' || s === 'UNCHANGED_304') return 'ok';
    if (s === 'DEGRADED') return 'warn';
    if (/^DISABLED/.test(s) || s === 'NOT_CHECKED') return 'off';
    return 'bad';
  }

  function renderHeader() {
    var st = state.status, now = Date.now();
    var box = $('status-box');
    clear(box);
    if (!st) {
      box.appendChild(badge('NO DATA', 'bad'));
      box.appendChild(el('p', 'muted', 'Collector status could not be loaded.'));
      return;
    }
    var fr = freshness(st, now);
    var row = el('div', 'status-row');
    row.appendChild(badge(st.overall_status, st.overall_status === 'HEALTHY' ? 'ok' : st.overall_status === 'DEGRADED' ? 'warn' : 'bad'));
    var frb = badge('Data: ' + fr.label + (fr.ageMinutes !== null ? ' (' + Math.round(fr.ageMinutes) + ' min since last success)' : ''),
      fr.level === 'fresh' ? 'ok' : fr.level === 'delayed' ? 'warn' : 'bad');
    frb.id = 'freshness';
    row.appendChild(frb);
    box.appendChild(row);
    function line(label, iso) {
      var p = el('p', 'kv');
      p.appendChild(el('span', 'k', label));
      p.appendChild(el('span', 'v', iso ? formatMYT(iso) + '  ·  ' + formatUTC(iso) : 'never recorded'));
      box.appendChild(p);
    }
    line('Last refresh attempt', st.last_attempt_at_utc);
    line('Last successful cycle', st.last_successful_cycle_at_utc);
    box.appendChild(el('p', 'muted', st.message || ''));
    if (fr.level === 'stale' || fr.level === 'failed') {
      var w = el('p', 'warning', '⚠ Data may be out of date. The scheduled refresh can be delayed or missed; check the Actions tab on GitHub.');
      w.id = 'stale-warning';
      box.appendChild(w);
    }
    if (st.workflow_run_url) {
      var a = el('a', 'small-link', 'View workflow run');
      var h = safeHref(st.workflow_run_url);
      if (h) { a.href = h; a.target = '_blank'; a.rel = 'noopener noreferrer'; box.appendChild(a); }
    }
  }

  function currentItems() {
    if (state.view === 'archive') return state.archive ? state.archive.items : (state.archiveFailed ? [] : null);
    return state.latest ? state.latest.items : [];
  }

  function fillSelect(sel, options, current) {
    clear(sel);
    options.forEach(function (o) {
      var opt = el('option', null, o[1]);
      opt.value = o[0];
      if (o[0] === current) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function renderFilters() {
    var cats = [['ALL', 'All categories']].concat(Object.keys(CATEGORY_LABELS).map(function (k) { return [k, CATEGORY_LABELS[k]]; }));
    fillSelect($('f-category'), cats, state.filters.category);
    fillSelect($('f-tier'), [['ALL', 'All tiers'], ['T1', TIER_LABELS.T1], ['T2', TIER_LABELS.T2], ['T3', TIER_LABELS.T3]], state.filters.tier);
    var srcs = (state.health ? state.health.sources : []).map(function (s) { return [s.source_id, s.name]; });
    fillSelect($('f-source'), [['ALL', 'All sources']].concat(srcs), state.filters.source);
    fillSelect($('f-window'), [['24h', 'Last 24 hours'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['all', 'All retained']], state.filters.window);
    fillSelect($('f-style'), [['all', 'All headlines'], ['hide_commentary', 'Hide commentary-like'], ['only_commentary', 'Only commentary-like']], state.filters.style);
    $('f-query').value = state.filters.query;
  }

  function itemNode(it) {
    var li = el('li', 'item');
    var h = el('h3', 'title');
    var href = safeHref(it.original_url || it.canonical_url);
    if (href) {
      var a = el('a', null, it.title || '(no title)');
      a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
      h.appendChild(a);
    } else { h.textContent = it.title || '(no title)'; }
    li.appendChild(h);

    var src = it.source || {};
    var meta = el('div', 'meta');
    meta.appendChild(badge(src.tier || '?', 'tier ' + (src.tier || '')));
    var pub = it.publisher && it.publisher !== src.name ? it.publisher + ' via ' + src.name : (it.publisher || src.name || 'Unknown source');
    meta.appendChild(el('span', 'publisher', pub));
    if (it.is_backfill) meta.appendChild(badge('baseline', 'off'));
    if (it.is_commentary_like === true) {
      var cb = badge('commentary-like', 'off');
      var mterms = Array.isArray(it.matched_commentary_terms) ? it.matched_commentary_terms.join(', ') : '';
      if (mterms) cb.title = 'Heuristic headline match: ' + mterms;
      meta.appendChild(cb);
    }
    li.appendChild(meta);

    var times = el('div', 'times');
    var p = formatMYT(it.published_at_utc);
    var pt = el('span', null, 'Published: ' + (p || 'not provided by source'));
    if (it.published_at_utc) pt.title = formatUTC(it.published_at_utc);
    times.appendChild(pt);
    var fs = el('span', null, 'First seen: ' + (formatMYT(it.first_seen_at_utc) || '—'));
    fs.title = formatUTC(it.first_seen_at_utc) || '';
    times.appendChild(fs);
    li.appendChild(times);

    if (it.summary) li.appendChild(el('p', 'summary', it.summary));

    var cats = el('div', 'cats');
    cats.appendChild(el('span', 'cats-label', 'Auto-tag (keyword heuristic):'));
    (it.category_candidates || []).forEach(function (c) { cats.appendChild(badge(CATEGORY_LABELS[c] || c, 'cat')); });
    li.appendChild(cats);
    return li;
  }

  function renderList() {
    var list = $('news-list'), note = $('list-note'), more = $('show-more');
    clear(list);
    var items = currentItems();
    if (items === null) { note.textContent = 'Loading archive…'; more.hidden = true; return; }
    if (!state.latest && state.view === 'latest') {
      note.textContent = 'Latest news could not be loaded.'; more.hidden = true; return;
    }
    if (state.view === 'archive' && !state.archive) {
      note.textContent = 'The archive could not be loaded. Try again later.'; more.hidden = true; return;
    }
    var filtered = applyFilters(items, state.filters, Date.now());
    var total = items.length;
    var shown = filtered.slice(0, state.shown);
    shown.forEach(function (it) { list.appendChild(itemNode(it)); });
    if (!filtered.length) {
      note.textContent = total === 0
        ? 'No items are stored yet. This does not mean nothing is happening in the market.'
        : 'No items match the current filters. Try "Reset filters".';
    } else {
      note.textContent = 'Showing ' + shown.length + ' of ' + filtered.length + ' matching items (' + total + ' in ' +
        (state.view === 'archive' ? 'archive' : 'latest list') + ').';
    }
    more.hidden = filtered.length <= shown.length;
  }

  function renderSources() {
    var box = $('source-list'), now = Date.now();
    clear(box);
    var hs = state.health ? state.health.sources : [];
    if (!hs.length) { box.appendChild(el('p', 'muted', 'Source health could not be loaded.')); return; }
    hs.forEach(function (s) {
      var row = el('div', 'source ' + statusClass(s.status));
      var top = el('div', 'source-top');
      top.appendChild(badge(s.tier, 'tier ' + s.tier));
      top.appendChild(el('strong', null, s.name));
      top.appendChild(badge(s.status, statusClass(s.status)));
      row.appendChild(top);
      var ok = s.last_success_at_utc;
      var d = el('div', 'meta');
      d.appendChild(el('span', null, 'Last success: ' + (ok ? formatMYT(ok) + ' (' + relativeAge(ok, now) + ')' : 'never recorded')));
      d.appendChild(el('span', null, 'HTTP: ' + (s.last_http_status === null || s.last_http_status === undefined ? '—' : s.last_http_status)));
      if (s.enabled) d.appendChild(el('span', null, 'Fetched: ' + s.items_fetched + ', new: ' + s.new_items));
      row.appendChild(d);
      if (s.error_message) row.appendChild(el('p', 'error', s.error_message));
      box.appendChild(row);
    });
  }

  function renderErrors() {
    var box = $('load-errors');
    clear(box);
    box.hidden = state.errors.length === 0;
    state.errors.forEach(function (e) { box.appendChild(el('p', null, 'Could not load ' + e)); });
  }

  function renderTabs() {
    ['latest', 'archive'].forEach(function (v) {
      var b = $('tab-' + v);
      b.setAttribute('aria-selected', String(state.view === v));
      b.classList.toggle('active', state.view === v);
    });
  }

  function renderAll() {
    renderHeader(); renderTabs(); renderFilters(); renderList(); renderSources(); renderErrors();
  }

  function bind() {
    function upd() {
      state.filters = {
        category: $('f-category').value, tier: $('f-tier').value, source: $('f-source').value,
        window: $('f-window').value, style: $('f-style').value, query: $('f-query').value
      };
      state.shown = PAGE_SIZE;
      renderList();
    }
    ['f-category', 'f-tier', 'f-source', 'f-window', 'f-style'].forEach(function (id) { $(id).addEventListener('change', upd); });
    $('f-query').addEventListener('input', upd);
    $('f-reset').addEventListener('click', function () { state.filters = defaultFilters(); state.shown = PAGE_SIZE; renderFilters(); renderList(); });
    $('show-more').addEventListener('click', function () { state.shown += PAGE_SIZE; renderList(); });
    ['latest', 'archive'].forEach(function (v) {
      $('tab-' + v).addEventListener('click', function () {
        state.view = v; state.shown = PAGE_SIZE; renderTabs(); renderList();
        if (v === 'archive') ensureArchive();
      });
    });
    setInterval(function () { renderHeader(); renderSources(); }, 60000);
    setInterval(loadAll, 5 * 60000);
  }

  document.addEventListener('DOMContentLoaded', function () { bind(); loadAll(); });
})(typeof window !== 'undefined' ? window : globalThis);
