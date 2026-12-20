// Run with: node tests/js/dashboard_logic.js   (also executed by tests/test_dashboard.py)
const assert = require('assert');
const path = require('path');
const app = require(path.join(__dirname, '..', '..', 'site', 'assets', 'app.js'));

const NOW = Date.parse('2026-12-12T06:00:00Z');
function item(o) {
  return Object.assign({
    title: 'T', summary: null, source: { source_id: 's1', tier: 'T2', name: 'S1' },
    category_candidates: ['GENERAL_UNCLASSIFIED'], published_at_utc: '2026-12-12T05:00:00Z',
    first_seen_at_utc: '2026-12-12T05:30:00Z'
  }, o);
}

// 21. Data URLs are relative to the project-site base path.
assert.strictEqual(app.resolveDataUrl('latest_news.json', 'https://owner.github.io/btc-news-radar/'),
  'https://owner.github.io/btc-news-radar/data/latest_news.json');
assert.strictEqual(app.resolveDataUrl('latest_news.json', 'https://owner.github.io/btc-news-radar/index.html'),
  'https://owner.github.io/btc-news-radar/data/latest_news.json');
assert.strictEqual(app.resolveDataUrl('source_health.json', 'http://localhost:8000/'),
  'http://localhost:8000/data/source_health.json');

// 22. Filters.
const items = [
  item({ title: 'Spot Bitcoin ETF inflows', summary: 'Funds saw record flows', category_candidates: ['ETF_INSTITUTIONAL'],
         source: { source_id: 'cd', tier: 'T2', name: 'CoinDesk' } }),
  item({ title: 'FOMC holds rates', category_candidates: ['MACRO_POLICY'], source: { source_id: 'fed', tier: 'T1', name: 'Fed' },
         published_at_utc: '2026-12-08T00:00:00Z' }),
  item({ title: 'Exchange hack reported', category_candidates: ['EXCHANGE_COUNTERPARTY', 'CUSTODY_CYBERSECURITY'],
         source: { source_id: 'gn', tier: 'T3', name: 'GN' }, published_at_utc: null,
         first_seen_at_utc: '2026-12-12T04:00:00Z' }),
  item({ title: 'Old story', published_at_utc: '2026-10-01T00:00:00Z', source: { source_id: 'gn', tier: 'T3', name: 'GN' } })
];
const f = (o) => app.applyFilters(items, o, NOW).map((i) => i.title);
assert.strictEqual(f({}).length, 4);
assert.deepStrictEqual(f({ category: 'ETF_INSTITUTIONAL' }), ['Spot Bitcoin ETF inflows']);
assert.deepStrictEqual(f({ category: 'CUSTODY_CYBERSECURITY' }), ['Exchange hack reported']);
assert.deepStrictEqual(f({ tier: 'T1' }), ['FOMC holds rates']);
assert.deepStrictEqual(f({ source: 'gn' }).sort(), ['Exchange hack reported', 'Old story']);
assert.deepStrictEqual(f({ window: '24h' }), ['Spot Bitcoin ETF inflows', 'Exchange hack reported']); // undated uses first-seen
assert.deepStrictEqual(f({ window: '7d' }).length, 3);
assert.deepStrictEqual(f({ window: '30d' }).length, 3);
assert.strictEqual(f({ window: 'all' }).length, 4);
assert.deepStrictEqual(f({ query: 'record' }), ['Spot Bitcoin ETF inflows']);        // matches summary
assert.deepStrictEqual(f({ query: 'BITCOIN etf' }), ['Spot Bitcoin ETF inflows']);   // case-insensitive, AND terms
assert.deepStrictEqual(f({ query: 'bitcoin hack' }), []);                            // honest empty result
assert.deepStrictEqual(f({ query: 'hack', tier: 'T3', window: '24h' }), ['Exchange hack reported']); // combined
assert.deepStrictEqual(app.applyFilters(items, app.defaultFilters(), NOW).length, 4); // reset

// Commentary-like filter (non-destructive).
const styled = [
  item({ title: 'Fed announces rate decision', is_commentary_like: false }),
  item({ title: 'Bitcoin price prediction: could BTC fall?', is_commentary_like: true, matched_commentary_terms: ['could', 'price prediction'] })
];
assert.deepStrictEqual(app.applyFilters(styled, { style: 'all' }, NOW).length, 2);
assert.deepStrictEqual(app.applyFilters(styled, { style: 'hide_commentary' }, NOW).map((i) => i.title), ['Fed announces rate decision']);
assert.deepStrictEqual(app.applyFilters(styled, { style: 'only_commentary' }, NOW).map((i) => i.title), ['Bitcoin price prediction: could BTC fall?']);

// Freshness thresholds (30 / 60 minutes); never "LIVE".
const mk = (mins, overall) => ({ overall_status: overall || 'HEALTHY',
  last_successful_cycle_at_utc: new Date(NOW - mins * 60000).toISOString(),
  freshness_thresholds_minutes: { fresh: 30, stale: 60 } });
assert.strictEqual(app.freshness(mk(10), NOW).level, 'fresh');
assert.strictEqual(app.freshness(mk(45), NOW).level, 'delayed');
assert.strictEqual(app.freshness(mk(90), NOW).level, 'stale');
assert.strictEqual(app.freshness(mk(5, 'FAILED'), NOW).level, 'failed');
assert.strictEqual(app.freshness({ overall_status: 'HEALTHY', last_successful_cycle_at_utc: null }, NOW).level, 'failed');
assert.strictEqual(app.freshness(null, NOW).level, 'failed');

// Time display: Malaysia time is UTC+8.
assert.strictEqual(app.formatMYT('2026-12-12T06:00:00Z'), '12 Dec 2026 14:00 MYT');
assert.strictEqual(app.formatMYT(null), null);
assert.strictEqual(app.formatUTC('2026-12-12T06:00:00Z'), '2026-12-12 06:00 UTC');

// Link safety.
assert.strictEqual(app.safeHref('javascript:alert(1)'), null);
assert.strictEqual(app.safeHref('https://example.test/a'), 'https://example.test/a');

// Invalid / empty / partial data never throws and never crashes filtering.
assert.strictEqual(app.sanitizeItems(null), null);
assert.strictEqual(app.sanitizeItems({}), null);
assert.deepStrictEqual(app.sanitizeItems([]), []);
const dirty = app.sanitizeItems([null, 7, 'x', [], {}, { foo: 1 },
  { title: 'No source, bad categories', category_candidates: 'MACRO_POLICY', source: 'oops', summary: 5 },
  { title: 'Fine', source: { tier: 'T1' }, category_candidates: ['MACRO_POLICY', 3] }]);
assert.strictEqual(dirty.length, 2);
assert.deepStrictEqual(dirty[0].category_candidates, []);
assert.deepStrictEqual(dirty[0].source, {});
assert.strictEqual(dirty[0].summary, null);
assert.deepStrictEqual(dirty[1].category_candidates, ['MACRO_POLICY']);
assert.doesNotThrow(() => app.applyFilters(dirty, { category: 'MACRO_POLICY', tier: 'T1', query: 'fine', window: '24h' }, NOW));
assert.deepStrictEqual(app.applyFilters([], { query: 'x' }, NOW), []);
assert.strictEqual(app.sanitizeSources('nope'), null);
const srcs = app.sanitizeSources([null, { name: 'no id' }, { source_id: 'a' }]);
assert.strictEqual(srcs.length, 1);
assert.strictEqual(srcs[0].status, 'UNKNOWN');

console.log('dashboard logic OK');
