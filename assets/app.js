const feed = document.getElementById('fixture-feed');
const meta = document.getElementById('feed-meta');
const pipelineStatus = document.getElementById('pipeline-status');
const marketFeed = document.getElementById('market-feed');
const marketFeedMeta = document.getElementById('market-feed-meta');
const topPicksHost = document.getElementById('top-picks');
let activeView = location.hash.replace('#', '') || 'dashboard';
let marketFilter = 'all';
let predictionData = { status: 'awaiting_data_provider', fixtures: [] };
let selectedDay = 'today';
let dailyResults = null;
let dailyResultsLoadError = false;
let historyData = null;
let historyLoadError = false;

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
function teamMark(name, logo, side) {
  const safeLogo = typeof logo === 'string' && /^https:\/\//i.test(logo) ? logo : '';
  const initials = String(name || side).trim().split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase() || side;
  return safeLogo ? '<span class="fixture-team-mark"><img src="' + escapeHtml(safeLogo) + '" alt="" loading="lazy"></span>' : '<span class="fixture-team-mark fixture-team-initials" aria-hidden="true">' + escapeHtml(initials) + '</span>';
}
let topPicksMode = 'day';
let topPicksWeekOffset = 0;

function mondayOfWeek(dateKey, weekOffset = 0) {
  const [year, month, day] = dateKey.split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  const mondayOffset = (date.getUTCDay() + 6) % 7;
  date.setUTCDate(date.getUTCDate() - mondayOffset + weekOffset * 7);
  return date.toISOString().slice(0, 10);
}
function shiftDateKey(dateKey, offset) {
  const [year, month, day] = dateKey.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day + offset)).toISOString().slice(0, 10);
}
function qualifyingTopPick(item, kickoff, record = false) {
  const fullTime = Array.isArray(item.selections) ? item.selections : [];
  const firstHalf = Array.isArray(item.first_half?.selections) ? item.first_half.selections : [];
  const selections = [
    ...fullTime.map(s => ({...s,period:'Full-time'})),
    ...firstHalf.map(s => ({...s,period:'First half'}))
  ].filter(s => s && s.qualifies === true && Number.isFinite(Number(s.probability)) && Number(s.probability) >= 80 &&
    s.baseline_probability !== null && s.baseline_probability !== undefined &&
    Number.isFinite(Number(s.baseline_probability)) && Number(s.probability) - Number(s.baseline_probability) >= 5);
  if (!selections.length) return null;
  selections.sort((a,b) => Number(b.probability)-Number(a.probability) ||
    (Number(b.probability)-Number(b.baseline_probability))-(Number(a.probability)-Number(a.baseline_probability)));
  return {item,selection:selections[0],kickoff,record};
}
function topPickCandidates() {
  const byFixture = new Map();
  (historyData?.records || []).forEach(record => {
    const kickoff = new Date(String(record.kickoff_utc || '').replace(' ', 'T') + 'Z');
    if (!Number.isFinite(kickoff.getTime())) return;
    const key = String(record.fixture_id);
    const previous = byFixture.get(key);
    if (!previous || String(record.recorded_at || '') > String(previous.recorded_at || '')) {
      byFixture.set(key, {...record, id:record.fixture_id, home_team_logo:record.home_team_logo || record.home_logo,
        away_team_logo:record.away_team_logo || record.away_logo});
    }
  });
  (predictionData.fixtures || []).forEach(item => {
    const key = String(item.fixture_id ?? item.id);
    byFixture.set(key,item); // The current published feed takes precedence over an older archived snapshot.
  });
  const candidates = [];
  byFixture.forEach(item => {
    const kickoff = new Date(String(item.kickoff_utc || '').replace(' ', 'T') + 'Z');
    if (!Number.isFinite(kickoff.getTime())) return;
    const pick = qualifyingTopPick(item,kickoff,Boolean(item.fixture_id));
    if (pick) candidates.push(pick);
  });
  return candidates;
}
function renderTopPickCards(picks, limit = 5) {
  const sorted = [...picks].sort((a,b) => Number(b.selection.probability)-Number(a.selection.probability) ||
    (Number(b.selection.probability)-Number(b.selection.baseline_probability))-(Number(a.selection.probability)-Number(a.selection.baseline_probability)));
  const shown = sorted.slice(0,limit);
  if (!shown.length) return '<div class="top-picks-empty">No selection for this date currently meets both publication requirements. The threshold has not been lowered.</div>';
  return '<div class="top-picks-list">'+shown.map(({item,selection,kickoff},index)=>{
    const lift=Number(selection.probability)-Number(selection.baseline_probability);
    const time=new Intl.DateTimeFormat('en-GH',{timeZone:'Africa/Accra',timeStyle:'short'}).format(kickoff)+' GMT';
    return '<article class="top-pick-card"><div class="top-pick-rank">'+(index+1)+'</div><div class="top-pick-main"><div class="top-pick-teams">'+
      teamMark(item.home_team,item.home_team_logo || item.home_logo,'H')+'<strong>'+escapeHtml(item.home_team||'Home')+'</strong><span>vs</span><strong>'+
      escapeHtml(item.away_team||'Away')+'</strong>'+teamMark(item.away_team,item.away_team_logo || item.away_logo,'A')+'</div><p class="top-pick-league">'+
      escapeHtml(item.competition||'Competition unavailable')+' · '+escapeHtml(time)+'</p><div class="top-pick-market"><span>'+
      escapeHtml(selection.period)+' · '+escapeHtml(selection.market)+'</span><strong>'+Number(selection.probability).toFixed(1)+'%</strong></div>'+
      '<p class="top-pick-lift">League baseline '+Number(selection.baseline_probability).toFixed(1)+'% · +'+lift.toFixed(1)+' pp</p></div></article>';
  }).join('')+'</div>';
}
function renderTopPicks() {
  if (!topPicksHost) return;
  const today = accraDateKey(new Date());
  const selectedKey = selectedDay === 'yesterday' ? dateOffsetKey(-1) : selectedDay === 'tomorrow' ? dateOffsetKey(1) : today;
  const weekStart = mondayOfWeek(today,topPicksWeekOffset);
  const weekEnd = shiftDateKey(weekStart,6);
  const candidates = topPickCandidates();
  const dayPicks = candidates.filter(pick => accraDateKey(pick.kickoff) === selectedKey);
  const weekPicks = candidates.filter(pick => {
    const key = accraDateKey(pick.kickoff);
    return key >= weekStart && key <= weekEnd;
  });
  const weekLabel = (dateKey, options = {}) => new Intl.DateTimeFormat('en-GH',{timeZone:'UTC',...options})
    .format(new Date(dateKey+'T12:00:00Z'));
  const modeControls = '<div class="top-picks-controls"><button type="button" class="top-picks-mode'+(topPicksMode==='day'?' active':'')+'" data-top-picks-mode="day" aria-pressed="'+(topPicksMode==='day')+'">Top picks · Day</button><button type="button" class="top-picks-mode'+(topPicksMode==='week'?' active':'')+'" data-top-picks-mode="week" aria-pressed="'+(topPicksMode==='week')+'">Top picks · Week</button></div>';
  const weekControls = '<div class="top-picks-week-nav"><button type="button" data-week-shift="-1" aria-label="Previous week">‹</button><strong>'+weekLabel(weekStart,{day:'numeric',month:'short'})+' – '+weekLabel(weekEnd,{day:'numeric',month:'short',year:'numeric'})+'</strong><button type="button" data-week-shift="1" aria-label="Next week">›</button></div>';
  let content = '';
  if (topPicksMode === 'day') {
    content = '<p class="top-picks-period">'+escapeHtml(weekLabel(selectedKey,{weekday:'long',day:'numeric',month:'long'}))+'</p>' + renderTopPickCards(dayPicks,5);
  } else {
    content = weekControls + '<div class="top-picks-week-grid">' + Array.from({length:7},(_,index)=>{
      const dateKey=shiftDateKey(weekStart,index);
      const picks=weekPicks.filter(pick=>accraDateKey(pick.kickoff)===dateKey);
      return '<section class="top-picks-week-day"><h4>'+weekLabel(dateKey,{weekday:'long',day:'numeric',month:'short'})+'</h4>'+
        (picks.length ? renderTopPickCards(picks,3) : '<p class="top-picks-empty">No qualifying picks</p>')+'</section>';
    }).join('')+'</div>';
  }
  topPicksHost.innerHTML='<div class="top-picks-heading"><div><p class="eyebrow">HIGHEST-RANKED QUALIFIERS</p><h3>Top picks</h3><p>Only published selections meeting both qualification rules are shown.</p></div></div>'+
    modeControls+content+'<p class="top-picks-disclaimer">Experimental model estimates, not calibrated confidence scores or proven betting recommendations. Related markets are not independent.</p>';
  topPicksHost.querySelectorAll('[data-top-picks-mode]').forEach(button=>button.addEventListener('click',()=>{
    topPicksMode=button.dataset.topPicksMode; renderTopPicks();
  }));
  topPicksHost.querySelectorAll('[data-week-shift]').forEach(button=>button.addEventListener('click',()=>{
    topPicksWeekOffset+=Number(button.dataset.weekShift); renderTopPicks();
  }));
}
function dateOffsetKey(offset) {
  const parts = accraDateKey(new Date()).split('-').map(Number);
  return new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + offset)).toISOString().slice(0, 10);
}
function latestHistoryByFixture(dateKey) {
  const latest = new Map();
  (historyData?.records || []).forEach(record => {
    const kickoff = new Date(String(record.kickoff_utc || '').replace(' ', 'T') + 'Z');
    if (!Number.isFinite(kickoff.getTime()) || accraDateKey(kickoff) !== dateKey) return;
    const key = String(record.fixture_id);
    const previous = latest.get(key);
    if (!previous || String(record.recorded_at || '') > String(previous.recorded_at || '')) latest.set(key, record);
  });
  return latest;
}
function renderDayOverview(host, offset) {
  const dateKey = dateOffsetKey(offset);
  const providerRows = offset === -1 && dailyResults?.date === dateKey ? (dailyResults.fixtures || []) : [];
  const predictions = latestHistoryByFixture(dateKey);
  const feedRows = offset === 0 ? (predictionData.fixtures || []).filter(item => {
    const kickoff = new Date(String(item.kickoff_utc || '').replace(' ', 'T') + 'Z');
    return Number.isFinite(kickoff.getTime()) && accraDateKey(kickoff) === dateKey;
  }) : [];
  const rowsById = new Map();
  providerRows.forEach(item => rowsById.set(String(item.id), {...item}));
  feedRows.forEach(item => rowsById.set(String(item.fixture_id ?? item.id), {
    ...item, id: item.fixture_id ?? item.id, home_logo: item.home_team_logo, away_logo: item.away_team_logo
  }));
  predictions.forEach((record, id) => {
    const previous = rowsById.get(id) || {};
    rowsById.set(id, {
      ...previous, id, kickoff: previous.kickoff || record.kickoff_utc,
      competition: previous.competition || record.competition,
      home_team: previous.home_team || record.home_team,
      away_team: previous.away_team || record.away_team,
      home_logo: previous.home_logo || record.home_team_logo || record.home_logo,
      away_logo: previous.away_logo || record.away_team_logo || record.away_logo,
      home_goals: previous.home_goals ?? record.home_goals,
      away_goals: previous.away_goals ?? record.away_goals,
      predictionRecord: record
    });
  });
  const rows = [...rowsById.values()].sort((a,b) => {
    if (offset === -1) {
      const aPicked = (a.predictionRecord?.selections || []).some(selection => selection.qualifies === true);
      const bPicked = (b.predictionRecord?.selections || []).some(selection => selection.qualifies === true);
      if (aPicked !== bPicked) return aPicked ? -1 : 1;
    }
    return String(a.kickoff || a.kickoff_utc || '').localeCompare(String(b.kickoff || b.kickoff_utc || ''));
  });
  if (!rows.length) {
    const waiting = offset === -1 && dailyResultsLoadError;
    host.innerHTML = '<div class="empty-state">' + (waiting
      ? 'Yesterday’s fixture list is temporarily unavailable.'
      : offset === 0 && historyLoadError
        ? 'Today’s prediction history is temporarily unavailable.'
        : 'No fixtures were found for this date in the available feed.') + '</div>';
    return;
  }
  const title = offset === -1 ? 'Yesterday’s results & picks' : 'Today’s fixtures & picks';
  host.innerHTML = '<div class="feed-meta">' + rows.length + ' fixtures · ' + escapeHtml(dateKey) + ' · ' + title + '</div>' +
    rows.map(item => {
      const record = item.predictionRecord || predictions.get(String(item.id));
      const settlementStatus = record?.settlement_status || (item.is_final ? 'pending' : 'pending');
      const settled = settlementStatus === 'settled';
      const voided = settlementStatus === 'void';
      const matchStatus = item.match_status || (item.is_final ? 'finished' : item.status_code === 'NS' || item.status === 'SCHEDULED' || item.status === 'TIMED' ? 'scheduled' : 'live');
      const liveMinute = Number.isFinite(Number(item.elapsed_minute)) && item.elapsed_minute != null ? Math.max(0, Number(item.elapsed_minute)) : null;
      const matchLabel = matchStatus === 'live' ? (liveMinute == null ? 'Started' : 'Live · ' + liveMinute + "'") :
        matchStatus === 'finished' ? 'Match finished' :
        matchStatus === 'scheduled' ? 'Not started' : String(matchStatus).replaceAll('_',' ');
      const hasScore = item.home_goals != null && item.away_goals != null;
      const score = hasScore ? '<strong class="daily-result-score">' + item.home_goals + '–' + item.away_goals + '</strong>' : '<strong class="daily-result-status">' + (matchStatus === 'live' ? (liveMinute == null ? 'Started' : liveMinute + "'") : matchStatus === 'finished' ? 'FT' : '—') + '</strong>';
      const settlementLabel = settled ? 'Settled' : voided ? 'Void' : record ? 'Pending settlement' : 'No published pick';
      const settlementClass = settled ? 'daily-final' : voided ? 'daily-not-final' : 'daily-pending';
      const kickoff = new Date(String(item.kickoff || item.kickoff_utc || '').replace(' ', 'T') + (String(item.kickoff || '').includes('+') || String(item.kickoff || '').endsWith('Z') ? '' : 'Z'));
      const time = Number.isFinite(kickoff.getTime()) ? new Intl.DateTimeFormat('en-GH',{timeZone:'Africa/Accra',timeStyle:'short'}).format(kickoff) + ' GMT' : 'Kickoff unavailable';
      const picks = (record?.selections || []).filter(selection => selection.qualifies === true);
      const pickHtml = picks.length ? '<div class="daily-picks"><div class="daily-picks-heading">GoalScope qualifying picks</div>' + picks.map(selection => {
        const result = voided ? 'Void' : selection.result === 'won' ? 'Won' : selection.result === 'lost' ? 'Lost' : 'Pending settlement';
        const resultClass = selection.result === 'won' ? 'won' : selection.result === 'lost' ? 'lost' : 'unsettled';
        return '<div class="daily-pick-row"><span>' + escapeHtml(selection.market) + '</span><strong>' + Number(selection.probability).toFixed(1) + '%</strong><em class="' + resultClass + '">' + result + '</em></div>';
      }).join('') + '</div>' : (record ? '<p class="daily-no-pick">No selection met the publication rule for this fixture.</p>' : '<p class="daily-no-pick">No archived GoalScope prediction for this fixture.</p>');
      const resultLabel = settlementLabel;
      return '<article class="daily-result-card"><div class="fixture-league">' + escapeHtml(item.competition || 'Competition unavailable') + ' · ' + escapeHtml(item.country || '') + '</div><div class="daily-result-matchup">' +
        teamMark(item.home_team, item.home_logo, 'H') + '<strong>' + escapeHtml(item.home_team || 'Home') + '</strong>' + score +
        '<strong>' + escapeHtml(item.away_team || 'Away') + '</strong>' + teamMark(item.away_team, item.away_logo, 'A') +
        '</div><div class="daily-result-meta">' + escapeHtml(time) + ' · <span class="' + (matchStatus === 'finished' ? 'daily-final' : matchStatus === 'live' ? 'daily-live' : 'daily-not-final') + '">' + escapeHtml(matchLabel) + '</span><span class="daily-status-separator"> · </span><span class="' + settlementClass + '">' + escapeHtml(settlementLabel) + '</span></div>' + pickHtml + '</article>';
    }).join('') + '<p class="analytics-footnote">A match can finish before GoalScope settles its markets. Picks remain Pending until the settlement process confirms their outcomes.</p>';
}
async function loadDailyResults() {
  try { const response = await fetch('./data/daily-results.json', {cache:'no-store'}); if (!response.ok) throw new Error('Unavailable'); dailyResults = await response.json(); }
  catch (_) { dailyResultsLoadError = true; }
  if (activeView === 'predictions' && selectedDay === 'yesterday') renderFeed();
}
async function loadHistoryData() {
  try { const response = await fetch('./data/history.json', {cache:'no-store'}); if (!response.ok) throw new Error('Unavailable'); historyData = await response.json(); }
  catch (_) { historyLoadError = true; }
  renderTopPicks();
  if (activeView === 'predictions' && selectedDay !== 'tomorrow') renderFeed();
}
function renderFeed() {
  const host = activeView === 'markets' ? marketFeed : feed;
  if (!host) return;
  if (activeView === 'predictions' && selectedDay === 'yesterday') return renderDayOverview(host, -1);
  if (activeView === 'predictions' && selectedDay === 'today') return renderDayOverview(host, 0);
  const now = new Date();
  const [year, month, day] = accraDateKey(now).split('-').map(Number);
  const targetDay = new Date(Date.UTC(year, month - 1, day + (selectedDay === 'tomorrow' ? 1 : 0)))
    .toISOString().slice(0, 10);
  const rows = (predictionData.fixtures || []).filter(item => {
    const kickoff = new Date(String(item.kickoff_utc).replace(' ', 'T') + 'Z');
    if (!Number.isFinite(kickoff.getTime()) || kickoff <= now) return false;
    if (activeView !== 'markets' && accraDateKey(kickoff) !== targetDay) return false;
    if (activeView === 'markets' && marketFilter !== 'all') {
      const markets = [...(item.selections || []).map(s => s.market), ...(item.first_half?.selections || []).map(s => s.market)];
      if (marketFilter === 'goals' && !markets.some(m => /^(Over|Under) |^(Home|Away) (under|over) /.test(m))) return false;
      if (marketFilter === 'btts' && !markets.some(m => /Both teams/.test(m))) return false;
      if (marketFilter === 'outcomes' && !markets.some(m => ['Home win','Draw','Away win','Home or draw','Draw or away','Home or away'].includes(m))) return false;
      if (marketFilter === 'firsthalf' && !(item.first_half?.selections || []).length) return false;
    }
    return true;
  });
  if (!rows.length) {
    const message = predictionData.status === 'awaiting_data_provider'
      ? 'Live fixtures are not connected yet. No predictions or fixtures are invented.'
      : 'No upcoming fixtures were returned for this date.';
    host.innerHTML = '<div class="empty-state">' + (activeView === 'markets' ? 'No upcoming fixtures currently have data for this market filter.' : message) + '</div>';
    if (activeView === 'markets' && marketFeedMeta) marketFeedMeta.textContent = '0 matching fixtures';
    return;
  }
  if (activeView === 'markets' && marketFeedMeta) marketFeedMeta.textContent = rows.length + ' upcoming fixtures · ' + (marketFilter === 'all' ? 'all available markets' : marketFilter + ' markets');
  host.innerHTML = rows.map(item => {
    const qualifyingSelections = [...(item.selections || []), ...(item.first_half?.selections || [])].filter(selection => {
      if (selection.qualifies !== true || activeView !== 'markets' || marketFilter === 'all') return selection.qualifies === true;
      if (marketFilter === 'goals') return /^(Over|Under) |^(Home|Away) (under|over) /.test(selection.market);
      if (marketFilter === 'btts') return /Both teams/.test(selection.market);
      if (marketFilter === 'outcomes') return ['Home win','Draw','Away win','Home or draw','Draw or away','Home or away'].includes(selection.market);
      if (marketFilter === 'firsthalf') return selection.market.startsWith('1H ');
      return true;
    });
    const markets = qualifyingSelections.map(selection =>
      '<div class="selection"><span>' + escapeHtml(selection.market) +
      ' <em class="qualifies">qualifying pick</em></span><strong>' +
      Number(selection.probability).toFixed(1) + '%</strong></div>'
    ).join('');
    const noQualifiedMarkets = item.model_status === 'experimental_estimate' && !markets
      ? '<p class="model-caption">No eligible market is published as an 80%+ pick for this fixture.</p>'
      : '';
    const estimate = item.model_status === 'experimental_estimate'
      ? '<p class="model-caption">Experimental Poisson estimate · λ ' + Number(item.home_expected_goals).toFixed(2) + ' – ' + Number(item.away_expected_goals).toFixed(2) + '</p>'
      : '<p class="model-caption">' + escapeHtml(item.model_note || 'Model estimate withheld') + '</p>';
    const kickoff = new Date(String(item.kickoff_utc).replace(' ', 'T') + 'Z');
    const accraTime = Number.isFinite(kickoff.getTime())
      ? new Intl.DateTimeFormat('en-GH', { timeZone: 'Africa/Accra', dateStyle: 'medium', timeStyle: 'short' }).format(kickoff) + ' GMT'
      : 'Kickoff time pending';
    const half = item.first_half?.selections || [];
    const firstHalf = half.length
      ? '<p class="model-caption">First half (experimental): ' + half.map(s =>
          escapeHtml(s.market.replace('1H ', '')) + ' ' + Number(s.probability).toFixed(1) + '%').join(' · ') + '</p>'
      : '';
    const modelLabels = {
      'poisson-scoreline-v0.4.1-recency-experimental': 'Poisson scoreline v0.4.1 · recency-weighted (experimental)',
      'poisson-firsthalf-v0.1-experimental': 'First-half model v0.1 · experimental'
    };
    const modelVersion = modelLabels[item.model] || item.model || modelLabels[predictionData.model_version] || predictionData.model_version || 'Model version unavailable';
    const fullTimeSelections = item.selections || [];
    const firstHalfSelections = item.first_half?.selections || [];
    const marketGroup = (heading, selections) => selections.length
      ? '<section class="detail-market-group"><h5>' + heading + '<span class="market-count">' + selections.length + ' markets</span></h5><div class="detail-market-grid">' +
        selections.map(selection => {
          const probability = Math.max(0, Math.min(100, Number(selection.probability) || 0));
          return '<div class="detail-market' + (selection.qualifies ? ' is-qualified' : '') + '">' +
            '<span>' + escapeHtml(selection.market.replace(/^1H /, '')) + '</span><strong>' +
            probability.toFixed(1) + '%</strong><div class="probability-track" role="meter" aria-label="' +
            escapeHtml(selection.market) + ' probability" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' +
            probability.toFixed(1) + '"><span style="width:' + probability + '%"></span></div>' +
            (selection.qualifies ? '<em>Qualifying pick · meets the 80% + league-lift rule</em>' : '') + '</div>';
        }).join('') +
        '</div></section>' : '';
    const outcomes = fullTimeSelections.filter(s => ['Home win','Draw','Away win','Home or draw','Draw or away','Home or away'].includes(s.market));
    const bttsMarkets = fullTimeSelections.filter(s => ['Both teams to score','Both teams not to score'].includes(s.market));
    const goalMarkets = fullTimeSelections.filter(s => /^(Over|Under) /.test(s.market));
    const teamTotals = fullTimeSelections.filter(s => /^(Home|Away) (under|over) /.test(s.market));
    const sample = item.sample || {};
    const sampleDetails = '<section class="detail-market-group"><h5>Model inputs</h5><div class="detail-stat-grid">' +
      '<div><span>Home expected goals</span><strong>' + (item.home_expected_goals == null ? '—' : Number(item.home_expected_goals).toFixed(2)) + '</strong></div>' +
      '<div><span>Away expected goals</span><strong>' + (item.away_expected_goals == null ? '—' : Number(item.away_expected_goals).toFixed(2)) + '</strong></div>' +
      '<div><span>Home home-match sample</span><strong>' + (sample.home_home_matches ?? '—') + '</strong></div>' +
      '<div><span>Away away-match sample</span><strong>' + (sample.away_away_matches ?? '—') + '</strong></div>' +
      '<div><span>Home effective sample</span><strong>' + (sample.home_effective_matches ?? '—') + '</strong></div>' +
      '<div><span>Away effective sample</span><strong>' + (sample.away_effective_matches ?? '—') + '</strong></div>' +
      '</div><p class="detail-note">Probabilities are model estimates from available league results. Sample sizes describe the historical home/away matches used; they are not a guarantee of accuracy.</p></section>';
    const firstHalfExpectedGoals = item.first_half && item.first_half.home_expected_goals != null && item.first_half.away_expected_goals != null
      ? '<p class="detail-note">First-half expected goals: ' + Number(item.first_half.home_expected_goals).toFixed(2) +
        ' home · ' + Number(item.first_half.away_expected_goals).toFixed(2) + ' away.</p>' : '';
    const firstHalfPanel = firstHalfSelections.length
      ? marketGroup('First-half probabilities · experimental', firstHalfSelections) + firstHalfExpectedGoals
      : '<section class="detail-market-group"><h5>First-half probabilities</h5><p class="detail-note">' + escapeHtml(item.first_half_note || 'No usable half-time score history; estimates withheld.') + '</p></section>';
    const detailPanel = '<details class="fixture-details"><summary><span>View all predictions and match statistics</span><span class="detail-summary-hint">' + fullTimeSelections.length + ' full-time · ' + firstHalfSelections.length + ' first-half</span></summary><div class="fixture-detail-content">' +
      sampleDetails +
      (activeView !== 'markets' || marketFilter === 'all' || marketFilter === 'outcomes' ? marketGroup('Full-time result & double chance', outcomes) : '') +
      (activeView !== 'markets' || marketFilter === 'all' || marketFilter === 'btts' ? marketGroup('Both teams to score', bttsMarkets) : '') +
      (activeView !== 'markets' || marketFilter === 'all' || marketFilter === 'goals' ? marketGroup('Full-time total goals', goalMarkets) + marketGroup('Home and away team totals', teamTotals) : '') +
      (activeView !== 'markets' || marketFilter === 'all' || marketFilter === 'firsthalf' ? firstHalfPanel : '') + '<p class="detail-note">Probabilities are estimates, not guarantees. Markets are related and their probabilities should not be treated as independent.</p>' +
      '</div></details>';
    return '<article class="fixture-card"><div class="fixture-league">' + escapeHtml(item.competition || 'Competition pending') + ' · ' + escapeHtml(item.country || '') + '</div><div class="fixture-matchup">' + teamMark(item.home_team,item.home_team_logo,'H') + '<h3>' + escapeHtml(item.home_team || 'Home') + '</h3><span class="fixture-vs">vs</span><h3>' + escapeHtml(item.away_team || 'Away') + '</h3>' + teamMark(item.away_team,item.away_team_logo,'A') + '</div><p class="fixture-time">' + escapeHtml(accraTime) + ' · ' + escapeHtml(item.kickoff_utc || '') + ' UTC</p>' + estimate + firstHalf + noQualifiedMarkets + '<p class="model-caption">Model: ' + escapeHtml(modelVersion) + '</p>' + (markets ? '<div class="selections">' + markets + '</div>' : '') + detailPanel + '</article>';
  }).join('');
}
document.querySelectorAll('.tab').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(tab => { tab.classList.remove('active'); tab.setAttribute('aria-selected', 'false'); });
    button.classList.add('active');
    button.setAttribute('aria-selected', 'true');
    selectedDay = button.dataset.day;
    renderTopPicks();
    renderFeed();
  });
});

// Load the two archived sources used by the date tabs. These calls must run
// after the renderers are defined; otherwise Yesterday has no provider slate
// and neither day view can join archived prediction records.
loadDailyResults();
loadHistoryData();

document.querySelectorAll('.market-filter').forEach(button => {
  button.addEventListener('click', () => {
    marketFilter = button.dataset.marketFilter;
    document.querySelectorAll('.market-filter').forEach(tab => { tab.classList.toggle('active', tab === button); tab.setAttribute('aria-pressed', String(tab === button)); });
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
      const providerErrors = Array.isArray(data.provider_errors) ? data.provider_errors : [];
      const pipelineWarnings = Array.isArray(data.pipeline_warnings) ? data.pipeline_warnings : [];
      const warningCount = providerErrors.length + pipelineWarnings.length;
      const firstWarning = pipelineWarnings[0] || providerErrors[0];
      pipelineStatus.innerHTML = '<span class="status-dot"></span> ' + escapeHtml(provider) + ' feed connected · ' +
        (data.modeled_fixture_count ?? 0) + ' fixtures modeled · ' +
        (warningCount ? warningCount + ' pipeline warning(s)' + (firstWarning ? ' · ' + escapeHtml(firstWarning) : '') : 'no provider warnings') +
        (data.model_version ? ' · ' + escapeHtml(data.model_version) : '');
    }
    renderFeed();
    renderTopPicks();
    renderResearchCentre();
    const dashboardStatus = document.getElementById('dashboard-status');
    if (dashboardStatus) dashboardStatus.innerHTML = '<span class="status-dot"></span> ' + (data.fixture_count ?? (data.fixtures || []).length) + ' fixtures in the current feed · ' + (data.modeled_fixture_count ?? 0) + ' modelled · ' + (data.qualified_market_count ?? 0) + ' qualifying markets';
  })
  .catch(() => {
    if (meta) meta.textContent = 'Data feed unavailable';
    if (pipelineStatus) pipelineStatus.textContent = 'Live data feed unavailable';
    if (feed) feed.innerHTML = '<div class="empty-state">The fixture data file could not be loaded. Please check again later.</div>';
    renderResearchCentre();
    if (marketFeed) marketFeed.innerHTML = '<div class="empty-state">Market data is unavailable.</div>';
  });


async function loadBaselineReadiness() {
  const host = document.getElementById('baseline-readiness');
  if (!host) return;
  const validPercent = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100;
  const validProbability = value => value !== null && value !== undefined && Number.isFinite(Number(value)) && Number(value) >= 0 && Number(value) <= 1;
  const parseJsonl = raw => raw.split(/\r?\n/).filter(line => line.trim()).map(line => JSON.parse(line));
  const key = (fixtureId, version, market) => JSON.stringify([String(fixtureId), String(version), String(market)]);
  try {
    const [historyResponse, evaluationResponse, settlementResponse] = await Promise.all([
      fetch('./data/prediction-history.jsonl', { cache: 'no-store' }),
      fetch('./data/model-evaluation.jsonl', { cache: 'no-store' }),
      fetch('./data/prediction-settlements.json', { cache: 'no-store' })
    ]);
    if (!historyResponse.ok || !evaluationResponse.ok || !settlementResponse.ok) {
      throw new Error('One or more evidence files are unavailable');
    }
    const [historyRaw, evaluationRaw, settlements] = await Promise.all([
      historyResponse.text(), evaluationResponse.text(), settlementResponse.json()
    ]);
    const history = parseJsonl(historyRaw);
    const evaluation = parseJsonl(evaluationRaw);
    const settlementFixtures = settlements.fixtures || settlements;
    const feedSelections = (predictionData.fixtures || []).flatMap(fixture => [
      ...(fixture.selections || []),
      ...(fixture.first_half?.selections || [])
    ]);
    const feedBaseline = feedSelections.filter(selection => validPercent(selection.baseline_probability)).length;
    const archived = new Map();
    history.forEach(record => {
      (record.selections || []).forEach(selection => {
        if (!validPercent(selection.baseline_probability)) return;
        const rowKey = key(record.fixture_id, record.model_version, selection.market);
        if (!archived.has(rowKey)) archived.set(rowKey, {
          fixture_id: record.fixture_id,
          model_version: record.model_version,
          market: selection.market
        });
      });
    });
    const evaluated = new Set();
    evaluation.forEach(row => {
      if (!validProbability(row.baseline_probability) || !validProbability(row.predicted_probability) ||
          typeof row.actual_outcome !== 'boolean') return;
      const rowKey = key(row.fixture_id, row.model_version, row.market);
      if (archived.has(rowKey)) evaluated.add(rowKey);
    });
    let waiting = 0, voided = 0, settledUnmatched = 0, review = 0;
    const fixtureStages = {
      awaiting: new Set(), compared: new Set(), voided: new Set(),
      review: new Set(), unmatched: new Set()
    };
    const fixtureRows = new Map();
    archived.forEach((row, rowKey) => {
      const fixtureId = String(row.fixture_id);
      const settlement = settlementFixtures[fixtureId] || {};
      const status = settlement.settlement_status || 'pending';
      if (!fixtureRows.has(fixtureId)) fixtureRows.set(fixtureId, { status, compared: false });
      if (evaluated.has(rowKey)) fixtureRows.get(fixtureId).compared = true;
      if (evaluated.has(rowKey)) return;
      if (status === 'settled') settledUnmatched++;
      else if (status === 'void') voided++;
      else if (status === 'manual_review' || status === 'pending_review') review++;
      else waiting++;
    });
    fixtureRows.forEach((row, fixtureId) => {
      if (row.status === 'void') fixtureStages.voided.add(fixtureId);
      else if (row.status === 'manual_review' || row.status === 'pending_review') fixtureStages.review.add(fixtureId);
      else if (row.status === 'settled' && row.compared) fixtureStages.compared.add(fixtureId);
      else if (row.status === 'settled') fixtureStages.unmatched.add(fixtureId);
      else fixtureStages.awaiting.add(fixtureId);
    });
    const archivedFixtures = fixtureRows.size;
    const metric = (label, value) => '<div><span>' + label + '</span><strong>' + value + '</strong></div>';
    host.innerHTML = '<details class="research-baseline-disclosure"><summary><span><small>RESEARCH STATUS</small><strong>Baseline evidence pipeline</strong><em>Coverage, archive and cohort lifecycle</em></span><b>View details ＋</b></summary><div class="research-baseline-content"><div class="research-baseline-heading"><div><p class="eyebrow">BASELINE EVIDENCE PIPELINE</p><h3>Readiness and coverage</h3></div>' +
      '<span>' + (feedSelections.length ? Math.round(feedBaseline / feedSelections.length * 100) : 0) + '% current-feed coverage</span></div>' +
      '<div class="research-baseline-grid">' +
      metric('Current feed · baseline captured', feedBaseline + ' / ' + feedSelections.length) +
      metric('Archived baseline fixtures', archivedFixtures) +
      metric('Archived market estimates', archived.size) +
      metric('Compared market estimates', evaluated.size) +
      metric('Awaiting results · market rows', waiting) +
      metric('Voided / review / unmatched · market rows', (voided + review + settledUnmatched)) +
      '</div>' +
      '<h4 class="research-cohort-stage-title">Fixture cohort lifecycle</h4>' +
      '<div class="research-cohort-stage-grid">' +
      metric('Awaiting results', fixtureStages.awaiting.size) +
      metric('Settled · comparison ready', fixtureStages.compared.size) +
      metric('Voided', fixtureStages.voided.size) +
      metric('Needs review', fixtureStages.review.size) +
      metric('Settled · unmatched', fixtureStages.unmatched.size) +
      '</div>' +
      (archived.size === 0
        ? '<p class="research-baseline-note">The current feed can contain baseline probabilities before they enter the permanent archive. No archived baseline cohort has been captured yet. New fixture/model records will enter this cohort once first recorded; existing archive rows are intentionally not rewritten.</p>'
        : '<p class="research-baseline-note">Archived baseline estimates are immutable. Fixture lifecycle counts are unique fixtures; market-row counts above may include several correlated markets per fixture. ' + waiting + ' market rows are awaiting results, ' + voided + ' are void, ' + review + ' need review, and ' + settledUnmatched + ' settled rows lack a matched comparison. Only ' + evaluated.size + ' matched settled market rows are ready for baseline comparison.</p>');
    host.innerHTML += '</div></details>';
  } catch (error) {
    host.innerHTML = '<div class="notice">Baseline evidence status is temporarily unavailable. The underlying prediction and settlement archives have not been changed.</div>';
  }
}


// Focused app views: navigation behaves like separate pages while remaining GitHub Pages-friendly.
const validViews = ['dashboard', 'predictions', 'markets', 'history', 'performance', 'research'];
function showView(view, updateHash = true) {
  activeView = validViews.includes(view) ? view : 'dashboard';
  document.querySelectorAll('[data-view]').forEach(section => {
    section.hidden = section.dataset.view !== activeView;
  });
  document.querySelectorAll('[data-view-link]').forEach(link => {
    const selected = link.dataset.viewLink === activeView;
    link.classList.toggle('active', selected);
    if (selected) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  document.body.dataset.activeView = activeView;
  document.querySelectorAll('.dashboard-only').forEach(panel => { panel.hidden = activeView !== 'dashboard'; });
  if (updateHash && location.hash !== '#' + activeView) history.pushState(null, '', '#' + activeView);
  renderFeed();
  window.scrollTo({ top: 0, behavior: 'auto' });
}
document.querySelectorAll('[data-view-link]').forEach(link => link.addEventListener('click', event => {
  event.preventDefault();
  showView(link.dataset.viewLink);
}));
window.addEventListener('hashchange', () => showView(location.hash.replace('#', ''), false));
window.addEventListener('popstate', () => showView(location.hash.replace('#', ''), false));
showView(activeView, false);

// Enable the installable iPhone home-screen experience.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(error => {
      console.warn('GoalScope offline support could not be enabled:', error);
    });
  });
}


async function loadAnalytics() {
  const summary = document.getElementById('analytics-summary');
  const modelsNode = document.getElementById('analytics-models');
  if (!summary || !modelsNode) return;
  try {
    const response = await fetch('./data/analytics.json', { cache: 'no-store' });
    if (!response.ok) throw new Error('Analytics not published yet');
    const data = await response.json();
    summary.innerHTML = '<div class="metric-grid">' +
      metricCard('Archived predictions', data.history_records) +
      metricCard('Settled fixtures', data.settled_fixtures) +
      metricCard('Awaiting results', data.pending_fixtures) +
      metricCard('Voided fixtures', data.void_fixtures) + '</div>';
    const versions = Object.entries(data.models || {});
    if (!versions.length) {
      modelsNode.innerHTML = '<div class="notice">No completed archived fixtures have been reconciled yet. Metrics will populate automatically as results arrive.</div>';
      return;
    }
    modelsNode.innerHTML = versions.map(([version, markets]) =>
      '<details class="analytics-version"><summary><strong>' + escapeHtml(version) + '</strong><span>' + Object.keys(markets).length + ' market groups · expand</span></summary>' +
      Object.entries(markets).map(([market, metric]) => {
        const all = metric.all_predictions || {};
        const picks = metric.qualifying_picks || {};
        return '<div class="analytics-market"><div class="analytics-market-title">' + escapeHtml(market) + '</div>' +
          '<div class="analytics-stats"><span>All estimates <strong>' + all.sample_size + '</strong></span><span>Accuracy <strong>' + fmtMetric(all.accuracy_percent, '%') + '</strong></span><span>Brier <strong>' + fmtMetric(all.brier_score) + '</strong></span><span>Log loss <strong>' + fmtMetric(all.log_loss) + '</strong></span></div>' +
          '<div class="analytics-picks">80%+ picks: ' + picks.sample_size + ' · Accuracy: ' + fmtMetric(picks.accuracy_percent, '%') + '</div>' +
          '<div class="calibration"><span>Calibration bands (sample · average predicted % · accuracy)</span>' +
          '<div class="calibration-grid">' + (metric.calibration_bands || []).map(b =>
            '<div><small>' + escapeHtml(b.band) + '</small><strong>' + b.sample_size + '</strong><em>' +
            (b.mean_predicted_percent == null ? '—' : b.mean_predicted_percent.toFixed(1) + '%') + ' / ' +
            (b.accuracy_percent == null ? '—' : b.accuracy_percent.toFixed(1) + '%') + '</em></div>'
          ).join('') + '</div></div></div>';
      }).join('') + '</details>'
    ).join('');
  } catch (error) {
    summary.innerHTML = '<div class="notice">Analytics are waiting for the first successful results reconciliation.</div>';
    modelsNode.innerHTML = '';
  }
}
function metricCard(label, value) {
  return '<div class="metric-card"><span>' + escapeHtml(label) + '</span><strong>' + Number(value || 0) + '</strong></div>';
}
function fmtMetric(value, suffix='') {
  return value == null ? '—' : Number(value).toFixed(2) + suffix;
}
loadAnalytics();


async function loadLiveScoreboard() {
  const host = document.getElementById('live-scoreboard');
  if (!host) return;
  try {
    const [evaluationResponse, analyticsResponse] = await Promise.all([
      fetch('./data/model-evaluation.jsonl', { cache: 'no-store' }),
      fetch('./data/analytics.json', { cache: 'no-store' })
    ]);
    if (!evaluationResponse.ok) throw new Error('Settled evaluation archive unavailable');
    const raw = await evaluationResponse.text();
    const analytics = analyticsResponse.ok ? await analyticsResponse.json() : {};
    const rows = raw.split(/\r?\n/).filter(Boolean).map(line => JSON.parse(line))
      .filter(row => Number.isFinite(Number(row.predicted_probability)) &&
        Number(row.predicted_probability) >= 0 && Number(row.predicted_probability) <= 1 &&
        typeof row.actual_outcome === 'boolean' && row.fixture_id != null);
    const unique = new Map();
    rows.forEach(row => { const key = [row.fixture_id, row.model_version, row.market].join('|'); if (!unique.has(key)) unique.set(key, row); });
    const cleanRows = [...unique.values()];
    const models = new Map();
    cleanRows.forEach(row => {
      if (!models.has(row.model_version)) models.set(row.model_version, []);
      models.get(row.model_version).push(row);
    });
    const fmt = value => Number.isFinite(value) ? value.toFixed(3) : '—';
    const pct = value => Number.isFinite(value) ? value.toFixed(1) + '%' : '—';
    const metrics = (list, probabilityKey = 'predicted_probability') => {
      const n = list.length;
      if (!n) return { n: 0, accuracy: null, brier: null, logLoss: null };
      let correct = 0, brier = 0, logLoss = 0;
      list.forEach(row => {
        const p = Math.max(1e-15, Math.min(1 - 1e-15, Number(row[probabilityKey])));
        const y = row.actual_outcome ? 1 : 0;
        if ((p >= 0.5) === Boolean(y)) correct++;
        brier += (p - y) ** 2;
        logLoss += -(y * Math.log(p) + (1 - y) * Math.log(1 - p));
      });
      return { n, accuracy: correct / n * 100, brier: brier / n, logLoss: logLoss / n };
    };
    const modelBlocks = [...models.entries()].sort((a,b) => a[0].localeCompare(b[0])).map(([version, modelRows]) => {
      const fixtureCount = new Set(modelRows.map(row => String(row.fixture_id))).size;
      const marketGroups = new Map();
      modelRows.forEach(row => {
        if (!marketGroups.has(row.market)) marketGroups.set(row.market, []);
        marketGroups.get(row.market).push(row);
      });
      const markets = [...marketGroups.entries()].sort((a,b) => a[0].localeCompare(b[0])).map(([market, group]) => {
        const all = metrics(group);
        const picks = metrics(group.filter(row => row.qualifies === true));
        const baselineRows = group.filter(row => row.baseline_probability !== null &&
          row.baseline_probability !== undefined && Number.isFinite(Number(row.baseline_probability)) &&
          Number(row.baseline_probability) >= 0 && Number(row.baseline_probability) <= 1);
        const baseline = metrics(baselineRows, 'baseline_probability');
        const matchedModel = metrics(baselineRows);
        const competitions = new Map();
        group.forEach(row => {
          const name = row.competition || 'Competition unavailable';
          if (!competitions.has(name)) competitions.set(name, []);
          competitions.get(name).push(row);
        });
        const competitionRows = [...competitions.entries()].sort((a,b) => a[0].localeCompare(b[0])).map(([name, list]) => {
          const m = metrics(list);
          return '<tr><td>' + escapeHtml(name) + '</td><td>' + m.n + '</td><td>' + pct(m.accuracy) + '</td><td>' + fmt(m.brier) + '</td><td>' + fmt(m.logLoss) + '</td></tr>';
        }).join('');
        const progress = Math.min(100, all.n / 300 * 100);
        return '<details class="scoreboard-market"><summary><strong>' + escapeHtml(market) +
          '</strong><span>n=' + all.n + ' · accuracy ' + pct(all.accuracy) + '</span></summary>' +
          '<div class="scoreboard-metrics"><span>Unique fixtures <strong>' + all.n + '</strong></span>' +
          '<span>Accuracy <strong>' + pct(all.accuracy) + '</strong></span>' +
          '<span>Brier score <strong>' + fmt(all.brier) + '</strong></span>' +
          '<span>Log loss <strong>' + fmt(all.logLoss) + '</strong></span>' +
          '<span>Qualifying picks <strong>' + picks.n + '</strong></span>' +
          '<span>Pick accuracy <strong>' + pct(picks.accuracy) + '</strong></span></div>' +
          '<div class="scoreboard-baseline"><strong>Same-fixture league baseline</strong>' +
          (baseline.n ? '<p>Matched estimates: ' + baseline.n + ' / ' + all.n +
            ' · Accuracy ' + pct(baseline.accuracy) + ' · Brier ' + fmt(baseline.brier) +
            ' · Log loss ' + fmt(baseline.logLoss) + '</p>' +
            '<p>Model minus baseline: Brier ' + (matchedModel.brier - baseline.brier).toFixed(3) +
            ' · Log loss ' + (matchedModel.logLoss - baseline.logLoss).toFixed(3) +
            ' (negative favours the model). Comparisons use the matched subset only.</p>' :
            '<p>Not available yet for this market. New predictions will carry a league-rate probability when the provider supplies the underlying match history.</p>') +
          '</div>' +
          '<div class="scoreboard-progress"><div><span>Evidence progress</span><strong>' + all.n + ' / 300 unique fixtures</strong></div>' +
          '<div class="scoreboard-track"><span style="width:' + progress.toFixed(1) + '%"></span></div>' +
          '<small>Milestones: 50 · 100 · 200 · 300. The 300-fixture checkpoint is a minimum evidence gate, not proof of an edge.</small></div>' +
          '<div class="scoreboard-competition"><strong>Competition breakdown</strong><div class="scoreboard-table-wrap"><table><thead><tr><th>Competition</th><th>n</th><th>Accuracy</th><th>Brier</th><th>Log loss</th></tr></thead><tbody>' +
          competitionRows + '</tbody></table></div></div></details>';
      }).join('');
      return '<details class="scoreboard-model"><summary><strong>' + escapeHtml(version) +
        '</strong><span>' + fixtureCount + ' unique settled fixtures · ' + marketGroups.size + ' markets</span></summary>' +
        '<p class="scoreboard-model-note">Fixture count is deduplicated within this model version. Each market below has its own sample size.</p>' +
        markets + '</details>';
    }).join('');
    const settled = Number(analytics.settled_fixtures || 0);
    const pending = Number(analytics.pending_fixtures || 0);
    const voided = Number(analytics.void_fixtures || 0);
    host.innerHTML = '<div class="scoreboard-heading"><div><p class="eyebrow">LIVE SETTLED EVIDENCE</p><h3>Performance scoreboard</h3></div>' +
      '<span>' + cleanRows.length + ' market estimates</span></div>' +
      '<div class="metric-grid">' + metricCard('Unique settled fixtures', settled) +
      metricCard('Unsettled fixtures', pending) + metricCard('Voided fixtures', voided) +
      metricCard('Model versions', models.size) + '</div>' +
      '<p class="scoreboard-note">Metrics below are recalculated from the permanent settled-market archive. A fixture can contribute several market estimates, so market rows are not independent fixtures. Over/Under complements and correlated markets must not be added together as separate wins.</p>' +
      (modelBlocks || '<div class="notice">No settled market estimates are available yet.</div>') +
      '<div class="scoreboard-baseline"><strong>How to read the live comparison</strong>' +
      '<p>Baseline scores are calculated only for settled market rows that contain a stored pre-match league-rate probability. Older archive rows and provider paths without historical match outcomes remain excluded. Negative model-minus-baseline Brier or log-loss differences favour the model. This is descriptive evidence, not proof of a betting edge.</p></div>';
  } catch (error) {
    host.innerHTML = '<div class="notice">The settled-fixture scoreboard could not be loaded. The existing performance and walk-forward reports remain available.</div>';
  }
}
loadLiveScoreboard();

async function loadBacktest() {
  const host = document.getElementById('backtest-panel');
  if (!host) return;
  try {
    const response = await fetch('./data/backtest.json', { cache: 'no-store' });
    if (!response.ok) throw new Error('Backtest unavailable');
    const data = await response.json();
    const versions = Object.entries(data.versions || {});
    const names = {
      'poisson-home-away-v0.2-equal-weight-backtest': 'v0.2 · Equal-weight baseline',
      'poisson-firsthalf-v0.1-backtest': 'First half v0.1',
      'poisson-scoreline-v0.4.1-recency-backtest': 'v0.4.1 · 90-day recency'
    };
    host.innerHTML = '<div class="backtest-heading"><div><p class="eyebrow">MODEL VALIDATION</p><h3>Chronological walk-forward backtest</h3></div><span>' +
      (data.competitions || []).length + ' competitions</span></div>' +
      '<p class="analytics-footnote">' + escapeHtml(data.method || '') + '</p>' +
      versions.map(([version, block]) => '<details class="backtest-version"><summary><strong>' +
        escapeHtml(names[version] || version) + '</strong><span>' + block.evaluated_fixtures + ' evaluated · expand</span></summary><div class="backtest-counts"><span>Evaluated fixtures <strong>' +
        block.evaluated_fixtures + '</strong></span><span>Withheld for insufficient history <strong>' +
        block.withheld_fixtures + '</strong></span></div>' +
        Object.entries(block.markets || {}).map(([market, stats]) => '<div class="backtest-market"><strong>' +
          escapeHtml(market) + '</strong><span>n=' + stats.all_predictions.sample_size +
          ' · Brier ' + fmtMetric(stats.all_predictions.brier_score) +
          ' · Log loss ' + fmtMetric(stats.all_predictions.log_loss) +
          ' · Accuracy ' + fmtMetric(stats.all_predictions.accuracy_percent, '%') +
          '</span>' + (stats.baseline ? '<small>Baseline Brier ' + fmtMetric(stats.baseline.brier_score) +
          ' · Log loss ' + fmtMetric(stats.baseline.log_loss) + ' · ' +
          (stats.all_predictions.brier_score < stats.baseline.brier_score ? 'Model Brier is lower' : 'Model does not beat baseline') +
          '</small>' : '') + '<small>80%+ picks: n=' + stats.qualifying_picks.sample_size +
          ' · accuracy ' + fmtMetric(stats.qualifying_picks.accuracy_percent, '%') +
          '</small></div>').join('') + '</details>').join('') +
      '<p class="analytics-footnote">' + (data.limitations || []).map(escapeHtml).join(' ') + '</p>';
  } catch (error) {
    host.innerHTML = '<div class="notice">Walk-forward backtest will appear after the next successful fixture refresh. No backtest results are assumed.</div>';
  }
}
loadBacktest();


async function loadPredictionHistory() {
  const host = document.getElementById('history-feed');
  const count = document.getElementById('history-count');
  const search = document.getElementById('history-search');
  const status = document.getElementById('history-status');
  const market = document.getElementById('history-market');
  if (!host || !count || !search || !status || !market) return;
  let rows = [];
  let visibleHistoryCount = 20;
  try {
    const cacheKey = 'goalscope-history-cache-v1';
    const cacheTtlMs = 6 * 60 * 60 * 1000;
    let cached = null;
    try {
      const saved = JSON.parse(localStorage.getItem(cacheKey) || 'null');
      if (saved && saved.data && Array.isArray(saved.data.records)) cached = saved;
    } catch (_) {}
    let data;
    let cacheLabel = '';
    if (cached && Date.now() - cached.saved_at < cacheTtlMs) {
      data = cached.data;
      cacheLabel = ' · saved on this device';
    } else {
      try {
        const response = await fetch('./data/history.json', { cache: 'no-store' });
        if (!response.ok) throw new Error('History is not published yet');
        data = await response.json();
        try { localStorage.setItem(cacheKey, JSON.stringify({ saved_at: Date.now(), data })); } catch (_) {}
      } catch (networkError) {
        if (!cached) throw networkError;
        data = cached.data;
        cacheLabel = ' · offline copy from this device';
      }
    }
    rows = Array.isArray(data.records) ? data.records : [];
    count.textContent = 'Last ' + (data.window_days || 7) + ' days · ' + rows.length +
      ' matches · ' + (data.settled_count || 0) + ' settled · ' +
      (data.pending_count || 0) + ' pending' + cacheLabel;
    const markets = [...new Set(rows.flatMap(row => (row.selections || []).map(item => item.market)))].sort();
    market.innerHTML = '<option value="all">All markets</option>' +
      markets.map(value => '<option value="' + escapeHtml(value) + '">' + escapeHtml(value) + '</option>').join('');
  } catch (error) {
    count.textContent = 'History unavailable';
    host.innerHTML = '<div class="empty-state">The prediction history will appear after the next successful archive build.</div>';
    return;
  }

  function render() {
    const query = search.value.trim().toLowerCase();
    const selectedStatus = status.value;
    const selectedMarket = market.value;
    const filtered = rows.filter(row => {
      const haystack = [row.home_team, row.away_team, row.competition, row.model_version].join(' ').toLowerCase();
      if (query && !haystack.includes(query)) return false;
      const state = row.settlement_status || 'pending';
      if (selectedStatus === 'pending' && !['pending', 'unknown'].includes(state)) return false;
      if (selectedStatus === 'settled' && state !== 'settled') return false;
      if (selectedStatus === 'void' && state !== 'void') return false;
      if (selectedStatus === 'review' && !['pending_review', 'manual_review'].includes(state)) return false;
      if (selectedMarket !== 'all' && !(row.selections || []).some(item => item.market === selectedMarket)) return false;
      return true;
    });
    if (!filtered.length) {
      host.innerHTML = '<div class="empty-state">No archived predictions match these filters.</div>';
      return;
    }
    const visibleRows = filtered.slice(0, visibleHistoryCount);
    count.textContent = 'Showing ' + visibleRows.length + ' of ' + filtered.length + ' matching records · ' + rows.length + ' total archived';
    host.innerHTML = visibleRows.map(row => {
      const state = row.settlement_status || 'pending';
      const stateLabel = state === 'settled' ? 'Settled' : state === 'void' ? 'Void' :
        state === 'pending_review' || state === 'manual_review' ? 'Needs review' : 'Pending';
      const stateClass = state === 'settled' ? 'settled' : state === 'void' ? 'void' :
        state === 'pending_review' || state === 'manual_review' ? 'review' : 'pending';
      const kickoff = row.kickoff_utc ? new Date(String(row.kickoff_utc).replace(' ', 'T') + 'Z') : null;
      const dateLabel = kickoff && Number.isFinite(kickoff.getTime())
        ? new Intl.DateTimeFormat('en-GH', {timeZone:'Africa/Accra',dateStyle:'medium',timeStyle:'short'}).format(kickoff) + ' GMT'
        : 'Kickoff unavailable';
      const score = state === 'settled' && row.home_goals != null && row.away_goals != null
        ? '<span class="history-score">Final: ' + row.home_goals + '–' + row.away_goals + '</span>' : '';
      const allSelections = (row.selections || []).filter(item => selectedMarket === 'all' || item.market === selectedMarket);
      const visibleSelections = selectedMarket === 'all' ? allSelections.filter(item => item.qualifies === true) : allSelections;
      const renderHistorySelection = item => {
        const result = item.result;
        const resultLabel = result === 'won' ? 'Won' : result === 'lost' ? 'Lost' : 'Unsettled';
        const resultClass = result === 'won' ? 'won' : result === 'lost' ? 'lost' : 'unsettled';
        return '<div class="history-selection"><span>' + escapeHtml(item.market) + (item.qualifies ? ' <em>80%+ pick</em>' : '') + '</span><strong>' + Number(item.probability).toFixed(1) + '%</strong><small class="' + resultClass + '">' + resultLabel + '</small></div>';
      };
      const selections = visibleSelections.map(renderHistorySelection).join('');
      const fullMarketBreakdown = selectedMarket === 'all' && allSelections.length ? '<details class="history-all-markets"><summary>All model markets · ' + allSelections.length + '</summary><div class="history-selections">' + allSelections.map(renderHistorySelection).join('') + '</div></details>' : '';
      return '<article class="history-card"><div class="history-card-top"><span class="fixture-league">' +
        escapeHtml(row.competition || 'Competition unavailable') + '</span><span class="history-status ' +
        stateClass + '">' + stateLabel + '</span></div><h3>' + escapeHtml(row.home_team || 'Home') +
        ' <span>vs</span> ' + escapeHtml(row.away_team || 'Away') + '</h3><div class="history-meta">' +
        escapeHtml(dateLabel) + ' · ' + escapeHtml(row.model_version || 'Model unavailable') + ' ' + score +
        '</div>' + (selections ? '<div class="history-selections">' + selections + '</div>' : (selectedMarket === 'all' ? '<p class="history-reason">No published qualifying picks for this fixture.</p>' : '')) + fullMarketBreakdown +
        (row.settlement_reason && state !== 'settled' ? '<p class="history-reason">' + escapeHtml(row.settlement_reason) + '</p>' : '') +
        '</article>';
    }).join('') + (visibleRows.length < filtered.length ? '<button class="load-more-history" id="load-more-history" type="button">Load 20 more records · ' + (filtered.length - visibleRows.length) + ' remaining</button>' : '');
    const more = document.getElementById('load-more-history');
    if (more) more.addEventListener('click', () => { visibleHistoryCount += 20; render(); });
  }
  [search, status, market].forEach(control => control.addEventListener('input', () => { visibleHistoryCount = 20; render(); }));
  render();
}
loadPredictionHistory();
loadDailyResults();
loadHistoryData();


function renderResearchCentre() {
  const summary = document.getElementById('research-summary');
  const host = document.getElementById('research-fixtures');
  if (!summary || !host) return;
  const fixtures = predictionData.fixtures || [];
  const modeled = fixtures.filter(item => item.model_status === 'experimental_estimate');
  const fullTime = modeled.filter(item => item.feature_snapshot);
  const firstHalf = modeled.filter(item => item.first_half?.feature_snapshot);
  const missingFull = modeled.length - fullTime.length;
  const missingHalf = modeled.length - firstHalf.length;
  const researchMetric = (label, value) => '<div class="metric-card"><span>' + label + '</span><strong>' + escapeHtml(value) + '</strong></div>';
  summary.innerHTML = '<div class="metric-grid">' +
    researchMetric('Upcoming fixtures', fixtures.length) +
    researchMetric('Modelled fixtures', modeled.length) +
    researchMetric('Full-time snapshots', fullTime.length + ' / ' + modeled.length) +
    researchMetric('First-half snapshots', firstHalf.length + ' / ' + modeled.length) +
    '</div><p class="research-coverage-note">Missing snapshots: ' + missingFull +
    ' full-time · ' + missingHalf + ' first-half. Coverage is calculated from the current upcoming feed, not the permanent archive.</p>';
  loadBaselineReadiness();
  const rows = modeled;
  const controls = document.getElementById('research-controls');
  if (controls) controls.hidden = !rows.length;
  if (!rows.length) {
    host.innerHTML = '<div class="notice">No modelled fixtures are available in the current feed.</div>';
    return;
  }
  const fmt = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(2);
  const pct = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(1) + '%';
  const panel = (label, snapshot) => {
    if (!snapshot) return '<section class="research-model-panel"><h4>' + label + '</h4><p class="detail-note">Snapshot unavailable for this model.</p></section>';
    const home = snapshot.home_team || {};
    const away = snapshot.away_team || {};
    const baseline = snapshot.league_baseline || {};
    const expected = snapshot.expected_goals || {};
    return '<section class="research-model-panel"><h4>' + label + '</h4>' +
      '<p class="research-provenance">' + escapeHtml(snapshot.provider || 'Provider unavailable') +
      ' · captured ' + escapeHtml(snapshot.as_of_utc || 'time unavailable') +
      ' · ' + escapeHtml(snapshot.schema_version || 'schema unavailable') + '</p>' +
      '<div class="research-feature-grid">' +
      '<div><span>Home historical matches</span><strong>' + (home.home_matches ?? '—') + '</strong></div>' +
      '<div><span>Away historical matches</span><strong>' + (away.away_matches ?? '—') + '</strong></div>' +
      '<div><span>Home effective sample</span><strong>' + fmt(home.effective_matches) + '</strong></div>' +
      '<div><span>Away effective sample</span><strong>' + fmt(away.effective_matches) + '</strong></div>' +
      '<div><span>Home shrunk attack rate</span><strong>' + fmt(home.shrunk_attack_rate) + '</strong></div>' +
      '<div><span>Away shrunk attack rate</span><strong>' + fmt(away.shrunk_attack_rate) + '</strong></div>' +
      '<div><span>Home shrunk defence rate</span><strong>' + fmt(home.shrunk_defence_rate) + '</strong></div>' +
      '<div><span>Away shrunk defence rate</span><strong>' + fmt(away.shrunk_defence_rate) + '</strong></div>' +
      '<div><span>League home goals / match</span><strong>' + fmt(baseline.home_goals_per_match) + '</strong></div>' +
      '<div><span>League away goals / match</span><strong>' + fmt(baseline.away_goals_per_match) + '</strong></div>' +
      '<div><span>Expected home goals</span><strong>' + fmt(expected.home) + '</strong></div>' +
      '<div><span>Expected away goals</span><strong>' + fmt(expected.away) + '</strong></div>' +
      '</div><p class="detail-note">Recency half-life: ' + (snapshot.recency_half_life_days ?? '—') +
      ' days · shrinkage prior: ' + (snapshot.shrinkage_prior_matches ?? '—') + ' matches.</p></section>';
  };
  const teamMark = (name, logo, side) => {
    const safeLogo = typeof logo === 'string' && /^https:\/\//i.test(logo) ? logo : '';
    const initials = String(name || side).trim().split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase() || side;
    return safeLogo
      ? '<span class="research-team-mark"><img src="' + escapeHtml(safeLogo) + '" alt="" loading="lazy"></span>'
      : '<span class="research-team-mark research-team-initials" aria-hidden="true">' + escapeHtml(initials) + '</span>';
  };
  const marketSection = (label, selections) => {
    const valid = (Array.isArray(selections) ? selections : []).filter(selection =>
      selection && typeof selection.market === 'string' && Number.isFinite(Number(selection.probability)) &&
      Number(selection.probability) >= 0 && Number(selection.probability) <= 100);
    if (!valid.length) return '<details class="match-centre-market"><summary>' + label + '<span>No market estimates available</span></summary></details>';
    const body = valid.map(selection => {
      const probability = Number(selection.probability);
      const baselineValid = Number.isFinite(Number(selection.baseline_probability)) &&
        selection.baseline_probability !== null && Number(selection.baseline_probability) >= 0 &&
        Number(selection.baseline_probability) <= 100;
      const baseline = baselineValid ? Number(selection.baseline_probability) : null;
      const lift = baselineValid ? probability - baseline : null;
      const liftLabel = lift == null ? '—' : (lift > 0 ? '+' : '') + lift.toFixed(1) + 'pp';
      const qualifies = selection.qualifies === true;
      return '<div class="match-centre-market-row' + (qualifies ? ' is-qualified' : '') + '">' +
        '<div class="match-centre-market-name"><span>' + escapeHtml(selection.market) + '</span>' +
        (qualifies ? '<b>QUALIFIES</b>' : '') + '</div>' +
        '<div class="match-centre-probability"><strong>' + probability.toFixed(1) + '%</strong>' +
        '<span class="match-centre-track"><i style="width:' + probability + '%"></i></span></div>' +
        '<span class="match-centre-baseline">' + (baseline == null ? '—' : baseline.toFixed(1) + '%') + '</span>' +
        '<span class="match-centre-lift' + (lift != null && lift >= 5 ? ' is-positive' : '') + '">' + liftLabel + '</span>' +
        '</div>';
    }).join('');
    return '<details class="match-centre-market"><summary>' + label + '<span>' + valid.length + ' estimates</span></summary>' +
      '<div class="match-centre-market-table"><div class="match-centre-market-head"><span>Market</span><span>Model</span><span>League</span><span>Lift</span></div>' +
      body + '</div></details>';
  };
  host.innerHTML = rows.map(item => {
    const kickoff = new Date(String(item.kickoff_utc || '').replace(' ', 'T') + 'Z');
    const kickoffLabel = Number.isFinite(kickoff.getTime())
      ? new Intl.DateTimeFormat('en-GH', { timeZone: 'Africa/Accra', dateStyle: 'medium', timeStyle: 'short' }).format(kickoff) + ' GMT'
      : 'Kickoff pending';
    const fullSnapshot = item.feature_snapshot;
    const halfSnapshot = item.first_half?.feature_snapshot;
    const homeXg = fullSnapshot?.expected_goals?.home ?? item.home_expected_goals;
    const awayXg = fullSnapshot?.expected_goals?.away ?? item.away_expected_goals;
    const qualifying = [
      ...(Array.isArray(item.selections) ? item.selections.filter(selection => selection.qualifies).map(selection => ({...selection, period:'Full-time'})) : []),
      ...(Array.isArray(item.first_half?.selections) ? item.first_half.selections.filter(selection => selection.qualifies).map(selection => ({...selection, period:'First half'})) : [])
    ].sort((a, b) => Number(b.probability || 0) - Number(a.probability || 0));
    const picks = qualifying.length
      ? qualifying.slice(0, 3).map(selection => '<div class="match-centre-pick"><span>' +
          escapeHtml(selection.period) + '</span><strong>' + escapeHtml(selection.market) +
          '</strong><b>' + pct(selection.probability) + '</b></div>').join('')
      : '<p class="research-no-picks">No selections meet both qualification requirements: at least 80% model probability and at least 5 percentage points above the league baseline.</p>';
    const homeLogo = item.home_team_logo || item.home_crest || item.home_team_crest;
    const awayLogo = item.away_team_logo || item.away_crest || item.away_team_crest;
    const status = String(item.status || 'SCHEDULED').replace(/_/g, ' ');
    const markets = '<div class="match-centre-market-groups">' +
      marketSection('Full-time markets', item.selections) +
      marketSection('First-half markets', item.first_half?.selections) + '</div>';
    return '<article class="research-fixture-card research-fixture-accordion"><details class="research-fixture-details">' +
      '<summary><div class="research-fixture-summary-top"><span class="fixture-league">' +
      escapeHtml(item.competition || 'Competition unavailable') + (item.country ? ' · ' + escapeHtml(item.country) : '') +
      '</span><span class="research-fixture-kickoff">' + escapeHtml(kickoffLabel) + '</span></div>' +
      '<div class="research-matchup">' + teamMark(item.home_team, homeLogo, 'H') +
      '<strong>' + escapeHtml(item.home_team || 'Home') + '</strong><span class="research-vs">vs</span>' +
      '<strong>' + escapeHtml(item.away_team || 'Away') + '</strong>' + teamMark(item.away_team, awayLogo, 'A') + '</div>' +
      '<div class="research-fixture-summary-bottom"><span>Expected goals <strong>' + fmt(homeXg) + ' – ' + fmt(awayXg) +
      '</strong></span><span>' + escapeHtml(status) + '</span></div>' +
      '<div class="research-fixture-pick-summary"><span class="research-pick-summary-label">Model picks</span>' +
      (qualifying.length ? qualifying.slice(0, 2).map(selection => '<span class="research-pick-chip">' +
        escapeHtml(selection.market) + ' <strong>' + pct(selection.probability) + '</strong></span>').join('') :
        '<span class="research-no-picks">No qualifying picks</span>') + '</div>' +
      '<span class="research-expand-hint">Open match centre · markets, picks and evidence</span></summary>' +
      '<div class="research-fixture-expanded"><section class="match-centre-overview">' +
      '<div class="match-centre-overview-head"><div><span class="eyebrow">MATCH CENTRE</span><h3>' +
      escapeHtml(item.home_team || 'Home') + ' vs ' + escapeHtml(item.away_team || 'Away') + '</h3>' +
      '<p>' + escapeHtml(item.competition || 'Competition unavailable') + ' · ' + escapeHtml(kickoffLabel) + '</p></div>' +
      '<span class="match-centre-status">' + escapeHtml(status) + '</span></div>' +
      '<div class="match-centre-xg"><div><span>' + escapeHtml(item.home_team || 'Home') + '</span><strong>' + fmt(homeXg) +
      '</strong><small>Expected goals</small></div><span class="match-centre-xg-divider">—</span><div><span>' +
      escapeHtml(item.away_team || 'Away') + '</span><strong>' + fmt(awayXg) + '</strong><small>Expected goals</small></div></div>' +
      '<div class="match-centre-picks"><h4>Qualifying selections</h4>' + picks + '</div>' +
      '<p class="match-centre-disclaimer">Percentages are model estimates, not guarantees or calibrated confidence scores. League baseline is the comparison rate; lift is the difference in percentage points.</p>' +
      '</section><section class="match-centre-markets"><div class="match-centre-section-heading"><h3>Market probabilities</h3><p>All available estimates, including selections that do not qualify.</p></div>' +
      '<div class="match-centre-market-legend"><span>Model probability</span><span>League baseline</span><span>Lift (pp)</span></div>' +
      markets + '</section>' + window.GoalScopeAttackingPressure.render(item.attacking_pressure || null, item.home_team, item.away_team) + '<details class="match-centre-evidence"><summary>Model evidence and input snapshots <span>View technical details</span></summary>' +
      '<div class="research-model-grid">' + panel('Full-time goals model', fullSnapshot) +
      panel('First-half goals model', halfSnapshot) + '</div></details></div></details></article>';
  }).join('');
  const search = document.getElementById('research-search');
  const pickFilter = document.getElementById('research-pick-filter');
  const count = document.getElementById('research-result-count');
  const filterResearchFixtures = () => {
    const query = String(search?.value || '').trim().toLocaleLowerCase();
    const pickMode = pickFilter?.value || 'all';
    const cards = [...host.querySelectorAll('.research-fixture-accordion')];
    let visible = 0;
    cards.forEach(card => {
      const matchesText = !query || card.textContent.toLocaleLowerCase().includes(query);
      const hasPick = !card.querySelector('.research-no-picks');
      const matchesPick = pickMode === 'all' || (pickMode === 'qualified' ? hasPick : !hasPick);
      const show = matchesText && matchesPick;
      card.hidden = !show;
      if (show) visible++;
    });
    if (count) count.textContent = visible + ' of ' + cards.length + ' fixtures';
  };
  if (search && !search.dataset.bound) {
    search.addEventListener('input', filterResearchFixtures);
    search.dataset.bound = 'true';
  }
  if (pickFilter && !pickFilter.dataset.bound) {
    pickFilter.addEventListener('change', filterResearchFixtures);
    pickFilter.dataset.bound = 'true';
  }
  filterResearchFixtures();
}
