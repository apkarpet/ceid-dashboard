'use strict';
/* Extras on top of app.js: motion (count-up, rings, stagger, task pop), 3D tilt + spotlight + ambient gradient,
   command palette (Ctrl+K), study timer + heatmap + hours per course, exam readiness. Reuses app.js globals. */

const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const norm = s => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
const mmss = ms => { const t = Math.max(0, Math.round(ms / 1000)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };

/* ================================================================ study log + timer state (in user.json) */
const log = () => (S.u.study_log ||= []);
function logMinutes(course, minutes, task) {
  if (!course || minutes < 1) return;
  log().push({ d: iso(new Date()), c: course, m: Math.round(minutes), t: task || null });
  save(false);
}
function minutesBy(filter) { return log().filter(filter).reduce((n, e) => n + e.m, 0); }
const timer = () => S.u.timer || null;
function timerLeft(t = timer()) { if (!t) return 0; return t.paused != null ? t.paused : t.start + t.dur * 6e4 - Date.now(); }

function startTimer(course, dur = 25, task = null, kind = 'focus') {
  S.u.timer = { course, task, dur, kind, start: Date.now(), paused: null };
  save(); tickTimer();
}
function stopTimer(logIt = true) {
  const t = timer(); if (!t) return;
  const elapsed = t.dur - timerLeft(t) / 6e4;
  if (logIt && t.kind === 'focus') logMinutes(t.course, elapsed, t.task);
  S.u.timer = null; save();
}
function pauseTimer() {
  const t = timer(); if (!t) return;
  if (t.paused == null) t.paused = timerLeft(t);
  else { t.start = Date.now() - (t.dur * 6e4 - t.paused); t.paused = null; }
  save(false); tickTimer();
}
function tickTimer() {
  const t = timer();
  const chip = $('#timer-chip');
  if (!t) { if (chip) chip.hidden = true; return; }
  const left = timerLeft(t);
  if (left <= 0 && t.paused == null) {                // session finished
    const c = course(t.course).name;
    if (t.kind === 'focus') {
      logMinutes(t.course, t.dur, t.task);
      post('/api/notify', { title: 'Τέλος συνεδρίας μελέτης', body: `${t.dur}′ ${c}. Ώρα για διάλειμμα 5′.` });
      S.u.timer = { course: t.course, task: t.task, dur: 5, kind: 'break', start: Date.now(), paused: null };
    } else {
      post('/api/notify', { title: 'Τέλος διαλείμματος', body: `Πίσω στο ${c};` });
      S.u.timer = null;
    }
    save(); return;
  }
  if (chip) {
    chip.hidden = false;
    chip.className = `timer-chip c-${ck(t.course)} ${t.kind}`;
    chip.innerHTML = `<i></i>${esc(course(t.course).short)} ${t.kind === 'break' ? 'διάλειμμα ' : ''}${mmss(left)}${t.paused != null ? ' ⏸' : ''}`;
  }
  const big = $('#tm-time'); if (big) big.textContent = mmss(left);
  const ring = $('#tm-ring');
  if (ring) { const C = 2 * Math.PI * 54; ring.setAttribute('stroke-dasharray', `${(C * (1 - left / (t.dur * 6e4))).toFixed(1)} ${C.toFixed(1)}`); }
}
setInterval(tickTimer, 1000);

/* ================================================================ exam readiness */
function planProgress(k) {
  const p = plan(k); if (!p) return null;
  const all = p.weeks.flatMap(w => w.tasks), done = all.filter(t => isDone(t.id)).length;
  return { done, total: all.length, pct: all.length ? done / all.length : 0 };
}
function nextExam(k) {
  const today = iso(new Date());
  const ex = items().filter(x => x.course === k && x.kind === 'exam' && x.date >= today);
  return ex.find(x => !/^Εργ/.test(x.title)) || ex[0] || null;
}

/* ================================================================ Study tab: timer, heatmap, readiness */
function studyTop() {
  const t = timer(), order = ranked().map(f => f.k);
  const opts = order.map(k => `<option value="${esc(k)}">${esc(course(k).name)}</option>`).join('');
  const C = 2 * Math.PI * 54;
  const timerCard = t ? `
    <div class="tm-run c-${esc(ck(t.course))}">
      <svg viewBox="0 0 128 128" width="150" height="150" aria-hidden="true"><circle cx="64" cy="64" r="54" class="tm-bg"/><circle id="tm-ring" cx="64" cy="64" r="54" class="tm-fg" stroke-dasharray="0 ${C.toFixed(1)}" transform="rotate(-90 64 64)"/></svg>
      <div class="tm-center"><b id="tm-time">${mmss(timerLeft(t))}</b><span>${t.kind === 'break' ? 'Διάλειμμα' : esc(course(t.course).short)}</span></div>
    </div>
    <div class="stack" style="gap:6px;text-align:center"><b>${esc(course(t.course).name)}</b>${t.task ? `<span class="small muted">${safe(t.task)}</span>` : ''}</div>
    <div class="row" style="justify-content:center"><button class="btn" data-tm="pause">${t.paused != null ? 'Συνέχεια' : 'Παύση'}</button><button class="btn" data-tm="plus">+5′</button><button class="btn danger" data-tm="stop">Τέλος</button></div>`
    : `<form id="tm-form" class="add">
        <label class="wide">Μάθημα<select name="course" id="tm-course">${opts}</select></label>
        <label class="wide">Εργασία (προαιρετικά)<select name="task" id="tm-task"></select></label>
        <div class="seg-mini wide" role="group" aria-label="Διάρκεια">${[25, 50, 90].map((m, i) => `<label><input type="radio" name="dur" value="${m}" ${i === 0 ? 'checked' : ''}><span>${m}′</span></label>`).join('')}</div>
        <button class="btn primary wide">Έναρξη</button></form>`;

  // heatmap: Monday of semester start .. this week
  const start = monday(parseD(S.d.semester.start || '2026-10-01')), end = sod(new Date());
  const byDay = {}; for (const e of log()) byDay[e.d] = (byDay[e.d] || 0) + e.m;
  let cells = '', d = new Date(start), weeks = 0;
  while (d <= addDays(monday(end), 6)) {
    if ((d.getDay() || 7) === 1) weeks++;
    const k = iso(d), m = byDay[k] || 0, fut = d > end;
    const lv = fut ? 'f' : m === 0 ? 0 : m < 30 ? 1 : m < 60 ? 2 : m < 120 ? 3 : 4;
    cells += `<i class="l${lv}" title="${esc(cap(fD.format(d)))}: ${m ? Math.round(m) + '′' : 'καθόλου'}"></i>`;
    d = addDays(d, 1);
  }
  const total = minutesBy(() => true), week = minutesBy(e => e.d >= iso(monday(new Date())));
  const streak = (() => { let n = 0, x = sod(new Date()); if (!byDay[iso(x)]) x = addDays(x, -1); while (byDay[iso(x)]) { n++; x = addDays(x, -1); } return n; })();

  // hours per course vs exam proximity
  const perCourse = order.map(k => ({ k, m: minutesBy(e => e.c === k), ex: nextExam(k) }));
  const maxM = Math.max(60, ...perCourse.map(x => x.m));
  const hoursRows = perCourse.map(x => {
    const days = x.ex ? dayDiff(new Date(), x.ex.when) : null;
    const warn = days != null && days <= 21 && x.m < 180;
    return `<div class="b c-${esc(x.k)}"><span>${esc(course(x.k).short)}</span><span class="tr"><i style="width:${Math.round(100 * x.m / maxM)}%"></i></span><span class="v">${(x.m / 60).toFixed(1).replace('.', ',')} ώ</span><span class="ex ${warn ? 'warn' : ''}">${days != null ? (warn ? '⚠ ' : '') + 'εξέταση σε ' + days + ' ημ.' : ''}</span></div>`;
  }).join('');

  // readiness
  const ready = order.map(k => {
    const pp = planProgress(k), ex = nextExam(k), days = ex ? dayDiff(new Date(), ex.when) : null;
    const pct = pp ? Math.round(pp.pct * 100) : null, C2 = 2 * Math.PI * 20;
    return `<div class="rd c-${esc(k)}">
      <svg viewBox="0 0 48 48" width="48" height="48" aria-hidden="true"><circle cx="24" cy="24" r="20" class="rd-bg"/><circle cx="24" cy="24" r="20" class="rd-fg" data-dash="${pct != null ? (C2 * pct / 100).toFixed(1) : 0} ${C2.toFixed(1)}" stroke-dasharray="0 ${C2.toFixed(1)}" transform="rotate(-90 24 24)"/></svg>
      <div class="rd-t"><b>${esc(course(k).name)}</b>
        <span>${pct != null ? `${pp.done}/${pp.total} βήματα πλάνου · ` : ''}${(minutesBy(e => e.c === k) / 60).toFixed(1).replace('.', ',')} ώρες</span>
        <span>${ex ? `<span class="${days <= 7 ? 'hot' : ''}">${esc(ex.title)} · ${esc(cap(fD.format(ex.when)))} · σε ${days} ημ.</span>` : `Η εξέταση δεν έχει ανακοινωθεί <label class="setdate">· ορισμός <input type="date" data-exam-date="${esc(k)}"></label>`}</span></div>
      <span class="rd-p">${pct != null ? pct + '%' : '—'}</span></div>`;
  }).join('');

  return `<div class="grid study-top">
    <div class="s4 card widget"><div class="w-h"><h3>Χρονόμετρο μελέτης</h3>${t ? `<span class="tag ${t.kind === 'break' ? 'good' : ''}">${t.kind === 'break' ? 'Διάλειμμα' : 'Συγκέντρωση'}</span>` : ''}</div>${timerCard}</div>
    <div class="s8 card widget"><div class="w-h"><h3>Διάβασμα</h3><div class="kpis small-kpis"><div class="kpi"><span>Εβδομάδα</span><b data-count="${(week / 60).toFixed(1)}">${(week / 60).toFixed(1).replace('.', ',')}</b></div><div class="kpi"><span>Σύνολο</span><b data-count="${(total / 60).toFixed(1)}">${(total / 60).toFixed(1).replace('.', ',')}</b></div><div class="kpi"><span>Σερί</span><b data-count="${streak}">${streak}</b></div></div></div>
      <div class="heat" style="grid-template-columns:repeat(${weeks},15px)">${cells}</div>
      <div class="heat-legend"><span>λιγότερο</span><i class="l0"></i><i class="l1"></i><i class="l2"></i><i class="l3"></i><i class="l4"></i><span>περισσότερο</span></div>
      <div class="bars hours">${hoursRows}</div>
    </div>
    <div class="s12 card widget"><div class="w-h"><h3>Ετοιμότητα για εξετάσεις</h3><span class="small muted">πόσο από το πλάνο του οδηγού έχεις τσεκάρει</span></div><div class="ready">${ready}</div></div>
  </div>`;
}
function fillTaskOptions() {
  const sel = $('#tm-task'), k = $('#tm-course')?.value; if (!sel || !k) return;
  const p = plan(k), open = p?.cur ? p.cur.tasks.filter(t => !isDone(t.id)) : [];
  sel.innerHTML = '<option value="">—</option>' + open.map(t => { const txt = t.t.replace(/<[^>]+>/g, ''); return `<option value="${esc(txt)}">${esc(txt.length > 70 ? txt.slice(0, 70) + '…' : txt)}</option>`; }).join('');
}

/* ================================================================ hook into app.js rendering */
const _renderStudy = renderStudy;
renderStudy = function () {
  _renderStudy();
  $('#tab-study').insertAdjacentHTML('afterbegin', studyTop());
  fillTaskOptions(); tickTimer();
};
const _render = render;
render = function () {
  _render();
  if (!S.d) return;
  ensureChip();
  // dashboard: start-timer buttons on the study suggestions
  document.querySelectorAll('#tab-dash .study-mini').forEach(el => {
    const k = [...el.classList].find(c => c.startsWith('c-'))?.slice(2);
    if (k && !el.querySelector('[data-timer-start]')) el.querySelector('.row')?.insertAdjacentHTML('beforeend', `<button class="btn tiny" data-timer-start="${esc(k)}" title="Ξεκίνα 25′ μελέτης">▶ 25′</button>`);
  });
  if (S.tab === 'dash') $('#tab-dash').insertAdjacentHTML('afterbegin', welcome());
  ambient();
  if (S.entering || !S._seen) { S.entering = false; S._seen = true; enterMotion(); }
  else settleRings();
};

/* ================================================================ welcome (Dashboard) */
function welcome() {
  const now = new Date(), h = now.getHours();
  const hello = h >= 5 && h < 12 ? 'Καλημέρα' : h >= 12 && h < 19 ? 'Καλησπέρα' : 'Καλό βράδυ';
  const name = S.u.name ? `, <em>${esc(S.u.name)}</em>` : '';
  const lines = [];
  const t = timer();
  if (t) lines.push(`${t.kind === 'break' ? 'Κάνεις διάλειμμα' : `Μελετάς <b>${esc(course(t.course).name)}</b>`}, μένουν <b>${mmss(timerLeft(t))}</b>.`);
  const today = dayEntries(sod(now)).filter(x => x.timed && x.kind !== 'deadline' && x.kind !== 'personal');
  const live = today.find(x => x.when <= now && now < (x.end ? at(x.date, x.end) : x.when));
  const next = today.find(x => x.when > now);
  const nm = x => esc(x.origin === 'gcal' || x.isSlot ? course(x.course).name : x.title);
  if (live) lines.push(`Τώρα έχεις <b>${nm(live)}</b> μέχρι τις ${esc(live.end || '')}${live.room ? ', ' + esc(live.room) : ''}.`);
  if (next) lines.push(`${live ? 'Μετά' : 'Επόμενο'}: <b>${nm(next)}</b> στις ${esc(next.start)}${next.room ? ', ' + esc(next.room) : ''}.`);
  if (!live && !next) {
    let i = 1, e = [];
    for (; i <= 7; i++) { e = dayEntries(addDays(sod(now), i)).filter(x => x.timed && x.kind !== 'deadline' && x.kind !== 'personal'); if (e.length) break; }
    lines.push(today.length ? 'Τα μαθήματα της ημέρας τελείωσαν.' : 'Σήμερα δεν έχεις μαθήματα.');
    if (e.length) lines.push(`${i === 1 ? 'Αύριο' : cap(fLong.format(addDays(sod(now), i)))} ξεκινάς στις ${esc(e[0].start)} με <b>${nm(e[0])}</b>.`);
  }
  const dl = items().find(x => ['deadline', 'exam'].includes(x.kind) && !x.submitted && !x.optional && (x.timed ? x.when >= now : x.date >= iso(now)));
  if (dl) lines.push(`Πιο κοντινή προθεσμία: <b>${esc(dl.title)}</b>, ${esc(rel(dl.when, dl.timed).toLowerCase())}.`);
  const f = ranked()[0], task = f?.p?.cur?.tasks.find(x => !isDone(x.id));
  if (f && task && !t) lines.push(`Πρόταση: <b>${esc(course(f.k).name)}</b> · ${safe(task.t.replace(/<[^>]+>/g, '')).slice(0, 120)}`);
  return `<section class="hello"><h2 class="hello-t">${hello}${name}.</h2><p class="hello-s">${lines.join(' ')}</p></section>`;
}

/* ================================================================ motion */
function countUp(el) {
  const target = parseFloat(String(el.dataset.count ?? el.textContent).replace(',', '.'));
  if (!isFinite(target) || reduceMotion()) return;
  const dec = (String(el.dataset.count ?? el.textContent).split(/[.,]/)[1] || '').length, t0 = performance.now(), dur = 900;
  const step = now => {
    const p = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - p, 3);
    el.textContent = (target * e).toFixed(dec).replace('.', ',');
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
function settleRings() {
  document.querySelectorAll('.rd-fg[data-dash]').forEach(c => c.setAttribute('stroke-dasharray', c.dataset.dash));
}
function enterMotion() {
  const tab = $('#tab-' + S.tab); if (!tab) return;
  tab.querySelectorAll('.card').forEach((c, i) => { c.style.setProperty('--d', `${Math.min(i, 10) * 45}ms`); c.classList.add('rise'); setTimeout(() => c.classList.remove('rise'), 900 + i * 45); });
  tab.querySelectorAll('.prog-top .big, .tile b, .ring b, [data-count]').forEach(countUp);
  // rings: start empty, then fill (CSS transitions do the easing)
  tab.querySelectorAll('.ring-fg').forEach(c => { const v = c.getAttribute('stroke-dasharray'); c.setAttribute('stroke-dasharray', `0 ${v.split(' ')[1]}`); requestAnimationFrame(() => requestAnimationFrame(() => c.setAttribute('stroke-dasharray', v))); });
  requestAnimationFrame(() => requestAnimationFrame(settleRings));
  tab.querySelectorAll('.prog i, .bars .tr i').forEach(b => { const w = b.style.width; b.style.width = '0'; requestAnimationFrame(() => requestAnimationFrame(() => { b.style.width = w; })); });
}
document.addEventListener('change', e => {
  if (e.target.matches?.('input[data-task]') && e.target.checked) {
    const li = e.target.closest('li'); li?.classList.remove('pop'); void li?.offsetWidth; li?.classList.add('pop');
  }
});

/* ================================================================ 3D tilt + spotlight + ambient gradient */
let tiltEl = null;
document.addEventListener('pointermove', e => {
  if (reduceMotion()) return;
  const el = e.target.closest?.('.widget, .fc');
  if (tiltEl && tiltEl !== el) { tiltEl.style.transform = ''; tiltEl = null; }
  if (!el || e.target.closest('input, select, textarea, dialog')) return;
  tiltEl = el;
  const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
  const k = Math.min(1, 520 / r.width);                        // big cards tilt less
  el.style.transform = `perspective(1100px) rotateX(${((0.5 - y) * 3.2 * k).toFixed(2)}deg) rotateY(${((x - 0.5) * 3.2 * k).toFixed(2)}deg) translateZ(0)`;
}, { passive: true });
document.addEventListener('pointerleave', () => { if (tiltEl) { tiltEl.style.transform = ''; tiltEl = null; } });

function ambient() {
  const now = new Date();
  const next = dayEntries(sod(now)).find(x => x.timed && (x.end ? at(x.date, x.end) : x.when) > now) || upcomingHard(ranked()[0]?.k)[0];
  const dark = document.documentElement.dataset.theme === 'dark' || (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
  const c = next && S.d.courses[next.course] ? S.d.courses[next.course][dark ? 'dark' : 'light'] : null;
  const c2 = S.d.courses[ranked()[0]?.k]?.[dark ? 'dark' : 'light'];
  document.documentElement.style.setProperty('--amb1', c || '#007AFF');
  document.documentElement.style.setProperty('--amb2', c2 || '#AF52DE');
}

/* ================================================================ header chip for a running timer */
function ensureChip() {
  if ($('#timer-chip')) return;
  $('.status')?.insertAdjacentHTML('afterbegin', '<a id="timer-chip" class="timer-chip" href="#study" hidden></a>');
  tickTimer();
}

/* ================================================================ command palette */
function paletteItems() {
  const out = [], add = (type, title, sub, run, key) => out.push({ type, title, sub: sub || '', run, key: norm(title + ' ' + (sub || '') + ' ' + type), k: key });
  for (const [k, t] of Object.entries(TABS)) add('Σελίδα', t, '', () => { location.hash = '#' + k; });
  for (const c of Object.values(S.d.courses)) {
    add('Μάθημα', c.name, c.short, () => { location.hash = '#study'; setTimeout(() => [...document.querySelectorAll('#tab-study h2')].find(h => h.textContent === c.name)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 350); }, c.key);
    if (c.guide) add('Οδηγός', `Οδηγός μελέτης · ${c.name}`, c.short, () => post('/api/open', { path: c.guide }), c.key);
    if (c.exams_dir) add('Θέματα', `Παλιά θέματα · ${c.name}`, c.short, () => post('/api/open', { path: c.exams_dir }), c.key);
    for (const n of c.notes) add('Σημειώσεις', n.title, c.short, () => post('/api/open', { path: n.path }), c.key);
    add('Χρονόμετρο', `Ξεκίνα 25′ μελέτης · ${c.name}`, c.short, () => { startTimer(c.key, 25); location.hash = '#study'; }, c.key);
  }
  const today = iso(new Date());
  for (const x of items().filter(x => x.date >= today))
    add(KIND[x.kind] || 'Γεγονός', x.title, `${cap(fD.format(x.when))}${x.start ? ' ' + x.start : ''} · ${course(x.course).short}`, () => { const u = okUrl(x.url); if (u) window.open(u, '_blank', 'noopener'); else location.hash = '#calendar'; }, x.course);
  for (const a of S.d.announcements) add('Ανακοίνωση', a.title, `${course(a.course).short} · ${fDM.format(new Date(a.when))}`, () => { const u = okUrl(a.url); if (u) window.open(u, '_blank', 'noopener'); else location.hash = '#news'; }, a.course);
  add('Ενέργεια', 'Ανανέωση βαθμών και ημερολογίου', '', () => $('#sync').click());
  add('Ενέργεια', 'Φέρε βαθμούς από progress', 'CAPTCHA', () => progFlow('start'));
  add('Ενέργεια', 'Αλλαγή θέματος (φωτεινό / σκοτεινό)', '', () => $('#theme').click());
  for (const [cmd, t] of [['toggle', 'Widget: εμφάνιση / απόκρυψη'], ['reset', 'Widget: επαναφορά θέσης και μεγέθους'], ['always', 'Widget: πάντα ορατό'], ['empty', 'Widget: μόνο σε άδειο workspace']])
    add('Widget', t, 'επιφάνεια εργασίας', () => post('/api/widget/' + cmd, {}));
  if (timer()) add('Χρονόμετρο', 'Τέλος συνεδρίας μελέτης', course(timer().course).name, () => stopTimer(true));
  return out;
}
let palItems = [], palSel = 0;
function score(it, q) {
  if (!q) return 1;
  let s = 0;
  for (const w of q.split(/\s+/).filter(Boolean)) {
    const i = it.key.indexOf(w);
    if (i < 0) return 0;
    s += (i === 0 || it.key[i - 1] === ' ' ? 3 : 1) + (norm(it.title).startsWith(w) ? 4 : 0);
  }
  return s;
}
function drawPalette() {
  const q = norm($('#pal-in').value.trim());
  const res = palItems.map(it => ({ it, s: score(it, q) })).filter(r => r.s > 0).sort((a, b) => b.s - a.s).slice(0, 40);
  palSel = Math.min(palSel, Math.max(0, res.length - 1));
  $('#pal-list').innerHTML = res.map((r, i) => `<div class="pi ${i === palSel ? 'sel' : ''}" role="option" aria-selected="${i === palSel}" data-pi="${i}">
      <span class="pt c-${esc(ck(r.it.k))}"><i></i>${esc(r.it.type)}</span><span class="pn">${esc(r.it.title)}</span><span class="ps">${esc(r.it.sub)}</span></div>`).join('') || '<p class="empty" style="padding:14px 18px">Τίποτα.</p>';
  $('#pal-list').querySelector('.sel')?.scrollIntoView({ block: 'nearest' });
  drawPalette.res = res;
}
function openPalette() {
  if (!S.d) return;
  palItems = paletteItems(); palSel = 0;
  $('#pal-in').value = '';
  $('#palette').showModal(); drawPalette(); $('#pal-in').focus();
}
function runPalette(i) {
  const r = (drawPalette.res || [])[i]; if (!r) return;
  $('#palette').close(); r.it.run();
}
$('#pal-in').addEventListener('input', () => { palSel = 0; drawPalette(); });
$('#pal-in').addEventListener('keydown', e => {
  const n = (drawPalette.res || []).length;
  if (e.key === 'ArrowDown') { palSel = (palSel + 1) % Math.max(1, n); drawPalette(); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { palSel = (palSel - 1 + Math.max(1, n)) % Math.max(1, n); drawPalette(); e.preventDefault(); }
  else if (e.key === 'Enter') { runPalette(palSel); e.preventDefault(); }
});
$('#pal-list').addEventListener('click', e => { const el = e.target.closest('[data-pi]'); if (el) runPalette(+el.dataset.pi); });
$('#palette').addEventListener('click', e => { if (e.target.id === 'palette') $('#palette').close(); });
$('#cmdk').addEventListener('click', openPalette);
document.addEventListener('keydown', e => {   // e.code so Ctrl+K also works with the Greek layout (key = 'κ')
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === 'KeyK' || /^[kκ]$/i.test(e.key))) { e.preventDefault(); $('#palette').open ? $('#palette').close() : openPalette(); }
  else if (e.key === '/' && !e.target.closest('input, textarea, select') && !$('#palette').open) { e.preventDefault(); openPalette(); }
});

/* ================================================================ clicks / forms for the new parts */
document.addEventListener('click', e => {
  const t = e.target.closest('[data-tm], [data-timer-start]'); if (!t) return;
  if (t.dataset.timerStart) { startTimer(t.dataset.timerStart, 25); return; }
  const a = t.dataset.tm;
  if (a === 'pause') pauseTimer();
  else if (a === 'stop') stopTimer(true);
  else if (a === 'plus') { const x = timer(); if (x) { x.dur += 5; save(false); tickTimer(); } }
  if (a === 'pause') render();
});
document.addEventListener('change', e => {
  if (e.target.id === 'tm-course') fillTaskOptions();
  const k = e.target.dataset?.examDate;
  if (k && e.target.value) {
    (S.u.events ||= []).push({ id: 'u-ex-' + Date.now().toString(36), title: `Εξέταση: ${course(k).name}`, course: k, kind: 'exam', date: e.target.value, start: null, end: null, room: null, note: null });
    save();
  }
});
document.addEventListener('submit', e => {
  if (e.target.id !== 'tm-form') return;
  e.preventDefault(); e.stopImmediatePropagation();
  const f = new FormData(e.target);
  startTimer(f.get('course'), Number(f.get('dur')) || 25, f.get('task') || null);
}, true);
