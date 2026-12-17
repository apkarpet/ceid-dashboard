'use strict';
/* CEID dashboard. Third-party text (eclass, announcements, calendar) always goes through esc();
   study-guide snippets (with <b>/<code>) go through safe(), which keeps only formatting tags. */

const S = { d: null, u: null, tab: 'dash', wk: 0, ann: 'all', recent: 'grades' };
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const okUrl = u => /^https?:\/\//i.test(u || '') ? u : null;

function safe(html) {
  const t = document.createElement('template');
  t.innerHTML = String(html ?? '');
  const keep = ['b', 'i', 'em', 'strong', 'code', 'sub', 'sup', 'br', 'span'];
  const walk = n => {
    for (const c of [...n.childNodes]) {
      if (c.nodeType === 1) {
        const tag = c.tagName.toLowerCase();
        if (!keep.includes(tag)) { c.replaceWith(document.createTextNode(c.textContent)); continue; }
        for (const a of [...c.attributes]) c.removeAttribute(a.name);
        walk(c);
      } else if (c.nodeType !== 3) c.remove();
    }
  };
  walk(t.content);
  const d = document.createElement('div'); d.appendChild(t.content); return d.innerHTML;
}

/* ---------------------------------------------------------------- dates */
const DAY = 864e5;
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseD = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const at = (date, hm) => { const d = parseD(date); if (hm) { const [h, mi] = hm.split(':').map(Number); d.setHours(h, mi); } return d; };
const sod = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const dayDiff = (a, b) => Math.round((sod(b) - sod(a)) / DAY);
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const monday = d => addDays(sod(d), -((d.getDay() || 7) - 1));
const F = o => new Intl.DateTimeFormat('el-GR', o);
const fD = F({ weekday: 'short', day: 'numeric', month: 'short' }), fDM = F({ day: 'numeric', month: 'short' });
const fWd = F({ weekday: 'short' }), fMon = F({ month: 'short' }), fLong = F({ weekday: 'long', day: 'numeric', month: 'long' });
const fMonth = F({ month: 'long', year: 'numeric' });
const DOW = ['', 'Δευτέρα', 'Τρίτη', 'Τετάρτη', 'Πέμπτη', 'Παρασκευή', 'Σάββατο', 'Κυριακή'];
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const strip = s => s.replace(/\.$/, '');

function rel(d, timed) {
  const now = new Date(), n = dayDiff(now, d);
  if (timed && d < now) return n === 0 ? 'Πέρασε' : `Πριν ${-n} ημ.`;
  if (n === 0) {
    if (!timed) return 'Σήμερα';
    const h = Math.round((d - now) / 36e5);
    return h <= 0 ? 'Σε λίγο' : `Σε ${h} ώρ${h === 1 ? 'α' : 'ες'}`;
  }
  if (n === 1) return 'Αύριο';
  return n > 1 ? `Σε ${n} ημέρες` : `Πριν ${-n} ημ.`;
}
function ago(isoStr) {
  if (!isoStr) return 'ποτέ';
  const m = Math.round((Date.now() - new Date(isoStr)) / 6e4);
  if (m < 1) return 'μόλις τώρα';
  if (m < 60) return `πριν ${m}′`;
  const h = Math.round(m / 60);
  if (h < 36) return `πριν ${h} ώρ${h === 1 ? 'α' : 'ες'}`;
  return `πριν ${Math.round(h / 24)} ημέρες`;
}

/* ---------------------------------------------------------------- data */
const KIND = { deadline: 'Προθεσμία', exam: 'Εξέταση', lab: 'Εργαστήριο', lecture: 'Διάλεξη', tutorial: 'Φροντιστήριο',
  info: 'Ενημέρωση', other: 'Εκδήλωση', event: 'Γεγονός', study: 'Διάβασμα', personal: 'Προσωπικό' };
const HARD = new Set(['deadline', 'exam', 'lab']);
const TABS = { dash: 'Dashboard', today: 'Σήμερα', study: 'Μελέτη', calendar: 'Ημερολόγιο', grades: 'Βαθμοί', news: 'Ανακοινώσεις' };
const ck = k => S.d.courses[k] ? k : 'none';
const course = k => (S.d.courses[k] || { key: 'none', short: 'Γενικό', name: 'Γενικό' });
const chip = (k, label) => `<span class="chip c-${esc(ck(k))}" title="${esc(course(k).name)}"><i></i>${esc(label || course(k).short)}</span>`;
const hid = () => (S.u.hidden ||= {});
const gcalOn = () => !!(S.d.gcal && S.d.gcal.source && S.d.gcal.events.length);

function items() {
  const d = S.d, h = hid();
  return [
    ...d.eclass_items.map(x => ({ ...x, origin: 'eclass' })),
    ...d.curated.events.map(x => ({ ...x, origin: 'curated' })),
    ...(S.u.events || []).map(x => ({ ...x, origin: 'user' })),
  ].filter(x => !h[x.id] && x.date).map(x => ({ ...x, when: at(x.date, x.start), timed: !!x.start }))
   .sort((a, b) => a.when - b.when);
}
function slots() {
  const h = hid(), cur = gcalOn() ? [] : S.d.curated.weekly.map(s => ({ ...s, origin: 'curated' }));
  return [...cur, ...(S.u.weekly || []).map(s => ({ ...s, origin: 'user' }))].filter(s => !h[s.id]);
}
const inBreak = ds => (S.d.semester.breaks || []).find(b => b[0] <= ds && ds <= b[1]);
function slotOn(s, date) {
  const ds = iso(date), sem = S.d.semester;
  return (date.getDay() || 7) === Number(s.day) && ds >= (s.from || sem.start) && ds <= (s.until || sem.end) && !inBreak(ds);
}
const overlaps = (a, b) => a.timed && b.timed && a.start < (b.end || b.start) && b.start < (a.end || a.start);
function dayEntries(date) {
  const ds = iso(date), its = items().filter(x => x.date === ds);
  const sl = slots().filter(s => slotOn(s, date)).map(s => ({ ...s, isSlot: true, date: ds,
    title: course(s.course).name, when: at(ds, s.start), timed: !!s.start }));
  const gc = gcalOn() ? S.d.gcal.events.filter(e => e.date === ds && !hid()[e.id])
    .map(e => ({ ...e, origin: 'gcal', when: at(ds, e.start), timed: !e.all_day }))
    .filter(e => !(e.course && its.some(x => x.course === e.course && x.kind !== 'deadline' && overlaps(x, e)))) : [];
  return [...sl, ...gc, ...its.filter(x => !(x.kind === 'deadline' && x.submitted))].sort((a, b) => (a.timed ? a.when : 0) - (b.timed ? b.when : 0));
}
const entryTitle = x => ((x.origin === 'gcal' && x.course) || x.isSlot) ? course(x.course).name : x.title;
const upcomingHard = k => {
  const now = new Date(), today = iso(now);
  return items().filter(x => x.course === k && HARD.has(x.kind) && !x.submitted && !x.optional && (x.timed ? x.when >= now : x.date >= today));
};
const srcLabel = x => x.origin === 'eclass' ? 'eclass' : x.origin === 'user' ? 'Δική σου καταχώριση' : x.origin === 'gcal' ? 'Google Calendar' : (x.source || '');

/* ---------------------------------------------------------------- study plan + ranking */
function tid(k, text) { let h = 5381; for (const c of k + '|' + text) h = ((h << 5) + h + c.charCodeAt(0)) | 0; return k + ':' + (h >>> 0).toString(36); }
const isDone = id => !!(S.u.done || {})[id];
const blockTitle = t => t.replace(/^Πέρασμα \d · /, '');
function plan(k) {
  const g = S.d.guides[k];
  if (!g || !(g.weeks || []).length) return null;
  const today = iso(new Date());
  const weeks = g.weeks.map((w, i) => ({ ...w, i, tasks: (w.tasks || []).map(t => ({ t, id: tid(k, t) })) })).filter(w => w.range);
  const cur = weeks.find(w => w.range[0] <= today && today <= w.range[1]) || weeks.find(w => w.range[0] > today) || weeks[weeks.length - 1];
  return { g, weeks, cur, past: weeks.filter(w => w.range[1] < today), next: weeks.find(w => cur && w.range[0] > cur.range[1]) };
}
function focus(k) {
  const p = plan(k), nx = upcomingHard(k)[0], now = new Date();
  const days = nx ? Math.max(0, dayDiff(now, nx.when)) : null;
  let open = 0, total = 0, back = 0;
  if (p?.cur) { total = p.cur.tasks.length; open = p.cur.tasks.filter(t => !isDone(t.id)).length; }
  if (p) back = p.past.reduce((n, w) => n + w.tasks.filter(t => !isDone(t.id)).length, 0);
  const score = 55 * (nx ? Math.max(0, 21 - days) / 21 : 0) + 30 * (total ? open / total : 0) + 1.5 * Math.min(back, 10);
  const reasons = [];
  if (nx) reasons.push({ t: `${KIND[nx.kind]} · ${rel(nx.when, nx.timed).toLowerCase()}`, c: days <= 2 ? 'bad' : days <= 7 ? 'warn' : '' });
  if (total) reasons.push({ t: open ? `${open} από ${total} αυτή την εβδομάδα` : 'Εβδομάδα ✓', c: open ? '' : 'good' });
  if (back) reasons.push({ t: `${back} πίσω`, c: '' });
  return { k, p, nx, score, reasons };
}
const ranked = () => Object.keys(S.d.courses).map(focus).sort((a, b) => b.score - a.score);

/* ---------------------------------------------------------------- shared pieces */
const openBtn = (path, label) => `<button class="btn tiny" data-open="${esc(path)}">${esc(label)}</button>`;
const card = (title, right, body, cls = '') => `<div class="card ${cls}"><div class="card-h"><h2>${title}</h2>${right || ''}</div><div class="card-b">${body}</div></div>`;
function dlRow(x, opts = {}) {
  const n = dayDiff(new Date(), x.when);
  const cls = ['dl', x.submitted ? 'done' : '', !x.submitted && n <= 2 ? 'urgent' : !x.submitted && n <= 7 ? 'soon' : ''].join(' ');
  const u = okUrl(x.url);
  const sub = [chip(x.course), esc(KIND[x.kind] || x.kind), x.timed ? esc(x.start) + (x.end ? '–' + esc(x.end) : '') : '', esc(x.room || ''),
    x.optional ? 'προαιρετικό' : ''].filter(Boolean);
  const ctl = opts.controls ? (x.origin === 'user'
    ? `<button class="linkbtn" data-del-event="${esc(x.id)}">Διαγραφή</button>`
    : `<button class="linkbtn" data-hide="${esc(x.id)}">Απόκρυψη</button>`) : '';
  const extra = [
    x.note ? `<details class="note"><summary>Λεπτομέρειες</summary><p>${esc(x.note)}</p></details>` : '',
    ...(x.files || []).map(f => openBtn(f, f.split('/').pop())),
    u ? `<a href="${esc(u)}" target="_blank" rel="noopener">eclass ↗</a>` : '', ctl].filter(Boolean);
  return `<div class="${cls}">
    <div class="dt"><span>${esc(cap(strip(fWd.format(x.when))))}</span><b>${x.when.getDate()}</b><small>${esc(strip(fMon.format(x.when)))}</small></div>
    <div class="what">
      <span class="title">${esc(x.title)}</span>
      <span class="sub">${sub.map((s, i) => i ? `<span class="sepdot"></span>${s}` : s).join('')}</span>
      ${extra.length ? `<div class="extra">${extra.join('')}</div>` : ''}
    </div>
    <div class="cd">${x.submitted ? '<span class="check">✓ Υποβλήθηκε</span>' : esc(rel(x.when, x.timed))}</div>
  </div>`;
}
function agRow(x) {
  const now = new Date(), end = x.end ? at(x.date, x.end) : x.when;
  const past = x.timed && end < now, live = x.timed && x.when <= now && now < end;
  const sub = [x.kind !== 'personal' ? KIND[x.kind] || x.kind : '', x.room, x.isSlot && !x.timed ? 'ώρα άγνωστη' : ''].filter(Boolean);
  return `<div class="ag c-${esc(ck(x.course))} ${past ? 'past' : ''} ${live ? 'now' : ''}">
    <div class="t">${x.timed ? esc(x.start) + (x.end ? `<small>${esc(x.end)}</small>` : '') : '<small>όλη μέρα</small>'}</div><div class="bar"></div>
    <div class="x"><span>${esc(entryTitle(x))}</span>${sub.length ? `<small>${sub.map(esc).join(' · ')}</small>` : ''}</div>
  </div>`;
}
function taskList(tasks, k) {
  return `<ul class="tasks c-${esc(k)}">${tasks.map(t => `<li class="${isDone(t.id) ? 'done' : ''}"><label>
    <input type="checkbox" data-task="${esc(t.id)}" ${isDone(t.id) ? 'checked' : ''}><span>${safe(t.t)}</span></label></li>`).join('')}</ul>`;
}

/* ---------------------------------------------------------------- Dashboard */
const normName = s => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/\s+/g, ' ').trim();
function studies() {
  const best = new Map();
  for (const p of [...(S.d.transcript?.courses || []), ...(S.u.prev_grades || [])]) {
    if (p.in_progress || p.grade == null || p.grade === '') continue;          // this semester: no grade yet
    const k = normName(p.name), g = Number(p.grade), e = Number(p.ects) || 0;
    const ok = p.passed ?? g >= 5, cur = best.get(k);
    if (!cur || (ok && !cur.ok) || (ok === cur.ok && g > cur.grade)) best.set(k, { name: p.name, grade: g, ects: e, sem: p.sem, ok });
  }
  const all = [...best.values()], passed = all.filter(c => c.ok), failed = all.filter(c => !c.ok);
  const ects = passed.reduce((n, c) => n + c.ects, 0);
  const avg = ects ? passed.reduce((n, c) => n + c.ects * c.grade, 0) / ects : null;
  const gs = passed.map(c => c.grade).sort((a, b) => a - b), m = gs.length;   // median over passed courses only
  const median = m ? (m % 2 ? gs[(m - 1) / 2] : (gs[m / 2 - 1] + gs[m / 2]) / 2) : null;
  return { passed, failed, ects, avg, median, total: 300 };
}
const parseShortDate = s => { const m = /^(\d{1,2})\/(\d{1,2})\/(\d{2,4})$/.exec(String(s || '').trim()); if (!m) return null; const y = +m[3] < 100 ? 2000 + +m[3] : +m[3]; return new Date(y, m[2] - 1, m[1]); };
function gradeFeed() {
  const g = S.d.grades || {}, out = [];
  for (const gb of g.gradebooks || []) for (const p of gb.parts || []) if (p.grade != null)
    out.push({ course: gb.course, title: `${shortGb(gb.title)} · ${partName(p.title).toLowerCase()}`, v: `${fmtN(p.grade)}/${fmtN(p.max)}`, date: parseShortDate(p.date), good: p.grade / (p.max || 10) >= .5 });
  for (const s of g.sheets || []) s.sessions.forEach((x, i) => { if (x.grade != null) out.push({ course: s.course, title: `Εργαστήριο · άσκηση Α${i + 1}`, v: fmtN(x.grade), date: parseShortDate(x.date), good: x.grade >= 5 }); });
  for (const a of g.assignments || []) if (a.grade) out.push({ course: a.course, title: a.title, v: a.grade, date: a.deadline ? new Date(a.deadline) : null, good: true });
  for (const m of S.u.grades || []) out.push({ course: m.course, title: m.title, v: fmtN(m.grade) + (m.max ? '/' + fmtN(m.max) : ''), date: m.added ? parseD(m.added) : null, good: m.grade / (m.max || 10) >= .5 });
  return out.sort((a, b) => (b.date || 0) - (a.date || 0));
}
function ring(frac, label, sub) {
  const r = 34, c = 2 * Math.PI * r, f = Math.max(0, Math.min(1, frac || 0));
  return `<div class="ring"><svg viewBox="0 0 84 84" width="84" height="84" aria-hidden="true"><circle cx="42" cy="42" r="${r}" class="ring-bg"/><circle cx="42" cy="42" r="${r}" class="ring-fg" stroke-dasharray="${(c * f).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 42 42)"/></svg><div><b>${label}</b><span>${sub}</span></div></div>`;
}
function renderDash() {
  const now = new Date(), today = iso(now);
  let day = sod(now), ent = dayEntries(day);
  const over = ent.length && ent.every(x => x.timed && (x.end ? at(x.date, x.end) : x.when) < now);
  let dayLbl = 'Σήμερα';
  if (!ent.length || over) { for (let i = 1; i <= 7; i++) { const d = addDays(sod(now), i), e = dayEntries(d); if (e.length) { day = d; ent = e; dayLbl = i === 1 ? 'Αύριο' : cap(fLong.format(d)); break; } } }
  const nextUp = ent.find(x => x.timed && x.when > now);
  const st = studies(), tr = S.d.transcript?.courses || [], cur = tr.length ? tr.filter(c => c.in_progress).length : Object.keys(S.d.courses).length;
  const dls = items().filter(x => ['deadline', 'exam', 'lab', 'info'].includes(x.kind) && !x.submitted && !x.optional && (x.timed ? x.when >= now : x.date >= today)).slice(0, 5);
  const feed = gradeFeed().slice(0, 7);
  const anns = S.d.announcements.slice(0, 6), mails = (S.d.emails || []).filter(m => !m.eclass_copy).slice(0, 7);
  const tabsHtml = [['grades', 'Βαθμοί'], ['ann', 'Ανακοινώσεις'], ['mail', 'Email']].map(([k, l]) => `<button data-recent="${k}" aria-pressed="${S.recent === k}">${l}</button>`).join('');
  const recentBody = S.recent === 'grades'
    ? (feed.length ? `<div class="feed">${feed.map(x => `<div>${chip(x.course)}<span class="ft">${esc(x.title)}</span><span class="fd">${x.date ? esc(fDM.format(x.date)) : ''}</span><span class="fv ${x.good ? '' : 'low'}">${esc(x.v)}</span></div>`).join('')}</div>` : '<p class="empty">Δεν υπάρχουν βαθμοί ακόμα.</p>')
    : S.recent === 'ann'
      ? `<div class="feed">${anns.map(a => `<div class="two">${chip(a.course)}<span class="ft"><b>${esc(a.title)}</b><small>${esc(a.body.replace(/\s+/g, ' ').slice(0, 140))}</small></span><span class="fd">${esc(fDM.format(new Date(a.when)))}</span>${okUrl(a.url) ? `<a class="fv" href="${esc(a.url)}" target="_blank" rel="noopener">↗</a>` : '<span></span>'}</div>`).join('') || '<p class="empty">Καμία.</p>'}</div>`
      : `<div class="feed">${mails.map(m => `<div class="two">${chip(m.course)}<span class="ft"><b>${esc(m.subject)}</b><small>${esc(m.from)}${m.body ? ' · ' + esc(m.body.replace(/\s+/g, ' ').slice(0, 110)) : ''}${m.attachments.length ? ' · 📎 ' + m.attachments.length : ''}</small></span><span class="fd">${esc(fDM.format(new Date(m.when)))}</span><span></span></div>`).join('') || '<p class="empty">Κανένα.</p>'}</div>`;
  const top = ranked().slice(0, 2);

  $('#tab-dash').innerHTML = `<div class="grid dash">
    <div class="s4 card widget">
      <div class="w-h"><h3>${esc(dayLbl)}</h3><span class="muted small">${esc(cap(fD.format(day)))}</span></div>
      ${nextUp ? `<div class="next-up c-${esc(ck(nextUp.course))}"><span>Επόμενο · ${esc(rel(nextUp.when, true).toLowerCase())}</span><b>${esc(entryTitle(nextUp))}</b><small>${esc(nextUp.start)}${nextUp.end ? '–' + esc(nextUp.end) : ''}${nextUp.room ? ' · ' + esc(nextUp.room) : ''}</small></div>` : ''}
      <div>${ent.map(agRow).join('') || '<p class="empty">Ελεύθερη μέρα.</p>'}</div>
      <a class="small w-more" href="#calendar">Όλη η εβδομάδα</a>
    </div>

    <div class="s5 card widget">
      <div class="w-h"><h3>Πρόοδος σπουδών</h3>${S.d.transcript?.courses?.length ? `<button class="linkbtn small" data-progress title="Ενημερώθηκε ${esc(ago(S.d.transcript.fetched))}">Ανανέωση</button>` : '<a class="small" href="#grades">Βαθμοί</a>'}</div>
      ${st.passed.length || st.failed.length ? `<div class="prog-top">
          <div class="kpi"><span>Μέσος όρος</span><b class="big">${fmtN(st.avg)}</b><small class="muted" title="Από τα περασμένα μαθήματα">διάμεσος ${fmtN(st.median)}</small></div>
          ${ring(st.ects / st.total, `${st.ects}`, `από ${st.total} ECTS`)}
        </div>
        <div class="tiles">
          <div class="tile ok"><b>${st.passed.length}</b><span>Περασμένα</span></div>
          <div class="tile bad"><b>${st.failed.length}</b><span>Χρωστούμενα</span></div>
          <div class="tile"><b>${cur}</b><span>Σε εξέλιξη</span></div>
        </div>
        ${st.failed.length ? `<p class="small muted">Χρωστάς: ${st.failed.map(c => esc(c.name)).join(', ')}</p>` : ''}`
      : `<div class="tiles"><div class="tile"><b>—</b><span>Μέσος όρος</span></div><div class="tile ok"><b>—</b><span>Περασμένα</span></div><div class="tile bad"><b>—</b><span>Χρωστούμενα</span></div></div>
         <p class="small muted">Φέρε τη βαθμολογία σου από το progress. Θα σου ζητηθεί μόνο να λύσεις το CAPTCHA.</p>
         <div><button class="btn primary" data-progress>Φέρε από progress</button></div>`}
    </div>

    <div class="s3 card widget">
      <div class="w-h"><h3>Προθεσμίες</h3><a class="small" href="#today">Όλες</a></div>
      <div class="mini-dl">${dls.map(x => { const n = dayDiff(now, x.when); return `<div class="${n <= 2 ? 'urgent' : n <= 7 ? 'soon' : ''}"><span class="md"><b>${x.when.getDate()}</b>${esc(strip(fMon.format(x.when)))}</span><span class="mt">${esc(x.title)}<small>${chip(x.course)} · ${esc(KIND[x.kind])}</small></span><span class="mc">${esc(rel(x.when, x.timed))}</span></div>`; }).join('') || '<p class="empty">Τίποτα ανοιχτό.</p>'}</div>
    </div>

    <div class="s8 card widget">
      <div class="w-h"><h3>Πρόσφατα</h3><div class="filters">${tabsHtml}</div></div>
      ${recentBody}
    </div>

    <div class="s4 card widget">
      <div class="w-h"><h3>Διάβασε τώρα</h3><a class="small" href="#study">Μελέτη</a></div>
      ${top.map(f => { const open = f.p?.cur ? f.p.cur.tasks.filter(t => !isDone(t.id)) : []; return `<div class="study-mini c-${esc(f.k)}"><div class="row"><span class="dot"></span><b class="sp">${esc(course(f.k).name)}</b>${f.reasons[0] ? `<span class="tag ${f.reasons[0].c}">${esc(f.reasons[0].t)}</span>` : ''}</div>${open.length ? taskList(open.slice(0, 2), f.k) : '<p class="small muted">Η εβδομάδα έκλεισε ✓</p>'}</div>`; }).join('')}
    </div>
  </div>`;
}

/* ---------------------------------------------------------------- Σήμερα */
function renderToday() {
  const now = new Date(), today = iso(now);
  const up = items().filter(x => !['lecture', 'tutorial'].includes(x.kind) && (x.timed ? x.when >= now : x.date >= today) && dayDiff(now, x.when) <= 45);
  const recent = items().filter(x => HARD.has(x.kind) && x.when < now && dayDiff(x.when, now) <= 7 && x.date < today);
  const days = [sod(now)];
  for (let i = 1; i <= 7 && days.length < 2; i++) if (dayEntries(addDays(now, i)).length) days.push(addDays(sod(now), i));
  const sched = days.map(d => {
    const e = dayEntries(d), n = dayDiff(now, d), br = inBreak(iso(d));
    const lbl = n === 0 ? 'Σήμερα' : n === 1 ? 'Αύριο' : cap(fLong.format(d));
    return `<div class="dayhead ${n === 0 ? 'is-today' : ''}">${esc(lbl)}${n <= 1 ? ' · ' + esc(fDM.format(d)) : ''}</div>${br ? `<p class="small muted">${esc(br[2] || 'Διακοπές')}</p>` : ''}${e.map(agRow).join('') || '<p class="empty">Ελεύθερη μέρα.</p>'}`;
  }).join('');

  $('#tab-today').innerHTML = `<div class="grid">
    <div class="s7">${card('Προθεσμίες', '<span class="small muted">Επόμενες 45 ημέρες</span>',
      `<div class="list">${up.map(x => dlRow(x)).join('') || '<p class="empty">Τίποτα ανοιχτό.</p>'}</div>
       ${recent.length ? `<details class="fold"><summary>Πέρασαν αυτή την εβδομάδα (${recent.length})</summary><div class="list">${recent.map(x => dlRow(x)).join('')}</div></details>` : ''}`)}</div>
    <div class="s5 stack" style="gap:20px">
      ${card('Πρόγραμμα', '<a class="small" href="#calendar">Εβδομάδα</a>', sched)}
      ${card('Βαθμοί', '<a class="small" href="#grades">Όλοι</a>', gradeSnapshot(S.d.grades || {}))}
    </div>
    <div class="s12"><div class="sec-h"><h2>Τι να διαβάσεις</h2><p>Πρώτα ό,τι έχει την πιο κοντινή προθεσμία, μετά ό,τι μένει από το πλάνο.</p></div>
      <div class="focus">${ranked().slice(0, 3).map((f, i) => focusCard(f, i + 1)).join('')}</div></div>
    <div class="s12">${card('Ανακοινώσεις', '<a class="small" href="#news">Όλες</a>', `<div class="list">${S.d.announcements.slice(0, 3).map(annRow).join('') || '<p class="empty">Καμία.</p>'}</div>`)}</div>
  </div>`;
}
function focusCard(f, rank) {
  const c = course(f.k), p = f.p;
  const open = p?.cur ? p.cur.tasks.filter(t => !isDone(t.id)) : [];
  const done = p?.cur ? p.cur.tasks.length - open.length : 0;
  return `<div class="card fc c-${esc(f.k)}">
    <div class="fc-head"><span class="rank">${rank}</span><h3 class="sp">${esc(c.name)}</h3></div>
    <div class="reasons">${f.reasons.map(r => `<span class="tag ${r.c}">${esc(r.t)}</span>`).join('') || '<span class="tag">Χωρίς επείγον</span>'}</div>
    ${p?.cur ? `<div class="stack" style="gap:6px"><span class="wk-label">${esc(p.cur.when)}</span><span class="block-t">${safe(blockTitle(p.cur.title))}</span>
        <div class="prog"><i style="width:${p.cur.tasks.length ? Math.round(100 * done / p.cur.tasks.length) : 0}%"></i></div></div>
      ${open.length ? taskList(open.slice(0, 4), f.k) : '<p class="small muted">Τα έκανες όλα αυτή την εβδομάδα.</p>'}
      ${open.length > 4 ? `<a class="small" href="#study">${open.length - 4} ακόμα</a>` : ''}`
    : `<p class="small muted">Χωρίς εβδομαδιαίο πλάνο.${f.nx ? ' Επόμενο: ' + esc(f.nx.title) + '.' : ''}</p>`}
    ${c.guide ? `<div>${openBtn(c.guide, 'Οδηγός μελέτης')}</div>` : ''}
  </div>`;
}

/* ---------------------------------------------------------------- Μελέτη */
function renderStudy() {
  $('#tab-study').innerHTML = `<div class="sec-h"><p>Τα πλάνα είναι από τους οδηγούς μελέτης. Τσέκαρε ό,τι κάνεις· η σειρά αλλάζει με τις προθεσμίες.</p></div>
    <div class="stack" style="gap:20px">${ranked().map((f, i) => studyCard(f, i + 1)).join('')}</div>`;
}
function studyCard(f, rank) {
  const c = course(f.k), p = f.p, g = p?.g;
  const back = p ? p.past.map(w => ({ w, open: w.tasks.filter(t => !isDone(t.id)) })).filter(x => x.open.length) : [];
  const maxT = g ? Math.max(1, ...g.topics.map(t => t[1])) : 1;
  const hard = upcomingHard(f.k).slice(0, 4);
  return `<div class="card c-${esc(f.k)}" style="padding:20px 22px">
    <div class="row" style="margin-bottom:16px;gap:10px"><span class="rank">${rank}</span><h2 class="sp">${esc(c.name)}</h2>
      <div class="reasons">${c.ects ? `<span class="tag">${esc(c.ects)} ECTS</span>` : ''}${f.reasons.map(r => `<span class="tag ${r.c}">${esc(r.t)}</span>`).join('')}</div></div>
    <div class="course-card">
      <div class="stack" style="gap:18px">
        ${p?.cur ? `<div><h4>Αυτή την εβδομάδα · ${esc(p.cur.when)}</h4><div class="block-t" style="margin:2px 0 6px">${safe(blockTitle(p.cur.title))}</div>${taskList(p.cur.tasks, f.k)}</div>` : '<p class="muted">Χωρίς εβδομαδιαίο πλάνο.</p>'}
        ${back.length ? `<details class="fold backlog"><summary>Από προηγούμενες εβδομάδες: ${back.reduce((n, x) => n + x.open.length, 0)} ανοιχτά</summary>
            ${back.map(x => `<div class="wk">${esc(x.w.when)} · ${safe(blockTitle(x.w.title))}</div>${taskList(x.open, f.k)}`).join('')}
            <p style="margin-top:10px"><button class="btn tiny" data-done-past="${esc(f.k)}">Τα έκανα όλα</button></p></details>` : ''}
        ${p?.next ? `<div><h4>Μετά · ${esc(p.next.when)}</h4><div class="small">${safe(blockTitle(p.next.title))}</div></div>` : ''}
        ${hard.length ? `<div class="upnext"><h4>Επόμενα</h4>${hard.map(x => `<div>${esc(cap(fD.format(x.when)))}<span class="sepdot"></span>${esc(x.title)} <span class="muted">· ${esc(rel(x.when, x.timed).toLowerCase())}</span></div>`).join('')}</div>` : ''}
      </div>
      <div class="side">
        ${g?.topics?.length ? `<div><h4>Τι πέφτει στις εξετάσεις</h4><div class="bars">${g.topics.map(t => `<div class="b" title="${esc(t[2])}"><span>${esc(t[0])}</span><span class="tr"><i style="width:${Math.round(100 * t[1] / maxT)}%"></i></span><span class="v">${esc(t[1])}</span></div>`).join('')}</div></div>` : ''}
        ${g?.next?.length ? `<div><h4>Τι έρχεται</h4><dl class="outlook">${g.next.map(n => `<dt>${esc(n[0])}</dt><dd>${safe(n[1])}</dd>`).join('')}</dl></div>` : ''}
        ${c.grading ? `<div><h4>Βαθμολόγηση</h4><p class="small">${esc(c.grading)}</p></div>` : ''}
        <div class="links">${c.guide ? openBtn(c.guide, 'Οδηγός μελέτης') : ''}${c.exams_dir ? openBtn(c.exams_dir, 'Παλιά θέματα') : ''}</div>
        ${c.notes.length ? `<div><h4>Σημειώσεις</h4><div class="links">${c.notes.map(n => openBtn(n.path, n.title)).join('')}</div></div>` : ''}
      </div>
    </div></div>`;
}

/* ---------------------------------------------------------------- Ημερολόγιο */
const H0D = 8, H1D = 21;   // default visible hours; the grid widens to fit earlier / later events
const endH = x => { const e = x.end ? at(x.date, x.end) : new Date(+x.when + 36e5); return sod(e) > sod(x.when) ? 24 : e.getHours() + e.getMinutes() / 60; };
function renderCal() {
  const now = new Date(), start = addDays(monday(now), S.wk * 7);
  const days = [...Array(7)].map((_, i) => addDays(start, i)), ent = days.map(dayEntries);
  let H0 = H0D, H1 = H1D;
  for (const x of ent.flat()) if (x.timed && x.kind !== 'deadline') { H0 = Math.min(H0, x.when.getHours()); H1 = Math.max(H1, Math.ceil(endH(x))); }
  H1 = Math.min(24, H1);
  const show = days.map((d, i) => i < 5 || ent[i].length), cols = show.filter(Boolean).length;
  const hourH = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hour')) || 48;
  let head = '<div></div>', allday = '<div class="gut ad">όλη μέρα</div>', body = `<div class="gut">${[...Array(H1 - H0)].map((_, i) => `<div>${pad(H0 + i)}:00</div>`).join('')}</div>`;
  days.forEach((d, i) => {
    if (!show[i]) return;
    const isT = dayDiff(now, d) === 0, br = inBreak(iso(d)), we = i >= 5;
    head += `<div class="hd ${isT ? 'today' : ''}"><b>${d.getDate()}</b><span>${esc(cap(strip(fWd.format(d))))}${br ? `<small> · ${esc(br[2] || 'διακοπές')}</small>` : ''}</span></div>`;
    const untimed = ent[i].filter(x => !x.timed || x.kind === 'deadline');
    allday += `<div class="allday">${untimed.map(x => `<div class="pill c-${esc(ck(x.course))} ${x.kind === 'deadline' ? 'dl' : ''} ${x.isSlot ? 'unk' : ''}" title="${esc([entryTitle(x), x.room, srcLabel(x)].filter(Boolean).join(' · '))}">${x.kind === 'deadline' ? (x.submitted ? '✓ ' : '⏰ ') : ''}${x.timed ? esc(x.start) + ' ' : ''}${esc(x.isSlot ? course(x.course).short + ' · ώρα;' : entryTitle(x))}</div>`).join('')}</div>`;
    const timed = ent[i].filter(x => !untimed.includes(x)).map(x => {
      return { x, s: x.when.getHours() + x.when.getMinutes() / 60, e: Math.min(H1, endH(x)) };
    }).sort((a, b) => a.s - b.s);
    const lanes = [];
    timed.forEach(t => { let l = lanes.findIndex(end => end <= t.s); if (l < 0) { l = lanes.length; lanes.push(0); } lanes[l] = t.e; t.l = l; });
    const w = 100 / Math.max(1, lanes.length);
    let col = `<div class="col ${we ? 'weekend' : ''}" style="height:${(H1 - H0) * hourH}px">`;
    for (const t of timed) {
      const x = t.x, pers = x.kind === 'personal';
      const head2 = x.course && (x.origin === 'gcal' || x.isSlot) ? `${course(x.course).short} · ${KIND[x.kind] || ''}` : entryTitle(x);
      col += `<div class="ev c-${esc(ck(x.course))} ${pers ? 'personal' : ''}" style="top:${(t.s - H0) * hourH + 1}px;height:${Math.max(22, (t.e - t.s) * hourH - 3)}px;left:calc(${t.l * w}% + 3px);width:calc(${w}% - 6px)" title="${esc([entryTitle(x), x.room, srcLabel(x)].filter(Boolean).join(' · '))}">
        <b>${esc(head2)}</b><small>${esc(x.start)}${x.end ? '–' + esc(x.end) : ''}${x.room ? ' · ' + esc(x.room) : ''}</small></div>`;
    }
    if (isT) { const h = now.getHours() + now.getMinutes() / 60; if (h >= H0 && h <= H1) col += `<div class="nowline" style="top:${(h - H0) * hourH}px"></div>`; }
    body += col + '</div>';
  });

  const today = iso(now), ag = items().filter(x => x.date >= today && x.date <= (S.d.semester.exams_until || '2027-02-28'));
  let lastM = '', agHtml = '';
  for (const x of ag) { const m = cap(fMonth.format(x.when)); if (m !== lastM) { agHtml += `<div class="month">${esc(m)}</div>`; lastM = m; } agHtml += dlRow(x, { controls: true }); }
  const courseOpts = '<option value="">Γενικό</option>' + Object.values(S.d.courses).map(c => `<option value="${esc(c.key)}">${esc(c.name)}</option>`).join('');
  const kindOpts = ks => ks.map(k => `<option value="${k}">${esc(KIND[k])}</option>`).join('');
  const nHidden = Object.keys(hid()).length, g = S.d.gcal || {};
  const gStatus = g.source === 'ical'
    ? `<div class="callout"><span class="dot" style="--cc:var(--green);margin-top:5px"></span><div><b>Συνδεδεμένο</b>Τα μαθήματα έρχονται ζωντανά από το Google Calendar σου (${esc(ago(g.fetched))}).</div></div>`
    : `<div class="callout"><span class="dot" style="--cc:var(--orange);margin-top:5px"></span><div><b>Στιγμιότυπο από το Google Calendar</b>Τα μαθήματα είναι αντίγραφο των επαναλαμβανόμενων γεγονότων σου (26/11). Για ζωντανό συγχρονισμό, βάλε τη «Μυστική διεύθυνση σε μορφή iCal» του ημερολογίου σου στο keyring.${g.error ? `<br><span style="color:var(--red)">${esc(g.error)}</span>` : ''}</div></div>`;

  $('#tab-calendar').innerHTML = `
    <div class="cal-bar"><h2>${esc(cap(fMonth.format(days[3])))}</h2><span class="small muted">${esc(fDM.format(days[0]))} – ${esc(fDM.format(days[6]))}</span>
      <div class="nav-group"><button class="btn" data-wk="-1" aria-label="Προηγούμενη εβδομάδα">‹</button><button class="btn" data-wk="0">Σήμερα</button><button class="btn" data-wk="1" aria-label="Επόμενη εβδομάδα">›</button></div></div>
    <div class="week" style="grid-template-columns:54px repeat(${cols},minmax(0,1fr))">${head}${allday}${body}</div>
    <div class="legend">${Object.values(S.d.courses).map(c => chip(c.key, c.name)).join('')}${chip(null, 'Προσωπικό')}</div>

    <div class="grid" style="margin-top:28px">
      <div class="s7">${card('Μέχρι το τέλος της εξεταστικής', nHidden ? `<button class="linkbtn small" data-unhide>Επαναφορά κρυμμένων (${nHidden})</button>` : '',
        `<div class="list">${agHtml || '<p class="empty">Τίποτα.</p>'}</div><p class="small muted" style="margin-top:14px">Οι ημερομηνίες των εξετάσεων Ιαν–Φεβ δεν έχουν ανακοινωθεί ακόμα.</p>`)}</div>
      <div class="s5 stack" style="gap:20px">
        ${card('Google Calendar', '', gStatus)}
        ${card('Νέο γεγονός', '', `<form class="add" id="f-event">
            <label class="wide">Τίτλος<input name="title" required maxlength="200"></label>
            <label>Μάθημα<select name="course">${courseOpts}</select></label>
            <label>Είδος<select name="kind">${kindOpts(['other', 'personal', 'deadline', 'exam', 'lab', 'lecture', 'tutorial', 'study'])}</select></label>
            <label>Ημερομηνία<input type="date" name="date" required></label>
            <label>Από<input type="time" name="start"></label>
            <label>Έως<input type="time" name="end"></label>
            <label>Αίθουσα<input name="room" maxlength="60"></label>
            <label class="wide">Σημείωση<input name="note" maxlength="500"></label>
            <button class="btn primary">Προσθήκη</button></form>`)}
        ${(S.u.weekly || []).length ? card('Δικά σου εβδομαδιαία', '', `<div class="mini-list">${(S.u.weekly || []).map(s => `<div class="row">${chip(s.course)}<span class="sp">${esc(DOW[s.day])} ${esc(s.start || '')}–${esc(s.end || '')} · ${esc(KIND[s.kind] || s.kind)}</span><button class="linkbtn" data-del-slot="${esc(s.id)}">Διαγραφή</button></div>`).join('')}</div>`) : ''}
      </div>
    </div>`;
}

/* ---------------------------------------------------------------- Βαθμοί */
const fmtN = v => v == null ? '—' : (Math.round(v * 100) / 100).toLocaleString('el-GR');
const partName = t => /ΥΠΟΒΟΛ/.test(t) ? 'Υποβολή άσκησης' : /ΠΡΟΦΟΡ/.test(t) ? 'Ατομική προφορική' : t;
const partial = gb => gb.grade != null && (gb.parts || []).some(p => p.grade == null);
const shortGb = t => String(t || '').replace(/\s*\(.*?ΕΒΔΟΜΑΔΑ.*?\)/, '').replace('ΕΡΓΑΣΤΗΡΙΑΚΗ ΑΣΚΗΣΗ', 'Εργαστηριακή άσκηση');
function gradeSnapshot(g) {
  const rows = [];
  for (const gb of g.gradebooks || []) rows.push(`<div>${chip(gb.course)}<span>${esc(shortGb(gb.title))}</span><span class="v">${gb.grade == null ? '<span class="muted">—</span>' : fmtN(gb.grade) + '<span class="muted"> / ' + fmtN(gb.max) + '</span>' + (partial(gb) ? ' <span class="tag warn">μερικός</span>' : '')}</span></div>`);
  for (const s of g.sheets || []) rows.push(`<div>${chip(s.course)}<span>Ασκήσεις εργαστηρίου</span><span class="v">${s.sessions.filter(x => x.grade != null).map(x => fmtN(x.grade)).join(' · ')}</span></div>`);
  const waiting = (g.assignments || []).filter(a => a.submitted && !a.grade).length;
  return (rows.length ? `<div class="snap">${rows.join('')}</div>` : '<p class="empty">Δεν βρέθηκαν βαθμοί. Πάτα «Ανανέωση».</p>')
    + (waiting ? `<p class="small muted" style="margin-top:8px">${waiting} υποβολές περιμένουν βαθμό.</p>` : '');
}
function renderGrades() {
  const g = S.d.grades || {}, manual = S.u.grades || [], prev = S.u.prev_grades || [];
  const cards = Object.values(S.d.courses).map(c => {
    let rows = '';
    for (const gb of (g.gradebooks || []).filter(x => x.course === c.key)) {
      rows += `<div><span>${esc(shortGb(gb.title))}</span><span class="v">${gb.grade == null ? '<span class="muted">—</span>' : fmtN(gb.grade) + ' / ' + fmtN(gb.max)}${partial(gb) ? ' <span class="tag warn">μερικός</span>' : ''}</span></div>`;
      for (const p of gb.parts || []) rows += `<div class="sub"><span>${esc(partName(p.title))} · ${esc(p.weight)}${p.date && p.date !== '—' ? ' · ' + esc(p.date) : ''}</span><span class="v">${p.grade == null ? 'εκκρεμεί' : fmtN(p.grade) + ' / ' + fmtN(p.max)}</span></div>`;
    }
    for (const s of (g.sheets || []).filter(x => x.course === c.key)) {
      rows += `<div><span>Ασκήσεις εργαστηρίου <span class="muted small">· σύνολο/6 ως τώρα</span></span><span class="v">${fmtN(s.running_total)}</span></div>`;
      s.sessions.forEach((x, i) => {
        const fut = x.grade == null && parseD(x.date.split('/').reverse().join('-')) > addDays(new Date(), -1);
        rows += `<div class="sub"><span>Α${i + 1}${fut ? '' : ' · ' + esc(x.date)}</span><span class="v">${x.grade != null ? fmtN(x.grade) : fut ? 'έρχεται' : '—'}</span></div>`;
      });
    }
    for (const a of (g.assignments || []).filter(x => x.course === c.key))
      rows += `<div><span>${esc(a.title)}</span><span class="v">${a.grade ? esc(a.grade) : a.submitted ? '<span class="tag">Χωρίς βαθμό ακόμα</span>' : (a.deadline && new Date(a.deadline) > new Date() ? '<span class="tag warn">Ανοιχτή</span>' : '<span class="muted">—</span>')}</span></div>`;
    for (const m of manual.filter(x => x.course === c.key))
      rows += `<div><span>${esc(m.title)} <button class="linkbtn small" data-del-grade="${esc(m.id)}">Διαγραφή</button></span><span class="v">${fmtN(m.grade)}${m.max ? ' / ' + fmtN(m.max) : ''}</span></div>`;
    return `<div class="s6 card c-${esc(c.key)}"><div class="card-h"><h3 class="row" style="gap:8px"><span class="dot"></span>${esc(c.name)}</h3></div><div class="card-b">
      ${c.grading ? `<p class="small muted" style="margin-bottom:6px">${esc(c.grading)}</p>` : ''}
      ${rows ? `<div class="g-rows">${rows}</div>` : '<p class="empty">Τίποτα βαθμολογημένο ακόμα.</p>'}</div></div>`;
  }).join('');
  const ects = prev.reduce((n, p) => n + (Number(p.ects) || 0), 0);
  const wavg = ects ? prev.reduce((n, p) => n + (Number(p.ects) || 0) * (Number(p.grade) || 0), 0) / ects : null;
  const courseOpts = Object.values(S.d.courses).map(c => `<option value="${esc(c.key)}">${esc(c.name)}</option>`).join('');
  $('#tab-grades').innerHTML = `
    <div class="sec-h"><p>eclass: ${esc(ago(g.fetched))}${S.d.sync?.last_error ? ' · ' + esc(S.d.sync.last_error) : ''}</p></div>
    <div class="grid">${cards}</div>
    <div class="grid" style="margin-top:20px">
      <div class="s6">${card('Πρόσθεσε βαθμό', '', `<form class="add" id="f-grade">
          <label>Μάθημα<select name="course">${courseOpts}</select></label>
          <label class="wide">Τι<input name="title" required maxlength="120" placeholder="π.χ. Εξέταση Select"></label>
          <label>Βαθμός<input name="grade" type="number" step="0.01" required></label>
          <label>Με άριστα<input name="max" type="number" step="0.01" value="10"></label>
          <button class="btn primary">Προσθήκη</button></form>`)}</div>
      <div class="s6">${card('Προηγούμενα εξάμηνα', `<button class="btn tiny" data-progress>${S.d.transcript?.courses?.length ? 'Ανανέωση από progress' : 'Φέρε από progress'}</button>`,
        `${(S.d.transcript?.courses || []).length ? `<p class="small muted" style="margin-bottom:6px">Από το progress · ${esc(ago(S.d.transcript.fetched))}</p><div class="g-rows" style="margin-bottom:14px">${S.d.transcript.courses.map(c => `<div><span>${esc(c.name)} <span class="muted small">${[c.period, c.ects != null ? fmtN(c.ects) + ' ECTS' : ''].filter(Boolean).map(esc).join(' · ')}</span></span><span class="v" style="${c.passed === false ? 'color:var(--red)' : ''}">${c.in_progress ? '<span class="tag">Σε εξέλιξη</span>' : fmtN(c.grade)}</span></div>`).join('')}</div>` : ''}
        ${ects ? `<div class="kpis" style="margin-bottom:12px"><div class="kpi"><span>Μέσος όρος</span><b class="big">${fmtN(wavg)}</b></div><div class="kpi"><span>ECTS (καταχωρίσεις σου)</span><b class="big">${ects}</b></div></div>` : ''}
        <h4 style="margin-bottom:6px">Δικές σου καταχωρίσεις</h4>${prev.length ? `<div class="g-rows" style="margin-bottom:12px">${prev.map(p => `<div><span>${esc(p.name)} <span class="muted small">· ${esc(p.sem)}ο · ${esc(p.ects)} ECTS</span> <button class="linkbtn small" data-del-prev="${esc(p.id)}">Διαγραφή</button></span><span class="v">${fmtN(Number(p.grade))}</span></div>`).join('')}</div>`
          : '<p class="small muted" style="margin-bottom:12px">Πέρασε τους βαθμούς σου από το progress μία φορά και βγαίνει ο σταθμισμένος μέσος όρος.</p>'}
        <form class="add" id="f-prev">
          <label class="wide">Μάθημα<input name="name" required maxlength="120"></label>
          <label>Εξάμηνο<input name="sem" type="number" min="1" max="12" required></label>
          <label>ECTS<input name="ects" type="number" min="0" max="30" step="0.5" required></label>
          <label>Βαθμός<input name="grade" type="number" min="0" max="10" step="0.01" required></label>
          <button class="btn primary">Προσθήκη</button></form>`)}</div>
    </div>`;
}

/* ---------------------------------------------------------------- Ανακοινώσεις */
function annRow(a) {
  const u = okUrl(a.url);
  return `<div class="ann"><div class="meta">${chip(a.course)}<span>${esc(a.course_title)}</span><span class="sp"></span><span>${esc(cap(fD.format(new Date(a.when))))}</span></div>
    <b>${esc(a.title)}</b><div class="body">${esc(a.body)}</div>
    <div class="acts"><button class="linkbtn" data-more>Περισσότερα</button>${u ? `<a href="${esc(u)}" target="_blank" rel="noopener">eclass ↗</a>` : ''}</div></div>`;
}
const k2name = k => k === 'none' ? 'Άλλα' : course(k).name;
function renderNews() {
  const list = S.d.announcements.filter(a => S.ann === 'all' || (a.course || 'none') === S.ann);
  const keys = [...new Set(S.d.announcements.map(a => a.course || 'none'))];
  $('#tab-news').innerHTML = `<div class="sec-h"><div class="filters"><button data-ann="all" aria-pressed="${S.ann === 'all'}">Όλα</button>${keys.map(k => `<button data-ann="${esc(k)}" aria-pressed="${S.ann === k}">${esc(k === 'none' ? 'Άλλα' : course(k).short)}</button>`).join('')}</div><span class="sp"></span><p>Τελευταίες 4 εβδομάδες</p></div>
    ${card(S.ann === 'all' ? 'Όλα τα μαθήματα' : esc(k2name(S.ann)), `<span class="small muted">${list.length}</span>`, `<div class="list">${list.map(annRow).join('') || '<p class="empty">Καμία.</p>'}</div>`)}`;
}

/* ---------------------------------------------------------------- progress (you solve the CAPTCHA) */
let progDone = false;
function sheet(state, j = {}) {
  const el = $('#prog-sheet');
  const head = '<h3>Βαθμολογία από progress</h3>';
  const okImg = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(j.captcha || '');
  el.innerHTML = state === 'loading' ? `${head}<div class="spinner" role="status"></div><p class="muted small center">${esc(j.msg)}</p>`
    : state === 'captcha' && okImg ? `${head}<p class="muted small">Γράψε τους χαρακτήρες της εικόνας, όπως θα έκανες στο progress. Ο κωδικός σου μένει σε αυτόν τον υπολογιστή.</p>
        ${j.error ? `<p class="err small">${esc(j.error)}</p>` : ''}<img class="captcha" src="${j.captcha}" alt="CAPTCHA">
        <form id="pd-form" class="stack" style="gap:12px"><input name="answer" class="captcha-in" autocomplete="off" autocapitalize="off" spellcheck="false" required maxlength="20" aria-label="Κωδικός CAPTCHA">
        <div class="row"><button type="button" class="linkbtn small" data-pd="refresh">Νέα εικόνα</button><span class="sp"></span><button type="button" class="btn" data-pd="cancel">Άκυρο</button><button class="btn primary">Συνέχεια</button></div></form>`
    : state === 'done' ? `${head}<p>${j.count ? `Βρέθηκαν <b>${j.count}</b> μαθήματα. Ο μέσος όρος και τα περασμένα/χρωστούμενα ενημερώθηκαν.` : 'Η σελίδα διαβάστηκε, αλλά δεν αναγνώρισα τον πίνακα βαθμών. Η ακατέργαστη σελίδα είναι στο <code>progress_raw.json</code>.'}</p><div class="row"><span class="sp"></span><button class="btn primary" data-pd="close">ΟΚ</button></div>`
    : `${head}<p class="err">${esc(j.fatal || 'Κάτι πήγε στραβά.')}</p><div class="row"><span class="sp"></span><button class="btn" data-pd="close">Κλείσιμο</button></div>`;
  $('#pd-form input')?.focus();
}
async function progFlow(action, payload) {
  const dlg = $('#prog-dlg');
  if (!dlg.open) { progDone = false; dlg.showModal(); }
  sheet('loading', { msg: action === 'start' ? 'Σύνδεση στο progress… (περίπου 20″)' : action === 'refresh' ? 'Νέα εικόνα…' : 'Έλεγχος και ανάγνωση βαθμολογίας…' });
  try {
    const j = await (await post('/api/progress/' + action, payload || {})).json();
    if (j.captcha) sheet('captcha', j);
    else if (j.done) { progDone = true; sheet('done', j); await load(); }
    else { progDone = true; sheet('fatal', j); }
  } catch (e) { progDone = true; sheet('fatal', { fatal: e.message }); }
}

/* ---------------------------------------------------------------- shell */
function injectColors() {
  let l = '.c-none{--cc:#8E8E93}', dk = '.c-none{--cc:#98989D}';
  for (const c of Object.values(S.d.courses)) { l += `.c-${c.key}{--cc:${c.light}}`; dk += `.c-${c.key}{--cc:${c.dark}}`; }
  const pre = (p, css) => css.replace(/(^|\})\s*\./g, `$1${p} .`);
  let st = $('#course-colors'); if (!st) { st = document.createElement('style'); st.id = 'course-colors'; document.head.appendChild(st); }
  st.textContent = l + `@media (prefers-color-scheme:dark){${pre(':root:not([data-theme="light"])', dk)}}` + pre(':root[data-theme="dark"]', dk);
}
function renderHeader() {
  const now = new Date(), sem = S.d.semester;
  const wk = sem.start ? Math.floor(dayDiff(monday(parseD(sem.start)), now) / 7) + 1 : null;
  $('#eyebrow').textContent = cap(fLong.format(now)) + (wk > 0 && iso(now) <= sem.end ? ` · Εβδομάδα ${wk}` : '');
  $('#today-title').textContent = TABS[S.tab];
  document.title = `${TABS[S.tab]} · CEID`;
  const g = S.d.gcal || {};
  $('#status-line').textContent = `eclass ${ago(S.d.last_update)}` + (g.source ? ` · Calendar ${g.source === 'ical' ? ago(g.fetched) : 'στιγμιότυπο'}` : '');
}
function render() {
  if (!S.d) return;
  renderHeader();
  for (const t of Object.keys(TABS)) $('#tab-' + t).hidden = t !== S.tab;
  document.querySelectorAll('.seg a').forEach(a => a.setAttribute('aria-selected', a.dataset.tab === S.tab));
  const keep = [...document.querySelectorAll('form.add[id]')].map(f => [f.id, [...f.elements].filter(el => el.name).map(el => [el.name, el.value])]);
  const act = document.activeElement, actF = act?.form?.id, actN = act?.name;
  ({ dash: renderDash, today: renderToday, study: renderStudy, calendar: renderCal, grades: renderGrades, news: renderNews })[S.tab]();
  for (const [id, vals] of keep) { const f = document.getElementById(id); if (f) for (const [n, v] of vals) if (f.elements[n]) f.elements[n].value = v; }
  if (actF && actN) document.getElementById(actF)?.elements[actN]?.focus({ preventScroll: true });
}
async function load() {
  try {
    const r = await fetch('/api/data', { cache: 'no-store' });
    if (!r.ok) throw new Error((await r.json()).error || r.status);
    S.d = await r.json(); S.u = S.d.user || {};
    if (S.ver && S.d.app_version && S.d.app_version !== S.ver && !$('#prog-dlg').open) { location.reload(); return; }   // the page itself was updated
    S.ver ||= S.d.app_version;
    injectColors(); $('#err').hidden = true; render();
  } catch (e) { $('#err').hidden = false; $('#err').textContent = 'Δεν φορτώθηκαν τα δεδομένα: ' + e.message; }
}
let saveT;
const post = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CEID': '1' }, body: JSON.stringify(body) });
function save(rerender = true) {
  clearTimeout(saveT);
  saveT = setTimeout(() => post('/api/user', S.u).catch(e => { $('#err').hidden = false; $('#err').textContent = 'Δεν αποθηκεύτηκε: ' + e.message; }), 250);
  if (rerender) render();
}
const uid = p => p + '-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
const formObj = f => Object.fromEntries([...new FormData(f)].map(([k, v]) => [k, String(v).trim() || null]));

document.addEventListener('click', e => {
  const t = e.target.closest('button,a'); if (!t) return;
  const ds = t.dataset;
  if (ds.open) { e.preventDefault(); post('/api/open', { path: ds.open }); return; }
  if ('wk' in ds) { S.wk = ds.wk === '0' ? 0 : S.wk + Number(ds.wk); render(); return; }
  if (ds.hide) { hid()[ds.hide] = true; save(); return; }
  if ('unhide' in ds) { S.u.hidden = {}; save(); return; }
  if (ds.delEvent) { S.u.events = (S.u.events || []).filter(x => x.id !== ds.delEvent); save(); return; }
  if (ds.delSlot) { S.u.weekly = (S.u.weekly || []).filter(x => x.id !== ds.delSlot); save(); return; }
  if (ds.delGrade) { S.u.grades = (S.u.grades || []).filter(x => x.id !== ds.delGrade); save(); return; }
  if (ds.delPrev) { S.u.prev_grades = (S.u.prev_grades || []).filter(x => x.id !== ds.delPrev); save(); return; }
  if (ds.donePast) { const p = plan(ds.donePast); S.u.done ||= {}; p.past.forEach(w => w.tasks.forEach(x => S.u.done[x.id] = true)); save(); return; }
  if ('progress' in ds) { progFlow('start'); return; }
  if (ds.pd === 'refresh') { progFlow('refresh'); return; }
  if (ds.pd === 'cancel' || ds.pd === 'close') { $('#prog-dlg').close(); return; }
  if (ds.ann) { S.ann = ds.ann; render(); return; }
  if (ds.recent) { S.recent = ds.recent; render(); return; }
  if ('more' in ds) { const a = t.closest('.ann'); a.classList.toggle('open'); t.textContent = a.classList.contains('open') ? 'Λιγότερα' : 'Περισσότερα'; }
});
document.addEventListener('change', e => {
  const id = e.target.dataset?.task; if (!id) return;
  S.u.done ||= {};
  if (e.target.checked) S.u.done[id] = true; else delete S.u.done[id];
  document.querySelectorAll(`input[data-task="${CSS.escape(id)}"]`).forEach(b => { b.checked = e.target.checked; b.closest('li')?.classList.toggle('done', e.target.checked); });
  save(false);   // no full re-render: the cards would re-rank and jump under the cursor
});
document.addEventListener('submit', e => {
  const f = e.target; e.preventDefault();
  if (f.id === 'pd-form') { progFlow('answer', { answer: f.answer.value.trim() }); return; }
  const o = formObj(f);
  if (f.id === 'f-event') {
    const bad = o.end && !o.start ? 'Βάλε και ώρα έναρξης.' : o.start && o.end && o.end <= o.start ? 'Η λήξη πρέπει να είναι μετά την έναρξη.' : '';
    f.end.setCustomValidity(bad); if (bad) { f.end.reportValidity(); return; }
    (S.u.events ||= []).push({ id: uid('u'), ...o, course: o.course || null });
    S.wk = Math.round(dayDiff(monday(new Date()), monday(parseD(o.date))) / 7);   // show the week the event landed in
  }
  else if (f.id === 'f-grade') (S.u.grades ||= []).push({ id: uid('g'), added: iso(new Date()), ...o, grade: Number(o.grade), max: o.max ? Number(o.max) : null });
  else if (f.id === 'f-prev') (S.u.prev_grades ||= []).push({ id: uid('p'), ...o });
  else return;
  f.reset(); save();
});
document.addEventListener('input', e => { if (e.target.form?.id === 'f-event') e.target.form.end.setCustomValidity(''); });
window.addEventListener('hashchange', () => {
  const go = () => { S.tab = TABS[location.hash.slice(1)] ? location.hash.slice(1) : 'dash'; S.entering = true; render(); window.scrollTo({ top: 0 }); };
  if (document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches) document.startViewTransition(go); else go();   // smooth page morph
});

$('#sync').addEventListener('click', async () => {
  const b = $('#sync'); b.disabled = true; b.textContent = 'Ανανέωση…';
  try { const r = await post('/api/sync', {}); S.d = await r.json(); S.u = S.d.user || S.u; render(); }
  catch (e) { $('#err').hidden = false; $('#err').textContent = 'Η ανανέωση απέτυχε: ' + e.message; }
  b.disabled = false; b.textContent = 'Ανανέωση';
});
const THEMES = ['system', 'light', 'dark'];
function applyTheme(t) { if (t === 'system') document.documentElement.removeAttribute('data-theme'); else document.documentElement.dataset.theme = t; $('#theme').title = 'Θέμα: ' + ({ system: 'αυτόματο', light: 'φωτεινό', dark: 'σκοτεινό' })[t]; }
let theme = 'system'; try { theme = localStorage.getItem('ceid-theme') || 'system'; } catch (_) {}
applyTheme(theme);
$('#theme').addEventListener('click', () => { theme = THEMES[(THEMES.indexOf(theme) + 1) % 3]; applyTheme(theme); try { localStorage.setItem('ceid-theme', theme); } catch (_) {} });

$('#prog-dlg').addEventListener('close', () => { if (!progDone) post('/api/progress/cancel', {}); });
S.tab = TABS[location.hash.slice(1)] ? location.hash.slice(1) : 'dash';
load();
setInterval(load, 5 * 6e4);
setInterval(() => { if (!document.querySelector('form.add input:focus, form.add select:focus, input[data-task]:focus')) render(); }, 6e4);
