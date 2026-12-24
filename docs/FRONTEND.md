# Frontend

The web process renders Escalane's Jinja templates and serves the packaged
static assets. The interface has no SPA, JavaScript package-manager command, or
separate frontend bundle.

## Routes

| Route | Purpose | Access |
|---|---|---|
| `/admin/login` | Operator sign-in | Admin key |
| `/admin` | Alarm worklist | Browser session |
| `/admin/alarms/{alarm_id}` | Alarm context, activity, notes, and actions | Browser session |
| `/admin/alarms/{alarm_id}/drawer` | Progressive worklist detail fragment and action forms | Browser session |
| `/admin/configuration/*` | Resource and escalation configuration | Browser session |
| `/admin/activity` | Recent operational activity | Browser session |
| `/admin/system` | Dependency and runtime status | Browser session |
| `/admin/simulation` | Mock delivery feed | Browser session and simulation mode |
| `/a/{ack_token}` | Responder acknowledgement | Capability token |

Every authenticated form submission must pass CSRF protection. JavaScript adds
the detail drawer, confirmation prompts, busy states, dialogs, local times, theme
preferences, the folded menu, and the list that renews itself. The
server still authorizes each action and decides every lifecycle transition. If
JavaScript is unavailable, the full alarm-detail page remains the destination.

## Source layout

- Add or edit Jinja templates in `src/escalane/web/templates/`.
- Keep CSS, JavaScript, and SVG files in `src/escalane/web/assets/`.
- Add CSS modules through `src/escalane/web/assets/ui.css`.
- Put browser enhancements in `src/escalane/web/assets/ui.js`.
- Keep the English and German strings together in `src/escalane/web/i18n.py`.

## Design system

Two groups use this interface. Desk staff keep the console open all day and look
at it from a distance. Responders open one link on a phone, often while walking.
Both need the same three answers first: does somebody have to go, where, and is
somebody already on the way?

- **Colours have one job each.** Red means that an alarm waits for someone.
  Yellow means that somebody has it and it is still open. Blue is for things to
  press. Everything else is slate and white. Red text also marks failed pages and
  destructive actions. Do not use red or yellow for decoration.
- **Room first.** The room is the largest text of an alarm, then the person, then
  floor and site.
- **The escalation lane.** Every open alarm shows who has been paged, what failed
  and who is next. The way that has been covered is solid, the way to the next
  step is hollow and fills up, and an answer puts up a stop. The mark and the E
  of the wordmark use the same three growing steps.
- **Severity is weight, not colour.** P0 is solid, P1 is outlined, P2 is plain.
- **Type.** Atkinson Hyperlegible Next (SIL OFL, licence in
  `assets/fonts-OFL.txt`) is self-hosted, because the CSP allows only same-origin
  fonts. Its tabular figures keep times and counts in line. Labels are written in
  sentence case. Code and JSON use the monospaced font of the system.
- **Tokens.** `tokens.css` defines colours, type sizes, spacing and radii for both
  themes. Use the custom properties rather than literal values.
- **Breakpoints.** The top bar folds into a menu at 74rem, the lane moves below
  the room at 75rem, and it turns upright at 40rem.
- **Static demo.** A dashed line marks anything simulated or fictional.

`escalane-mark.svg` is the icon, and `escalane-wordmark.svg` is the name. The
wordmark is drawn as a CSS mask and takes the colour of the text around it.

## The list renews itself

The worklist asks for the revision every 15 seconds. The revision covers the
alarms, the version of the escalation policy, and whether the worker is running.
When it changed, or when a lane has news, `ui.js` loads the page again and
exchanges the elements marked `data-live` whose markup is different. When the
list cannot be loaded twice in a row, the page says so instead of "Live". While somebody moves the pointer or types in the list, has rows
selected or a dialog open, only the head line changes, and a notice offers the
rest. Rows must never move under a hand that is about to press something.

These background requests carry `X-Requested-With: EscalaneUI`. They do not
extend the session and do not use up messages meant for the next page.

## Interface requirements

- Give each page semantic landmarks and one visible `h1`. Prefer native
  buttons, labelled controls, tables, description lists, and fieldsets.
- Never communicate status through colour alone. Pair it with text and retain a
  visible `:focus-visible` style.
- When a dialog closes, return focus to the control that opened it.
- Make responder controls at least 44 CSS pixels high.
- At 320 CSS pixels, the page itself must not scroll horizontally. A wide table
  may scroll inside a labelled container.
- Keep every critical action usable without hover, animation, or JavaScript.
- Enter must never acknowledge an alarm by accident. The first button of the
  worklist form does nothing on purpose.

## Validation

For a user-facing change, test keyboard access and visible focus. Exercise
sign-in, the worklist, the drawer and full-detail views, configuration, and
acknowledgement. Cover loading, empty, error, expired-session, and conflict
states. Also check 320 CSS pixel reflow, reduced motion, forced colours, and
English and German string parity.

Automated checks do not replace a manual screen-reader review or testing in the
browsers supported by the target deployment.

The [static demo source](../pages/README.md) reuses selected production assets,
but it does not connect to the service. Its [screenshot tour](../pages/tour.html)
shows the `worklist.png`, `alarm.png`, `acknowledge.png`, and
`simulation.png` captures from `pages/assets/screenshots/`. These images contain
fictional demo data rather than information from a live deployment. Make
changes in `pages/` and then rebuild `build/pages/`; generated demo output is
never the frontend source.
