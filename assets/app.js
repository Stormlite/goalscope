const feed = document.getElementById('fixture-feed');
const meta = document.getElementById('feed-meta');
let predictionData = { status: 'awaiting_data_provider', fixtures: [] };
let selectedDay = 'today';

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function renderFeed() {
  if (!feed) return;
  const rows = (predictionData.fixtures || []).filter(item => item.day === selectedDay);
  if (!rows.length) {
    const message = predictionData.status === 'awaiting_data_provider'
      ? 'Live fixtures are not connected yet. No predictions or fixtures are invented.'
      : 'No fixtures were returned for this date.';
    feed.innerHTML = '<div class="empty-state">' + message + '</div>';
    return;
  }
  feed.innerHTML = rows.map(item => {
    const selections = (item.selections || []).filter(selection => Number.isFinite(Number(selection.probability)));
    const markets = selections.map(selection =>
      '<div class="selection"><span>' + escapeHtml(selection.market) + '</span><strong>' + Number(selection.probability).toFixed(1) + '%</strong></div>'
    ).join('');
    const state = markets ? '<div class="selections">' + markets + '</div>' : '<p class="fixture-time">Fixture confirmed · Model analysis pending</p>';
    return '<article class="fixture-card"><div class="fixture-league">' + escapeHtml(item.competition || 'Competition pending') + '</div><h3>' + escapeHtml(item.home_team) + ' <span>vs</span> ' + escapeHtml(item.away_team) + '</h3><p class="fixture-time">' + escapeHtml(item.kickoff_utc || 'Kickoff time pending') + ' UTC</p>' + state + '</article>';
  }).join('');
}
document.querySelectorAll('.tab').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(tab => tab.classList.remove('active'));
    button.classList.add('active');
    selectedDay = button.dataset.day;
    renderFeed();
  });
});
fetch('./data/predictions.json', { cache: 'no-store' })
  .then(response => { if (!response.ok) throw new Error('Feed unavailable'); return response.json(); })
  .then(data => {
    predictionData = data;
    if (meta) meta.textContent = data.generated_at ? 'Last updated: ' + data.generated_at + ' UTC · ' + (data.fixtures || []).length + ' fixtures' : 'Data feed: awaiting provider connection';
    renderFeed();
  })
  .catch(() => {
    if (meta) meta.textContent = 'Data feed unavailable';
    if (feed) feed.innerHTML = '<div class="empty-state">The fixture data file could not be loaded. Please check again later.</div>';
  });
