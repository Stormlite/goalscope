const feed = document.getElementById('fixture-feed');
const meta = document.getElementById('feed-meta');
const pipelineStatus = document.getElementById('pipeline-status');
let predictionData = { status: 'awaiting_data_provider', fixtures: [] };
let selectedDay = 'today';

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function accraDateKey(date) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Africa/Accra', year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
  return values.year + '-' + values.month + '-' + values.day;
}
function renderFeed() {
  if (!feed) return;
  const now = new Date();
  const [year, month, day] = accraDateKey(now).split('-').map(Number);
  const targetDay = new Date(Date.UTC(year, month - 1, day + (selectedDay === 'tomorrow' ? 1 : 0)))
    .toISOString().slice(0, 10);
  const rows = (predictionData.fixtures || []).filter(item => {
    const kickoff = new Date(String(item.kickoff_utc).replace(' ', 'T') + 'Z');
    return Number.isFinite(kickoff.getTime()) && kickoff > now && accraDateKey(kickoff) === targetDay;
  });
  if (!rows.length) {
    const message = predictionData.status === 'awaiting_data_provider'
      ? 'Live fixtures are not connected yet. No predictions or fixtures are invented.'
      : 'No upcoming fixtures were returned for this date.';
    feed.innerHTML = '<div class="empty-state">' + message + '</div>';
    return;
  }
  feed.innerHTML = rows.map(item => {
    const qualifyingSelections = (item.selections || []).filter(selection => selection.qualifies === true);
    const markets = qualifyingSelections.map(selection =>
      '<div class="selection"><span>' + escapeHtml(selection.market) +
      ' <em class="qualifies">≥80% qualifying</em></span><strong>' +
      Number(selection.probability).toFixed(1) + '%</strong></div>'
    ).join('');
    const noQualifiedMarkets = item.model_status === 'experimental_estimate' && !markets
      ? '<p class="model-caption">No market meets the 80% publication threshold for this fixture.</p>'
      : '';
    const estimate = item.model_status === 'experimental_estimate'
      ? '<p class="model-caption">Experimental Poisson estimate · λ ' + Number(item.home_expected_goals).toFixed(2) + ' – ' + Number(item.away_expected_goals).toFixed(2) + '</p>'
      : '<p class="model-caption">' + escapeHtml(item.model_note || 'Model estimate withheld') + '</p>';
    const kickoff = new Date(String(item.kickoff_utc).replace(' ', 'T') + 'Z');
    const accraTime = Number.isFinite(kickoff.getTime())
      ? new Intl.DateTimeFormat('en-GH', { timeZone: 'Africa/Accra', dateStyle: 'medium', timeStyle: 'short' }).format(kickoff) + ' GMT'
      : 'Kickoff time pending';
    const modelVersion = item.model || predictionData.model_version || 'Model version unavailable';
    return '<article class="fixture-card"><div class="fixture-league">' + escapeHtml(item.competition || 'Competition pending') + ' · ' + escapeHtml(item.country || '') + '</div><h3>' + escapeHtml(item.home_team) + ' <span>vs</span> ' + escapeHtml(item.away_team) + '</h3><p class="fixture-time">' + escapeHtml(accraTime) + ' · ' + escapeHtml(item.kickoff_utc || '') + ' UTC</p>' + estimate + noQualifiedMarkets + '<p class="model-caption">Model: ' + escapeHtml(modelVersion) + '</p>' + (markets ? '<div class="selections">' + markets + '</div>' : '') + '</article>';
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
    if (meta) meta.textContent = data.generated_at
      ? 'Updated ' + data.generated_at + ' UTC · ' + (data.fixture_count ?? (data.fixtures || []).length) + ' upcoming fixtures · ' + (data.modeled_fixture_count ?? 0) + ' modeled · ' + (data.qualified_market_count ?? 0) + ' markets above threshold'
      : 'Data feed: awaiting provider connection';
    if (pipelineStatus) {
      const provider = data.provider || 'Data provider';
      const errors = Array.isArray(data.provider_errors) ? data.provider_errors.length : 0;
      pipelineStatus.innerHTML = '<span class="status-dot"></span> ' + escapeHtml(provider) + ' feed connected · ' +
        (data.modeled_fixture_count ?? 0) + ' fixtures modeled · ' +
        (errors ? errors + ' provider warnings' : 'no provider warnings') +
        (data.model_version ? ' · ' + escapeHtml(data.model_version) : '');
    }
    renderFeed();
  })
  .catch(() => {
    if (meta) meta.textContent = 'Data feed unavailable';
    if (pipelineStatus) pipelineStatus.textContent = 'Live data feed unavailable';
    if (feed) feed.innerHTML = '<div class="empty-state">The fixture data file could not be loaded. Please check again later.</div>';
  });


// Enable the installable iPhone home-screen experience.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(error => {
      console.warn('GoalScope offline support could not be enabled:', error);
    });
  });
}
