# Landing page

**Status: built (2026-11-01), web only, on `web/landing`; §5 is the as-built record; the How it works shots retaken on 2026-11-18 (§7, "Retaken").** No API, model or solver change; `METHOD_VERSION` unchanged (1.6.0). The owner set the goals in an interview (§2). Their answers are product decisions. The page's layout and wording are reversible web defaults under D14. Follows [`../ui-guide.md`](../ui-guide.md).

## 1. Scope

**The owner's request (2026-11-01).** "Make a proper landing page for the app. Interview me about the goals for the landing page first. Simple, minimal styling is good, for starters."

**Already decided, not re-opened.** Privacy (D3, GOALS §4.5): no analytics, cookies or third-party requests, and every image is served from the site itself. The legal notices on the home page (AGPL-3.0 §0 and §13, TSD §11.1): the copyright, the source of this build and of the calculation server, and the third-party licenses. The README disclaimer (GOALS §4.8). Phone and desktop equal (GOALS §4.7). The examples keep their links (GOALS §4.3).

## 2. The owner's answers (2026-11-01)

| Question | Answer |
|---|---|
| Who it is for, what it should get them to do | **Both, equally:** a short opening section with the calls to action for returning users, then sections that win over first-time visitors |
| Sections | **What it can model, how it's verified, screenshots, scope and limits** (all four offered) |
| Where it lives | **Replace the home page at `/`**; New project and the examples stay on it; project links (`/p#…`) unchanged |
| Tone | **Plain and technical**, like the docs |
| Screenshots | **Taken once by hand** and committed; replaced by hand when they go out of date |
| Privacy | **Short, with the details below** in a "Details" disclosure |
| Figures in the verification section | **Method only:** no counts, tolerance or version number that could drift from the code |
| Recent projects on this device (ui-ux-refinement.md item 14, F12) | **Yes, include it** |
| Headline | **What it does** |
| Comparisons with other tools | **None.** EPANET appears only as part of how results are verified |
| Open source (AGPL-3.0) | **Footer only**, as before |

## 3. Design

**Order.** The title, the one-line headline and a second line, then New project and Open an example. Recent projects follow when there are any. Then the screenshots, the examples, What it models, How the results are checked, Scope and limits, Your project lives in the link (short, with "Details"), and the disclaimer and license. The start comes first so a returning user needs no scrolling. The sections that answer a newcomer's questions come in the order they ask them: what is this, can it do my system, can I trust it, what can't it do, where does my data go.

**Content sources.** What it models is D5's v1 scope in an engineer's words. The fittings come from `data/fittings.json`, and tees and wyes from D9. How the results are checked comes from D1, D6, D8, D10 and D13, and the limits from PRD §2.2 and D14. Nothing on the page quotes a number from the code, so nothing goes stale when the suite grows.

**Recent projects (`utils/recent.ts`, `RecentProjects.svelte`).**
- The project page remembers each project's link in this browser's `localStorage` (`opensolve-pipe:recent-projects`). An entry is the project's id, its name, the encoded project (what the address bar already holds) and the time.
- It records a project on each new link: when a project is opened, after each edit's URL write, and when the page is left or hidden. It skips an example still as published and a project with no components, since neither is worth returning to.
- The list keeps one entry per project, the newest first, and at most 8. A project over 500,000 characters is not kept. On a full quota the oldest entries are dropped until the list fits.
- Every read and write is in try/catch: a private window or blocked storage just shows no list.
- The home page reads the list after loading, because the page is prerendered. The section exists only when the list is not empty. It shows each name and date, a Forget button per entry and Forget all, which removes the key.
- The privacy section's Details says what is kept and that it never leaves the browser.

**Screenshots.** Taken by hand on 2026-11-01 with Playwright from the dev server and the e2e API, then saved as WebP (`static/landing/`, 134 KB together):
- laptop: 1280×800, the pump transfer example solved, the pump's panel with the pump and system curves;
- phone: 390×844 at 2× density, the same project's results summary.

A phone shows only the phone shot, because the laptop's is too small to read at that width; from 640 px both show. **They go out of date when the UI changes; retake them by hand** (the owner's choice), with the same states. Since §6 they are in a carousel, and since §7 they tell the workflow as seven steps (eight since §8); §7 lists them and the state each shows. All sixteen were last retaken on 2026-11-18 (§7, "Retaken").

## 4. Verification plan

`tests/home.e2e.ts`, at both sizes:
- **The landing page:** New project and Open an example are visible, along with each section heading. There is no recent list in a fresh browser. The right screenshot shows at each size and has loaded. The privacy details are hidden until "Details" is opened. axe-core finds no WCAG 2.2 A/AA violation with Details open.
- **Recent projects:**
  - An example opened unchanged and an empty new project are not kept; a changed example is, under its new name.
  - Its link reopens the project, and a second change updates the one entry.
  - Forget removes one entry; Forget all removes the list and the key, and a reload confirms it.
  - axe runs on the list.

`recent.test.ts` covers the store itself: order, one entry per id, the limit, a full quota, the size cap, forgetting, and unreadable or blocked storage.

## 5. As built

1. Built as designed in §3; the carousel as designed in §6, then retold as the workflow in §7. The fittings sentence was checked against `data/fittings.json`: the fitting types are elbows, bends, reducers, entrances, exits and inline valves, and tees and wyes are separate elements. It says "losses from cited correlations (Crane TP-410)" rather than "every fitting by Crane", because one tee pattern uses Darby 3-K and is flagged (D9).
2. The caption names only the screens shown at each size ("on a laptop and on a phone" is hidden below 640 px). Both images' alt texts stand on their own.
3. Docs brought in line with recent projects: SDD §3.1.4 (Storage) and §5.2 (they said nothing is kept in browser storage), TSD §11 (the deployment check now expects only this key in `localStorage`), and `ui-guide.md` (per-browser choices).

## 6. The screenshot carousel (the owner's request, 2026-11-01)

**The request.** "Make screenshots a user-swipable carousel to be able to see more angles of the app."

**The slides.** Seven shots, taken by hand on 2026-11-01 like the first two (§3): laptops at 1280×800 and phones at 390×844 at 2× density, WebP at quality 82 (`static/landing/`, 456 KB together, every slide after the first loaded lazily). Laptop and phone shots alternate so the row shows both:

| # | File | Screen | Shows |
|---|---|---|---|
| 1 | `desktop.webp` | laptop | Pump transfer, solved: the pump's panel; Results, Pumps, with the pump and system curves |
| 2 | `phone.webp` | phone | Pump transfer, solved: the results summary |
| 3 | `compare.webp` | laptop | Chiller plant, Solve all: Compare cases, the base against "Winter: tower bypassed" |
| 4 | `phone-build.webp` | phone | Pump transfer: the transfer pump's form after Next, with its last solve |
| 5 | `trace.webp` | laptop | Pump transfer, solved: the pump's trace, scrolled to its equations |
| 6 | `phone-nodes.webp` | phone | Pump transfer, solved: Results, Nodes, as a list with Sort and Fields |
| 7 | `phone-chart.webp` | phone | Pump transfer, solved: Results, Pumps, scrolled to the chart's four panels |

A phone shows slides 2, 4, 6 and 7, because laptop shots are too small to read there (§3). From 640 px all seven show.

**The carousel (`ScreenshotCarousel.svelte`).**
- **Motion:** the slides are one horizontal scroll-snap row, so a touch swipe, a trackpad's sideways scroll and Shift+wheel move it natively, with no library and no script for the motion. This is the same sideways row the UI guide uses for groups of buttons.
- **Controls:** Previous and Next wrap around, a dot per slide jumps to it, and ← and → move the row while it has focus.
- **State:** the dot shown and the announcement follow the scroll position, whatever moved it.
- **Accessibility (WAI-ARIA APG carousel):** a region named "Screenshots" with `aria-roledescription="carousel"`, each slide a group "n of N", and a polite live line "Screenshot n of N: caption". There is no automatic rotation, so there is nothing to pause. Motion is instant under `prefers-reduced-motion`.
- **Sizes:** each slide is a fixed frame (16:10 from 640 px; on a phone min(70 svh, 34 rem) tall) with the shot contained and its caption below, so the page does not jump between slides. The dots are 24 px targets with a mouse and 44 px on touch.

**Verified.** `home.e2e.ts`, "the screenshot carousel", runs at both sizes:
- 4 slides on a phone (no laptop shot) and 7 wider;
- Next through every slide and around, Previous to the last, a dot, ← and →, and a swipe as the row's own scroll;
- at each step, the right dot, the announcement, the slide in view and its image loaded;
- axe clean.

## 7. How it works: the workflow as a story, and the squashed phone shots (the owner's request, 2026-11-01)

**The request.** "Screenshots appear squished in mobile view. Also, have the screenshots tell a story about workflow and capabilities of the app." §6's slides below are replaced.

**Why the phone shots looked squashed.**
- The frame took its height from the viewport (`min(70svh, 34rem)`), and the image sized itself inside a flex box: `height: 100%; width: auto`, with its HTML width and height as the ratio. Chromium drew that in proportion but small: a 390 px screen at 244 px, 63 %.
- WebKit resolves a percentage height on a flex item and an image's automatic width differently, which is where Safari is known to stretch or squash images. WebKit is not installed here, so its rendering could not be checked directly.
- Either way, the layout depended on how each browser sizes an image itself.

**The fix:**
- Every frame has its shots' exact aspect ratio in CSS (`aspect-ratio: 390/560` below 640 px, `16/10` from there).
- The image is absolutely positioned to fill the frame with `object-fit: contain`, so no browser's image sizing is involved: an image cannot be drawn out of proportion.
- The phone shots are crops: a 390×560 window over the 390×844 screen, its top just above the element the step is about. A phone shows them at full width, 356×512 on a 390 px screen (91 % of real size), with the caption and the dots still on one screen.
- The e2e test asserts, at both sizes and on every step, that the image's drawn box has the image's own ratio within 1 %, that the shot is the one made for the screen, and that a phone's is at least 85 % of the screen's width.

**The story.** Seven steps, from an empty network to a shared one. Each step has a laptop shot (1280×800) and a phone shot (the crop, at 2× density) of the same moment. A `<picture>` serves the phone's below 640 px and the laptop's from there, so each screen downloads only its own seven (436 KB for laptops, 352 KB for phones, all but the first loaded lazily; the eight of §8, as retaken on 2026-11-18, are 490 KB and 399 KB). The section is headed **How it works**, after the opening buttons and recent projects, before the examples.

| # | Step | The caption's line | Shown (both screens) |
|---|---|---|---|
| 1 | Lay out the network | Add each element in the order the flow meets it | Pump transfer: Add after the transfer pump (quick buttons, every type, where it goes) |
| 2 | Describe each element | The fields that define it first; the rest under More, each default labelled | The transfer pump's form, before solving |
| 3 | Solve | Flows, pressures and each pump's duty, physically invalid results flagged | Solved: converged, the summary |
| 4 | Check the pumps | Each pump on its system curve, with efficiency, power and NPSH on one flow axis | Results, Pumps: the chart |
| 5 | See the working | Every result's trace: inputs with sources, equations, data | The pump's trace at its equations |
| 6 | Compare scenarios | Named cases compared with the base case side by side | Chiller plant, Solve all: Compare cases, base against "Winter: tower bypassed" |
| 7 | Share the link | The whole project in the link, nothing on a server; or export | The Share dialog |

The captions state only what the app does, checked against D5, D10, D15, D17 and the build-density proposal (More, "default"). Files: `static/landing/<step>-laptop.webp` and `<step>-phone.webp`. To retake them, open each state at 1280×800 and at 390×844 (2× or 3× density), and crop the phone's to 390×560 from just above the step's element.

**Retaken (2026-11-18, on `web/pumps-leftovers`; `pumps-nits.md` §11.9, leftover L26).** Due since the Pumps nits' item 4 (`pumps-nits.md` §7.6, review E-1-5): the shots showed the absolute NPSH margin ("NPSH margin 9.701 m", "Smallest NPSH margin", Compare's default row "· NPSH margin", Build's strip "NPSH margin (m)") where the app shows the ratio. Every laptop shot was out of date besides: one Solve (`build-density.md` §19: the Results pane's hint, no Solve all in Compare cases) and the Pumps tab's restructure with item 2's status pill; and the phone's Check the pumps had its axis titles over their ticks (`pumps-nits.md` §11.5, L21).
- **How:** all sixteen in one session at the branch's head `8864bee`, with Playwright from the built app (`pnpm build`, then `pnpm preview`) against the e2e API (`tests.e2e_app`), in the states of the table above with §8's order and goal seek. Laptops at 1280×800. Phones at 390×844 at 2× density with the e2e mobile project's touch emulation (a selected link is drawn in a phone's light blue), each cropped to 390×560 from just above its step's element. WebP at quality 82.
- **Phone crops that moved:** Describe each element now starts at the pump's heading, so its rating and head curve are in view; Solve starts at "Converged" and runs to the extremes' highest pressure; Compare scenarios starts at the view's heading, so the first pump's NPSH margin ratio card is whole.
- **Sizes:** 490 KB for the eight laptop shots and 399 KB for the eight phone shots (485 KB and 397 KB before).
- **Alt texts** (`ScreenshotCarousel.svelte`): Solve's now names the NPSH margin ratio, and Compare scenarios' each pump's flow, head and NPSH margin ratio, since both new shots show that row. The other six still describe their shots and are unchanged. No test pins an alt text.
- **Verified:** `home.e2e.ts` on both projects (each shot loaded, drawn in its own proportion within 1 %, the phone's at least 85 % of the screen's width, axe clean).

**The carousel**, besides the frames:
- The dots and the announcement name the step ("Step 4 of 7: Check the pumps"), and the dot shown is `aria-current="step"`.
- A press of Previous, Next, a dot or a key during the scroll motion goes on from the step it chose: the row's scroll events no longer move it back.
- When the scroll ends (`scrollend`, or after a second where there is none), the dots read the row again, and a touch, press or wheel hands control back to the user.
- Verified: `home.e2e.ts`, "how it works", at both sizes and three times over, with axe clean.

## 8. Captions above, a press that always advances, goal seek, and the order (the owner's request, 2026-11-01)

**The request.** "Move the screenshot caption to the top, above the screenshot. Make the carousel advance on button click. Include a show of the goal seek function. Put the share before the power-use tools like compare scenarios and goal seek."

**The order, eight steps.** The everyday work comes first, then the power tools: 1 Lay out the network, 2 Describe each element, 3 Solve, 4 Check the pumps, 5 See the working, **6 Share the link**, 7 Compare scenarios, **8 Goal seek**. The last is new: the pump transfer example with the flow into the discharge valve set to reach 15 L/s by varying the pump's speed (20–100 %), goal met at 86.1 %, with Apply to base case and Apply as new scenario (`goal-laptop.webp`; `goal-phone.webp` cropped from just above its Result).

**Captions above.** Each slide is a column: the caption (step number and title, then its line), then the shot. The slides in the row are as tall as the tallest, and each caption sits at its slide's foot above its shot, so every shot is at the same height as the row moves, whatever its caption's length.

**A press always advances.**
- In Chromium the buttons already moved the row; a smooth programmatic scroll on a scroll-snap row is where WebKit can snap back to where it began. That fits the report, which most likely came from Safari: Next and the dots did nothing.
- `go()` now turns snapping off while a press drives the row. `arrive()` runs when the row reaches the step, when the scroll ends, or after 0.9 s at the latest. It puts the row exactly on the step, instantly where it did not get there, then turns snapping back on.
- A touch, press or wheel on the row ends this at once and gives the row back to the user.
- The new e2e test makes the browser ignore every smooth `scrollTo`: Next and a dot still bring their step fully into view. With `arrive()`'s correction removed, the test fails at both sizes.
- **Not verified here:** WebKit itself (only Chromium is installed).

**Eight dots** are 24 px, and 32 px on touch screens from 360 px wide, so the arrows and the dots share one row on a 320 px screen. The test checks one row within 320 px with no sideways page scroll.

**Found on the way: goal seek's number fields.**
- Since build-density (its label beside the field from a 21 rem container), the goal and variable cards' Target, Tolerance, From and To were about 20 px wide. Their two fields share a card in half-width cells, while the container queried was the whole dialog, so each label took its 8 rem column.
- Each half is now its own container (`GoalCard.svelte`, `VariableCard.svelte`), so a field that narrow puts its label above.
- The other two-up field grids in dialogs (the library's pipe spec and resistance entry, design checks) were measured at both sizes: no input under 72 px.

## 9. Later

- Retake the screenshots after a visible UI change (by hand, §3). The last retake, 2026-11-18, on `web/pumps-leftovers` (`pumps-nits.md` §11.9, leftover L26), took all sixteen, each step's laptop and phone shot: Lay out the network, Describe each element, Solve, Check the pumps, See the working, Share the link, Compare scenarios and Goal seek; it changed the Solve and Compare scenarios alt texts (§7, "Retaken"). Due again since the navigator's whole names of 2026-11-24 (`usability-entry.md` §4, U2): Describe each element's laptop shot still reads "Next: Discharge isol…". To be retaken with the next visible UI change (`loose-ends.md` CS-7).
- A recent project shows the time it was last seen here; a summary (component count, last solve) would need more stored data, so it waits for a request.
