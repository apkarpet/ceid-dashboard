<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.webp">
  <img src="docs/images/hero-light.webp" alt="An operating system for my semester: the CEID dashboard with today's classes, study progress and deadlines">
</picture>

# CEID Dashboard

A local web app that puts my whole semester at the [Computer Engineering & Informatics Department](https://www.ceid.upatras.gr) (University of Patras) on one screen: what I have today, what is due, what my grades are, and what to study next.

The information already exists, but it's spread over an e-learning site, a mailbox, a calendar, a transcript portal and sentences inside announcements. This project collects it, merges it, and ranks it. Everything runs on my laptop.

**Python standard library + vanilla JavaScript + QML.** No framework, no build step, no database, no cloud.

![Walkthrough: dashboard, study timer, calendar, grades, search and dark mode](docs/images/walkthrough.gif)

> The interface is in Greek. Every grade, email and announcement in these pictures is invented: they come from the built-in [demo mode](#try-it-in-a-minute).

## Contents

[Try it](#try-it-in-a-minute) ·
[Tour](#tour) ·
[How it works](#how-it-works) ·
[The study ranking](#the-study-ranking) ·
[Hard parts](#hard-parts) ·
[Privacy and security](#privacy-and-security) ·
[Full setup](#full-setup) ·
[Limits](#limits) ·
[Code map](#code-map)

## Try it in a minute

Demo mode needs only Python 3.10+. No accounts and nothing to install:

```sh
git clone https://github.com/apkarpet/ceid-dashboard.git
cd ceid-dashboard
CEID_DEMO=1 CEID_DASH_PORT=47816 python3 dashboard/server.py
```

Open <http://127.0.0.1:47816>. The clock is pinned to Thursday 26 November 2026, 10:24, in the middle of a busy week, so "tomorrow" and "in 1 hour" always mean something. Tick tasks, start the timer, press <kbd>Ctrl</kbd>+<kbd>K</kbd>.

## Tour

### Dashboard: the ten-second answer

The greeting is a generated summary: next class, closest deadline, and one concrete thing to study. Below it are today's schedule, the ECTS-weighted average, the next five deadlines, the latest grades, and the two courses that need attention most.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dash-dark.webp">
  <img src="docs/images/dash-light.webp" alt="Dashboard tab: schedule, study progress, deadlines, recent grades and study suggestions">
</picture>

### Study: a plan that reorders itself

A focus timer (25, 50 or 90 minutes), a heatmap of the semester, hours per course next to the days left until its exam, and how much of each course's plan is done. Below these, every course shows this week's tasks and what usually comes up in its exams.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/study-tools-dark.webp">
  <img src="docs/images/study-tools-light.webp" alt="Study tab: timer, heatmap, hours per course and exam readiness">
</picture>

<table>
<tr>
<td width="31%"><img src="docs/images/timer-light.webp" alt="Focus timer with 16:22 left on Databases"></td>
<td><img src="docs/images/study-light.webp" alt="Study tab overview"></td>
</tr>
</table>

### Calendar: classes, labs and deadlines in one week

Classes come from Google Calendar, deadlines from eclass, and one-off changes from announcements. If an announcement says more about a class than the recurring calendar entry does, the specific one replaces it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/week-dark.webp">
  <img src="docs/images/week-light.webp" alt="Week view with colour-coded courses, a deadline and the current time">
</picture>

### Today and Grades

| Today | Grades |
|---|---|
| ![Today tab: deadlines for 45 days, schedule and study cards](docs/images/today-light.webp) | ![Grades tab: lab grades with weights, assignments, transcript](docs/images/grades-light.webp) |
| Every deadline in the next 45 days, with its source. | eclass gradebooks with their weights, lab spreadsheets, and the official transcript. |

### Ctrl+K: everything from the keyboard

Courses, notes, past exams, deadlines, announcements and actions in one search. It ignores Greek accents (`βασ` finds *Βάσεις*), and the shortcut works with the Greek keyboard layout too.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/palette-dark.webp">
  <img src="docs/images/palette-light.webp" alt="Command palette with results for βασ">
</picture>

### Desktop widget

A native [Quickshell](https://quickshell.org) widget for [Omarchy](https://omarchy.org) (Hyprland). It sits between the wallpaper and the windows, counts down to the next class, and by default appears only on empty workspaces.

![The widget on the desktop: next class, tomorrow's schedule, deadlines and average](docs/images/desktop-widget.webp)

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/arch-dark.webp">
  <img src="docs/images/arch-light.webp" alt="Data flow: six sources, their collectors and local files, merged by collect.py, served by server.py to the web app and widget">
</picture>

Each source has its own collector, and each collector writes a plain JSON or Markdown file. Unless you press refresh, the page never waits for a university server: it reads what is already on disk. If one source breaks, its last good file is still there and the rest is unaffected.

| Step | What happens |
|---|---|
| **1. Collect** | `ceid-update` signs in to eclass, compares it with the last run, downloads new files into the right course folder, reads unread university email, and writes a report. |
| **2. Merge** | `collect.py` matches every item to a course, places it in time, and hides classes during breaks and labs that have finished. |
| **3. Serve** | `server.py` offers one endpoint for the page (`/api/data`) and a small precomputed one for the widget (`/api/widget`). |
| **4. Rank and draw** | The page decides what is urgent and renders it. Your ticks and study sessions are saved to `user.json`. |

**In real use:** 46 runs between 5 November and 17 December 2026, keeping track of 754 announcements and 338 course files so that each is reported only once.

## The study ranking

"What should I study now?" gets a score from 0 to 100 per course:

$$
\text{score} = 55\cdot\frac{\max(0,\;21-d)}{21} \;+\; 30\cdot\frac{\text{open}}{\text{total}} \;+\; 1.5\cdot\min(\text{backlog},\,10)
$$

where *d* is the number of days to the next deadline, exam or lab, *open / total* are this week's plan tasks, and *backlog* is the number of unfinished tasks from earlier weeks.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/rank-dark.webp">
  <img src="docs/images/rank-light.webp" alt="Study score per course: Databases 62.4, Artificial Intelligence 62.2, Electronics Lab 41.9, Digital Signal Processing 25.8, Microcomputers 21.5, Operating Systems 15.0">
</picture>

The example shows the trade-off the weights are there for:

- **Databases** leads because its project is due tomorrow, even though most of the work is done.
- **Artificial Intelligence** is only 0.2 points behind. Its deadline is a week away, but three of four tasks are open and two are overdue.
- **Finish one more Databases task** and the order flips: 62.4 drops to 57.4.

Three choices keep it usable. Deadlines further than 21 days add nothing, so a distant exam can't drown out this week. Backlog is capped at 10 tasks, so one neglected course can't stay on top forever. And ticking a task doesn't reorder the page under your cursor; the new order appears on the next refresh.

## Hard parts

**Dates that exist only in prose.** "The exam moves to Monday" never reaches any calendar feed. These dates go in [`curated.json`](dashboard/curated.example.json), and every entry has to name its source, so a wrong date can be traced back. When a time hasn't been announced, it's stored as unknown and shown that way.

**Deadlines that seemed to change every day.** eclass appends a live countdown to the deadline text, so comparing text reported a "change" on every run. The fix was to parse the Greek date and compare that.

**Recurring classes and daylight saving.** A weekly 09:00 lecture has to stay at 09:00 after the clocks change. `gcal.py` expands recurrence rules in local wall-clock time and applies exceptions and moved lessons, without a calendar library.

**A transcript behind a CAPTCHA.** The CAPTCHA is there to check for a person, so a person solves it:

```mermaid
sequenceDiagram
    actor Me
    participant Page as Dashboard
    participant Fetch as progress_fetch.py
    participant Portal as progress.upatras.gr
    Me->>Page: "Fetch from progress"
    Page->>Fetch: start
    Fetch->>Portal: sign in (password from the keyring)
    Portal-->>Fetch: CAPTCHA image
    Fetch-->>Page: show the image
    Me->>Page: type the answer
    Page->>Fetch: answer
    Fetch->>Portal: submit
    Portal-->>Fetch: transcript table
    Fetch-->>Page: grades and ECTS
```

**Email that must not get lost.** Messages are fetched without changing their unread flag. They're marked as read only after the report has been written to disk, so a crash in between can't hide one.

## Privacy and security

| Risk | What the code does |
|---|---|
| Passwords in files | They live only in the system keyring and are read when needed. |
| Other devices reaching the server | It listens on `127.0.0.1` only. |
| Another website calling the local API | Changes need a custom header, which a foreign page can't send without permission. The `Host` header is checked to block DNS rebinding. |
| Malicious text in an announcement or email | It's escaped before display, and the Content Security Policy blocks inline and third-party scripts. |
| Opening files outside the course folder | Paths are resolved and must stay inside it. |
| Changing things on eclass | The code only reads: it never submits, posts or edits. |
| Personal data in this repository | Everything personal is in [`.gitignore`](.gitignore). The demo data is invented. |

Data leaves the laptop only to sign in to the university's own services and to fetch the calendar from Google.

## Full setup

This is for CEID students on Linux. You need Python 3.10+, `secret-tool` (libsecret) and, for study plans, Node.

```sh
mkdir -p ~/Ceid
git clone https://github.com/apkarpet/ceid-dashboard.git ~/Ceid/.ceid-bot
~/Ceid/.ceid-bot/install.sh
```

Then follow the steps it prints:

1. Put your UpnetID and your courses in `config.json`. Each eclass course code maps to a folder under `~/Ceid`.
2. Store your password with `secret-tool`.
3. Optionally, store your Google Calendar's secret iCal address for a live timetable.
4. Run `ceid-update --dry-run`, then `ceid-update`, then `ceid-dashboard`.

| Command | Does |
|---|---|
| `ceid-update` | Checks eclass and email, downloads new files, prints the report |
| `ceid-update --dry-run` | Same check, but downloads nothing and marks nothing as read |
| `ceid-dashboard` | Opens the app |
| `ceid-dashboard --demo` | Opens the app with invented data |
| `ceid-dashboard --widget toggle` | Shows or hides the desktop widget |

Fetching the transcript also needs [Playwright](https://playwright.dev/python/) with Chromium. Weekly study plans are small JavaScript files you write yourself: see the [format](docs/STUDY-GUIDES.md).

<details>
<summary><b>Optional: a briefing when a Claude Code session starts</b></summary>

<br>

`ceid-update --hook` prints a short summary meant for a [Claude Code](https://claude.com/claude-code) `SessionStart` hook. Add this to `~/Ceid/.claude/settings.json`, and describe in `~/Ceid/CLAUDE.md` how you want to be briefed:

```json
{
  "hooks": {
    "SessionStart": [
      { "matcher": "startup",
        "hooks": [{ "type": "command", "command": "\"$HOME/.local/bin/ceid-update\" --hook", "timeout": 600 }] }
    ]
  }
}
```

</details>

## Limits

- It was built for one student's setup. The course colours, short names and calendar keywords for this semester are constants in `collect.py`.
- eclass and progress have no public API, so the collectors read their web pages. A redesign there can break them.
- Monthly and yearly calendar rules show only their first occurrence. Timetables are weekly, so this hasn't mattered.
- There are no automated tests.
- The widget runs only on Omarchy.

## Code map

```text
ceid_update.py            eclass + email collector, reports                  846 lines
dashboard/
  collect.py              merges every source, prepares the widget's data    529
  server.py               local server, API, transcript relay                348
  gcal.py                 iCal parser and recurrence rules                   241
  grades.py               gradebooks, assignments, .xlsx lab sheets          204
  progress_fetch.py       transcript, with the CAPTCHA relayed to you        138
  demo.py, demo/          demo mode and its invented data                     43
  static/app.js           tabs, study ranking, calendar                      633
  static/extras.js        timer, heatmap, command palette, motion            347
  static/app.css          light and dark themes                              428
widget/Widget.qml         desktop widget                                     396
bin/, install.sh          launchers and installer
docs/STUDY-GUIDES.md      format of the weekly study plans
```

---

Made by [Apostolos Karpetas](https://github.com/apkarpet), CEID student.
Unofficial project, not affiliated with or endorsed by the University of Patras.

© 2026 Apostolos Karpetas. All rights reserved. You may read the code and run it for yourself, but not reuse it: see [LICENSE](LICENSE).
