(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.GoalScopeAttackingPressure = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const METRICS = [
    ['shots_total', 'Shots'],
    ['shots_on_target', 'Shots on target'],
    ['corners', 'Corners'],
    ['crosses', 'Crosses'],
    ['possession_pct', 'Possession', '%'],
    ['dangerous_attacks', 'Dangerous attacks'],
    ['final_third_entries', 'Final-third entries']
  ];

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
  }

  function displayValue(value, suffix = '') {
    if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return '—';
    const number = Number(value);
    if (number < 0 || (suffix === '%' && number > 100)) return '—';
    return (suffix === '%' ? number.toFixed(1) : String(number)) + suffix;
  }

  function renderUnavailable(stats) {
    const provider = stats && stats.provider ? escapeHtml(stats.provider) : 'No event-statistics provider';
    return '<section class="attacking-pressure-panel" aria-label="Attacking pressure and shooting statistics">' +
      '<div class="attacking-pressure-heading"><div><span class="eyebrow">MATCH ANALYTICS</span><h3>Attacking pressure &amp; shooting</h3></div>' +
      '<span class="attacking-pressure-status">Statistics unavailable</span></div>' +
      '<p class="attacking-pressure-empty">This fixture has no verified event-statistics feed yet. Shots, shots on target, corners, crosses and possession are not reported as zero; they are unavailable.</p>' +
      '<p class="attacking-pressure-provenance">Source status: ' + provider + '. No pressure score or market estimate is inferred from missing data.</p></section>';
  }

  function render(stats, homeName, awayName) {
    if (!stats || !stats.teams || !stats.teams.home || !stats.teams.away) return renderUnavailable(stats);
    const home = stats.teams.home;
    const away = stats.teams.away;
    const available = METRICS.some(([key]) => home[key] != null || away[key] != null);
    if (!available) return renderUnavailable(stats);
    const rows = METRICS.map(([key, label, suffix = '']) =>
      '<div class="attacking-pressure-row"><span>' + label + '</span><strong>' + displayValue(home[key], suffix) +
      '</strong><strong>' + displayValue(away[key], suffix) + '</strong></div>'
    ).join('');
    const players = Array.isArray(stats.players) ? stats.players.filter(player =>
      player && (player.team_side === 'home' || player.team_side === 'away') && player.player_name
    ) : [];
    const playerRows = side => {
      const selected = players.filter(player => player.team_side === side)
        .sort((a, b) => (Number(b.shots_total) || 0) - (Number(a.shots_total) || 0));
      if (!selected.length) return '<p class="attacking-pressure-empty">Individual player shot data is not available for this team.</p>';
      return '<div class="attacking-pressure-player-list">' + selected.map(player =>
        '<div class="attacking-pressure-player"><span>' + escapeHtml(player.player_name) + '</span>' +
        '<strong>' + displayValue(player.shots_total) + '</strong><strong>' +
        displayValue(player.shots_on_target) + '</strong></div>'
      ).join('') + '</div>';
    };
    const captured = stats.captured_at_utc ? escapeHtml(stats.captured_at_utc) : 'capture time unavailable';
    const provider = stats.provider ? escapeHtml(stats.provider) : 'provider unavailable';
    return '<section class="attacking-pressure-panel" aria-label="Attacking pressure and shooting statistics">' +
      '<div class="attacking-pressure-heading"><div><span class="eyebrow">MATCH ANALYTICS</span><h3>Attacking pressure &amp; shooting</h3></div>' +
      '<span class="attacking-pressure-status">' + escapeHtml(stats.status || 'Partial data') + '</span></div>' +
      '<div class="attacking-pressure-table"><div class="attacking-pressure-row is-header"><span>Indicator</span><strong>' +
      escapeHtml(homeName || 'Home') + '</strong><strong>' + escapeHtml(awayName || 'Away') + '</strong></div>' + rows + '</div>' +
      '<details class="attacking-pressure-players"><summary>Individual player shots <span>' + players.length + ' player records</span></summary>' +
      '<div class="attacking-pressure-player-groups"><section><h4>' + escapeHtml(homeName || 'Home') +
      '</h4><div class="attacking-pressure-player is-header"><span>Player</span><strong>Shots</strong><strong>On target</strong></div>' +
      playerRows('home') + '</section><section><h4>' + escapeHtml(awayName || 'Away') +
      '</h4><div class="attacking-pressure-player is-header"><span>Player</span><strong>Shots</strong><strong>On target</strong></div>' +
      playerRows('away') + '</section></div></details>' +
      '<p class="attacking-pressure-provenance">Source: ' + provider + ' · captured ' + captured +
      '. Corners, shots, crosses and possession are separate indicators, not interchangeable measures. No combined danger score is published until its definition is validated.</p></section>';
  }

  return { render, displayValue };
});
