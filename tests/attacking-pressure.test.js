const test = require('node:test');
const assert = require('node:assert/strict');
const pressure = require('../assets/attacking-pressure.js');

test('missing event data is labelled unavailable, never zero', () => {
  const html = pressure.render(null, 'Home FC', 'Away FC');
  assert.match(html, /Statistics unavailable/);
  assert.match(html, /not reported as zero/);
  assert.doesNotMatch(html, />0<\/strong>/);
});

test('renders team indicators and individual player shots from supplied data', () => {
  const html = pressure.render({
    provider: 'Test provider',
    captured_at_utc: '2026-12-31T00:00:00Z',
    status: 'available',
    teams: {
      home: { shots_total: 14, shots_on_target: 6, corners: 8, crosses: 21, possession_pct: 61.5, dangerous_attacks: 42, final_third_entries: 55 },
      away: { shots_total: 7, shots_on_target: 2, corners: 3, crosses: 10, possession_pct: 38.5, dangerous_attacks: 19, final_third_entries: 27 }
    },
    players: [
      { team_side: 'home', player_name: 'Home Striker', shots_total: 5, shots_on_target: 3 },
      { team_side: 'away', player_name: 'Away Forward', shots_total: 2, shots_on_target: 1 }
    ]
  }, 'Home FC', 'Away FC');
  for (const value of ['Shots on target', 'Corners', 'Crosses', 'Possession', 'Dangerous attacks', 'Final-third entries', 'Home Striker', 'Away Forward', '61.5%']) {
    assert.ok(html.includes(value), 'expected rendered value: ' + value);
  }
});

test('escapes untrusted team, provider and player labels', () => {
  const html = pressure.render({
    provider: '<script>alert(1)</script>',
    teams: { home: { shots_total: 1 }, away: { shots_total: 2 } },
    players: [{ team_side: 'home', player_name: '<img src=x onerror=alert(1)>', shots_total: 1 }]
  }, '<b>Home</b>', 'Away');
  assert.doesNotMatch(html, /<script>|<img src=x/);
  assert.match(html, /&lt;b&gt;Home&lt;\/b&gt;/);
});

test('invalid and missing measurements render as unavailable', () => {
  assert.equal(pressure.displayValue(null), '—');
  assert.equal(pressure.displayValue(-1), '—');
  assert.equal(pressure.displayValue(120, '%'), '—');
  assert.equal(pressure.displayValue(3, '%'), '3.0%');
});
