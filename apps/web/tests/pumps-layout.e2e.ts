/**
 * The Results pane's Pumps tab below the pump chart (proposal pumps-results-layout.md), measured
 * in the running app, so a later slice that breaks a budget fails CI as the Build pane's do
 * (tests/build-density.e2e.ts). The audit's probe (§2, its measure.mjs) is the support below: the
 * three views it measured and what it read in each (§2.1), each view recorded at the project's
 * size and, on the phone, at 320×640 too. The budgets of §5.7 join with their slices (§9).
 *
 * S0 (§9): the Results pane's own scroller, the element that scrolls the tab, never scrolls
 * sideways (§5.7 row 1). The audit found it scrolling in the condenser example, its cases added and
 * the card open, at both sizes, while the page did not (§2.1; F10: the four "Also found" buttons
 * did not wrap), so the check reads that scroller as well as `document.documentElement`, and the
 * other two views are held to it too.
 *
 * With PUMPS_LAYOUT_RECORD set to a directory, each view's numbers (JSON), its accessibility
 * snapshot and the pane's screenshots from the pump chart's canvas down (one per screen of the
 * pane, at CSS pixels) are written there: the before and after records of each slice.
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import {
	expect,
	test,
	type JSHandle,
	type Locator,
	type Page,
	type Route,
	type TestInfo
} from '@playwright/test';
import { gzip } from 'pako';
import type { Project, SystemCurveRequest, SystemCurveResponse } from '../src/lib/api/types';
import type {
	CurveLabelsDrawn,
	LegendDrawn,
	PointLabelsDrawn
} from '../src/lib/utils/pump-chart-config';
import { exampleProject, pumpTransferExample } from '../src/lib/utils/examples';
import { canonicalJson } from '../src/lib/utils/json';
import { IMPERIAL_UNITS } from '../src/lib/utils/units';
import {
	buildPane,
	caseGroup,
	caseTagBoxes,
	chooseCase,
	curveTableFold,
	openCases,
	openCurveTable,
	resultsPane,
	resultsScroller,
	resultsView,
	setNumber,
	showPane,
	sig4,
	solve,
	solveAll as pressSolveAll,
	solveAllButton,
	solveConverged,
	traceOf
} from './support';

interface FixtureCase {
	name: string;
	project: Project;
}
const fixture = JSON.parse(
	readFileSync(
		new URL('../src/lib/utils/__fixtures__/pump-groups-input.json', import.meta.url),
		'utf8'
	)
) as { cases: FixtureCase[] };
const projectOf = (name: string) =>
	structuredClone(fixture.cases.find((c) => c.name === name)!.project);

/** Open a project by its link, as utils/encoding.ts writes it (canonical JSON, gzip, base64url). */
async function open(page: Page, project: Project) {
	const bytes = gzip(new TextEncoder().encode(canonicalJson(project)), { level: 9 });
	await page.goto(`/p#${Buffer.from(bytes).toString('base64url')}`);
	await expect(page).toHaveURL(/\/p#[A-Za-z0-9_-]+$/);
}

const RECORD = process.env.PUMPS_LAYOUT_RECORD ?? '';

// ---- The views (§2) -----------------------------------------------------------------------------

/** Count the solves the page is answered from now on. */
function solveCounter(page: Page): { n: number } {
	const counter = { n: 0 };
	page.on('response', (r) => {
		if (r.url().endsWith('/api/v1/solve') && r.request().method() === 'POST') counter.n++;
	});
	return counter;
}

/**
 * Solve all from the Scenarios menu, its one home (build-density.md §19), and wait for its
 * `expected` solves and the run's end.
 */
async function solveAll(page: Page, counter: { n: number }, expected: number) {
	const start = counter.n;
	await pressSolveAll(page);
	await expect.poll(() => counter.n - start, { timeout: 180_000 }).toBe(expected);
	await expect(caseGroup(page)).not.toContainText('Solving', { timeout: 60_000 });
	if (await page.getByRole('group', { name: 'Case', exact: true }).isVisible()) {
		await page.keyboard.press('Escape');
	}
	await showPane(page, 'Results');
	await expect(resultsPane(page).getByRole('heading', { name: 'Converged' })).toBeVisible();
}

/** The Pumps tab at rest: nothing busy and no request in progress, for `stable` ms on end. */
async function settle(page: Page, stable = 1500) {
	let since = 0;
	await expect
		.poll(
			async () => {
				const quiet = await page.evaluate(() => {
					const pane = document.querySelector('section[aria-label="Results"]');
					const tab = [...(pane?.querySelectorAll('[role="tabpanel"]') ?? [])].find(
						(p) => !(p as HTMLElement).hidden
					) as HTMLElement | undefined;
					if (!tab) return false;
					// Busy is a figure's or, from S1, its canvas's (pumps-results-layout.md §5.3).
					if (tab.querySelector('[aria-busy="true"]')) return false;
					return !/Computing|Solving/.test(tab.innerText);
				});
				if (!quiet) {
					since = 0;
					return false;
				}
				since ||= Date.now();
				return Date.now() - since >= stable;
			},
			{ timeout: 240_000, intervals: [250] }
		)
		.toBe(true);
}

async function pumpsTab(page: Page): Promise<Locator> {
	await showPane(page, 'Results');
	return resultsView(page, 'Pumps');
}

/** The Pumps together card, opened, its first requests answered. */
async function openCard(page: Page, tab: Locator): Promise<Locator> {
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	await settle(page);
	return card;
}

/**
 * 1. one-off (`pump-groups-input.json`): 2 pumps and 4 scenarios after Solve all (5 solves), the
 * Pumps tab with its defaults (the card closed, no data table, every chip on), Pump PA viewed.
 */
async function oneOff(page: Page) {
	const counter = solveCounter(page);
	await open(page, projectOf('one-off'));
	await solveAll(page, counter, 5);
	const tab = await pumpsTab(page);
	await tab.getByRole('combobox', { name: 'Pump chart' }).selectOption('PA');
	await settle(page);
	return { solves: counter.n };
}

/**
 * 2. lineups (the same fixture): 4 pumps on Crane tees and 8 scenarios after Solve all (9 solves);
 * the card open, "Also show the other cases' station duties" ticked (the rings and the curve
 * family drawn), both data tables shown and every disclosure at or below the chart opened. The
 * project can be given, with names of its own (the long-name test).
 */
async function lineups(page: Page, project: Project = projectOf('lineups')) {
	const counter = solveCounter(page);
	await open(page, project);
	await solveAll(page, counter, 9);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	await card.getByRole('checkbox', { name: "Also show the other cases' station duties" }).check();
	await expect(card.getByRole('figure').getByRole('img')).toHaveAccessibleName(
		/other cases' group curves drawn/,
		{ timeout: 240_000 }
	);
	await settle(page, 2500);
	// A pressed one is renamed "Hide data table": press the first one left, until none is.
	for (let i = 0; i < 4; i++) {
		const show = tab.getByRole('button', { name: 'Show data table' });
		if (!(await show.count())) break;
		await show.first().click();
	}
	// The first closed disclosure at or below the pump chart, found anew each round since an opened
	// one can hold more, pressed as a user would, until none is closed.
	const summaries = tab.locator('details > summary');
	for (let round = 0; round < 60; round++) {
		const index = await summaries.evaluateAll((all) => {
			const figure = [...document.querySelectorAll('section[aria-label="Results"] figure')].find(
				(f) =>
					(f.querySelector(':scope > figcaption')?.textContent ?? '')
						.trim()
						.startsWith('Pump and system curves')
			);
			const top = figure!.querySelector('[role="img"]')!.getBoundingClientRect().top;
			return all.findIndex((s) => {
				const r = s.getBoundingClientRect();
				return (
					!(s.parentElement as HTMLDetailsElement).open &&
					s.checkVisibility() &&
					r.height > 1 &&
					r.top >= top
				);
			});
		});
		if (index < 0) break;
		await summaries.nth(index).click();
	}
	await settle(page);
	const details = await tab.locator('details').evaluateAll((all) => ({
		total: all.length,
		open: all.filter((d) => (d as HTMLDetailsElement).open).length
	}));
	return { solves: counter.n, details };
}

/**
 * 3. condenser (the example "Chiller plant condenser water system"): 6 pumps and 1 scenario; the
 * base case solved, the card open, Add cases by number running pressed (5 cases, "Also show the
 * other cases' station duties" ticked by it) and its notice dismissed, then the Scenarios menu's
 * Solve all, the page's one (build-density.md §19): 7 solves in all.
 */
async function condenser(page: Page) {
	const counter = solveCounter(page);
	await open(page, exampleProject('condenser-water')!);
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const block = card.getByRole('region', { name: 'Add cases' });
	const preset = block.getByRole('radio', { name: 'By number running' });
	if (!(await preset.isChecked())) await preset.click();
	await expect(preset).toBeChecked();
	const add = block.getByRole('button', { name: /^Add \d+ cases?$/ });
	const added = (await add.innerText()).trim();
	// The Add posts an info notice, which closes itself 6 s after it appears (Workspace.svelte's
	// timer): not before this.
	const closes = Date.now() + 6_000;
	await add.click();
	// The focus stays on Add, the same button, which then reads "Add cases" (build-density.md §19).
	await expect(block.getByRole('button', { name: /^Add( \d+)? cases?$/ })).toBeFocused();
	// The Add's notice sits over the pane's foot: pressed away while it is new, as a user would.
	// Pressed after the solves, it raced its own timer: on main's CI after PRs #273–#275 (runs
	// 42932749641 and 42932792439) it was seen then and gone by the press, which waited for it until
	// the test's timeout. So the notice must be the Add's (an error notice fails here), the press is
	// bounded well inside its 6 s, and the press, not the timer, must be what closed it.
	const dismiss = page.getByRole('button', { name: 'Dismiss' });
	const notice = page.getByRole('status').filter({ has: dismiss });
	await expect(notice).toHaveText(/^\s*Added \d+ cases? by number running: /);
	await notice.getByRole('button', { name: 'Dismiss' }).click({ timeout: 4_000 });
	await expect(dismiss).toHaveCount(0);
	expect(Date.now(), "the press closed the Add's notice, not its own timer").toBeLessThan(closes);
	await solveAll(page, counter, 6);
	await expect.poll(() => counter.n, { timeout: 240_000 }).toBe(7);
	await expect(solveAllButton(page)).toHaveText('Solve all', { timeout: 240_000 });
	await expect(solveAllButton(page)).toHaveAttribute('aria-disabled', 'true');
	// The menu's line, its description, says why it waits: a reason that lasts.
	await expect(solveAllButton(page)).toHaveAccessibleDescription(
		"Every case's results are current."
	);
	await settle(page, 3000);
	await expect(dismiss, "no notice over the pane's foot").toHaveCount(0);
	return { solves: counter.n, added };
}

// ---- What the probe reads, in the page (§2) ----------------------------------------------------

/**
 * The audit's numbers for the tab shown (measure.mjs `collect`), in px from the bottom of the pump
 * chart's canvas: the pane, the charts, the outline, the paragraphs and controls below the chart
 * (each control's distance below the nearest chart above it), the blocks of the figure and the
 * card, the runs of notes with no heading or control between them, and what overflows sideways.
 */
function collect() {
	const results = document.querySelector('section[aria-label="Results"]')!;
	const panel = [...results.querySelectorAll('[role="tabpanel"]')].find(
		(p) => !(p as HTMLElement).hidden
	) as HTMLElement;
	const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
	const text = (el: Element | null | undefined) =>
		squash((el as HTMLElement | null)?.innerText ?? el?.textContent ?? '');
	const pumpFigure = [...panel.querySelectorAll('figure')].find((f) =>
		text(f.querySelector(':scope > figcaption')).startsWith('Pump and system curves')
	)!;
	const chart = pumpFigure.querySelector('[role="img"]')!;
	const card = panel.querySelector('[data-pumps-together]');
	const groupFigure = card?.querySelector('figure') ?? null;
	const groupChart = groupFigure?.querySelector('[role="img"]') ?? null;
	const cr = chart.getBoundingClientRect();
	const base = cr.bottom;
	const pr = panel.getBoundingClientRect();
	const R = Math.round;
	const y = (el: Element) => R(el.getBoundingClientRect().top - base);
	const h = (el: Element) => R(el.getBoundingClientRect().height);

	/** Out of sight for screen readers only: sr-only, or a responsive max-sm:sr-only applied. */
	const srOnly = (el: Element) => {
		for (let e: Element | null = el; e && e !== panel; e = e.parentElement) {
			if (e.classList.contains('sr-only')) return true;
			const cs = getComputedStyle(e);
			if (
				cs.position === 'absolute' &&
				parseFloat(cs.width) <= 1 &&
				parseFloat(cs.height) <= 1 &&
				(cs.overflow === 'hidden' || /inset\(50%\)/.test(cs.clipPath) || cs.clip !== 'auto')
			)
				return true;
		}
		return false;
	};
	const shown = (el: Element | null | undefined): boolean => {
		if (!el || srOnly(el)) return false;
		if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
		const r = el.getBoundingClientRect();
		return r.width > 1 && r.height > 1;
	};
	type Labelled = Element & { labels?: NodeListOf<HTMLLabelElement> | null };
	/** A control is visible when it or its label is (the segments' radios are transparent). */
	const controlShown = (el: Labelled) => {
		if (shown(el)) return true;
		const label = el.labels?.[0] ?? el.closest('label');
		return !!label && shown(label);
	};
	// The section nav (S2, §5.4) is the tab's first child, above the pump chart: pinned, it sits
	// over the area below the canvas but is not part of it, so none of the probe's counts holds it.
	const below = (el: Element) =>
		!el.closest('[data-pumps-nav]') && el.getBoundingClientRect().top >= base - 0.5;

	function nameOf(el: Labelled): string {
		const aria = el.getAttribute('aria-label');
		if (aria) return squash(aria);
		const by = el.getAttribute('aria-labelledby');
		if (by)
			return squash(
				by
					.split(/\s+/)
					.map((id) => text(document.getElementById(id)))
					.join(' ')
			);
		switch (el.tagName) {
			case 'FIELDSET':
				return text(el.querySelector(':scope > legend'));
			case 'FIGURE':
				return text(el.querySelector(':scope > figcaption'));
			case 'TABLE':
				return text(el.querySelector(':scope > caption'));
			case 'DETAILS':
				return text(el.querySelector(':scope > summary'));
		}
		if (el.labels?.length) return text(el.labels[0]);
		if (el.tagName === 'INPUT' && el.closest('label')) return text(el.closest('label'));
		return text(el);
	}
	const clip = (s: string, n = 90) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

	// The outline: headings, regions, groups, figures, tables, disclosures and named lists, with
	// their depth among these containers.
	const OUTLINE =
		'h1,h2,h3,h4,h5,h6,section,[role=region],fieldset,[role=group],[role=radiogroup],figure,table,details,ul[aria-label],ol[aria-label],dl[aria-label],[role=list][aria-label],ul[aria-labelledby],[role=img]';
	const CONTAINERS =
		'section,[role=region],fieldset,[role=group],[role=radiogroup],figure,details,table';
	const outline = [];
	for (const el of panel.querySelectorAll(OUTLINE)) {
		if (!shown(el)) continue;
		const tag = el.tagName.toLowerCase();
		const role = el.getAttribute('role');
		const kind = /^h[1-6]$/.test(tag)
			? tag
			: role === 'img'
				? 'chart'
				: role
					? role
					: tag === 'section'
						? 'region'
						: tag === 'fieldset'
							? 'group'
							: tag === 'figure'
								? 'figure'
								: tag === 'table'
									? 'table'
									: tag === 'details'
										? (el as HTMLDetailsElement).open
											? 'disclosure (open)'
											: 'disclosure (closed)'
										: `list:${tag}`;
		if (kind === 'region' && !el.getAttribute('aria-labelledby') && !el.getAttribute('aria-label'))
			continue;
		const name = nameOf(el);
		let depth = 0;
		for (let e = el.parentElement; e && e !== panel; e = e.parentElement) {
			if (e.matches(CONTAINERS) && shown(e)) depth++;
		}
		outline.push({
			kind,
			level: /^h[1-6]$/.test(tag) ? Number(tag[1]) : null,
			depth,
			name: clip(kind === 'chart' ? `(canvas) ${name.slice(0, 60)}` : name, 120),
			y: y(el),
			height: h(el),
			below: below(el)
		});
	}

	// Paragraphs below the chart.
	const words = (s: string) => (s.match(/[\p{L}\p{N}][\p{L}\p{N}'’.-]*/gu) ?? []).length;
	const paragraphs = [...panel.querySelectorAll('p')]
		.filter((p) => shown(p) && below(p))
		.map((p) => ({
			y: y(p),
			height: h(p),
			words: words(text(p)),
			fontSize: getComputedStyle(p).fontSize,
			text: text(p)
		}));

	// Controls below the chart.
	const charts = [chart, groupChart].filter((c): c is Element => c !== null);
	const kindOf = (c: Element) =>
		c.tagName === 'INPUT'
			? `input:${(c as HTMLInputElement).type}`
			: c.tagName === 'BUTTON' && c.getAttribute('aria-pressed') !== null
				? 'button:toggle'
				: c.tagName === 'BUTTON' && c.getAttribute('aria-expanded') !== null
					? 'button:disclosure'
					: c.tagName.toLowerCase();
	const controls = [...panel.querySelectorAll<Labelled>('input,select,textarea,button,summary')]
		.filter((c) => controlShown(c) && below(c.labels?.[0] ?? c))
		.map((c) => {
			const box = (c.labels?.[0] && !shown(c) ? c.labels[0] : c).getBoundingClientRect();
			let near: { chart: Element; bottom: number } | null = null;
			for (const ch of charts) {
				const bottom = ch.getBoundingClientRect().bottom;
				if (bottom <= box.top + 0.5 && (!near || bottom > near.bottom))
					near = { chart: ch, bottom };
			}
			return {
				kind: kindOf(c),
				name: clip(nameOf(c), 100),
				y: R(box.top - base),
				x: R(box.left - pr.left),
				disabled:
					c.getAttribute('aria-disabled') === 'true' || (c as HTMLButtonElement).disabled === true,
				nearestChartAbove: near ? (near.chart === chart ? 'pump chart' : 'group chart') : null,
				pxBelowThatChart: near ? R(box.top - near.bottom) : null
			};
		});

	// Each block's place and height, for the containers that hold the area.
	const pumpCard = pumpFigure.closest('.card') ?? pumpFigure.parentElement!;
	const stackOf = (container: Element | null | undefined, label: string) =>
		container
			? [...container.children]
					.filter((c) => shown(c))
					.map((c) => ({
						in: label,
						tag:
							c.tagName.toLowerCase() +
							(c.getAttribute('role') ? `[${c.getAttribute('role')}]` : ''),
						label: clip(nameOf(c) || text(c), 80),
						y: y(c),
						height: h(c)
					}))
			: [];
	const cardBody = card?.querySelector(':scope > div[id$="-body"]') ?? null;
	const stack = [
		...stackOf(pumpFigure, 'pump chart figure').filter((b) => b.y >= -1),
		...stackOf(pumpFigure.querySelector('[id$="-table"]'), 'pump chart data table'),
		...stackOf(card, 'Pumps together card'),
		...stackOf(cardBody, 'card body'),
		...stackOf(groupFigure, 'group figure'),
		...stackOf(card?.querySelector('[id$="-data"]'), 'group data tables'),
		...stackOf(card?.querySelector('[data-add-cases]'), 'Add cases')
	];

	// Runs of paragraphs with nothing else between them (walls of notes), in document order.
	const BLOCKS =
		'p,h1,h2,h3,h4,h5,h6,input,select,button,summary,table,[role=img],legend,li,dt,ul,ol';
	const runs: {
		paragraphs: number;
		words: number;
		y: number;
		height: number;
		first: string;
		last: string;
		inCard: boolean;
		inDisclosure: boolean;
	}[] = [];
	let run: Element[] = [];
	const flush = () => {
		if (run.length >= 3) {
			runs.push({
				inCard: !!card && card.contains(run[0]!),
				inDisclosure: !!run[0]!.closest('details'),
				paragraphs: run.length,
				words: run.reduce((s, p) => s + words(text(p)), 0),
				y: y(run[0]!),
				height: R(run.at(-1)!.getBoundingClientRect().bottom - run[0]!.getBoundingClientRect().top),
				first: clip(text(run[0]), 100),
				last: clip(text(run.at(-1)), 100)
			});
		}
		run = [];
	};
	for (const el of panel.querySelectorAll<Labelled>(BLOCKS)) {
		if (!below(el)) continue;
		if (el.tagName === 'P') {
			if (!shown(el)) continue;
			if (run.length && run.at(-1)!.contains(el)) continue;
			run.push(el);
		} else if (shown(el) || controlShown(el)) {
			if (el.tagName === 'UL' || el.tagName === 'OL') {
				if (run.length) flush();
				continue;
			}
			if (run.some((p) => p.contains(el))) continue; // a link or Details inside a note
			flush();
		}
	}
	flush();

	// Sideways: the page, the pane's scroller, what sticks out of the tab, and the boxes that scroll.
	const row = results.querySelector('[role="tablist"][aria-label="Results view"]')!;
	let scroller: Element = document.scrollingElement!;
	for (let e = row.parentElement; e && e !== results; e = e.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
			scroller = e;
			break;
		}
	}
	const inScrollBox = (el: Element) => {
		for (let e = el.parentElement; e && e !== panel; e = e.parentElement) {
			if (/(auto|scroll|hidden)/.test(getComputedStyle(e).overflowX)) return true;
		}
		return false;
	};
	const sticking = [];
	for (const el of panel.querySelectorAll('*')) {
		if (!shown(el) || !below(el) || inScrollBox(el)) continue;
		const r = el.getBoundingClientRect();
		if (r.right > pr.right + 1 || r.left < pr.left - 1)
			sticking.push({
				tag: el.tagName.toLowerCase(),
				name: clip(nameOf(el), 60),
				left: R(r.left - pr.left),
				right: R(r.right - pr.left)
			});
	}
	const sidewaysBoxes = [...panel.querySelectorAll('*')]
		.filter(
			(el) =>
				shown(el) &&
				below(el) &&
				el.scrollWidth > el.clientWidth + 1 &&
				/(auto|scroll)/.test(getComputedStyle(el).overflowX)
		)
		.map((el) => ({
			name: clip(nameOf(el), 80),
			clientWidth: el.clientWidth,
			scrollWidth: el.scrollWidth,
			y: y(el)
		}));
	const tallBoxes = [...panel.querySelectorAll('[role=region]')]
		.filter((el) => shown(el) && below(el) && el.scrollHeight > el.clientHeight + 1)
		.map((el) => ({
			name: clip(nameOf(el), 80),
			clientHeight: el.clientHeight,
			scrollHeight: el.scrollHeight,
			y: y(el)
		}));

	const fontSize = (el: Element | null | undefined) => (el ? getComputedStyle(el).fontSize : null);
	return {
		pane: {
			width: R(pr.width),
			scrollerClientHeight: scroller.clientHeight,
			scrollerIsDocument: scroller === document.scrollingElement
		},
		chart: { top: R(cr.top - pr.top), height: R(cr.height), width: R(cr.width) },
		groupChart: groupChart
			? {
					y: y(groupChart),
					height: h(groupChart),
					width: R(groupChart.getBoundingClientRect().width)
				}
			: null,
		belowChartHeightPx: R(pr.bottom - base),
		pumpChartBelowCanvasPx: R(pumpCard.getBoundingClientRect().bottom - base),
		card: card ? { y: y(card), height: h(card), open: !!cardBody } : null,
		outline,
		headingsBelowChart: outline.filter((o) => o.level !== null && o.below).length,
		paragraphs: {
			count: paragraphs.length,
			words: paragraphs.reduce((s, p) => s + p.words, 0),
			small: paragraphs.filter((p) => parseFloat(p.fontSize) <= 12).length,
			list: paragraphs
		},
		controls: { count: controls.length, list: controls },
		stack,
		runs,
		sideways: {
			documentScrollWidth: document.documentElement.scrollWidth,
			innerWidth: window.innerWidth,
			pageScrollsSideways: document.documentElement.scrollWidth > window.innerWidth,
			scrollerClientWidth: scroller.clientWidth,
			scrollerScrollWidth: scroller.scrollWidth,
			scrollerScrollsSideways: scroller.scrollWidth > scroller.clientWidth,
			stickingCount: sticking.length,
			sticking: sticking.slice(0, 20),
			sidewaysBoxes
		},
		tallBoxes,
		fontSizes: {
			figcaption: fontSize(pumpFigure.querySelector('figcaption')),
			cardHeading: fontSize(card?.querySelector('h3'))
		}
	};
}

/** The Tab stops from the pump chart's figure until the focus leaves the tab (measure.mjs). */
async function tabStops(page: Page): Promise<{ kind: string; name: string }[]> {
	await page.evaluate(() => {
		const figure = [...document.querySelectorAll('section[aria-label="Results"] figure')].find(
			(f) =>
				(f.querySelector(':scope > figcaption')?.textContent ?? '')
					.trim()
					.startsWith('Pump and system curves')
		) as HTMLElement;
		figure.focus();
	});
	const stops: { kind: string; name: string }[] = [];
	for (let i = 0; i < 600; i++) {
		await page.keyboard.press('Tab');
		const info = await page.evaluate(() => {
			const pane = document.querySelector('section[aria-label="Results"]')!;
			const panel = [...pane.querySelectorAll('[role="tabpanel"]')].find(
				(p) => !(p as HTMLElement).hidden
			);
			const a = document.activeElement as (HTMLElement & { labels?: NodeListOf<Element> }) | null;
			if (!a || !panel?.contains(a)) return null;
			const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
			const by = a.getAttribute('aria-labelledby');
			const label =
				a.getAttribute('aria-label') ||
				(by
					? by
							.split(/\s+/)
							.map((id) => squash(document.getElementById(id)?.textContent))
							.join(' ')
					: '') ||
				(a.labels?.[0] ? squash(a.labels[0].textContent) : '') ||
				(a.closest('label') ? squash(a.closest('label')!.textContent) : '') ||
				squash(a.innerText ?? a.textContent);
			const role = a.getAttribute('role');
			const kind =
				a.tagName === 'INPUT'
					? `input:${(a as HTMLInputElement).type}`
					: role
						? `${a.tagName.toLowerCase()}[${role}]`
						: a.tagName.toLowerCase();
			return { kind, name: label.length > 90 ? `${label.slice(0, 89)}…` : label };
		});
		if (!info) break;
		stops.push(info);
	}
	return stops;
}

/**
 * The record (PUMPS_LAYOUT_RECORD): an element inside the pane's scroller, one screenshot per
 * screen of it at CSS pixels (`{label}-{i}.png` under `segments`, each with the element's offset
 * it starts at), the section nav hidden so that nothing is drawn over it; the scroller is put back
 * where it was. Element screenshots cannot be used: the page does not scroll, its scroller does.
 */
async function elementScreens(page: Page, element: Locator, label: string) {
	const scroll = (to: number | null) =>
		element.evaluate((el, top) => {
			let s = el.parentElement;
			while (s && !/(auto|scroll)/.test(getComputedStyle(s).overflowY)) s = s.parentElement;
			if (top !== null) s!.scrollTop = top;
			const sr = s!.getBoundingClientRect();
			const er = el.getBoundingClientRect();
			return {
				scrollTop: s!.scrollTop,
				view: { y: sr.top + s!.clientTop, height: s!.clientHeight },
				element: { x: er.left, top: er.top, width: er.width, height: er.height }
			};
		}, to);
	const start = await scroll(null);
	const top = start.element.top - start.view.y + start.scrollTop;
	const parts: { file: string; from: number }[] = [];
	for (let from = 0, i = 0; from < start.element.height && i < 40; i++) {
		const at = await scroll(top + from);
		await page.waitForTimeout(150);
		const y = Math.max(at.view.y, at.element.top + from);
		const height = Math.min(at.view.y + at.view.height - y, at.element.top + at.element.height - y);
		if (height < 1) break;
		const file = path.join(RECORD, 'segments', `${label}-${String(i).padStart(2, '0')}.png`);
		await page.screenshot({
			path: file,
			scale: 'css',
			clip: {
				x: Math.round(at.element.x),
				y: Math.round(y),
				width: Math.round(at.element.width),
				height: Math.floor(height)
			},
			style: '[data-pumps-nav] { visibility: hidden; }'
		});
		parts.push({ file, from: Math.round(y - at.element.top) });
		from = Math.round(y - at.element.top) + Math.floor(height);
	}
	await scroll(start.scrollTop);
	writeFileSync(
		path.join(RECORD, 'segments', `${label}.json`),
		JSON.stringify({ height: Math.round(start.element.height), parts }, null, 1)
	);
}

/**
 * The pane's scroller from the pump chart's canvas to the tab's end, one screenshot per screen at
 * CSS pixels (measure.mjs `stitched`); the files and the scroll offset each was taken at. Where
 * the section nav is pinned over a screen's top (S2, §5.4), that screen's `cover` is its height,
 * and the screen starts that much sooner than where the one before it ended: measured on the
 * screen itself, since the nav pins as the canvas scrolls out, so nothing under the nav is left
 * out (S2 review LAYOUT-2).
 */
async function screens(page: Page, dir: string, label: string) {
	const geometry = await page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Results"]')!;
		const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
		let scroller: HTMLElement | null = null;
		for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
			if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
				scroller = e;
				break;
			}
		}
		document
			.querySelectorAll('[data-layout-scroller]')
			.forEach((e) => e.removeAttribute('data-layout-scroller'));
		scroller!.setAttribute('data-layout-scroller', '');
		const panel = [...pane.querySelectorAll('[role="tabpanel"]')].find(
			(p) => !(p as HTMLElement).hidden
		)!;
		const figure = [...panel.querySelectorAll('figure')].find((f) =>
			(f.querySelector(':scope > figcaption')?.textContent ?? '')
				.trim()
				.startsWith('Pump and system curves')
		)!;
		const chart = figure.querySelector('[role="img"]')!.getBoundingClientRect();
		const sr = scroller!.getBoundingClientRect();
		const box = {
			x: sr.left + scroller!.clientLeft,
			y: sr.top + scroller!.clientTop,
			width: scroller!.clientWidth,
			height: scroller!.clientHeight
		};
		const at = scroller!.scrollTop;
		return {
			box,
			start: Math.round(chart.top - box.y + at - 8),
			chartBottom: Math.round(chart.bottom - box.y + at),
			end: Math.round(panel.getBoundingClientRect().bottom - box.y + at + 8)
		};
	});
	const segments: { file: string; scrollTop: number; cover: number }[] = [];
	let position = Math.max(0, geometry.start);
	const at = async (top: number) => {
		const actual = await page.evaluate((to) => {
			const s = document.querySelector('[data-layout-scroller]')!;
			s.scrollTop = to;
			return s.scrollTop;
		}, top);
		await page.waitForTimeout(150);
		const cover = await page.evaluate(() => {
			const nav = document.querySelector('[data-pumps-nav][data-pinned]');
			return nav ? Math.round(nav.getBoundingClientRect().height) : 0;
		});
		return { actual, cover };
	};
	for (let i = 0; i < 200 && position < geometry.end; i++) {
		let { actual, cover } = await at(position);
		const last = segments.at(-1);
		if (last && actual + cover > last.scrollTop + geometry.box.height) {
			// The nav pinned over this screen and not the one before: start it sooner by its height.
			position = last.scrollTop + geometry.box.height - cover;
			({ actual, cover } = await at(position));
		}
		const file = path.join(dir, 'segments', `${label}-${String(i).padStart(3, '0')}.png`);
		const b = geometry.box;
		await page.screenshot({
			path: file,
			scale: 'css',
			clip: { x: Math.round(b.x), y: Math.round(b.y), width: b.width, height: b.height }
		});
		segments.push({ file, scrollTop: actual, cover });
		// Each screen starts, below the nav pinned over it, at or above where the screen before
		// it ended: no line of the tab is left out of the record (S2 review LAYOUT-2).
		const before = segments.at(-2);
		if (before) {
			expect
				.soft(
					actual + cover,
					`screen ${i} of ${label} starts in sight where screen ${i - 1} ends (${before.scrollTop} + ${b.height})`
				)
				.toBeLessThanOrEqual(before.scrollTop + b.height);
		}
		if (actual + b.height >= geometry.end) break;
		const next = actual + b.height - cover;
		if (next <= position && actual < position) break; // it cannot scroll further
		position = next;
	}
	return { ...geometry, segments };
}

/**
 * Measure the tab as shown and record it: a one-line summary in the run's output, the numbers
 * attached to the test and, with PUMPS_LAYOUT_RECORD, written there with the accessibility
 * snapshot and the screens.
 */
async function measure(page: Page, info: TestInfo, label: string, extra: object) {
	await page.mouse.move(1, 1);
	const data = await page.evaluate(collect);
	const stops = await tabStops(page);
	const report: Record<string, unknown> = {
		label,
		viewport: page.viewportSize(),
		...extra,
		...data,
		tabStops: { count: stops.length, list: stops }
	};
	if (RECORD) {
		mkdirSync(path.join(RECORD, 'segments'), { recursive: true });
		const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
		writeFileSync(path.join(RECORD, `${label}.aria.yaml`), await tab.ariaSnapshot());
		report.screenshot = await screens(page, RECORD, label);
		writeFileSync(path.join(RECORD, `${label}.json`), JSON.stringify(report, null, 1));
	}
	await info.attach(`${label}.json`, {
		body: JSON.stringify(report, null, 1),
		contentType: 'application/json'
	});
	const s = data.sideways;
	console.log(
		`${label}: pane ${data.pane.width} px wide (scroller ${s.scrollerClientWidth} wide, ${data.pane.scrollerClientHeight} high, holding ${s.scrollerScrollWidth}), ` +
			`below the pump canvas ${data.belowChartHeightPx} px, headings ${data.headingsBelowChart}, ` +
			`paragraphs ${data.paragraphs.count} (${data.paragraphs.words} words), controls ${data.controls.count}, ` +
			`Tab stops ${stops.length}, sticking out ${s.stickingCount}, page sideways ${s.pageScrollsSideways}, pane sideways ${s.scrollerScrollsSideways}`
	);
	return data;
}

/**
 * §5.7 row 1: neither the page nor the Results pane's own scroller scrolls sideways (soft, so a
 * run reports every size).
 */
async function noSidewaysScroll(page: Page, where: string) {
	const pageWidth = await page.evaluate(() => ({
		scrollWidth: document.documentElement.scrollWidth,
		innerWidth: window.innerWidth
	}));
	expect
		.soft(pageWidth.scrollWidth, `the page's width, ${where}`)
		.toBeLessThanOrEqual(pageWidth.innerWidth);
	const scroller = await resultsScroller(page);
	expect.soft(scroller, `the Results pane's scroller, ${where}`).not.toBeNull();
	if (scroller) {
		expect
			.soft(scroller.scrollWidth, `the width the Results pane's scroller holds, ${where}`)
			.toBeLessThanOrEqual(scroller.clientWidth);
	}
}

const sizeOf = (page: Page) => {
	const v = page.viewportSize()!;
	return `${v.width}x${v.height}`;
};

// ---- S1: the pump chart (§9 S1) -----------------------------------------------------------------

/**
 * §5.7 row 2: the pump chart's Show data table at most this far below its canvas, measured idle
 * after the requests; at 320×640 no budget (§5.7: the sideways, nav and outline checks only).
 */
/**
 * What Chromium's `<select>` keeps for itself beyond the author's padding: its inner start padding
 * and its arrow. Measured in this Chromium at 16 px by comparing a select's text with the same
 * select 80 px wider, pixel for pixel: names of 69, 237 and 276 px drew whole from 18 or 19 px
 * more than text and padding, with `pr-8` or `pr-3` alike.
 */
const MENULIST_INNER = 20;

const SHOW_TABLE_BELOW_CANVAS: Readonly<Record<string, number>> = {
	'1280x800': 300,
	'390x844': 400
};

/**
 * The owner's answer B5 (2026-11-28; docs/proposals/loose-ends.md OW-5, option B): the layout
 * below the pump chart is accepted as built, with a height budget for the pump card, so that it
 * cannot grow unnoticed. Held where §15 item 44 measured its growth: the one-off at its defaults
 * (two pumps, Design checks on, so four toggle chips, on two rows and on three at 320×640; the
 * Pumps together card closed), the area below the pump canvas, which is the pump card below its
 * canvas, the 16 px between the two cards and the closed card (1,096, 1,308 and 1,488 px after
 * S1). At most this: today's height in this container, 1,072, 1,268 and 1,464 px (the pump
 * card's own part 958, 1,138 and 1,318), with no margin, so a card 20 px taller fails at every
 * size; the file's + 10 % would let 107 to 146 px through. The text is in the system fonts (TSD
 * §2.1), so another machine draws it at another height: CI's Chromium drew the same code 16, 48
 * and 32 px shorter (1,056, 1,220 and 1,432 px, the run on da43e96), so the budget holds there,
 * and a growth smaller than that passes CI and fails here. A change that rightly makes the card
 * taller raises the budget on purpose, with its measurement.
 */
const BELOW_PUMP_CANVAS: Readonly<Record<string, Readonly<Record<string, number>>>> = {
	// The reading block (owner, 2026-12-20) drew the one-off 36 px taller at 1280×800 in CI (1,056 to
	// 1,092 px; shorter on the phones, 1,200 and 1,360) on 051ea9c: its desktop budget is CI's
	// 1,092 plus the 16 px this container drew above CI before, with no margin.
	'1-one-off': { '1280x800': 1_108, '390x844': 1_268, '320x640': 1_464 }
};

/** B5's budget at the size shown, in a view that has one (soft, so a run reports every size). */
function pumpCardPart(
	page: Page,
	view: string,
	where: string,
	data: Awaited<ReturnType<typeof measure>>
) {
	const budget = BELOW_PUMP_CANVAS[view]?.[sizeOf(page)];
	if (budget === undefined) return;
	console.log(
		`${where}: ${data.belowChartHeightPx} px below the pump canvas, the pump card's part ` +
			`${data.pumpChartBelowCanvasPx} (budget ${budget})`
	);
	expect
		.soft(data.belowChartHeightPx, `the area below the pump canvas, the card closed, ${where}`)
		.toBeLessThanOrEqual(budget);
}

/** On screen at a size of its own: not hidden, and not sr-only's 1 px box, which toBeVisible accepts. */
async function seenBox(locator: Locator): Promise<boolean> {
	return locator.evaluate((el) => {
		const r = el.getBoundingClientRect();
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			r.width > 1 &&
			r.height > 1
		);
	});
}

/**
 * A line on screen as text: seenBox's test, no `.sr-only` element at or above it, and at least a
 * 12 px line tall (pumps-results-layout.md §9 S4 "New lines … visible"; S4 review MUT-01, MUT-02).
 */
async function seenLine(locator: Locator): Promise<boolean> {
	return locator.evaluate((el) => {
		const r = el.getBoundingClientRect();
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			!el.closest('.sr-only') &&
			r.width > 1 &&
			r.height >= 12
		);
	});
}

const pumpFigure = (page: Page) =>
	resultsView(page, 'Pumps').then((tab) =>
		tab.getByRole('figure', { name: /^Pump and system curves/ })
	);

/**
 * The pump chart's part of S1, at the size shown (soft, so a run reports every check): its
 * budget, the tab's outline down to the Pumps together card (§7: h3 Results per pump, h3 Pump
 * chart, h4 Other cases on the pump chart), the containers (§5.5: none above a "Fields shown in …"
 * group, whose sheet is fixed on a phone) and its two live lines at rest (§7 Live regions).
 */
async function pumpChartPart(page: Page, where: string) {
	const size = sizeOf(page);
	const figure = await pumpFigure(page);
	const budget = SHOW_TABLE_BELOW_CANVAS[size];
	if (budget !== undefined) {
		const canvas = await figure.getByRole('img').boundingBox();
		const toggle = await figure
			.getByRole('button', { name: /^(Show|Hide) data table of the pump chart$/ })
			.boundingBox();
		expect.soft(canvas && toggle, `the canvas and Show data table drawn, ${where}`).toBeTruthy();
		if (canvas && toggle) {
			const below = Math.round(toggle.y - (canvas.y + canvas.height));
			console.log(`${where}: Show data table ${below} px below the pump canvas (budget ${budget})`);
			expect
				.soft(below, `Show data table below the pump canvas, ${where}`)
				.toBeLessThanOrEqual(budget);
		}
	}

	const read = await page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Results"]')!;
		const tab = [...pane.querySelectorAll('[role="tabpanel"]')].find(
			(p) => !(p as HTMLElement).hidden
		)!;
		const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
		const card = tab.querySelector('[data-pumps-together]');
		const headings = [...tab.querySelectorAll('h1,h2,h3,h4,h5,h6')]
			.filter((h) => h.checkVisibility() && h.getBoundingClientRect().height > 1)
			.map((h) => ({
				level: Number(h.tagName[1]),
				text: squash(h.textContent),
				inCard: !!card && card.contains(h)
			}));
		const containers: string[] = [];
		const groups = [...document.querySelectorAll('[role="group"][aria-label^="Fields shown in"]')];
		for (const group of groups) {
			for (let e = group.parentElement; e; e = e.parentElement) {
				const type = getComputedStyle(e).containerType;
				if (type !== 'normal') {
					containers.push(
						`${group.getAttribute('aria-label')}: <${e.tagName.toLowerCase()} class="${e.className}"> ${type}`
					);
				}
			}
		}
		const figure = [...tab.querySelectorAll('figure')].find((f) =>
			squash(f.querySelector(':scope > figcaption')?.textContent).startsWith(
				'Pump and system curves'
			)
		)!;
		const lines = [
			figure.querySelector('[data-pump-strip] [aria-live]'),
			figure.querySelector('[data-overlay-state]')
		]
			.filter((l): l is Element => l !== null)
			.map((l) => ({
				id: l.id,
				live: l.getAttribute('aria-live'),
				atomic: l.getAttribute('aria-atomic'),
				role: l.getAttribute('role'),
				text: squash(l.textContent),
				busyAncestor: !!l.parentElement?.closest('[aria-busy="true"]'),
				buttons: l.querySelectorAll('button').length
			}));
		// What §5.3 keeps visible, on screen at this size: not hidden and not a 1 px visually hidden
		// box (toBeVisible accepts sr-only's): the notes about the values and the strip's plain
		// lines (§10 Words on screen), the select's cost sentence, an off case's note, the cap and
		// the overlay's cost (§6.4 item 8).
		const seen = (el: Element) => {
			const r = el.getBoundingClientRect();
			return (
				el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
				r.width > 1 &&
				r.height > 1
			);
		};
		const select = tab.querySelector('select[aria-labelledby][aria-describedby]');
		const kept = [
			...figure.querySelectorAll('[data-pump-notes] p, [data-pump-strip] p'),
			document.getElementById(select?.getAttribute('aria-describedby') ?? ''),
			...figure.querySelectorAll('[data-pump-others] fieldset p, [id$="-overlay-hint"]')
		].filter((el): el is Element => el !== null);
		const unseen = kept.filter((el) => !seen(el)).map((el) => squash(el.textContent));
		return {
			headings,
			groups: groups.length,
			containers,
			lines,
			kept: kept.length,
			unseen,
			scenarios: !!figure.querySelector('[data-pump-others]'),
			// The card's group curve keeps its status until S3 (§10 S3); the pump chart has none.
			statuses: figure.querySelectorAll('[role="status"]').length
		};
	});

	// The outline down to the card, in order: the pump chart's part (§7).
	const before = read.headings.filter((h) => !h.inCard);
	expect
		.soft(before, `the headings above the Pumps together card, ${where}`)
		.toEqual([
			{ level: 3, text: 'Results per pump', inCard: false },
			{ level: 3, text: 'Pump chart', inCard: false },
			...(read.scenarios
				? [{ level: 4, text: 'Other cases on the pump chart', inCard: false }]
				: [])
		]);
	const next = read.headings[before.length];
	expect.soft(next?.level, `the card's heading next, ${where}`).toBe(3);
	expect.soft(next?.text ?? '', `the card's heading next, ${where}`).toMatch(/^Pumps together/);

	// §5.5: no container above a "Fields shown in …" group (a phone's sheet is fixed).
	expect.soft(read.groups, `"Fields shown in …" groups, ${where}`).toBeGreaterThan(0);
	expect
		.soft(read.containers, `containers above a "Fields shown in …" group, ${where}`)
		.toEqual([]);

	// The live lines, at rest: there, polite, never a status, never busy, holding no button.
	expect
		.soft(read.lines.length, `the pump chart's live lines, ${where}`)
		.toBe(read.scenarios ? 2 : 1);
	for (const line of read.lines) {
		expect.soft(line, `the live line ${line.id || 'of the other cases'}, ${where}`).toEqual({
			id: line.id,
			live: 'polite',
			atomic: 'true',
			role: null,
			text: '',
			busyAncestor: false,
			buttons: 0
		});
	}
	expect.soft(read.statuses, `role=status in the pump chart, ${where}`).toBe(0);

	// Kept visible (§5.3, §6.4 item 8, §10 Words on screen): each at a size of its own.
	expect.soft(read.kept, `the pump chart's notes and hints read, ${where}`).toBeGreaterThan(2);
	expect.soft(read.unseen, `the pump chart's notes and hints out of sight, ${where}`).toEqual([]);

	// §5.3 item 2 (§15 item 17): the select shows each pump's whole name, since a name's end can be
	// the only part that tells two pumps apart ("Condenser water pump CWP-1" to "… CWP-6"). Its
	// text box is its width less its padding and less what Chromium's own select keeps beyond the
	// author's padding (MENULIST_INNER, measured), against the longest name in its own font. At
	// 320×640 no row holds the condenser's names: there the select takes the row's whole width.
	const select = await page.evaluate((inner) => {
		const el = document.querySelector<HTMLSelectElement>('[data-pump-chart] select');
		if (!el) return null;
		const css = getComputedStyle(el);
		const context = document.createElement('canvas').getContext('2d')!;
		context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
		const longest = [...el.options].reduce(
			(widest, option) => {
				const width = context.measureText(option.text).width;
				return width > widest.width ? { name: option.text, width } : widest;
			},
			{ name: '', width: 0 }
		);
		const padding = parseFloat(css.paddingLeft) + parseFloat(css.paddingRight);
		return {
			name: longest.name,
			text: Math.ceil(longest.width),
			room: Math.floor(el.clientWidth - padding - inner),
			width: Math.round(el.getBoundingClientRect().width),
			row: Math.round(el.parentElement!.getBoundingClientRect().width)
		};
	}, MENULIST_INNER);
	if (select && size === '320x640') {
		expect.soft(select.width, `the Pump chart select's width, ${where}`).toBe(select.row);
	} else if (select) {
		expect
			.soft(select.room, `room in the Pump chart select for "${select.name}", ${where}`)
			.toBeGreaterThanOrEqual(select.text);
	}
}

// ---- S2: the card's sections and the section nav (§9 S2) -----------------------------------------

/**
 * §5.7 row 3: the group chart's Show data table at most this far below its canvas, measured idle
 * after the requests, with the card open; at 320×640 no budget (§5.7: the sideways, nav and
 * outline checks only).
 */
const GROUP_SHOW_TABLE_BELOW_CANVAS: Readonly<Record<string, number>> = {
	'1280x800': 600,
	'390x844': 900
};

/** §5.7 row 6 and §7's outline below the pump canvas, as S2 builds it (§15). */
const OUTLINE_CARD_CLOSED = [
	{ level: 4, text: 'Other cases on the pump chart' },
	{ level: 3, text: expect.stringMatching(/^Pumps together/) }
];
const OUTLINE_CARD_OPEN = [
	{ level: 4, text: 'Other cases on the pump chart' },
	{ level: 3, text: 'Pumps together' },
	{ level: 4, text: 'Station' },
	{ level: 4, text: 'Group chart' },
	{ level: 5, text: 'Other cases on the group chart' },
	{ level: 4, text: 'Add cases' },
	{ level: 4, text: 'Running combinations' },
	{ level: 5, text: 'Extremes over these cases (current results)' }
];

/** The section nav and its pane as laid out (viewport px), and the element with the focus. */
function readNav() {
	const pane = document.querySelector('section[aria-label="Results"]')!;
	const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
	let scroller: HTMLElement | null = null;
	for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
			scroller = e as HTMLElement;
			break;
		}
	}
	const nav = document.querySelector<HTMLElement>('[data-pumps-nav]')!;
	const toolbar = nav.querySelector<HTMLElement>('[role="toolbar"]')!;
	const figure = [...pane.querySelectorAll('figure')].find((f) =>
		(f.querySelector(':scope > figcaption')?.textContent ?? '')
			.trim()
			.startsWith('Pump and system curves')
	)!;
	const canvas = figure.querySelector('[role="img"]')!.getBoundingClientRect();
	const s = scroller!.getBoundingClientRect();
	const n = nav.getBoundingClientRect();
	const t = toolbar.getBoundingClientRect();
	const a = document.activeElement as HTMLElement | null;
	const ar = a?.getBoundingClientRect();
	const here = toolbar.querySelector('[aria-current="location"]')?.getBoundingClientRect();
	return {
		pinned: nav.hasAttribute('data-pinned'),
		position: getComputedStyle(nav).position,
		navTop: n.top,
		navBottom: n.bottom,
		navHeight: n.height,
		scrollerTop: s.top + scroller!.clientTop,
		scrollerBottom: s.top + scroller!.clientTop + scroller!.clientHeight,
		scrollerLeft: s.left + scroller!.clientLeft,
		scrollerRight: s.left + scroller!.clientLeft + scroller!.clientWidth,
		innerWidth: window.innerWidth,
		innerHeight: window.innerHeight,
		// The toolbar's row as it clips (its client box), and the current button in it.
		toolbarLeft: t.left + toolbar.clientLeft,
		toolbarRight: t.left + toolbar.clientLeft + toolbar.clientWidth,
		current: here ? { left: here.left, right: here.right } : null,
		clientHeight: scroller!.clientHeight,
		scrollTop: scroller!.scrollTop,
		scrollMax: scroller!.scrollHeight - scroller!.clientHeight,
		scrollPadding: getComputedStyle(scroller!).scrollPaddingTop,
		canvasTop: canvas.top,
		canvasBottom: canvas.bottom,
		buttons: [...toolbar.querySelectorAll<HTMLElement>('button')].map((b) => ({
			// Its accessible name: a marked button's aria-label (§5.4 Marks), else its words.
			name: b.getAttribute('aria-label') ?? (b.textContent ?? '').trim(),
			stop: b.tabIndex === 0,
			current: b.getAttribute('aria-current')
		})),
		active: a
			? {
					tag: a.tagName,
					text: (a.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 80),
					name: a.getAttribute('aria-label') ?? (a.textContent ?? '').replace(/\s+/g, ' ').trim(),
					inNav: nav.contains(a),
					top: ar!.top,
					bottom: ar!.bottom,
					left: ar!.left,
					right: ar!.right,
					height: ar!.height
				}
			: null
	};
}

type NavState = ReturnType<typeof readNav>;

/** Two animation frames: an observer's callback after a scroll has run (S2 review KBD-2). */
const frames = (page: Page) =>
	page.evaluate(
		() =>
			new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done())))
	);

/**
 * The pane's scroll and the nav's row at rest: neither has moved for ten frames (a press's
 * smooth scroll, the row's keep-in-view), at most 10 s.
 */
async function scrollStops(page: Page) {
	await page.evaluate(
		() =>
			new Promise<void>((done) => {
				const pane = document.querySelector('section[aria-label="Results"]')!;
				const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
				let scroller: HTMLElement | null = null;
				for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
					if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
						scroller = e as HTMLElement;
						break;
					}
				}
				const toolbar = document.querySelector<HTMLElement>('[data-pumps-nav] [role="toolbar"]')!;
				let last = '';
				let same = 0;
				let n = 0;
				const step = () => {
					const now = `${scroller!.scrollTop} ${toolbar.scrollLeft}`;
					same = now === last ? same + 1 : 0;
					last = now;
					if (same >= 10 || ++n > 600) done();
					else requestAnimationFrame(step);
				};
				requestAnimationFrame(step);
			})
	);
}

/**
 * The page itself never scrolls (§5.4 Place: only under `short:` does the workspace scroll as one
 * page; S2 review KBD-1, TS-05): the document no taller than the viewport, not scrolled, the
 * header at its top (soft).
 */
async function pageStill(page: Page, where: string) {
	const p = await page.evaluate(() => ({
		scrollY: window.scrollY,
		scrollHeight: document.documentElement.scrollHeight,
		innerHeight: window.innerHeight,
		// The banner: the header outside main and the sections (the app's, with Solve).
		bannerTop: [...document.querySelectorAll('header')]
			.find((h) => !h.parentElement?.closest('main, section, article, aside, nav'))!
			.getBoundingClientRect().top
	}));
	expect.soft(p.scrollHeight, `the page's height, ${where}`).toBeLessThanOrEqual(p.innerHeight);
	expect.soft(p.scrollY, `the page's scroll, ${where}`).toBe(0);
	expect.soft(p.bannerTop, `the header's top, ${where}`).toBe(0);
}

/** As pageStill, and a wheel over the header scrolls nothing either (S2 review TS-05). */
async function pageHolds(page: Page, where: string) {
	await pageStill(page, where);
	const banner = (await page.getByRole('banner').boundingBox())!;
	await page.mouse.move(banner.x + banner.width / 2, banner.y + banner.height / 2);
	await page.mouse.wheel(0, 1500);
	await page.waitForTimeout(300);
	await pageStill(page, `${where}, after a wheel over the header`);
	await page.mouse.move(1, 1);
}

/**
 * The focused element in sight (§5.4 Focus never hidden, WCAG 2.4.11; S2 review): a box of its
 * own inside the pane's visible area and the viewport and, for a button of the nav, inside the
 * row that clips it.
 */
function focusInSight(s: NavState, what: string) {
	const a = s.active;
	const soft = expect.configure({ soft: true });
	soft(a && a.height > 1, `${what}: a focused box`).toBe(true);
	if (!a) return;
	const top = Math.max(s.scrollerTop, 0);
	const bottom = Math.min(s.scrollerBottom, s.innerHeight);
	soft(
		a.top,
		`${what}: the focus's top in the pane's view and the viewport`
	).toBeGreaterThanOrEqual(top - 0.5);
	soft(
		a.bottom,
		`${what}: the focus's bottom in the pane's view and the viewport`
	).toBeLessThanOrEqual(bottom + 0.5);
	soft(a.left >= Math.max(s.scrollerLeft, 0) - 0.5, `${what}: the focus's left in sight`).toBe(
		true
	);
	soft(
		a.right <= Math.min(s.scrollerRight, s.innerWidth) + 0.5,
		`${what}: the focus's right in sight`
	).toBe(true);
	if (a.inNav) {
		soft(
			a.left >= s.toolbarLeft - 0.5 && a.right <= s.toolbarRight + 0.5,
			`${what}: the focused button inside the row (${Math.round(a.left)} to ${Math.round(a.right)} in ${Math.round(s.toolbarLeft)} to ${Math.round(s.toolbarRight)})`
		).toBe(true);
	}
}

/**
 * Where the pane says you are (§5.4 Where you are), read from the targets given in document order
 * (the sections' targets, as their presses focused them): the last whose top is at or above the
 * line under the nav (the pane's top, the nav's height, the targets' 0.5 rem and 1 px for
 * rounding), else the first; and whether each is on screen in the pane.
 */
function sectionsPassed(targets: Element[]) {
	const pane = document.querySelector('section[aria-label="Results"]')!;
	const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
	let scroller: HTMLElement | null = null;
	for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
			scroller = e as HTMLElement;
			break;
		}
	}
	const box = scroller!.getBoundingClientRect();
	const top = Math.max(box.top + scroller!.clientTop, 0);
	const bottom = Math.min(box.top + scroller!.clientTop + scroller!.clientHeight, innerHeight);
	const nav = document.querySelector('[data-pumps-nav]')!.getBoundingClientRect().height;
	const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
	const line = top + nav + rem / 2 + 1;
	const boxes = targets.map((t) => t.getBoundingClientRect());
	let passed = 0;
	boxes.forEach((b, i) => {
		if (b.top <= line) passed = i;
	});
	return {
		passed,
		line,
		bottom,
		tops: boxes.map((b) => Math.round(b.top)),
		onScreen: boxes.map((b) => b.top < bottom && b.bottom > top)
	};
}

/** Scroll the Results pane's scroller by `by` px (or to `to`), and let its observers run. */
async function scrollPane(page: Page, move: { by?: number; to?: number }) {
	await page.evaluate((m) => {
		const pane = document.querySelector('section[aria-label="Results"]')!;
		const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
		for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
			if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
				e.scrollTop = m.to ?? e.scrollTop + (m.by ?? 0);
				return;
			}
		}
	}, move);
	await page.waitForTimeout(150);
}

/**
 * The section nav's part of S2 at the size shown (§5.4, §5.7, §10 The nav; soft, so a run reports
 * every check): the group chart's budget; the outline below the pump canvas; one Tab stop and a
 * ring the row never clips; pinned only once the pump canvas has scrolled out, at the pane's top,
 * at most 15 % of it, and the canvas whole under the tab's top at 1280×800; each press, by the
 * keyboard, lands on its target under the nav, uncovered, without motion when reduced motion is
 * asked for, the link untouched; `aria-current` follows the scroll; Tab and Shift+Tab through the
 * card never put the focus under the pinned nav; and "Back to the sections" gives the nav's
 * current button the focus.
 */
async function navPart(page: Page, where: string) {
	const soft = expect.configure({ soft: true });
	const size = sizeOf(page);
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const nav = tab.getByRole('navigation', { name: 'Pumps view sections' });
	const toolbar = nav.getByRole('toolbar', { name: 'Go to' });
	await soft(toolbar, `the section nav's toolbar, ${where}`).toHaveAttribute(
		'aria-orientation',
		'horizontal'
	);
	// Its lead word seen, a box of its own, not sr-only's 1 px (§5.4 Markup: "a visible lead word").
	soft(
		await seenBox(nav.getByText('Go to', { exact: true })),
		`the nav's lead word "Go to" seen, ${where}`
	).toBe(true);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	const open = (await toggle.getAttribute('aria-expanded')) === 'true';
	const hash = await page.evaluate(() => location.hash);

	// §5.7 row 3: the group canvas to its Show data table, with the card open.
	const budget = GROUP_SHOW_TABLE_BELOW_CANVAS[size];
	if (open && budget !== undefined) {
		const figure = card.getByRole('figure');
		const canvas = await figure.getByRole('img').boundingBox();
		const button = await figure
			.getByRole('button', { name: /^(Show|Hide) data table of the group chart$/ })
			.boundingBox();
		soft(canvas && button, `the group canvas and its Show data table, ${where}`).toBeTruthy();
		if (canvas && button) {
			const below = Math.round(button.y - (canvas.y + canvas.height));
			console.log(
				`${where}: group Show data table ${below} px below its canvas (budget ${budget})`
			);
			soft(
				below,
				`the group chart's Show data table below its canvas, ${where}`
			).toBeLessThanOrEqual(budget);
		}
	}

	// §5.7 row 6, §7: the outline below the pump canvas, in order; the nav holds no heading.
	const outline = await page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Results"]')!;
		const panel = [...pane.querySelectorAll('[role="tabpanel"]')].find(
			(p) => !(p as HTMLElement).hidden
		)!;
		const figure = [...panel.querySelectorAll('figure')].find((f) =>
			(f.querySelector(':scope > figcaption')?.textContent ?? '')
				.trim()
				.startsWith('Pump and system curves')
		)!;
		const base = figure.querySelector('[role="img"]')!.getBoundingClientRect().bottom;
		return [...panel.querySelectorAll('h1,h2,h3,h4,h5,h6')]
			.filter(
				(h) =>
					h.checkVisibility() &&
					h.getBoundingClientRect().height > 1 &&
					h.getBoundingClientRect().top >= base - 0.5
			)
			.map((h) => ({
				level: Number(h.tagName[1]),
				text: (h.textContent ?? '').replace(/\s+/g, ' ').trim()
			}));
	});
	soft(outline, `the headings below the pump canvas, ${where}`).toEqual(
		open ? OUTLINE_CARD_OPEN : OUTLINE_CARD_CLOSED
	);
	expect
		.soft(await nav.locator('h1,h2,h3,h4,h5,h6').count(), `headings in the nav, ${where}`)
		.toBe(0);

	// One Tab stop (§5.4): from the Pumps view's tab, Tab lands in the toolbar, once.
	await scrollPane(page, { to: 0 });
	await resultsPane(page).getByRole('tab', { name: 'Pumps', exact: true }).focus();
	await page.keyboard.press('Tab');
	let state = await page.evaluate(readNav);
	soft(state.active?.inNav, `Tab from the view's tab lands in the nav, ${where}`).toBe(true);
	soft(state.buttons.filter((b) => b.stop).length, `the nav's Tab stops, ${where}`).toBe(1);
	// Its ring (2 px at a 2 px offset) whole inside the row, which clips (§5.4 One shared component).
	const ring = await page.evaluate(() => {
		const a = document.activeElement as HTMLElement;
		const row = a.closest('[role="toolbar"]') as HTMLElement;
		const r = a.getBoundingClientRect();
		const box = row.getBoundingClientRect();
		const style = getComputedStyle(a);
		return {
			outline: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0,
			reach: parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset),
			top: r.top - box.top - row.clientTop,
			bottom: box.top + row.clientTop + row.clientHeight - r.bottom
		};
	});
	soft(ring.outline, `the focused button's ring drawn, ${where}`).toBe(true);
	soft(ring.top, `room above the ring in the row, ${where}`).toBeGreaterThanOrEqual(ring.reach);
	soft(ring.bottom, `room below the ring in the row, ${where}`).toBeGreaterThanOrEqual(ring.reach);
	await page.keyboard.press('Tab');
	state = await page.evaluate(readNav);
	soft(state.active?.inNav, `a second Tab leaves the nav, ${where}`).toBe(false);

	// Pinned only once the pump canvas has scrolled out (§5.4 Place): at the tab's top static;
	// the canvas 2 px in view, static; 2 px out, pinned at the pane's top, ≤ 15 % of its height.
	await scrollPane(page, { to: 0 });
	state = await page.evaluate(readNav);
	soft(state.pinned, `the nav at the tab's top, ${where}`).toBe(false);
	soft(state.position, `the nav at the tab's top, ${where}`).toBe('static');
	await scrollPane(page, { by: state.canvasBottom - state.scrollerTop - 2 });
	state = await page.evaluate(readNav);
	soft(state.pinned, `the nav with the canvas's last 2 px in view, ${where}`).toBe(false);
	await scrollPane(page, { by: 4 });
	state = await page.evaluate(readNav);
	const share = state.navHeight / state.clientHeight;
	console.log(
		`${where}: the nav ${Math.round(state.navHeight)} px, ${(share * 100).toFixed(1)} % of a ${state.clientHeight} px pane, pinned ${state.pinned}`
	);
	soft(share, `the nav's share of the pane, ${where}`).toBeLessThanOrEqual(0.15);
	soft(state.pinned, `the nav with the canvas scrolled out, ${where}`).toBe(true);
	soft(state.position, `the nav with the canvas scrolled out, ${where}`).toBe('sticky');
	soft(
		Math.abs(state.navTop - state.scrollerTop),
		`the pinned nav at the pane's top, ${where}`
	).toBeLessThan(1);
	// Its height and 0.5 rem: a focus ring and a scroll's rounding never reach under it.
	soft(state.scrollPadding, `the pane's scroll padding while pinned, ${where}`).toBe(
		`${state.navHeight + 8}px`
	);
	if (size === '1280x800') {
		// §5.7: the canvas whole under the tab's top, the nav not over it (F12).
		await scrollPane(page, { by: state.canvasTop - state.scrollerTop });
		state = await page.evaluate(readNav);
		soft(state.pinned, `the nav over the whole canvas, ${where}`).toBe(false);
		soft(state.canvasBottom, `the canvas's bottom in the pane, ${where}`).toBeLessThanOrEqual(
			state.scrollerBottom
		);
	}

	// Each press, by the keyboard (§5.4 A press): the focus on its target, 0.5 rem under the nav
	// (pinned) or the pane's top (static), unless the pane cannot scroll that far; no motion.
	await page.emulateMedia({ reducedMotion: 'reduce' });
	const names = state.buttons.map((b) => b.name);
	/** Each button's target, as its press focused it, in the buttons' order. */
	const targets: JSHandle<Element>[] = [];
	for (const name of names) {
		await toolbar.getByRole('button', { name, exact: true }).press('Enter');
		const animations = await page.evaluate(() => document.getAnimations().length);
		// The nav's state once the canvas's observer has run, two frames after the scroll (S2
		// review KBD-2: read at once, it was sometimes the state before the press; and a press back
		// to the pump chart unpins the nav a frame after the jump, so a read in between took it
		// still pinned over a target already at the pane's top).
		await frames(page);
		const pressed = await page.evaluate(() => {
			const n = document.querySelector('[data-pumps-nav]')!;
			return {
				nav: { pinned: n.hasAttribute('data-pinned'), bottom: n.getBoundingClientRect().bottom }
			};
		});
		state = await page.evaluate(readNav);
		const label = name.split(',')[0]!;
		const top = state.active ? state.active.top : NaN;
		const edge = pressed.nav.pinned ? pressed.nav.bottom : state.scrollerTop;
		const atEnd = state.scrollTop >= state.scrollMax - 1;
		soft(animations, `animations after pressing ${label}, ${where}`).toBe(0);
		soft(state.active?.inNav, `the focus after pressing ${label}, ${where}`).toBe(false);
		soft(state.active?.text ?? '', `the focus after pressing ${label}, ${where}`).toMatch(
			label === 'Per pump' ? /^Results per pump/ : new RegExp(`^${label}`)
		);
		if (atEnd) {
			soft(top, `${label}'s target below the nav, ${where}`).toBeGreaterThanOrEqual(edge - 0.5);
		} else {
			soft(Math.round(top - edge), `${label}'s target under the nav, ${where}`).toBe(8);
		}
		soft(state.active!.bottom, `${label}'s target in the pane, ${where}`).toBeLessThanOrEqual(
			state.scrollerBottom + 0.5
		);
		soft(
			state.buttons.find((b) => b.current === 'location')?.name,
			`aria-current after pressing ${label}, ${where}`
		).toBe(name);
		soft(
			await page.evaluate(() => location.hash),
			`the link after pressing ${label}, ${where}`
		).toBe(hash);
		focusInSight(state, `after pressing ${label}, ${where}`);
		await pageStill(page, `after pressing ${label}, ${where}`);

		// Then 150 px back up: aria-current follows, to the section passed last, unless the pane
		// stopped at its end with the target short of the line and it is still on screen (§5.4
		// Where you are; S2 check NAV2-LEAVE: a target at rest on the observer's edge left it
		// unseen, and the section pressed stayed current). Then back where the press left it.
		targets.push(await page.evaluateHandle(() => document.activeElement!));
		const i = targets.length - 1;
		const landed = await page.evaluate(sectionsPassed, targets);
		await scrollPane(page, { by: -150 });
		await frames(page);
		const up = await page.evaluate(sectionsPassed, targets);
		const held = landed.passed < i && up.onScreen[i]!;
		soft(
			(await page.evaluate(readNav)).buttons.find((b) => b.current === 'location')?.name,
			`aria-current 150 px back up after pressing ${label} (tops ${up.tops.join(', ')}, the line at ${Math.round(up.line)}), ${where}`
		).toBe(names[held ? i : up.passed]);
		await scrollPane(page, { to: state.scrollTop });
	}

	// Each press from the tab's top, the nav static, with motion (the default): the target lands
	// as it does from the pinned nav, 0.5 rem under it, and once the scroll has stopped the button
	// pressed is current (S2 review TS-01, NAV-2).
	await page.emulateMedia({ reducedMotion: 'no-preference' });
	for (const name of names) {
		await scrollPane(page, { to: 0 });
		await toolbar.getByRole('button', { name, exact: true }).press('Enter');
		await scrollStops(page);
		state = await page.evaluate(readNav);
		const label = `${name.split(',')[0]!} from the tab's top`;
		const top = state.active ? state.active.top : NaN;
		const edge = state.pinned ? state.navBottom : state.scrollerTop;
		soft(state.active?.text ?? '', `the focus after pressing ${label}, ${where}`).toMatch(
			name.startsWith('Per pump') ? /^Results per pump/ : new RegExp(`^${name.split(',')[0]}`)
		);
		if (state.scrollTop >= state.scrollMax - 1) {
			soft(top, `${label}'s target below the nav, ${where}`).toBeGreaterThanOrEqual(edge - 0.5);
		} else {
			soft(Math.round(top - edge), `${label}'s target under the nav, ${where}`).toBe(8);
		}
		soft(
			state.buttons.find((b) => b.current === 'location')?.name,
			`aria-current once the scroll has stopped, after pressing ${label}, ${where}`
		).toBe(name);
		focusInSight(state, `after pressing ${label}, ${where}`);
		await pageStill(page, `after pressing ${label}, ${where}`);
	}

	// A press cut short (S2 check NAV2-STUCK): the last button pressed from the tab's top, with
	// motion, then Home, or the scrollbar dragged back to where the press began (an instant
	// scroll), while its scroll runs and its target is still below the pane. Later the user's own
	// scroll brings the target in from below, 60 px above the pane's foot and then 100 px further:
	// aria-current is the section passed last, never the target before it is passed.
	const last = names.at(-1)!;
	for (const cut of ['Home', 'a drag'] as const) {
		let below = false;
		// The cut must come while the target is below the pane: tried again if the press was
		// quicker (at most three times).
		for (let attempt = 0; attempt < 3 && !below; attempt++) {
			await scrollPane(page, { to: 0 });
			await toolbar.getByRole('button', { name: last, exact: true }).press('Enter');
			below = await page.evaluate(
				([target, drag]) =>
					new Promise<boolean>((done) => {
						const pane = document.querySelector('section[aria-label="Results"]')!;
						const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
						let scroller: HTMLElement | null = null;
						for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
							if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
								scroller = e as HTMLElement;
								break;
							}
						}
						const s = scroller!;
						const from = s.scrollTop;
						let n = 0;
						// 200 px into the press's scroll (or its end, or 10 s), then the cut.
						const step = () => {
							if (s.scrollTop < from + 200 && ++n < 600) {
								requestAnimationFrame(step);
								return;
							}
							const box = s.getBoundingClientRect();
							const bottom = Math.min(box.top + s.clientTop + s.clientHeight, innerHeight);
							const out = target.getBoundingClientRect().top >= bottom;
							if (drag) s.scrollTop = from;
							done(out);
						};
						requestAnimationFrame(step);
					}),
				[targets.at(-1)!, cut === 'a drag'] as const
			);
			if (cut === 'Home') await page.keyboard.press('Home');
			await scrollStops(page);
			await frames(page);
		}
		soft(
			below,
			`the press of ${last} cut short (${cut}) while its target was below the pane, ${where}`
		).toBe(true);
		for (const [step, by] of [
			['60 px above the pane’s foot', null],
			['100 px further', 100]
		] as const) {
			const at = await page.evaluate(sectionsPassed, targets);
			await scrollPane(page, { by: by ?? at.tops.at(-1)! - (at.bottom - 60) });
			await frames(page);
			const now = await page.evaluate(sectionsPassed, targets);
			soft(
				(await page.evaluate(readNav)).buttons.find((b) => b.current === 'location')?.name,
				`aria-current, ${last} pressed and cut short (${cut}), then scrolled in to ${step} (tops ${now.tops.join(', ')}, the line at ${Math.round(now.line)}), ${where}`
			).toBe(names[now.passed]);
		}
	}
	await page.emulateMedia({ reducedMotion: 'reduce' });

	if (open) {
		// aria-current follows the scroll (§5.4 Where you are): each heading brought under the nav.
		for (const heading of ['Station', 'Group chart', 'Running combinations']) {
			const top = await card
				.getByRole('heading', { name: heading, exact: true })
				.evaluate((h) => h.getBoundingClientRect().top);
			state = await page.evaluate(readNav);
			await scrollPane(page, { by: top - state.scrollerTop - state.navHeight - 4 });
			await soft
				.poll(
					async () =>
						(await page.evaluate(readNav)).buttons
							.find((b) => b.current === 'location')
							?.name.split(',')[0],
					{ message: `aria-current scrolled to ${heading}, ${where}`, timeout: 3000 }
				)
				.toBe(heading);
			// The row scrolls to keep it in view (§5.4 Where you are; S2 review TS-07).
			await frames(page);
			state = await page.evaluate(readNav);
			soft(
				!!state.current &&
					state.current.left >= state.toolbarLeft - 0.5 &&
					state.current.right <= state.toolbarRight + 0.5,
				`the current button inside the row, scrolled to ${heading}, ${where}`
			).toBe(true);
		}

		// Tab and Shift+Tab through the card, the nav pinned: no focused element meets it (§5.7,
		// WCAG 2.4.11). The toggle first (the nav's Pumps together), then to the card's end.
		await toolbar.getByRole('button', { name: /^Pumps together/ }).press('Enter');
		const covered: string[] = [];
		const tall: string[] = [];
		const check = (s: Awaited<ReturnType<typeof readNav>>, how: string) => {
			if (!s.pinned || !s.active || s.active.inNav || s.active.height < 1) return;
			const seen = `${how} ${s.active.tag} "${s.active.text.slice(0, 40)}" at ${Math.round(s.active.top - s.navBottom)}`;
			if (s.active.height > s.scrollerBottom - s.navBottom) {
				// A box taller than the pane under the nav always meets it: WCAG 2.4.11's own test,
				// some of it in sight below the nav.
				tall.push(seen);
				if (!(s.active.bottom > s.navBottom + 1 && s.active.top < s.scrollerBottom - 1)) {
					covered.push(`${seen} (none of it in sight)`);
				}
			} else if (s.active.bottom + 4 > s.navTop + 0.5 && s.active.top - 4 < s.navBottom - 0.5) {
				// Its ring too: 2 px at a 2 px offset.
				covered.push(seen);
			}
		};
		let steps = 0;
		for (; steps < 300; steps++) {
			await page.keyboard.press('Tab');
			state = await page.evaluate(readNav);
			check(state, 'Tab');
			const last = await page.evaluate(
				() => !!document.activeElement?.closest('[data-back-to-sections]')
			);
			if (last) break;
		}
		soft(steps, `Tab reached "Back to the sections" at the card's end, ${where}`).toBeLessThan(300);
		for (let i = 0; i < 300; i++) {
			await page.keyboard.press('Shift+Tab');
			state = await page.evaluate(readNav);
			check(state, 'Shift+Tab');
			if (await toggle.evaluate((t) => t === document.activeElement)) break;
		}
		soft(covered, `focused elements under the pinned nav, ${where}`).toEqual([]);
		if (tall.length)
			console.log(`${where}: focused boxes taller than the pane: ${tall.join('; ')}`);

		// "Back to the sections" (§5.4 The way back): visible once focused; the nav's current
		// button gets the focus.
		const back = card.getByRole('button', { name: 'Back to the sections' });
		const unshown = await page.evaluate(readNav);
		await back.focus();
		await frames(page);
		const shown = await page.evaluate(readNav);
		soft(await seenBox(back), `"Back to the sections" seen when focused, ${where}`).toBe(true);
		// Shown, it lies over the card's foot (from the end of the card's content, over its
		// padding) and moves nothing: the pane's scroll range is the same, so a press elsewhere
		// that hides it lands where it was aimed (S2 review LAYOUT-1).
		const foot = await back.evaluate((b) => ({
			top: b.getBoundingClientRect().top,
			cardBottom: b.closest('section')!.getBoundingClientRect().bottom
		}));
		soft(
			foot.top >= foot.cardBottom - 16 && foot.top <= foot.cardBottom,
			`"Back to the sections" shown at its card's foot (${Math.round(foot.top - foot.cardBottom)} px from its bottom), ${where}`
		).toBe(true);
		soft(
			shown.scrollMax,
			`the pane's scroll range with "Back to the sections" shown, ${where}`
		).toBe(unshown.scrollMax);
		// The nav's row wheeled back to its start, so the current button is out of its view and
		// the focus must bring it in: the row alone moves.
		await toolbar.evaluate((t) => (t.scrollLeft = 0));
		const before = await page.evaluate(readNav);
		await page.keyboard.press('Enter');
		await frames(page);
		state = await page.evaluate(readNav);
		const focused = state.buttons.find((b) => b.current === 'location');
		soft(state.active?.inNav, `the focus after "Back to the sections", ${where}`).toBe(true);
		soft(state.active?.name, `the focus after "Back to the sections", ${where}`).toBe(
			focused?.name
		);
		// The nav pinned is in sight: the focus scrolls nothing (S2 review TS-02).
		if (before.pinned) {
			soft(state.scrollTop, `the pane after "Back to the sections", the nav pinned, ${where}`).toBe(
				before.scrollTop
			);
		}
		focusInSight(state, `after "Back to the sections", ${where}`);
		await pageStill(page, `after "Back to the sections", ${where}`);
	}

	// The toolbar's keys with the nav pinned (§5.4 One Tab stop, §7; S2 review TS-03, TS-04):
	// End, Home and the arrows move the focus along the row, which brings the button in, and
	// scroll nothing else (the browser's End and Home would take the pane to its ends).
	await scrollPane(page, { to: 0 });
	state = await page.evaluate(readNav);
	await scrollPane(page, { by: state.canvasBottom - state.scrollerTop + 200 });
	await toolbar
		.getByRole('button')
		.first()
		.evaluate((b) => (b as HTMLElement).focus({ preventScroll: true }));
	await frames(page);
	const keyed = await page.evaluate(readNav);
	soft(keyed.pinned, `the nav pinned for its keys, ${where}`).toBe(true);
	const order = keyed.buttons.map((b) => b.name);
	for (const [key, expected] of [
		['End', order.at(-1)],
		['Home', order[0]],
		['ArrowLeft', order.at(-1)],
		['ArrowRight', order[0]],
		['ArrowRight', order[1]]
	] as const) {
		await page.keyboard.press(key);
		await frames(page);
		state = await page.evaluate(readNav);
		soft(state.active?.name, `the focus after ${key} in the toolbar, ${where}`).toBe(expected);
		soft(state.scrollTop, `the pane after ${key} in the toolbar, ${where}`).toBe(keyed.scrollTop);
		focusInSight(state, `after ${key} in the toolbar, ${where}`);
		await pageStill(page, `after ${key} in the toolbar, ${where}`);
	}

	// Static, the nav scrolled out above the pane while the pump canvas is still in view: an
	// arrow key's focus brings it back into view (§5.4 Focus never hidden; S2 review NAV-3).
	await scrollPane(page, { to: 0 });
	await toolbar
		.getByRole('button')
		.first()
		.evaluate((b) => (b as HTMLElement).focus({ preventScroll: true }));
	state = await page.evaluate(readNav);
	await scrollPane(page, { by: state.navBottom - state.scrollerTop + 40 });
	state = await page.evaluate(readNav);
	soft(state.pinned, `the nav scrolled out with the canvas in view, ${where}`).toBe(false);
	soft(state.navBottom, `the nav scrolled out above the pane, ${where}`).toBeLessThan(
		state.scrollerTop
	);
	await page.keyboard.press('ArrowRight');
	await frames(page);
	state = await page.evaluate(readNav);
	soft(state.active?.name, `the focus after ArrowRight, the nav scrolled out, ${where}`).toBe(
		order[1]
	);
	focusInSight(state, `after ArrowRight, the nav scrolled out, ${where}`);
	await pageStill(page, `after ArrowRight, the nav scrolled out, ${where}`);

	if (!open) {
		// The closed card: Tab from its toggle to its "Back to the sections", the pane at its end,
		// then a press on the toggle opens the card. Shown, Back moves nothing, so the press is
		// not lost to content jumping under the pointer (S2 review LAYOUT-1).
		await toggle.focus();
		await page.keyboard.press('Tab');
		const back = card.getByRole('button', { name: 'Back to the sections' });
		soft(
			await back.evaluate((b) => b === document.activeElement),
			`Tab from the closed card's toggle reaches "Back to the sections", ${where}`
		).toBe(true);
		await scrollPane(page, { to: 1e7 });
		await toggle.click();
		soft(
			await toggle.getAttribute('aria-expanded'),
			`the toggle pressed, "Back to the sections" focused and the pane at its end, ${where}`
		).toBe('true');
		if ((await toggle.getAttribute('aria-expanded')) === 'true') await toggle.click();
		await expect(toggle).toHaveAttribute('aria-expanded', 'false');

		// The pump chart card's "Back to the sections", shown, reaches over the gap onto this
		// card's top, its toggle's top edge: a press there is the toggle's (S2 check
		// BACK-OVERLAY: it was Back's, and the focus jumped to the nav).
		const chartBack = page.locator('[data-pump-chart] [data-back-to-sections] button');
		await chartBack.evaluate((b) => b.scrollIntoView({ block: 'center' }));
		await chartBack.evaluate((b) => (b as HTMLElement).focus({ preventScroll: true }));
		await frames(page);
		const edge = await chartBack.evaluate(
			(b, t) => {
				const r = b.getBoundingClientRect();
				const box = t.getBoundingClientRect();
				const x = Math.max(box.left, r.left) + 10;
				const y = box.top + 2;
				const hit = document.elementFromPoint(x, y);
				return {
					x,
					y,
					over: x >= r.left && x <= r.right && y >= r.top && y <= r.bottom,
					hit: !!hit && t.contains(hit)
				};
			},
			(await toggle.elementHandle())!
		);
		console.log(
			`${where}: the pump chart card's Back shown, ${edge.over ? 'over' : 'clear of'} the toggle's top edge`
		);
		soft(
			edge.hit,
			`the toggle's top edge takes a press, the pump chart card's Back shown, ${where}`
		).toBe(true);
		await page.mouse.click(edge.x, edge.y);
		soft(
			await toggle.getAttribute('aria-expanded'),
			`a click on the toggle's top edge, the pump chart card's Back shown, ${where}`
		).toBe('true');
		if ((await toggle.getAttribute('aria-expanded')) === 'true') await toggle.click();
		await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	}
	await page.emulateMedia({ reducedMotion: null });
	soft(await page.evaluate(() => location.hash), `the link after the nav's part, ${where}`).toBe(
		hash
	);
}

/**
 * §9's merge condition "axe is clean with every disclosure open", over the whole Pumps tabpanel
 * (§7 Proof): axe-core with the suite's WCAG 2.0 to 2.2 A and AA tags, then `heading-order` and
 * `landmark-unique`, which those tags leave out. Run after the view's measurement, so the
 * disclosures it opens change no number. It presses only closed summaries
 * (`details:not([open]) > summary`), found anew each round since an opened one can hold more, so
 * it never closes one.
 */
async function axeClean(page: Page, where: string) {
	const panel = '[role="tabpanel"][id$="-panel-pumps"]';
	const closed = page.locator(`${panel} details:not([open]) > summary`);
	// The first closed one a user can see and press; one inside a closed one is pressed after it.
	const firstShown = () =>
		closed.evaluateAll((all) =>
			all.findIndex((s) => {
				const r = s.getBoundingClientRect();
				return s.checkVisibility() && r.width > 1 && r.height > 1;
			})
		);
	for (let round = 0; round < 60; round++) {
		const index = await firstShown();
		if (index < 0) break;
		await closed.nth(index).click();
	}
	expect(await firstShown(), `a closed disclosure left in the Pumps tab, ${where}`).toBe(-1);
	await settle(page, 1000);
	const wcag = await new AxeBuilder({ page })
		.include(panel)
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();
	expect
		.soft(
			wcag.violations.map((v) => `${v.id} (${v.nodes.length})`),
			`axe over the Pumps tab, every disclosure open, ${where}`
		)
		.toEqual([]);
	expect
		.soft(wcag.passes.length, `axe's rules that passed over the Pumps tab, ${where}`)
		.toBeGreaterThan(0);
	// Every table's Fields menu open too, one at a time (a menu under its button from 640 px, a
	// sheet on a phone): a disclosure axe never sees while it is hidden (§9 S6, §10 axe; S6 review
	// MUT-01). Each closed again by Escape from its button.
	const fieldsButtons = page.locator(`${panel} button[aria-controls][aria-expanded]`);
	const menus = await fieldsButtons.evaluateAll((all) =>
		all
			.map((b, i) => ({
				i,
				menu: document
					.getElementById(b.getAttribute('aria-controls') ?? '')
					?.getAttribute('aria-label')
			}))
			.filter((b) => b.menu?.startsWith('Fields shown in '))
	);
	expect.soft(menus.length, `the Fields menus in the Pumps tab, ${where}`).toBeGreaterThan(0);
	for (const { i, menu } of menus) {
		const button = fieldsButtons.nth(i);
		await button.scrollIntoViewIfNeeded();
		await button.click();
		await expect(page.getByRole('group', { name: menu! })).toBeVisible();
		const open = await new AxeBuilder({ page })
			.include(panel)
			.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
			.analyze();
		expect
			.soft(
				open.violations.map((v) => `${v.id} (${v.nodes.length})`),
				`axe over the Pumps tab, "${menu}" open, ${where}`
			)
			.toEqual([]);
		await button.focus();
		await page.keyboard.press('Escape');
		await expect(button).toHaveAttribute('aria-expanded', 'false');
	}
	const outline = await new AxeBuilder({ page })
		.include(panel)
		.withRules(['heading-order', 'landmark-unique'])
		.analyze();
	expect
		.soft(
			outline.violations.map((v) => `${v.id} (${v.nodes.length})`),
			`axe's heading-order and landmark-unique over the Pumps tab, ${where}`
		)
		.toEqual([]);
}

// ---- S3: Station and Group chart (§9 S3) -----------------------------------------------------

/**
 * §5.7 row 5: the card's header to the station's first value, at most this: from the header's
 * bottom (its toggle's) to the top of the first value of the dl "The station", as S3's first half
 * measured it (397 px in the condenser at 1280×800). The audit's "Before" (3,522 px, §2.1) ran
 * from the card's top to the dl's, 56 px more (the card's padding and its 44 px header).
 */
const STATION_BELOW_HEADER: Readonly<Record<string, number>> = {
	'1280x800': 400,
	'390x844': 600
};
/**
 * §5.7 row 7: the longest run of notes with no heading or control between them, paragraphs, as
 * drawn: a run inside a disclosure the user opened to read (the methods' items, in the lineups
 * view, which opens every one) is reference text, not counted; at its defaults (the condenser's
 * view, the one-off's) nothing is open, so every run counts.
 */
const LONGEST_RUN = { card: 5, tab: 6 };

/**
 * The card's longest run of notes as §5.7 row 7 counts it (collect's runs: three paragraphs or more
 * with no heading, control, list or list item between them; a run inside an opened disclosure is
 * not counted), with the runs, for leftover L15's checks at sizes `measure` does not visit.
 */
async function cardNotesRun(page: Page): Promise<{ run: number; runs: string[] }> {
	const data = await page.evaluate(collect);
	const drawn = data.runs.filter((r) => r.inCard && !r.inDisclosure);
	return {
		run: Math.max(0, ...drawn.map((r) => r.paragraphs)),
		runs: drawn.map((r) => `${r.paragraphs} paragraphs, ${r.words} words, ${r.height} px`)
	};
}
/**
 * §5.7 row 8: the ring notes under "Other cases on the group chart" at 1280×800, "How to read the
 * rings" closed (its default), from the first note under the live line to the last: the lineups'
 * measured in S3 + 10 % (458 px, so 503), the condenser's set from S8's words, the mock's after-S8
 * 466 px + 10 % (S3 measured 402). Re-measured in nit 5's slice 5b (pumps-nits.md item 5,
 * Budgets), its ring list a box column of 2.5 rem in place of "○ n ·" in 2.25 rem: the lineups'
 * 458 px as before (the ring list 326 px both times); the condenser's 442 px (466 on e10d2cc,
 * the ring list 390 px both times), since "Labels of 1 curve are left out for space" is no longer
 * drawn: its curve labels, "[1, 4, 5, 6] 3 running" since 5b, all fit. Tightened to 442 + 10 %.
 */
const RING_NOTES_1280: Readonly<Record<string, number>> = {
	'2-lineups': 503,
	'3-condenser': 487
};
/** §5.7 row 10: Tab stops from the card's header to the group chart's Show data table. */
const TABS_TO_GROUP_TABLE = 20;
/**
 * §5.7 row 4: the lineups' group legend at 390×844, at most this, and ≤ 452 px: measured in S3 +
 * 10 % (332 px, so 365), 364 px by nit 5's slice 5b. Tightened in slice 5c (owner, 2026-11-12, nit
 * 5; docs/proposals/pumps-nits.md item 5, Budgets): a running pump's point has no entry since the
 * chart names it beside its dot (the lineups' four, the condenser's six), so the legend is 339 px,
 * though its marker rows are now as tall as their drawn swatches (the ring's 22 px). The measurement
 * + 10 % (373) would loosen it, so the budget comes down by what 5c took away, 25 px, keeping its
 * 1 px over the measurement.
 */
const LEGEND_390 = 340;
/**
 * Nit 5 (owner, 2026-11-12; docs/proposals/pumps-nits.md item 5): a pump is its name, so no column
 * is kept before it for a slot symbol (§15 item 157's 1 rem, and its 4 px gap). In the card's two
 * tables a name's words start at its row header's edge plus the cell's and the name's padding
 * (px-1 each): 8 px, 28 px with the column. In "Pumps in the group" they start right after the
 * box, the label's gap (gap-2): 8 px, 32 px with the column. Measured at every size; at most this.
 */
const NAME_INSET = 8;

/**
 * No name in the card cut short: no button, summary, label, list item, legend or heading, and
 * nothing inside one, whose words run past its own box, so each shows its end (a name's end can be
 * what tells two apart, §15 item 17). Inside one too, since a child that clips its own words (an
 * ellipsis, `overflow: hidden`) leaves its parent's box whole (S3 review MUT-08). Each one cut,
 * by its tag, its first words and its widths.
 */
async function cutInCard(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const c = document.querySelector('[data-pumps-together]')!;
		const roots = 'button, summary, label, li, legend, h4, h5';
		return [...c.querySelectorAll(`${roots}, :is(${roots}) *`)]
			.filter((el): el is HTMLElement => el instanceof HTMLElement)
			.filter((el) => {
				const r = el.getBoundingClientRect();
				return el.checkVisibility() && r.width > 1 && el.scrollWidth > el.clientWidth + 1;
			})
			.map(
				(el) =>
					`${el.tagName.toLowerCase()} "${(el.textContent ?? '').trim().slice(0, 50)}" ${el.scrollWidth} in ${el.clientWidth}`
			);
	});
}

/**
 * Below 640 px the group table reads as a list (§5.3 Station, §5.5), so its box never scrolls
 * sideways, a long name wrapping inside its line (S3 review LAYOUT-2); at 640 px and over it is a
 * table, whose box may (false then).
 */
async function groupTableSideways(page: Page): Promise<boolean> {
	return page.evaluate(() => {
		// The table's box (a region only while it overflows since S7, §9 S7).
		const box = document.querySelector<HTMLElement>(
			'[data-pumps-together] [data-group-table] table[role="table"]'
		)?.parentElement;
		return !!box && window.innerWidth < 640 && box.scrollWidth > box.clientWidth + 1;
	});
}

/**
 * The card's part of S3 at the size shown, with the card open (soft, so a run reports every
 * check): its budgets (§5.7 rows 4, 5, 7, 8, 10); the other cases under their h5, the switch
 * before the list it reveals, in the DOM and on screen (§10 Order), their own live line at rest
 * (§7 Live regions), the ring notes in sight with "How to read the rings" closed before the list
 * (§5.3), and no name in the card cut short (a name the user must read is shown to its end).
 */
async function cardPart(
	page: Page,
	view: string,
	where: string,
	data: Awaited<ReturnType<typeof measure>>
) {
	const soft = expect.configure({ soft: true });
	const size = sizeOf(page);
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	if ((await toggle.getAttribute('aria-expanded')) !== 'true') {
		// The card closed (the one-off view's defaults): only the tab's run of notes is held.
		const tabRun = Math.max(
			0,
			...data.runs.filter((r) => !r.inDisclosure).map((r) => r.paragraphs)
		);
		console.log(`${where}: the longest run of notes, ${tabRun} paragraphs (the card closed)`);
		soft(tabRun, `the longest run of notes in the tab, ${where}`).toBeLessThanOrEqual(
			LONGEST_RUN.tab
		);
		return;
	}

	// Nit 5 (NAME_INSET): each member's name right after its box, no column kept for a symbol.
	const memberInsets = await page.evaluate(() => {
		const c = document.querySelector('[data-pumps-together]')!;
		const members = [...c.querySelectorAll('fieldset')].find(
			(f) => f.querySelector(':scope > legend')?.textContent?.trim() === 'Pumps in the group'
		);
		return [...(members?.querySelectorAll('label') ?? [])].map((label) => {
			const box = label.querySelector('input')!.getBoundingClientRect();
			const name = label.querySelector('span.min-w-0')!;
			return {
				name: (name.textContent ?? '').trim(),
				inset: name.getBoundingClientRect().left - box.right
			};
		});
	});
	console.log(
		`${where}: the members' names ${[...new Set(memberInsets.map((m) => Math.round(m.inset)))].join(', ')} px after their boxes`
	);
	soft(memberInsets.length, `the members' boxes, ${where}`).toBeGreaterThan(0);
	for (const member of memberInsets) {
		soft(member.inset, `"${member.name}" right after its box, ${where}`).toBeLessThanOrEqual(
			NAME_INSET + 0.5
		);
	}

	// §5.7 row 5: the station's first value under the card's header.
	const stationAt = await page.evaluate(() => {
		const c = document.querySelector('[data-pumps-together]')!;
		const header = c.querySelector('h3 button');
		const dl = c.querySelector('dl[aria-label="The station"]');
		const value = dl?.querySelector('dd');
		// In sight at a size of its own, not sr-only's 1 px box (S3 review MUT-09).
		const seen = (el: Element) => {
			const r = el.getBoundingClientRect();
			return (
				el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
				r.width > 1 &&
				r.height > 1
			);
		};
		return header && dl && value
			? {
					fromHeader: Math.round(
						value.getBoundingClientRect().top - header.getBoundingClientRect().bottom
					),
					fromCardTop: Math.round(dl.getBoundingClientRect().top - c.getBoundingClientRect().top),
					seen: [dl, ...dl.querySelectorAll('dt, dd')].every(seen)
				}
			: null;
	});
	const station = stationAt?.fromHeader ?? null;
	// The condenser's (§5.7 row 5): its card at its defaults, six members and four groups found.
	const stationBudget = view === '3-condenser' ? STATION_BELOW_HEADER[size] : undefined;
	console.log(
		`${where}: the station's first value ${station} px under the card's header (its dl ${stationAt?.fromCardTop} px under the card's top)`
	);
	soft(station, `the station's dl drawn, ${where}`).not.toBeNull();
	soft(stationAt?.seen, `the station's dl and its values in sight, ${where}`).toBe(true);
	if (stationBudget !== undefined && station !== null) {
		soft(
			station,
			`the station's first value under the card's header, ${where}`
		).toBeLessThanOrEqual(stationBudget);
	}

	// §5.7 row 7: the longest run of notes, in the card and in the tab.
	const drawn = data.runs.filter((r) => !r.inDisclosure);
	const cardRun = Math.max(0, ...drawn.filter((r) => r.inCard).map((r) => r.paragraphs));
	const tabRun = Math.max(0, ...drawn.map((r) => r.paragraphs));
	const opened = Math.max(0, ...data.runs.filter((r) => r.inDisclosure).map((r) => r.paragraphs));
	console.log(
		`${where}: the longest run of notes, ${cardRun} in the card, ${tabRun} in the tab (${opened} inside an opened disclosure)`
	);
	soft(cardRun, `the longest run of notes in the card, ${where}`).toBeLessThanOrEqual(
		LONGEST_RUN.card
	);
	soft(tabRun, `the longest run of notes in the tab, ${where}`).toBeLessThanOrEqual(
		LONGEST_RUN.tab
	);

	// The other cases (§5.3, §10 Order, §7 Live regions), and the ring notes' height (§5.7 row 8).
	const others = await page.evaluate(() => {
		const c = document.querySelector('[data-pumps-together]')!;
		const section = c.querySelector<HTMLElement>('[data-group-others]');
		if (!section) return null;
		const seen = (el: Element | null) => {
			if (!el) return false;
			const r = el.getBoundingClientRect();
			return (
				el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
				r.width > 1 &&
				r.height > 1
			);
		};
		const squash = (t: string | null) => (t ?? '').replace(/\s+/g, ' ').trim();
		const h5 = section.querySelector('h5');
		const box = [...section.querySelectorAll('label')].find((l) =>
			squash(l.textContent).startsWith("Also show the other cases' station duties")
		);
		const fieldset = section.querySelector('fieldset');
		const line = section.querySelector('[data-group-others-state]');
		const row = line?.parentElement ?? null;
		const how = section.querySelector<HTMLDetailsElement>('[data-group-rings-how]');
		// The ring notes, "How to read the rings" at its default (closed) while measured.
		const wasOpen = !!how?.open;
		if (how) how.open = false;
		const notes = row
			? [...section.children].slice([...section.children].indexOf(row) + 1).filter(seen)
			: [];
		// Every ring note after the live line's row (§5.3 top to bottom, §7 Tab order), so the
		// height above is theirs (S3 review MUT-07).
		const ringNotes = [
			...section.querySelectorAll(
				':scope > p:not([data-group-others-off]), :scope > [data-group-rings-how], :scope > [data-group-rings]'
			)
		];
		const height = notes.length
			? Math.round(
					notes.at(-1)!.getBoundingClientRect().bottom - notes[0]!.getBoundingClientRect().top
				)
			: 0;
		const list = section.querySelector('[data-group-rings] ul');
		const lead = list ? document.getElementById(list.getAttribute('aria-labelledby') ?? '') : null;
		const inSight = [
			...section.querySelectorAll(':scope > p'),
			...(list ? [lead, ...list.querySelectorAll('li')] : [])
		].filter((el): el is Element => !!el);
		const result = {
			h5: squash(h5?.textContent ?? null),
			switchFirst:
				!!box && !!h5 && !!(h5.compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING),
			listAfterSwitch:
				!fieldset ||
				(!!box &&
					!!(box.compareDocumentPosition(fieldset) & Node.DOCUMENT_POSITION_FOLLOWING) &&
					fieldset.getBoundingClientRect().top >= box.getBoundingClientRect().bottom - 0.5),
			line: line
				? {
						live: line.getAttribute('aria-live'),
						atomic: line.getAttribute('aria-atomic'),
						role: line.getAttribute('role'),
						text: squash(line.textContent),
						busyAncestor: !!line.parentElement?.closest('[aria-busy="true"]'),
						buttons: line.querySelectorAll('button').length,
						first: line.parentElement?.firstElementChild === line
					}
				: null,
			howBeforeList:
				!how ||
				(!!list && !!(how.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING)),
			howOpen: wasOpen,
			notesAfterRow:
				!!row &&
				ringNotes.every(
					(n) => !!(row.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)
				),
			rings: list ? list.querySelectorAll('li').length : 0,
			unseen: inSight.filter((el) => !seen(el)).map((el) => squash(el.textContent).slice(0, 60)),
			height,
			heights: notes.map((n) => ({
				what: squash(n.textContent).slice(0, 40),
				height: Math.round(n.getBoundingClientRect().height)
			}))
		};
		if (how) how.open = wasOpen;
		return result;
	});
	soft(others, `the other cases on the group chart, ${where}`).not.toBeNull();
	if (others) {
		console.log(
			`${where}: the ring notes ${others.height} px (${others.rings} rings): ${others.heights
				.map((h) => `${h.what} ${h.height}`)
				.join('; ')}`
		);
		soft(others.h5, `the other cases' heading, ${where}`).toBe('Other cases on the group chart');
		soft(others.switchFirst, `the switch first under the h5, ${where}`).toBe(true);
		soft(others.listAfterSwitch, `"Cases on this chart" after its switch, ${where}`).toBe(true);
		soft(others.line, `the other cases' live line at rest, ${where}`).toEqual({
			live: 'polite',
			atomic: 'true',
			role: null,
			text: '',
			busyAncestor: false,
			buttons: 0,
			first: true
		});
		soft(others.howBeforeList, `"How to read the rings" before the ring list, ${where}`).toBe(true);
		// Closed by default (§5.3): the condenser's view leaves every disclosure as drawn.
		if (view === '3-condenser') {
			soft(others.howOpen, `"How to read the rings" at its default, ${where}`).toBe(false);
		}
		soft(others.rings, `the ring list's lines, ${where}`).toBeGreaterThan(0);
		soft(others.notesAfterRow, `the ring notes after the live line's row, ${where}`).toBe(true);
		if (others.rings > 0) {
			soft(others.height, `the ring notes measured, ${where}`).toBeGreaterThan(0);
		}
		soft(others.unseen, `the ring notes out of sight, ${where}`).toEqual([]);
		const ringBudget = size === '1280x800' ? RING_NOTES_1280[view] : undefined;
		if (ringBudget) {
			soft(others.height, `the ring notes' height, ${where}`).toBeLessThanOrEqual(ringBudget);
		}
	}
	// The record (PUMPS_LAYOUT_RECORD): the other cases' section as measured, "How to read the
	// rings" closed, then open (the frame and the rule, §6.2 S8's W3 to W6).
	if (RECORD && others && others.rings > 0) {
		mkdirSync(path.join(RECORD, 'segments'), { recursive: true });
		const section = card.locator('[data-group-others]');
		const how = section.locator('[data-group-rings-how]');
		const hasHow = (await how.count()) > 0;
		const setOpen = async (open: boolean) => {
			if (hasHow) await how.evaluate((d, o) => ((d as HTMLDetailsElement).open = o), open);
		};
		for (const open of hasHow ? [false, true] : [false]) {
			await setOpen(open);
			await elementScreens(page, section, `rings-${view}-${size}-${open ? 'open' : 'closed'}`);
		}
		await setOpen(others.howOpen);
	}

	// §5.7 row 4: the group legend's height (the lineups' at 390×844 is the budget).
	const legend = await card.getByRole('list', { name: 'Legend' }).boundingBox();
	const legendHeight = legend ? Math.round(legend.height) : null;
	console.log(`${where}: the group legend ${legendHeight} px`);
	if (view === '2-lineups' && size === '390x844' && LEGEND_390 && legendHeight !== null) {
		soft(legendHeight, `the group legend's height, ${where}`).toBeLessThanOrEqual(LEGEND_390);
		soft(legendHeight, `the group legend's height, ${where}`).toBeLessThanOrEqual(452);
	}

	soft(await cutInCard(page), `names cut short in the card, ${where}`).toEqual([]);
	soft(await groupTableSideways(page), `the group table's box scrolls sideways, ${where}`).toBe(
		false
	);

	// §5.7 row 10: Tab stops from the card's header to the group chart's Show data table.
	await toggle.focus();
	let stops = 0;
	for (; stops < 80; stops++) {
		const at = await page.evaluate(() => {
			const a = document.activeElement;
			if (a?.tagName !== 'BUTTON') return false;
			// Its words as said: the word not said, kept beside them invisible and aria-hidden so
			// that the swap keeps one width (pumps-nits.md item 1), left out.
			const copy = a.cloneNode(true) as Element;
			for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
			return /^(Show|Hide) data table of the group chart$/.test(
				(copy.textContent ?? '').replace(/\s+/g, ' ').trim()
			);
		});
		if (at) break;
		await page.keyboard.press('Tab');
	}
	console.log(`${where}: ${stops} Tab stops from the card's header to the group's Show data table`);
	if (view === '3-condenser') {
		soft(
			stops,
			`Tab stops from the card's header to the group's Show data table, ${where}`
		).toBeLessThanOrEqual(TABS_TO_GROUP_TABLE);
	} else {
		soft(stops, `the group's Show data table reached by Tab, ${where}`).toBeLessThan(80);
	}
}

// ---- S4: Add cases (§9 S4) --------------------------------------------------------------------

/**
 * §5.5 and §6.4 item 7 (D24's measured block re-measured): Add cases folded, every planned case
 * made and the plan closed, at most this tall: S4's measurement + 10 %, the lineups' 354 / 370 px
 * and the condenser's 378 / 410 px (its "Now ticked" line drawn after its Add), at 1280×800 /
 * 390×844. Before S4 the block was 624 px in the condenser after its Add (§2.1), and D24 measured
 * it closed at 440 and 504 px.
 */
const ADD_CASES_FOLDED: Readonly<Record<string, Readonly<Record<string, number>>>> = {
	'2-lineups': { '1280x800': 389, '390x844': 407 },
	'3-condenser': { '1280x800': 415, '390x844': 451 }
};

/** Add cases as laid out (viewport px): its parts, its text lines, and the plan folded. */
function readAddCases(b: Element) {
	const R = Math.round;
	const r = b.getBoundingClientRect();
	const cs = getComputedStyle(b);
	const inner = {
		left: r.left + parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft),
		right: r.right - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight)
	};
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const mid = (e: Element) => {
		const x = e.getBoundingClientRect();
		return x.top + x.height / 2;
	};
	const h4 = b.querySelector('h4')!;
	const tag = b.querySelector('[data-add-cases-tag]');
	const label = b.querySelector('.label');
	const group = b.querySelector('[role="radiogroup"]');
	const segments = group
		? [...group.querySelectorAll('label')].map((l) => l.getBoundingClientRect())
		: [];
	const plan = b.querySelector<HTMLDetailsElement>('[data-lineup-plan]');
	const buttons = [...b.querySelectorAll('button')];
	// No Solve all in the block since build-density.md §19 (the Scenarios menu's is the page's
	// one): counted, so one coming back fails.
	const solveAlls = buttons.filter((x) => /^Solve all/.test(squash(x.textContent)));
	// The row: Add's, Add alone in it (§19); none under a gate.
	const add = buttons.find((x) => /^Add( \d+)? cases?$/.test(squash(x.textContent)));
	const row = add?.parentElement ?? null;
	// Every line of text in sight inside the panel's padding: a long name wraps there (§5.5).
	const past: string[] = [];
	const walker = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
	for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
		const el = n.parentElement!;
		if (!n.data.trim() || !el.checkVisibility() || el.closest('.sr-only')) continue;
		const range = document.createRange();
		range.selectNodeContents(n);
		for (const box of range.getClientRects()) {
			if (box.width > 0 && (box.right > inner.right + 0.5 || box.left < inner.left - 0.5)) {
				past.push(
					`${el.tagName.toLowerCase()} "${n.data.trim().slice(0, 40)}" ${R(box.left)} to ${R(box.right)} in ${R(inner.left)} to ${R(inner.right)}`
				);
			}
		}
	}
	// The scroller and the nav, for where a press of the nav's "Add cases" leaves the row.
	let scroller: HTMLElement | null = null;
	for (let e = b.parentElement; e; e = e.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) {
			scroller = e;
			break;
		}
	}
	const navHeight = document.querySelector('[data-pumps-nav]')?.getBoundingClientRect().height ?? 0;
	// Folded (§5.3 The fold): the plan closed, as it is drawn once every planned case exists.
	const fold = () => ({
		height: R(b.getBoundingClientRect().height),
		// A press lands the h4 0.5 rem under the pinned nav (§5.4): is the row then in the pane?
		rowInSight:
			!!row &&
			!!scroller &&
			row.getBoundingClientRect().bottom - h4.getBoundingClientRect().top + navHeight + 8 <=
				scroller.clientHeight
	});
	let folded: ReturnType<typeof fold> | null = null;
	if (plan) {
		const was = plan.open;
		plan.open = false;
		folded = fold();
		plan.open = was;
	}
	// The frame's padding at its foot, under its last part in sight, and at its head (§5.3).
	const shown = [...b.children].filter(
		(c) => !c.classList.contains('sr-only') && c.getBoundingClientRect().height > 1
	);
	const pad = {
		head: R(shown[0]!.getBoundingClientRect().top - r.top),
		foot: R(r.bottom - shown.at(-1)!.getBoundingClientRect().bottom)
	};
	return {
		height: R(r.height),
		pad,
		planOpen: plan?.open ?? null,
		summary: squash(plan?.querySelector(':scope > summary')?.textContent),
		h4: getComputedStyle(h4).fontSize,
		tag: tag ? getComputedStyle(tag).fontSize : null,
		tagBesideH4:
			!!tag && Math.abs(mid(tag) - mid(h4)) < 4 && tag.parentElement === h4.parentElement,
		label: label ? getComputedStyle(label).fontSize : null,
		segmentsOneRow: segments.length === 2 && Math.abs(segments[0]!.top - segments[1]!.top) < 1,
		group: group ? R(group.getBoundingClientRect().height) : null,
		solveAll: solveAlls.length,
		past,
		folded
	};
}

/**
 * Add cases' part of S4 at the size shown, with the card open (soft, so a run reports every
 * check): the panel's type (the h4 14 px, its label and tag 12 px, the tag beside the h4), its
 * segments one row of 44 px (§5.5), no Solve all (build-density.md §19: the Scenarios menu's is
 * the page's one), every line inside the frame, the plan's folded height (§5.7 via
 * ADD_CASES_FOLDED) with the row in sight after the nav's press (§2.2), the menu's Solve all's
 * lasting reason on screen, and its Tab order (§7 item 24): the segments, the plan's summary and
 * what it holds, Add, the table button.
 */
async function addCasesPart(page: Page, view: string, where: string) {
	const soft = expect.configure({ soft: true });
	const size = sizeOf(page);
	const block = page.locator('[data-pumps-together] [data-add-cases]');
	if (!(await block.count())) return;
	const m = await block.evaluate(readAddCases);
	console.log(
		`${where}: Add cases ${m.height} px (the plan ${m.planOpen ? 'open' : 'closed'}), folded ${m.folded?.height} px, the row ${m.folded?.rowInSight ? 'in sight' : 'out of sight'} after the nav's press; "${m.summary}"`
	);
	soft(m.h4, `Add cases' h4, ${where}`).toBe('14px');
	soft(m.label, `"Cases to add", ${where}`).toBe('12px');
	soft(m.tag, `"Changes the project", ${where}`).toBe('12px');
	soft(m.tagBesideH4, `the tag beside the h4, ${where}`).toBe(true);
	soft(m.segmentsOneRow, `the segments one row, ${where}`).toBe(true);
	soft(m.group, `the segments' height, ${where}`).toBeGreaterThanOrEqual(44);
	soft(m.solveAll, `Solve all in the block, ${where}`).toBe(0);
	soft(m.past, `lines past Add cases' frame, ${where}`).toEqual([]);
	soft(m.pad.foot, `the frame's padding at its foot as at its head, ${where}`).toBe(m.pad.head);
	soft(m.folded, `the plan drawn, ${where}`).not.toBeNull();
	const budget = ADD_CASES_FOLDED[view]?.[size];
	if (budget !== undefined && m.folded) {
		soft(m.folded.height, `Add cases folded, ${where}`).toBeLessThanOrEqual(budget);
		soft(m.folded.rowInSight, `Add in sight after the nav's press, ${where}`).toBe(true);
	}
	// The lines the block shows as text are on screen, each where it is drawn (§9 S4 New lines;
	// §5.3 items 4 and 5; S4 review MUT-01, MUT-02): the tag, the plan's summary clause, Add's
	// refusal, "Now ticked" and the id line while the plan is open.
	const lines: [string, Locator][] = [
		['"Changes the project"', block.locator('[data-add-cases-tag]')],
		["the plan's summary clause", block.locator('[data-lineup-plan] > summary > span > span')],
		["Add's refusal", block.locator('[id$="-refusal"]')],
		['"Now ticked"', block.locator('[data-now-ticked]')]
	];
	if (m.planOpen) lines.push(['the id line', block.locator('[data-lineup-ids]')]);
	for (const [what, line] of lines) {
		if (!(await line.count())) continue;
		soft(await seenLine(line), `${what} on screen, ${where}`).toBe(true);
	}
	// Solve all's reason while it lasts (unavailable at rest: no solve runs here), on screen in
	// the Scenarios menu, its one home since build-density.md §19: the menu opened to read it, and
	// closed again.
	const solveAllMenu = solveAllButton(page);
	if (
		(await solveAllMenu.count()) === 1 &&
		(await solveAllMenu.getAttribute('aria-disabled')) === 'true'
	) {
		await openCases(page);
		const reason = page.locator(`[id="${await solveAllMenu.getAttribute('aria-describedby')}"]`);
		soft(await seenLine(reason), `Solve all's lasting reason on screen, ${where}`).toBe(true);
		await page.keyboard.press('Escape');
		await expect(caseGroup(page)).toBeHidden();
	}

	// §7 item 24: the Tab order through the block, from its segments.
	const checked = block.locator('[role="radiogroup"] input:checked');
	await checked.focus();
	const stops: { name: string; inPlan: boolean; inBlock: boolean; summary: boolean }[] = [];
	for (let i = 0; i < 60; i++) {
		const at = await page.evaluate(() => {
			const a = document.activeElement as HTMLElement;
			const b = document.querySelector('[data-pumps-together] [data-add-cases]')!;
			return {
				name: (a.getAttribute('aria-label') ?? a.textContent ?? (a as HTMLInputElement).value ?? '')
					.replace(/\s+/g, ' ')
					.trim(),
				inPlan: !!a.closest('[data-lineup-plan]'),
				inBlock: b.contains(a),
				summary: a.tagName === 'SUMMARY'
			};
		});
		if (!at.inBlock) break;
		stops.push(at);
		await page.keyboard.press('Tab');
	}
	const names = stops.map((t) => t.name);
	soft(stops[0]?.inPlan, `the segments first, outside the plan, ${where}`).toBe(false);
	soft(
		stops[1]?.summary && /^The plan: /.test(stops[1].name),
		`then the plan's summary, ${where}`
	).toBe(true);
	soft(
		stops.slice(1, -2).every((t) => t.inPlan),
		`then what the plan holds, ${where}: ${names.join(' | ')}`
	).toBe(true);
	soft(
		names.slice(-2).map((n) => n.replace(/^Add (\d+ )?cases?$/, 'Add')),
		`then the row and the table button, ${where}`
	).toEqual(['Add', 'Pump lineups table…']);
}

// ---- S5: Running combinations' lead and the extremes as a table (§5.3, §9 S5, §10 S5) ----------

/** Running combinations' lead in each view with scenarios and a station shown (§5.3, §6.2). */
const COMBINATIONS_LEAD: Readonly<Record<string, { text: string; mark: string | null }>> = {
	// The proposal's own example (§5.3): S7's Pump P1 has a warning flag.
	'2-lineups': {
		text: '9 cases: 9 with current results (none physically invalid, 1 with warnings), none out of date, none without results.',
		mark: 'Warning'
	},
	// The condenser's cases with pumps off run the others beyond their curves (§10 New tests).
	'3-condenser': {
		text: '7 cases: 7 with current results (4 physically invalid, none with warnings), none out of date, none without results.',
		mark: 'Physically invalid'
	}
};
// The NPSH reading the margin ratio since nit 4 (the owner's Q3, "Ratio everywhere";
// docs/proposals/pumps-nits.md item 4, review E-1-4).
const EXTREMES_COLUMNS = [
	'Pump',
	'Largest flow',
	'Largest shaft power',
	'Smallest NPSH margin ratio'
];
/**
 * A list line's header ending in a space as drawn: its column's words and a space, as ::before
 * content (the mock's `attr(data-label) " "`; S5 review EXT-1, LAYOUT-1), as getComputedStyle
 * gives it, one string.
 */
const lineHeader = (label: string) => `"${label} "`;
/**
 * §5.7 row 9: the condenser's extremes with their h5 (the h5, the box and "Not counted"), at most
 * this: S5's measurement + 10 %, 725 px at 1280×800 (the mock's table 711 px and the h5) and 893 at
 * 390×844 (the mock's list 834 px), so 797 and 982. At 320×640 no budget (§5.7).
 */
const EXTREMES_HEIGHT: Readonly<Record<string, number>> = {
	'1280x800': 797,
	'390x844': 982
};

/**
 * The extremes table as drawn (§5.3 the extremes): its form (a table from 26 rem of its box, a
 * list below), its box, its headers and rows, each cell's text and line header, the icons in its
 * cells and in Running combinations' value cells, and the lead with its mark.
 */
function readExtremes() {
	const section = document.querySelector('[data-pumps-together] [data-group-combinations]');
	const box = section?.querySelector<HTMLElement>('[data-extremes]');
	const table = box?.querySelector('table');
	if (!section || !box || !table) return null;
	const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
	const OCTAGON = 'M8 3h8l5 5v8l-5 5H8l-5-5V8z';
	const TRIANGLE = 'M12 3 2 20h20z';
	const shapes = (el: Element) =>
		[...el.querySelectorAll('svg')].map((svg) => svg.querySelector('path')!.getAttribute('d'));
	/**
	 * A cell's value against the words after it on its line (S5 review EXT-2): the bottom of the
	 * rest's first line box less the bottom of the amount's text, in px, where the two share a
	 * line (null otherwise, or with no amount). 0 when the value sits on the line's baseline.
	 */
	const lift = (td: Element) => {
		const [amount, rest] = [...td.children];
		const text = [...(amount?.childNodes ?? [])].find(
			(n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? '').trim() !== ''
		);
		if (!amount || !rest || !text || amount.tagName !== 'SPAN') return null;
		const range = document.createRange();
		range.selectNodeContents(text);
		const a = range.getBoundingClientRect();
		range.selectNodeContents(rest);
		const r = range.getClientRects()[0];
		if (!r || r.top >= a.bottom) return null;
		return Math.round((r.bottom - a.bottom) * 10) / 10;
	};
	const thead = table.querySelector('thead')!;
	const rows = [...table.querySelectorAll('tbody tr')].map((tr) => {
		const th = tr.querySelector('th')!;
		const cells = [...tr.querySelectorAll('td')] as HTMLElement[];
		return {
			name: th.textContent ?? '',
			nameShown: th.scrollWidth <= th.clientWidth + 1,
			nameDisplay: getComputedStyle(th).display,
			nameWeight: getComputedStyle(th).fontWeight,
			cells: cells.map((td) => ({
				label: td.dataset.label ?? '',
				text: td.textContent ?? '',
				display: getComputedStyle(td).display,
				before: getComputedStyle(td, '::before').content,
				octagons: shapes(td).filter((d) => d === OCTAGON).length,
				triangles: shapes(td).filter((d) => d === TRIANGLE).length,
				others: shapes(td).filter((d) => d !== OCTAGON).length,
				lift: lift(td)
			}))
		};
	});
	// Its value cells: every cell but the flag lines' (S5's second half: no Flags column).
	const combos = [...section.querySelectorAll('[data-running-combinations] td')].filter(
		(td) => !td.querySelector('[data-label="Flags"]')
	);
	const lead = section.querySelector('[data-combinations-lead]');
	const mark = section.querySelector('[data-combinations-mark]');
	const container = box.parentElement!;
	return {
		width: Math.round(box.getBoundingClientRect().width),
		list: box.getBoundingClientRect().width < 26 * rem,
		display: getComputedStyle(table).display,
		sideways: box.scrollWidth > box.clientWidth + 1,
		tabindex: box.getAttribute('tabindex'),
		role: box.getAttribute('role'),
		containerType: getComputedStyle(container).containerType,
		containerWidth: Math.round(container.getBoundingClientRect().width),
		frame: getComputedStyle(box).borderTopWidth,
		height: Math.round(container.getBoundingClientRect().height),
		headClipped:
			getComputedStyle(thead).position === 'absolute' && thead.getBoundingClientRect().width <= 1,
		caption: table.querySelector('caption')?.textContent ?? '',
		columns: [...thead.querySelectorAll('th')].map((th) => th.textContent ?? ''),
		rows,
		combos: combos.map((td) => ({
			marked: td.textContent!.includes('physically invalid:'),
			octagons: shapes(td).filter((d) => d === OCTAGON).length,
			triangles: shapes(td).filter((d) => d === TRIANGLE).length
		})),
		lead: lead?.textContent ?? null,
		leadTag: lead?.tagName ?? null,
		mark: mark
			? {
					role: mark.getAttribute('role'),
					name: mark.getAttribute('aria-label'),
					// Drawn, its octagon or alert too: not only named (S5 review MUT-03).
					seen: [mark, mark.querySelector('svg')].every((el) => {
						const r = el?.getBoundingClientRect();
						return (
							!!el &&
							!!r &&
							el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
							r.width > 1 &&
							r.height > 1
						);
					}),
					beforeLead: mark.nextElementSibling === lead,
					shape:
						shapes(mark)[0] === OCTAGON
							? 'octagon'
							: shapes(mark)[0] === TRIANGLE
								? 'triangle'
								: 'other'
				}
			: null
	};
}

/**
 * The extremes as a list (soft; S5 review EXT-2): each value on its line's baseline, the octagon
 * beside it, so the amount's text and the words after it end on one line, in an invalid cell as
 * in a valid one (§5.3: the cell's words after it on the same line).
 */
function listLines(m: NonNullable<ReturnType<typeof readExtremes>>, where: string) {
	const soft = expect.configure({ soft: true });
	const measured = m.rows.flatMap((r) =>
		r.cells
			.filter((c) => c.lift !== null)
			.map((c) => ({ what: `"${r.name}", ${c.label}`, lift: c.lift!, marked: c.octagons > 0 }))
	);
	soft(measured.length, `the list's values measured on their lines, ${where}`).toBeGreaterThan(0);
	const marked = measured.filter((c) => c.marked).length;
	console.log(`${where}: the list's values on their lines, ${measured.length} (${marked} marked)`);
	for (const c of measured) {
		soft(
			Math.abs(c.lift),
			`${c.what}: its value lifted off its line (px), ${where}`
		).toBeLessThanOrEqual(0.5);
	}
}

/**
 * Each extremes cell's accessible name (soft; §7: in the list it gains its header there; S5
 * review EXT-1): in the list its column's words, a space, then its words, "no case gives one"
 * too, never the two run together; in the table its words alone.
 */
async function extremesNames(page: Page, list: boolean, where: string) {
	await cellNames(page.locator('[data-pumps-together] [data-extremes] td'), list, where);
}

/**
 * Each cell's accessible name (soft): in a list form, whose line header is ::before content, its
 * column's words, a space, then its words; in a table its words alone. Its words are its text
 * without its aria-hidden marks: since pumps-nits.md §11.4 (leftover L10) an extreme names its
 * case by its box, whose number is seen and hidden ("Case 3:" heard before it); a cell with no
 * such mark reads as its whole text, as before.
 */
async function cellNames(cells: Locator, list: boolean, where: string) {
	const soft = expect.configure({ soft: true });
	const said = await cells.evaluateAll((all) =>
		all.map((td) => {
			const copy = td.cloneNode(true) as HTMLElement;
			for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
			return {
				label: (td as HTMLElement).dataset.label ?? '',
				text: (copy.textContent ?? '').replace(/\s+/g, ' ').trim()
			};
		})
	);
	for (const [i, c] of said.entries()) {
		await soft(
			cells.nth(i),
			`the accessible name of "${c.label}: ${c.text.slice(0, 30)}", ${where}`
		).toHaveAccessibleName(list ? `${c.label} ${c.text}` : c.text);
	}
}

/**
 * S5's first half at the size shown (soft): Running combinations' lead and its mark (§5.3: named
 * by the worst severity, the red octagon or the amber alert); the extremes a table from 26 rem of
 * its box and a list below, with the same roles, headers and data-labels, each line headed by its
 * data-label as ::before content and each cell's text its words (the same as in the table form:
 * at 1280×800 the box's container is narrowed to a list and read again); the box never scrolls
 * sideways and has no Tab stop; every pump name shown to its end; the red octagon in exactly the
 * cells whose words say "physically invalid", and in Running combinations' marked cells, and no
 * triangle in any (§5.2, §6.4 item 15); axe's table rules over the extremes (§9 S5 Proof).
 */
async function extremesPart(page: Page, view: string, where: string) {
	const soft = expect.configure({ soft: true });
	const m = await page.evaluate(readExtremes);
	if (!m) return;
	console.log(
		`${where}: the extremes a ${m.list ? 'list' : 'table'} in a ${m.width} px box, ${m.height} px with their h5; lead "${m.lead}" (${m.mark?.name ?? 'no mark'})`
	);
	// §5.7 row 9: the condenser's extremes' height (S5).
	const heightBudget = view === '3-condenser' ? EXTREMES_HEIGHT[sizeOf(page)] : undefined;
	if (heightBudget !== undefined) {
		soft(m.height, `the extremes' height with their h5, ${where}`).toBeLessThanOrEqual(
			heightBudget
		);
	}
	const expected = COMBINATIONS_LEAD[view];
	if (expected) {
		soft(m.lead, `Running combinations' lead, ${where}`).toBe(expected.text);
		soft(m.mark?.name ?? null, `the lead's mark, ${where}`).toBe(expected.mark);
	}
	soft(m.leadTag, `the lead a paragraph, ${where}`).toBe('P');
	// On screen as text at every size, not a 1 px box (§5.2 Answers; S5 review MUT-04).
	const leadLine = page.locator('[data-pumps-together] [data-combinations-lead]');
	soft(await seenLine(leadLine), `the lead on screen, ${where}`).toBe(true);
	if (m.mark) {
		// Drawn, and an image of that name in the page's accessibility tree, which leaves out
		// what CSS hides (S5 review MUT-03).
		soft(m.mark.seen, `the lead's mark drawn, ${where}`).toBe(true);
		await soft(
			leadLine.locator('xpath=..').getByRole('img', { name: m.mark.name ?? '', exact: true }),
			`the lead's mark an image named "${m.mark.name}" in the accessibility tree, ${where}`
		).toBeVisible();
		soft(m.mark.role, `the lead's mark an image, ${where}`).toBe('img');
		soft(m.mark.beforeLead, `the lead's mark its own element before its <p>, ${where}`).toBe(true);
		soft(m.mark.shape, `the lead's mark's shape, ${where}`).toBe(
			m.mark.name === 'Physically invalid' ? 'octagon' : 'triangle'
		);
	}
	soft(m.caption, `the extremes' caption, ${where}`).toBe('Extremes over these cases');
	soft(m.columns, `the extremes' column headers, ${where}`).toEqual(EXTREMES_COLUMNS);
	soft(m.rows.length, `a row per member, ${where}`).toBeGreaterThan(1);
	soft(m.sideways, `the extremes' box scrolls sideways, ${where}`).toBe(false);
	// A Tab stop and a region only while it overflows (S7's rule, §7 item 25): it never scrolls
	// sideways (above), so neither.
	soft(m.tabindex, `the extremes' box a Tab stop (S7's), ${where}`).toBeNull();
	soft(m.role, `the extremes' box a region (S7's), ${where}`).toBeNull();
	soft(m.containerType, `the extremes' container, ${where}`).toBe('inline-size');
	soft(m.containerWidth, `the container the box's width, ${where}`).toBe(m.width);
	soft(m.display, `the extremes' form, ${where}`).toBe(m.list ? 'block' : 'table');
	soft(m.headClipped, `the header row visually hidden in the list only, ${where}`).toBe(m.list);
	soft(m.frame, `the box's frame, ${where}`).toBe(m.list ? '0px' : '1px');
	for (const row of m.rows) {
		soft(row.nameShown, `"${row.name}" shown to its end, ${where}`).toBe(true);
		soft(
			row.cells.map((c) => c.label),
			`"${row.name}"'s cells under the measures, ${where}`
		).toEqual(EXTREMES_COLUMNS.slice(1));
		if (m.list) {
			soft(row.nameDisplay, `"${row.name}" heads its block, ${where}`).toBe('block');
			soft(row.nameWeight, `"${row.name}" in semibold, ${where}`).toBe('600');
		}
		for (const cell of row.cells) {
			const what = `"${row.name}", ${cell.label}, ${where}`;
			soft(cell.text.trim(), `${what}: its words`).not.toBe('');
			soft(cell.text.includes(cell.label), `${what}: its header outside its text`).toBe(false);
			soft(cell.display, `${what}: its form`).toBe(m.list ? 'block' : 'table-cell');
			soft(cell.before, `${what}: its line header`).toBe(m.list ? lineHeader(cell.label) : 'none');
			const invalid = cell.text.includes('; physically invalid');
			soft(cell.octagons, `${what}: the octagon`).toBe(invalid ? 1 : 0);
			soft(cell.others, `${what}: another icon`).toBe(0);
			soft(cell.triangles, `${what}: a triangle`).toBe(0);
		}
	}
	if (m.list) listLines(m, where);
	await extremesNames(page, m.list, where);
	for (const [i, cell] of m.combos.entries()) {
		soft(cell.octagons, `Running combinations' value cell ${i}: the octagon, ${where}`).toBe(
			cell.marked ? 1 : 0
		);
		soft(cell.triangles, `Running combinations' value cell ${i}: a triangle, ${where}`).toBe(0);
	}
	const axe = await new AxeBuilder({ page })
		.include('[data-pumps-together] [data-extremes]')
		.withRules(['td-has-header', 'th-has-data-cells', 'scope-attr-valid', 'td-headers-attr'])
		.analyze();
	soft(
		axe.violations.map((v) => `${v.id} (${v.nodes.length})`),
		`axe's table rules over the extremes, ${where}`
	).toEqual([]);
	soft(
		axe.passes.length,
		`axe's table rules that passed over the extremes, ${where}`
	).toBeGreaterThan(0);

	// From 26 rem a table: its container narrowed to a list below 26 rem reads the same words in
	// every cell, each line headed by its data-label (§10 S5: the same as at 1280×800).
	if (!m.list) {
		const container = page.locator('[data-pumps-together] [data-combination-extremes]');
		await container.evaluate((el) => (el.style.width = '20rem'));
		const narrowed = await page.evaluate(readExtremes);
		if (narrowed?.list) {
			listLines(narrowed, `narrowed to 20 rem, ${where}`);
			await extremesNames(page, true, `narrowed to 20 rem, ${where}`);
		}
		await container.evaluate((el) => (el.style.width = ''));
		soft(narrowed?.list, `the extremes narrowed to 20 rem a list, ${where}`).toBe(true);
		soft(narrowed?.display, `the extremes narrowed, its form, ${where}`).toBe('block');
		soft(
			narrowed?.rows.map((r) => [r.name, ...r.cells.map((c) => c.text)]),
			`the extremes narrowed to a list: every cell's words as in the table, ${where}`
		).toEqual(m.rows.map((r) => [r.name, ...r.cells.map((c) => c.text)]));
		soft(
			narrowed?.rows.flatMap((r) => r.cells.map((c) => c.before)),
			`the extremes narrowed: each line headed by its data-label, ${where}`
		).toEqual(m.rows.flatMap((r) => r.cells.map((c) => lineHeader(c.label))));
		soft(narrowed?.sideways, `the extremes narrowed scroll sideways, ${where}`).toBe(false);
	}
}

// ---- S5: Running combinations' order, lines and names (§5.3, §9 S5, §10 S5) ------------------

/**
 * §5.7 row 11: the open card, the condenser's after Add cases at 1280×800, at most this: the
 * measurement + 10 %. S5 set 10,501 from its 9,547 px (S4's 7,418; §5.7 estimated about 5,650):
 * each flagged pump's flags visible under its row, and the names wrapping at 12 rem in 42 rows.
 * Since S6b (§9 S6b) Running combinations is a ResultsTable, its box held to ResultsTable's
 * height there (608 px, scrolling inside, its headings sticky), so the card is 5,724 px: 6,296.
 * Nit 5's slice 5b drew it 5,741 px; slice 5c 5,693 px (owner, 2026-11-12, nit 5;
 * docs/proposals/pumps-nits.md item 5, Budgets), the group legend 48 px shorter without its six
 * members' points: tightened to 5,693 + 10 %.
 */
const OPEN_CARD_1280 = 6_262;

/**
 * Running combinations as laid out (viewport px): its box and form; each case's group, its
 * heading's lines, its members' names and its flag lines, each read against the box's visible
 * width with the box at its start and scrolled to its end (the lines, names and flag lines are
 * sticky, §5.3); the cases of "Cases on this chart", ticked or not, in their numbers' order, each
 * with its case's number (owner, 2026-11-12, nit 5, Q2 "By list place"; docs/proposals/pumps-nits.md
 * item 5, slice 5b); and "Other cases' station duties" while drawn (a list below 640 px, §9 S5).
 * Each heading's words are read beside its case's number, which is read from its box.
 */
function readCombinations() {
	const card = document.querySelector('[data-pumps-together]');
	// The box: a ResultsTable's since S6b, the table's in the block that holds its controls (a
	// region only while it overflows since S7, §9 S7).
	const block = card?.querySelector<HTMLElement>('[data-running-combinations]');
	const box = block?.querySelector<HTMLElement>('table[role="table"]')?.parentElement;
	if (!card || !block || !box) return null;
	const table = box.querySelector('table')!;
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	/** An element's words without its aria-hidden marks (a ring; a slot's symbol before nit 5). */
	const words = (el: Element) => {
		const copy = el.cloneNode(true) as Element;
		for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
		return squash(copy.textContent);
	};
	/** An element's words beside its case's number: without its CaseTag, box and words (nit 5). */
	const beside = (el: Element) => {
		const copy = el.cloneNode(true) as Element;
		for (const tag of copy.querySelectorAll('[data-case-tag]')) tag.remove();
		return squash(copy.textContent);
	};
	/** The case's number in its CaseTag's box inside `el`, "Base", "3"; null without one (nit 5). */
	const tagOf = (el: Element | null | undefined) => {
		const tag = el?.querySelector('[data-case-tag]');
		if (!tag) return null;
		const shown =
			tag.getAttribute('aria-hidden') === 'true' ? tag : tag.querySelector('[aria-hidden="true"]');
		return shown ? squash(shown.textContent) : null;
	};
	const seen = (el: Element) => {
		const r = el.getBoundingClientRect();
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			r.width > 1 &&
			r.height > 1
		);
	};
	const shownWhole = (el: Element) => el.scrollWidth <= el.clientWidth + 1;
	const b = box.getBoundingClientRect();
	const left = b.left + box.clientLeft;
	const right = left + box.clientWidth;
	const inView = (el: Element) => {
		const r = el.getBoundingClientRect();
		return r.left >= left - 0.5 && r.right <= right + 0.5;
	};
	const read = () =>
		[...table.querySelectorAll(':scope > tbody')].map((tbody) => {
			const heading = tbody.querySelector('th[scope="rowgroup"]')!;
			return {
				// Its case's number, in the box before the name (nit 5, slice 5b).
				tag: tagOf(heading.firstElementChild),
				lines: [...heading.children].map((line) => ({
					text: beside(line),
					// On screen, not only in its place (S6 review MUT-03: a line made invisible kept
					// its text, position and box).
					seen: seen(line),
					position: getComputedStyle(line).position,
					inView: inView(line),
					shown: shownWhole(line)
				})),
				members: [...tbody.querySelectorAll('th[scope="row"]')].map((th) => {
					const name = th.firstElementChild!;
					const own = name.querySelector('span.min-w-0');
					return {
						name: words(name),
						button: name.tagName === 'BUTTON',
						inView: inView(name),
						shown: shownWhole(name) && [...name.children].every(shownWhole),
						// Where its words start in its row header (nit 5, NAME_INSET).
						inset: own ? own.getBoundingClientRect().left - th.getBoundingClientRect().left : null
					};
				}),
				notes: [...tbody.querySelectorAll<HTMLElement>('[data-row-notes]')].map((note) => ({
					id: note.dataset.rowNotes ?? '',
					label: note.dataset.label ?? '',
					text: squash(note.textContent),
					inView: inView(note),
					said: [...note.querySelectorAll('li')].map((li) => {
						// The flag's sentence, its own element after the pill: drawn as text, not
						// only its item (§10 Flags: the flag text visible; S5 review MUT-01).
						const text = li.querySelector('[data-flag-text]');
						return {
							seen: seen(li),
							inView: inView(li),
							textSeen:
								!!text &&
								seen(text) &&
								!text.closest('.sr-only') &&
								text.getBoundingClientRect().height >= 12 &&
								squash(text.textContent) !== '',
							textInView: !!text && inView(text)
						};
					})
				}))
			};
		});
	const atStart = read();
	const sideways = box.scrollWidth > box.clientWidth + 1;
	box.scrollLeft = box.scrollWidth;
	const atEnd = read();
	box.scrollLeft = 0;
	const fieldset = [...card.querySelectorAll('fieldset')].find(
		(f) => squash(f.querySelector('legend')?.textContent) === 'Cases on this chart'
	);
	const shownTag = fieldset?.querySelector(':scope > div > span');
	const duties = card.querySelector<HTMLElement>('[data-other-duties]');
	const dutiesTable = duties?.querySelector('table');
	const dutiesHead = dutiesTable?.querySelector('thead');
	return {
		containerType: getComputedStyle(box).containerType,
		sideways,
		list: getComputedStyle(table).display === 'block',
		height: Math.round(b.height),
		columns: [...table.querySelectorAll('thead th')].map((th) => squash(th.textContent)),
		nones: [...table.querySelectorAll('td')].filter((td) => squash(td.textContent) === 'None')
			.length,
		titles: table.querySelectorAll('[title]').length,
		atStart,
		atEnd,
		// Each entry's words and its case's number: the case shown's tag, then each box's label.
		chartOrder:
			fieldset && shownTag
				? [
						{ name: beside(shownTag), tag: tagOf(shownTag) },
						...[...fieldset.querySelectorAll('label')].map((label) => ({
							name: words(label.querySelector('span.min-w-0') ?? label),
							tag: tagOf(label)
						}))
					]
				: null,
		duties:
			duties && dutiesTable && dutiesHead && seen(duties)
				? {
						display: getComputedStyle(dutiesTable).display,
						sideways: duties.scrollWidth > duties.clientWidth + 1,
						headClipped:
							getComputedStyle(dutiesHead).position === 'absolute' &&
							dutiesHead.getBoundingClientRect().width <= 1,
						names: [...dutiesTable.querySelectorAll('tbody th')].map((th) => ({
							name: words(th),
							shown: shownWhole(th)
						})),
						cells: [...dutiesTable.querySelectorAll<HTMLElement>('tbody td[data-label]')].map(
							(td) => ({
								label: td.dataset.label ?? '',
								text: squash(td.textContent),
								before: getComputedStyle(td, '::before').content,
								// A number cell (a pair) or a cell of words (S5 review LAYOUT-1).
								numeric: /tabular-nums/.test(td.className),
								style: `${getComputedStyle(td).fontSize} ${getComputedStyle(td).color} ${getComputedStyle(td).fontWeight}`,
								beforeStyle: `${getComputedStyle(td, '::before').fontSize} ${getComputedStyle(td, '::before').color} ${getComputedStyle(td, '::before').fontWeight}`
							})
						)
					}
				: null
	};
}

/**
 * S5's second half at the size shown (soft): Running combinations' order, lines and names (§5.3,
 * §9 S5). The box an inline-size container; the case shown first, then the cases in the chart's
 * order, ticked or not; each line of a group's heading sticky (in the table) and in view at the
 * box's start and end, shown to its end; no Flags column and no "None"; a flag line under each
 * flagged pump, its text visible inside the box's visible width; names shown to their end, trace
 * buttons in the shown case's group only; the list below 640 px with no sideways scroll; "Other
 * cases' station duties" a list below 640 px. And §5.7 row 11, the condenser's open card.
 */
async function combinationsPart(
	page: Page,
	view: string,
	where: string,
	data: Awaited<ReturnType<typeof measure>> | null
) {
	const soft = expect.configure({ soft: true });
	const m = await page.evaluate(readCombinations);
	const size = sizeOf(page);
	if (data?.card?.open) {
		console.log(`${where}: the open card ${data.card.height} px`);
		if (view === '3-condenser' && size === '1280x800') {
			soft(data.card.height, `the open card's height, ${where}`).toBeLessThanOrEqual(
				OPEN_CARD_1280
			);
		}
	}
	if (!m) return;
	const flagLines = m.atStart.reduce((n, g) => n + g.notes.length, 0);
	console.log(
		`${where}: Running combinations a ${m.list ? 'list' : 'table'}, ${m.height} px, ${m.atStart.length} cases, ${flagLines} flag lines${m.sideways ? ', scrolls sideways' : ''}`
	);
	soft(m.containerType, `Running combinations' box a container, ${where}`).toBe('inline-size');
	soft(m.list, `Running combinations a list below 640 px only, ${where}`).toBe(
		page.viewportSize()!.width < 640
	);
	if (m.list) soft(m.sideways, `Running combinations' list scrolls sideways, ${where}`).toBe(false);
	soft(m.columns, `no Flags column, ${where}`).not.toContain('Flags');
	soft(m.nones, `"None" in Running combinations, ${where}`).toBe(0);
	soft(m.titles, `a tooltip in Running combinations, ${where}`).toBe(0);
	// The order (§5.3), since nit 5 (owner, 2026-11-12, Q2 "By list place"; pumps-nits.md item 5,
	// slice 5b): the case shown, then every other case in its number's order ("Base", then 1 to n
	// by the Scenarios list), with values or not, each heading led by its number, one per case;
	// "Cases on this chart" lists the cases it holds in the same order with the same numbers.
	const cases = m.atStart.map((g) => g.lines[0]?.text ?? '');
	const tags = m.atStart.map((g) => g.tag);
	const rank = (tag: string | null) => (tag === 'Base' ? 0 : Number(tag));
	soft(tags, `each case's number in its heading, ${where}`).not.toContain(null);
	soft(new Set(tags).size, `one number per case in Running combinations, ${where}`).toBe(
		tags.length
	);
	soft(
		tags.slice(1).map(rank),
		`Running combinations in number order after the case shown, ${where}`
	).toEqual(
		tags
			.slice(1)
			.map(rank)
			.sort((a, b) => a - b)
	);
	if (m.chartOrder) {
		soft(m.chartOrder.length, `"Cases on this chart" listed, ${where}`).toBeGreaterThan(1);
		soft(
			m.atStart
				.map((g, i) => ({ name: cases[i]!, tag: g.tag }))
				.filter((c) => m.chartOrder!.some((o) => o.name === c.name)),
			`"Cases on this chart" in Running combinations' order, with its numbers, ${where}`
		).toEqual(m.chartOrder);
	}
	soft(cases[0], `the case shown first, ${where}`).toMatch(/ \(shown\)/);
	for (const [label, groups] of [
		['at its start', m.atStart],
		['scrolled to its end', m.atEnd]
	] as const) {
		for (const [g, group] of groups.entries()) {
			const what = `"${cases[g]}" ${label}, ${where}`;
			for (const line of group.lines) {
				soft(line.seen, `${what}: "${line.text.slice(0, 40)}" on screen`).toBe(true);
				soft(line.position, `${what}: "${line.text.slice(0, 40)}" sticky`).toBe(
					m.list ? 'static' : 'sticky'
				);
				soft(line.inView, `${what}: "${line.text.slice(0, 40)}" in the box's view`).toBe(true);
				soft(line.shown, `${what}: "${line.text.slice(0, 40)}" shown to its end`).toBe(true);
			}
			for (const member of group.members) {
				soft(member.button, `${what}: "${member.name}" a trace button`).toBe(g === 0);
				soft(member.inView, `${what}: "${member.name}" in the box's view`).toBe(true);
				soft(member.shown, `${what}: "${member.name}" shown to its end`).toBe(true);
				// Nit 5: its words at its row header's edge, no column kept for a slot symbol.
				soft(member.inset, `${what}: where "${member.name}" starts`).not.toBeNull();
				soft(member.inset ?? 99, `${what}: where "${member.name}" starts`).toBeLessThanOrEqual(
					NAME_INSET + 0.5
				);
			}
			for (const note of group.notes) {
				soft(note.label, `${what}: a flag line's label`).toBe('Flags');
				soft(
					group.members.some((member) => note.text.startsWith(`${member.name}, flags:`)),
					`${what}: the flag line of ${note.id} named by its pump`
				).toBe(true);
				soft(note.inView, `${what}: the flag line of ${note.id} in the box's view`).toBe(true);
				soft(note.said.length, `${what}: the flag line of ${note.id}'s flags`).toBeGreaterThan(0);
				for (const said of note.said) {
					soft(said.seen, `${what}: a flag of ${note.id} visible`).toBe(true);
					soft(said.inView, `${what}: a flag of ${note.id} inside the box's view`).toBe(true);
					soft(said.textSeen, `${what}: a flag of ${note.id}: its text visible`).toBe(true);
					soft(said.textInView, `${what}: a flag of ${note.id}: its text in the box's view`).toBe(
						true
					);
				}
			}
		}
	}
	// S6b (§9 S6b): a ResultsTable, its controls, names, flag lines and shadow, in its own order.
	await combinationsTablePart(page, where, 'grouped');
	if (m.duties) {
		const list = page.viewportSize()!.width < 640;
		soft(m.duties.display, `"Other cases' station duties" a list below 640 px only, ${where}`).toBe(
			list ? 'block' : 'table'
		);
		soft(m.duties.headClipped, `its header row visually hidden in the list only, ${where}`).toBe(
			list
		);
		if (list) soft(m.duties.sideways, `its list scrolls sideways, ${where}`).toBe(false);
		for (const name of m.duties.names) {
			soft(name.shown, `"${name.name}" shown to its end in its duties, ${where}`).toBe(true);
		}
		soft(m.duties.cells.length, `"Other cases' station duties"' cells, ${where}`).toBeGreaterThan(
			0
		);
		for (const cell of m.duties.cells) {
			// A number's column's words alone (a flex pair), a cell of words' with a space.
			soft(cell.before, `a duty's line header (${cell.label}), ${where}`).toBe(
				list ? (cell.numeric ? `"${cell.label}"` : lineHeader(cell.label)) : 'none'
			);
			soft(cell.text.includes(cell.label), `a duty's header outside its text, ${where}`).toBe(
				false
			);
		}
		// In the list a cell of words in the list's value style, a number's (14 px slate-900), so
		// its column's words and its answer read apart (S5 review LAYOUT-1).
		const numbers = [...new Set(m.duties.cells.filter((c) => c.numeric).map((c) => c.style))];
		const words = m.duties.cells.filter((c) => !c.numeric && c.text !== '—');
		soft(numbers.length, `one style for the duties' numbers, ${where}`).toBe(1);
		if (list) {
			soft(words.length, `"Other cases' station duties"' cells of words, ${where}`).toBeGreaterThan(
				0
			);
			for (const cell of words) {
				const what = `"${cell.label}: ${cell.text.slice(0, 30)}", ${where}`;
				soft(cell.style, `${what}: its words as a number's`).toBe(numbers[0]);
				soft(cell.style, `${what}: its words apart from its column's`).not.toBe(cell.beforeStyle);
			}
		}
		await cellNames(
			page.locator('[data-pumps-together] [data-other-duties] tbody td[data-label]'),
			list,
			`"Other cases' station duties", ${where}`
		);
	}
}

// ---- S6b: Running combinations a ResultsTable (§9 S6b) -----------------------------------------

/**
 * Running combinations as a ResultsTable (§9 S6b; the owner's answer 3, §12) in either form, as
 * laid out (viewport px): its controls (Fields, Flagged only, a phone's "Sort by" with its room for
 * its longest field, the headings' sort buttons); its form, a row group per case or one flat table
 * with a Case column; each pump's row (its name, its case, its NPSH margin ratio, its NPSH reading
 * since nit 4 (pumps-nits.md item 4), a trace button or not,
 * in sight and shown to its end) and the flag line under it; and every element inside the box
 * that paints a fill over its right edge, where the sideways shadow is drawn (§15 item 157), with
 * the box scrolled to show more on its right and read screen by screen down it. A stale case's
 * amber is left out: it is its look (§5.3 Invalid and stale).
 */
function readCombinationsTable() {
	const block = document.querySelector<HTMLElement>(
		'[data-pumps-together] [data-running-combinations]'
	);
	// The table's box (a region only while it overflows since S7, §9 S7).
	const box = block?.querySelector<HTMLElement>('table[role="table"]')?.parentElement;
	const table = box?.querySelector('table');
	if (!block || !box || !table) return null;
	const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
	// In sight at a size of its own, inside no visually hidden box (readGroupTable's rule).
	const seen = (el: Element | null) => {
		if (!el) return false;
		const r = el.getBoundingClientRect();
		for (let a: Element | null = el; a; a = a.parentElement) {
			const b = a.getBoundingClientRect();
			if (getComputedStyle(a).overflow === 'hidden' && (b.width <= 1 || b.height <= 1)) {
				return false;
			}
		}
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			r.width > 1 &&
			r.height > 1
		);
	};
	const whole = (el: Element | null) => !!el && el.scrollWidth <= el.clientWidth + 1;
	const headerRoom = (td: Element) => {
		const css = getComputedStyle(td, '::before');
		if (css.content === 'none' || !td.firstElementChild) return null;
		const context = document.createElement('canvas').getContext('2d')!;
		context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
		const text = css.content.replace(/^"|"$/g, '');
		return {
			room: td.firstElementChild.getBoundingClientRect().left - td.getBoundingClientRect().left,
			text: Math.ceil(context.measureText(text).width)
		};
	};
	const drawn = (el: Element | null) => {
		if (!el) return '';
		const copy = el.cloneNode(true) as Element;
		for (const hidden of copy.querySelectorAll('.sr-only')) hidden.remove();
		return squash(copy.textContent);
	};
	const b = box.getBoundingClientRect();
	const left = b.left + box.clientLeft;
	const right = left + box.clientWidth;
	const inWidth = (el: Element) => {
		const r = el.getBoundingClientRect();
		return r.left >= left - 0.5 && r.right <= right + 0.5;
	};
	const select = block.querySelector<HTMLSelectElement>(
		'select[aria-label="Sort by, Running combinations"]'
	);
	const fields = [...block.querySelectorAll('button')].find((x) =>
		squash(x.textContent).startsWith('Fields')
	);
	const flagged = [...block.querySelectorAll('label')].find((l) =>
		squash(l.textContent).startsWith('Flagged only')
	);
	let sortRoom: {
		name: string;
		text: number;
		room: number;
		chosen: { name: string; text: number };
	} | null = null;
	if (select && seen(select)) {
		const css = getComputedStyle(select);
		const context = document.createElement('canvas').getContext('2d')!;
		context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
		const longest = [...select.options].reduce(
			(widest, option) => {
				const width = context.measureText(option.text).width;
				return width > widest.width ? { name: option.text, width } : widest;
			},
			{ name: '', width: 0 }
		);
		const chosen = select.selectedOptions[0]?.text ?? '';
		sortRoom = {
			name: longest.name,
			text: Math.ceil(longest.width),
			room: Math.floor(
				select.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)
			),
			// The field shown while sorted, beside its direction button (S6 review TBL-4).
			chosen: { name: chosen, text: Math.ceil(context.measureText(chosen).width) }
		};
	}
	const headings = [...table.querySelectorAll('thead th')].map((h) => ({
		name: squash(h.textContent),
		button: !!h.querySelector('button'),
		seen: seen(h.querySelector('button') ?? h)
	}));
	const bodies = [...table.querySelectorAll(':scope > tbody')];
	/**
	 * A case's words beside its number (nit 5, slice 5b: a box before each case's name, in its
	 * heading and in the Case column), and the number in that box ("Base", "3").
	 */
	const beside = (el: Element | null | undefined) => {
		if (!el) return '';
		const copy = el.cloneNode(true) as Element;
		for (const tag of copy.querySelectorAll('[data-case-tag]')) tag.remove();
		return squash(copy.textContent);
	};
	const tagOf = (el: Element | null | undefined) => {
		const tag = el?.querySelector('[data-case-tag]');
		if (!tag) return null;
		const shown =
			tag.getAttribute('aria-hidden') === 'true' ? tag : tag.querySelector('[aria-hidden="true"]');
		return shown ? squash(shown.textContent) : null;
	};
	const headingOf = (tr: Element) =>
		tr.closest('tbody')?.querySelector('th[scope="rowgroup"] > :first-child');
	const groupOf = (tr: Element) => beside(headingOf(tr));
	const rows = [...table.querySelectorAll(':scope > tbody > tr')]
		.filter((r) => r.querySelector('th[scope="row"]'))
		.map((r) => {
			const name = r.querySelector('th[scope="row"] span.min-w-0');
			const kase = r.querySelector('td[data-label="Case"]');
			const notes = r.nextElementSibling?.querySelector<HTMLElement>('[data-row-notes]') ?? null;
			return {
				name: squash(name?.textContent),
				nameSeen: seen(name),
				nameWhole: whole(name),
				case: kase ? beside(kase) : groupOf(r),
				// Its case's number, in its Case cell's box or its heading's (nit 5, slice 5b).
				caseTag: tagOf(kase ?? headingOf(r)),
				caseCell: kase
					? {
							// Its words in sight, not only its cell (whose header is ::before content).
							seen: seen(kase.firstElementChild ?? kase),
							whole: whole(kase) && whole(kase.firstElementChild),
							before: getComputedStyle(kase, '::before').content,
							// A phone's header ("Case") whole on its line: the room before the words
							// against the header's own width (never "Cas" over "e").
							headerRoom: headerRoom(kase)
						}
					: null,
				// Its words as drawn: a marked value's "physically invalid:" is for screen readers.
				ratio: drawn(r.querySelector('td[data-label="NPSH margin ratio"]')),
				// The margin hidden by default (pumps-nits.md item 4, review E-1-4).
				marginCell: r.querySelector('td[data-label="NPSH margin (m)"]') !== null,
				head: r.querySelector('td[data-label^="Head"]') !== null,
				button: !!r.querySelector('th[scope="row"] button'),
				flags: notes
					? {
							id: notes.dataset.rowNotes ?? '',
							label: notes.dataset.label ?? '',
							hidden: [...notes.querySelectorAll('.sr-only')].map((e) => squash(e.textContent)),
							said: [...notes.querySelectorAll('[data-flag-text]')].map((t) => ({
								seen: seen(t),
								inWidth: inWidth(t),
								words: squash(t.textContent)
							}))
						}
					: null
			};
		});
	// Each value on its line: in a row, the first line of every cell's words (a marked value's
	// amount after its octagon included) shares one baseline with the cells beside it (§15 item
	// 157: a marked value 3 px above its line on a phone; EXT-2). A case's number in its box before
	// the Case column's words (nit 5, slice 5b) is a box, not words: the words after it are read,
	// and the box is held to a line of its cell instead: its words' first line (its middle within
	// 1 px of theirs), or the whole line before it, where a word too long for the room left after
	// the box starts on the next line (a 40-character unbroken name: `tagsAbove`, logged, and
	// since pumps-nits.md §11.4, leftover L12, asserted empty: the box beside the name). A
	// member's State is a status pill since pumps-nits.md §11 (leftover L22), a 20 px box of 12 px
	// words, as Results per pump's: a box too, its words not read, the box held to its row's line
	// instead (its middle within 1 px of the first line of the cells beside it: `pillsOffLine`).
	// Moved: before L22 its plain words were read as a value's.
	const offLine: string[] = [];
	const tagsOffLine: string[] = [];
	const tagsAbove: string[] = [];
	const tagLines: number[] = [];
	const pillsOffLine: string[] = [];
	for (const tr of [...table.querySelectorAll(':scope > tbody > tr')].slice(0, 60)) {
		const lines: { cell: string; top: number; bottom: number }[] = [];
		const pills: { cell: string; top: number; bottom: number }[] = [];
		for (const td of tr.querySelectorAll<HTMLElement>(':scope > td[data-label]')) {
			const pill = td.querySelector('[data-status-pill]')?.getBoundingClientRect();
			if (pill && pill.height > 1) {
				pills.push({
					cell: `${td.dataset.label}: ${squash(td.textContent)}`,
					top: pill.top,
					bottom: pill.bottom
				});
			}
			const walker = document.createTreeWalker(td, NodeFilter.SHOW_TEXT);
			for (let n = walker.nextNode(); n; n = walker.nextNode()) {
				if (!n.textContent?.trim() || n.parentElement?.closest('.sr-only')) continue;
				if (n.parentElement?.closest('[data-case-tag]')) continue;
				if (n.parentElement?.closest('[data-status-pill]')) continue;
				const range = document.createRange();
				range.selectNodeContents(n);
				const r = range.getClientRects()[0];
				if (r && r.height > 1) {
					lines.push({
						cell: `${td.dataset.label}: ${squash(td.textContent)}`,
						top: r.top,
						bottom: r.bottom
					});
					const box = td
						.querySelector('[data-case-tag]')
						?.querySelector(':scope > [aria-hidden="true"]')
						?.getBoundingClientRect();
					if (box) {
						const delta = (box.top + box.bottom - r.top - r.bottom) / 2;
						const line = parseFloat(getComputedStyle(n.parentElement!).lineHeight);
						const what = `"${beside(td).slice(0, 40)}": its box ${Math.round(box.top)} to ${Math.round(box.bottom)}, its words ${Math.round(r.top)} to ${Math.round(r.bottom)}`;
						tagLines.push(Math.round(delta * 10) / 10);
						if (Math.abs(delta + line) <= 1) tagsAbove.push(what);
						else if (Math.abs(delta) > 1) tagsOffLine.push(what);
					}
				}
				break;
			}
		}
		for (const a of lines) {
			for (const c of lines) {
				if (Math.abs(a.top - c.top) < 6 && Math.abs(a.bottom - c.bottom) > 0.5) {
					offLine.push(`"${a.cell.slice(0, 40)}" against "${c.cell.slice(0, 40)}"`);
				}
			}
		}
		for (const p of pills) {
			for (const c of lines) {
				if (Math.abs(p.top - c.top) >= 6) continue;
				const delta = (p.top + p.bottom - c.top - c.bottom) / 2;
				if (Math.abs(delta) > 1) {
					pillsOffLine.push(
						`"${p.cell.slice(0, 40)}" ${Math.round(delta * 10) / 10} px from "${c.cell.slice(0, 40)}"`
					);
				}
			}
		}
	}
	// The fills over the box's right edge, screen by screen, the box scrolled to its middle.
	const covers: string[] = [];
	const sideways = box.scrollWidth > box.clientWidth + 1;
	if (sideways) {
		const [x0, y0] = [box.scrollLeft, box.scrollTop];
		box.scrollLeft = Math.floor((box.scrollWidth - box.clientWidth) / 2);
		const clear = (c: string) => c === 'rgba(0, 0, 0, 0)' || c === 'transparent';
		const top = b.top + box.clientTop;
		for (let at = 0; at < box.scrollHeight; at += Math.max(1, box.clientHeight)) {
			box.scrollTop = at;
			for (const el of box.querySelectorAll('tbody *')) {
				const bg = getComputedStyle(el).backgroundColor;
				if (clear(bg)) continue;
				const r = el.getBoundingClientRect();
				if (r.right <= right - 12 || r.left >= right) continue;
				if (r.bottom <= top || r.top >= top + box.clientHeight) continue;
				const tr = el.closest('tr');
				const stale =
					groupOf(el).includes('(out of date)') ||
					squash(tr?.querySelector('td[data-label="Case"]')?.textContent).includes(
						'(out of date)'
					) ||
					squash(
						tr?.previousElementSibling?.querySelector('td[data-label="Case"]')?.textContent
					).includes('(out of date)');
				if (stale) continue;
				covers.push(`<${el.tagName.toLowerCase()}> "${squash(el.textContent).slice(0, 30)}" ${bg}`);
			}
			if (box.scrollHeight <= box.clientHeight) break;
		}
		box.scrollLeft = x0;
		box.scrollTop = y0;
	}
	return {
		height: Math.round(b.height),
		scrollHeight: box.scrollHeight,
		list: getComputedStyle(table).display === 'block',
		sideways,
		flat: headings.some((h) => h.name === 'Case'),
		groups: bodies.map((t) =>
			t.querySelector('th[scope="rowgroup"]') ? groupOf(t.querySelector('tr')!) : null
		),
		headings,
		select: select ? { seen: seen(select), top: select.getBoundingClientRect().top } : null,
		sortRoom,
		// A count in Fields' name (a field hidden), drawn while no sort is on (review A2).
		counted:
			/\(\d+ of \d+\)/.test(fields?.getAttribute('aria-label') ?? '') &&
			select?.selectedOptions[0]?.text === 'Table order',
		fields: fields ? { seen: seen(fields), top: fields.getBoundingClientRect().top } : null,
		flagged: flagged ? { seen: seen(flagged), text: squash(flagged.textContent) } : null,
		rows,
		offLine: [...new Set(offLine)].slice(0, 6),
		pillsOffLine: [...new Set(pillsOffLine)].slice(0, 6),
		tagsOffLine: tagsOffLine.slice(0, 6),
		tagsAbove: [...new Set(tagsAbove.map((t) => t.replace(/: its box.*/, '')))],
		// Each Case cell's box middle from its words' middle, px (logged).
		tagLines: [...new Set(tagLines)],
		covers: [...new Set(covers)]
	};
}

/**
 * A phone's "Sort by" in `block` with field `name` chosen: its text's width and the room the field
 * gives it then (MENULIST_INNER is the caller's), and the table's own order again after. A table
 * with a field hidden by default has a count in Fields' name, drawn beside Sort while no sort is
 * on and for screen readers only while one is, so the field chosen shows whole (review
 * PUMPS-NITS-A2, Results per pump; the card's two tables since nit 4 hid their NPSH margin by
 * default, pumps-nits.md item 4, review E-1-4): their longest field is measured chosen, as it is
 * seen (S6 review TBL-4, §15 item 17), rather than in the room the count leaves while unsorted.
 */
async function chosenRoom(block: Locator, name: string): Promise<{ room: number; text: number }> {
	const select = block.getByRole('combobox', { name: /^Sort by, / });
	await select.selectOption({ label: name });
	await expect(block.getByRole('button', { name: /lowest first|highest first/ })).toHaveCount(1);
	const m = await select.evaluate((el) => {
		const s = el as HTMLSelectElement;
		const css = getComputedStyle(s);
		const context = document.createElement('canvas').getContext('2d')!;
		context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
		return {
			text: Math.ceil(context.measureText(s.selectedOptions[0]?.text ?? '').width),
			room: Math.floor(s.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight))
		};
	});
	await select.selectOption({ label: 'Table order' });
	await expect(block.getByRole('button', { name: /lowest first|highest first/ })).toHaveCount(0);
	return m;
}

/**
 * Running combinations' S6b checks at the size shown (soft): its controls in sight (Fields,
 * Flagged only, the headings' sort buttons from 640 px, "Sort by" below it on one line with Fields,
 * showing its longest field to its end while unsorted, §15 item 17), its form as expected, a
 * trace button in each row of the shown case and in no other, every name and Case cell in sight
 * and shown to its end, each flag line under its own pump with its sentences in sight inside the
 * box's visible width, and no fill over the box's right edge, where its shadow is (§15 item 157).
 */
async function combinationsTablePart(page: Page, where: string, form: 'grouped' | 'flat') {
	const soft = expect.configure({ soft: true });
	const m = await page.evaluate(readCombinationsTable);
	if (!m) return null;
	const phone = (page.viewportSize()?.width ?? 1280) < 640;
	console.log(
		`${where}: Running combinations ${form}, a ${m.list ? 'list' : 'table'}, its box ${m.height} px (holding ${m.scrollHeight}), ${m.rows.length} rows, ${m.rows.filter((r) => r.flags).length} flag lines${m.sortRoom ? `, Sort by ${m.sortRoom.room} px for "${m.sortRoom.name}" (${m.sortRoom.text})` : ''}${m.flagged ? `, "${m.flagged.text}"` : ''}`
	);
	soft(m.flat, `Running combinations ${form}, ${where}`).toBe(form === 'flat');
	if (form === 'flat') {
		soft(m.groups, `one row group, no case heading, ${where}`).toEqual([null]);
		soft(
			m.headings.slice(0, 2).map((h) => h.name),
			`Pump and Case first, ${where}`
		).toEqual(['Pump', 'Case']);
	} else {
		soft(
			m.groups.every((g) => !!g),
			`a heading on every row group, ${where}`
		).toBe(true);
	}
	soft(m.fields?.seen, `Running combinations' Fields in sight, ${where}`).toBe(true);
	if (m.flagged) soft(m.flagged.seen, `its Flagged only in sight, ${where}`).toBe(true);
	for (const h of m.headings) {
		if (!h.button) continue;
		soft(h.seen, `its heading "${h.name}" a sort in sight, ${where}`).toBe(!phone);
	}
	if (phone) {
		soft(m.select?.seen, `its "Sort by" in sight, ${where}`).toBe(true);
		soft(
			Math.abs((m.select?.top ?? 0) - (m.fields?.top ?? 99)) < 12,
			`its "Sort by" and Fields on one line, ${where}`
		).toBe(true);
		if (m.sortRoom && form === 'grouped') {
			const room = m.counted
				? await chosenRoom(
						page.locator('[data-pumps-together] [data-running-combinations]'),
						m.sortRoom.name
					)
				: { room: m.sortRoom.room, text: m.sortRoom.text };
			soft(
				room.room - MENULIST_INNER,
				`room in its "Sort by" for "${m.sortRoom.name}"${m.counted ? ' chosen' : ''}, ${where}`
			).toBeGreaterThanOrEqual(room.text);
		}
		// Sorted, the field it shows whole beside its direction button (S6 review TBL-4).
		if (m.sortRoom && form === 'flat') {
			soft(
				m.sortRoom.room - MENULIST_INNER,
				`room in its "Sort by" for "${m.sortRoom.chosen.name}" chosen, ${where}`
			).toBeGreaterThanOrEqual(m.sortRoom.chosen.text);
		}
	} else {
		soft(m.select?.seen ?? false, `its "Sort by" out of sight from 640 px, ${where}`).toBe(false);
	}
	soft(m.rows.length, `Running combinations' rows, ${where}`).toBeGreaterThan(0);
	for (const r of m.rows) {
		const what = `"${r.name}" in "${r.case}", ${where}`;
		// Its case's number before its case's words, in either form (nit 5, slice 5b).
		soft(r.caseTag, `${what}: its case's number`).toMatch(/^(Base|\d+)$/);
		soft(r.nameSeen, `${what}: its name in sight`).toBe(true);
		soft(r.nameWhole, `${what}: its name shown to its end`).toBe(true);
		soft(r.button, `${what}: a trace button in the shown case's rows only`).toBe(
			/\(shown\)/.test(r.case)
		);
		if (form === 'flat') {
			soft(r.caseCell?.seen, `${what}: its Case in sight`).toBe(true);
			soft(r.caseCell?.whole, `${what}: its Case shown to its end`).toBe(true);
			soft(r.caseCell?.before, `${what}: its Case's line header`).toBe(phone ? '"Case"' : 'none');
			if (phone && r.caseCell?.headerRoom) {
				soft(
					r.caseCell.headerRoom.room + 0.5,
					`${what}: its Case's line header whole before its words`
				).toBeGreaterThanOrEqual(r.caseCell.headerRoom.text);
			}
		}
		if (r.flags) {
			soft(r.flags.label, `${what}: its flag line labelled`).toBe('Flags');
			soft(r.flags.hidden, `${what}: its flag line named by its pump`).toEqual([
				`${r.name}, flags:`
			]);
			soft(r.flags.said.length, `${what}: its flags`).toBeGreaterThan(0);
			for (const said of r.flags.said) {
				soft(said.seen, `${what}: "${said.words.slice(0, 40)}" in sight`).toBe(true);
				soft(said.inWidth, `${what}: "${said.words.slice(0, 40)}" inside the box's width`).toBe(
					true
				);
			}
		}
	}
	soft(m.offLine, `Running combinations' values off their line, ${where}`).toEqual([]);
	soft(m.pillsOffLine, `Running combinations' status pills off their line, ${where}`).toEqual([]);
	if (form === 'flat') {
		console.log(
			`${where}: each Case cell's box ${m.tagLines.join(', ')} px from its words' middle${m.tagsAbove.length ? `; on the line before its words in ${m.tagsAbove.join(', ')}` : ''}`
		);
		soft(m.tagLines.length, `the Case cells' boxes, ${where}`).toBeGreaterThan(0);
		// Since pumps-nits.md §11.4 (leftover L12) a case's box and its name are one unit, the box
		// beside the name's first line: none on the line before its words (logged and allowed
		// before).
		soft(m.tagsAbove, `a Case cell's box on the line before its words, ${where}`).toEqual([]);
	}
	soft(m.tagsOffLine, `a Case cell's box off its words' line, ${where}`).toEqual([]);
	soft(m.covers, `fills over Running combinations' right shadow, ${where}`).toEqual([]);
	return m;
}

// ---- S6a: the group table a ResultsTable (§9 S6a) ----------------------------------------------

/**
 * The group table as the page draws it (§5.3 Station, §9 S6a): its title, its box (a region named
 * by the title), its controls and its rows, each read against the box's visible rectangle.
 */
function readGroupTable() {
	const block = document.querySelector<HTMLElement>('[data-pumps-together] [data-group-table]');
	if (!block) return null;
	const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
	// In sight at a size of its own: not hidden, and inside no visually hidden box (sr-only's 1 px
	// box, at any breakpoint: a phone's table headings), which clips it whatever its own size.
	const seen = (el: Element | null) => {
		if (!el) return false;
		const r = el.getBoundingClientRect();
		for (let a: Element | null = el; a; a = a.parentElement) {
			const b = a.getBoundingClientRect();
			if (getComputedStyle(a).overflow === 'hidden' && (b.width <= 1 || b.height <= 1)) {
				return false;
			}
		}
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			r.width > 1 &&
			r.height > 1
		);
	};
	const rect = (el: Element) => {
		const r = el.getBoundingClientRect();
		return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
	};
	const title = block.querySelector('p');
	// The table's box (a region only while it overflows since S7, §9 S7).
	const box = block.querySelector<HTMLElement>('table[role="table"]')?.parentElement;
	const table = box?.querySelector('table');
	const select = block.querySelector<HTMLSelectElement>('select[aria-label^="Sort by, The pumps"]');
	const fields = [...block.querySelectorAll('button')].find((b) =>
		squash(b.textContent).startsWith('Fields')
	);
	const flagged = [...block.querySelectorAll('label')].find((l) =>
		squash(l.textContent).startsWith('Flagged only')
	);
	const group = block.querySelector('[role="group"][aria-label^="Fields shown in"]');
	const containers: string[] = [];
	for (let e = group?.parentElement ?? null; e; e = e.parentElement) {
		const type = getComputedStyle(e).containerType;
		if (type !== 'normal') containers.push(`<${e.tagName.toLowerCase()}> ${type}`);
	}
	// A select's text box against its longest option (MENULIST_INNER is added by the caller).
	let sortRoom: { name: string; text: number; room: number } | null = null;
	if (select && seen(select)) {
		const css = getComputedStyle(select);
		const context = document.createElement('canvas').getContext('2d')!;
		context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
		const longest = [...select.options].reduce(
			(widest, option) => {
				const width = context.measureText(option.text).width;
				return width > widest.width ? { name: option.text, width } : widest;
			},
			{ name: '', width: 0 }
		);
		sortRoom = {
			name: longest.name,
			text: Math.ceil(longest.width),
			room: Math.floor(
				select.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)
			)
		};
	}
	const headings = [...(table?.querySelectorAll('thead th') ?? [])];
	const rows = [...(table?.querySelectorAll('tbody > tr') ?? [])];
	return {
		title: title
			? {
					id: title.id,
					text: squash(title.textContent),
					// Its words heard: its case's box's number is seen and hidden, "Case 2:" heard
					// before it (pumps-nits.md §11.4, leftover L10).
					heard: (() => {
						const copy = title.cloneNode(true) as HTMLElement;
						for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
						return squash(copy.textContent);
					})(),
					seen: seen(title)
				}
			: null,
		box: box
			? {
					labelledby: box.getAttribute('aria-labelledby'),
					tabindex: box.getAttribute('tabindex'),
					role: box.getAttribute('role'),
					// It overflows on an axis it scrolls (§9 S7: a Tab stop only then).
					overflows: (() => {
						const css = getComputedStyle(box);
						return (
							(/(auto|scroll)/.test(css.overflowX) && box.scrollWidth > box.clientWidth + 1) ||
							(/(auto|scroll)/.test(css.overflowY) && box.scrollHeight > box.clientHeight + 1)
						);
					})(),
					rect: rect(box),
					sideways: box.scrollWidth > box.clientWidth + 1,
					caption: squash(table?.querySelector('caption')?.textContent)
				}
			: null,
		list: !!table && getComputedStyle(table).display === 'block',
		// Each heading, whether it is a sort button, and whether its column shows a value in some
		// row: ResultsTable sorts a column only then (a column of "—" alone has no button).
		headingButtons: headings.map((h, k) => {
			const b = h.querySelector('button');
			const valued =
				k === 0 ||
				rows.some((r) => {
					const cell = r.querySelectorAll(':scope > td')[k - 1];
					return !!cell && squash(cell.textContent) !== '—';
				});
			return { name: squash(h.textContent), button: !!b, valued, seen: seen(b ?? h) };
		}),
		select: select ? { seen: seen(select), top: rect(select).top } : null,
		sortRoom,
		// A count in Fields' name (a field hidden), drawn while no sort is on (review A2).
		counted:
			/\(\d+ of \d+\)/.test(fields?.getAttribute('aria-label') ?? '') &&
			select?.selectedOptions[0]?.text === 'Table order',
		fields: fields ? { seen: seen(fields), top: rect(fields).top } : null,
		flagged: flagged ? { seen: seen(flagged), top: rect(flagged).top } : null,
		group: !!group,
		containers,
		titles: block.querySelectorAll('[title]').length,
		members: rows
			.filter((r) => r.querySelector('th[scope="row"]'))
			.map((r) => {
				const th = r.querySelector('th')!;
				const name = th.querySelector('span.min-w-0');
				return {
					name: squash(name?.textContent),
					seen: seen(name),
					whole: !!name && name.scrollWidth <= name.clientWidth + 1,
					button: !!th.querySelector('button'),
					// Where its words start (§15 item 157), and how far into its row header: since nit
					// 5 no 1 rem column is kept before them for a slot symbol (NAME_INSET).
					left: name ? name.getBoundingClientRect().left : null,
					inset: name ? name.getBoundingClientRect().left - th.getBoundingClientRect().left : null
				};
			}),
		lines: [...(table?.querySelectorAll('[data-row-notes]') ?? [])].map((line) => {
			const row = line.closest('tr')!.previousElementSibling;
			const whole = squash(line.textContent);
			return {
				id: line.getAttribute('data-row-notes'),
				label: line.getAttribute('data-label'),
				after: squash(row?.querySelector('th span.min-w-0')?.textContent),
				hidden: [...line.querySelectorAll('.sr-only')].map((e) => squash(e.textContent)),
				said: [...line.querySelectorAll('li')].map((li) => {
					const text = li.querySelector('[data-flag-text]');
					const words = squash(text?.textContent);
					return {
						words,
						seen: seen(text),
						rect: text ? rect(text) : null,
						once: !!words && whole.split(words).length === 2
					};
				})
			};
		})
	};
}

/**
 * The group table's part of S6a at the size shown, the card open (soft): a ResultsTable (§9 S6a)
 * with its title in sight naming its box (a region and a Tab stop) and its table; Fields in sight
 * at every size, its group under no container (§5.5); the heading buttons in sight from 640 px,
 * a list with "Sort by" in sight below it, sharing a line with Fields and showing its longest
 * field to its end (§15 item 17); each name in sight and shown to its end; each flag line
 * labelled Flags under its pump's row, named by its pump, each flag's sentence in sight, read once
 * and inside the box's visible width, with no FlagBadge (no tooltip, no hidden copy).
 */
async function groupTablePart(page: Page, where: string) {
	const soft = expect.configure({ soft: true });
	const m = await page.evaluate(readGroupTable);
	if (!m) {
		console.log(`${where}: no group table (the card closed or no member ticked)`);
		return;
	}
	const phone = (page.viewportSize()?.width ?? 1280) < 640;
	console.log(
		`${where}: the group table a ${m.list ? 'list' : 'table'}, ${m.members.length} pumps, ${m.lines.length} flag lines, ${Math.round((m.box?.rect.bottom ?? 0) - (m.box?.rect.top ?? 0))} px${m.sortRoom ? `, Sort by ${m.sortRoom.room} px for "${m.sortRoom.name}" (${m.sortRoom.text})` : ''}`
	);
	soft(m.title?.text ?? '', `the group table's title, ${where}`).toMatch(
		/^The pumps in the group(, .+)?$/
	);
	soft(m.title?.seen, `the group table's title in sight, ${where}`).toBe(true);
	// A region named by its title and a Tab stop while it overflows, neither when it fits (§9 S7).
	const stop = !!m.box?.overflows;
	soft(m.box?.labelledby, `the group table's box named by its title, ${where}`).toBe(
		stop ? m.title?.id : null
	);
	soft(m.box?.role, `the group table's box a region, ${where}`).toBe(stop ? 'region' : null);
	soft(m.box?.tabindex, `the group table's box a Tab stop, ${where}`).toBe(stop ? '0' : null);
	console.log(`${where}: the group table's box ${stop ? 'overflows: a Tab stop' : 'fits'}`);
	// Named as its title says it: since pumps-nits.md §11.4 (leftover L10) the title draws the
	// case's box (heard "Case 2:") and the caption, in words, reads "case 2: Winter" (caseNamed);
	// the base case its name alone in both. Moved from the title's whole text, which held the name
	// alone.
	soft(m.box?.caption, `the group table named as its title, ${where}`).toBe(
		m.title?.heard.replace(/, Case (\d+):/, ', case $1:')
	);
	soft(m.list, `the group table a list below 640 px only, ${where}`).toBe(phone);
	soft(m.fields?.seen, `Fields in sight, ${where}`).toBe(true);
	soft(m.group, `the Fields group drawn, ${where}`).toBe(true);
	soft(m.containers, `containers above the group table's Fields, ${where}`).toEqual([]);
	soft(m.titles, `a tooltip in the group table, ${where}`).toBe(0);
	soft(m.headingButtons.length, `the group table's headings, ${where}`).toBeGreaterThan(2);
	for (const h of m.headingButtons) {
		// A sort button over every column that shows a value (ResultsTable's sortableColumn).
		soft(h.button, `the heading "${h.name}" a sort button, ${where}`).toBe(h.valued);
		// From 640 px the headings sort; below it the list's "Sort by" does, the headings hidden.
		soft(h.seen, `the heading "${h.name}" in sight, ${where}`).toBe(!phone);
	}
	if (phone) {
		soft(m.select?.seen, `"Sort by" in sight, ${where}`).toBe(true);
		soft(
			Math.abs((m.select?.top ?? 0) - (m.fields?.top ?? 99)) < 12,
			`"Sort by" and Fields on one line, ${where}`
		).toBe(true);
		if (m.sortRoom) {
			const room = m.counted
				? await chosenRoom(
						page.locator('[data-pumps-together] [data-group-table]'),
						m.sortRoom.name
					)
				: { room: m.sortRoom.room, text: m.sortRoom.text };
			soft(
				room.room - MENULIST_INNER,
				`room in "Sort by" for "${m.sortRoom.name}"${m.counted ? ' chosen' : ''}, ${where}`
			).toBeGreaterThanOrEqual(room.text);
		}
	} else {
		soft(m.select?.seen ?? false, `"Sort by" out of sight from 640 px, ${where}`).toBe(false);
	}
	if (m.flagged) soft(m.flagged.seen, `Flagged only in sight, ${where}`).toBe(true);
	for (const member of m.members) {
		soft(member.seen, `the name "${member.name}" in sight, ${where}`).toBe(true);
		soft(member.whole, `the name "${member.name}" shown to its end, ${where}`).toBe(true);
		soft(member.button, `the name "${member.name}" a trace button, ${where}`).toBe(true);
	}
	// Every name starts at one edge (§15 item 157; S6 review MUT-04), and since nit 5 at its row
	// header's edge: no column kept before it for a slot symbol (NAME_INSET; 28 px with one).
	const lefts = m.members.map((member) => member.left ?? 0);
	soft(
		Math.max(...lefts) - Math.min(...lefts),
		`the group table's names start at one edge, ${where}`
	).toBeLessThanOrEqual(0.5);
	const insets = m.members.map((member) => member.inset ?? 99);
	console.log(
		`${where}: the group table's names ${[...new Set(insets.map(Math.round))].join(', ')} px into their row headers`
	);
	for (const [i, inset] of insets.entries()) {
		soft(
			inset,
			`where "${m.members[i]!.name}" starts in its row header, ${where}`
		).toBeLessThanOrEqual(NAME_INSET + 0.5);
	}
	for (const line of m.lines) {
		const what = `the flag line of ${line.id}, ${where}`;
		soft(line.label, `${what}: labelled`).toBe('Flags');
		soft(line.hidden, `${what}: named by its pump`).toEqual([`${line.after}, flags:`]);
		soft(line.said.length, `${what}: its flags`).toBeGreaterThan(0);
		for (const flag of line.said) {
			const said = `${what}: "${flag.words.slice(0, 40)}"`;
			soft(flag.seen, `${said} in sight`).toBe(true);
			soft(flag.once, `${said} read once`).toBe(true);
			if (flag.rect && m.box) {
				soft(
					flag.rect.left >= m.box.rect.left - 0.5 && flag.rect.right <= m.box.rect.right + 0.5,
					`${said} inside the box's visible width`
				).toBe(true);
			}
		}
	}
	if (phone) soft(m.box?.sideways, `the group table's box scrolls sideways, ${where}`).toBe(false);
}

// ---- S7: data without scroll traps (§9 S7) -----------------------------------------------------

/**
 * §5.7 row 11: the scroll regions that are Tab stops in the lineups, every disclosure and data
 * table open, at each size: the boxes that overflow, as measured after S7 (13 on main). The rule
 * holds in every view at every size: every focusable box overflows, and every box of the data
 * regions and the card's tables that overflows is one.
 */
const SCROLL_STOPS: Readonly<Record<string, number>> = {
	// The group table's, the group curve's and Running combinations' boxes.
	'1280x800': 3,
	// The group curve's box alone: the group table and Running combinations are lists there.
	'390x844': 1,
	'320x640': 1
};

/**
 * The tab's scroll boxes (§9 S7): every element made a Tab stop that is no control of its own,
 * and every box S7 measures (the two data regions' tables', the group table's, Running
 * combinations' and the extremes'), each with what it holds, whether it is drawn, whether it
 * overflows on an axis it scrolls, and what it is: a Tab stop, a region, its name.
 */
function readScrollBoxes() {
	const pane = document.querySelector('section[aria-label="Results"]')!;
	const tab = [...pane.querySelectorAll('[role="tabpanel"]')].find(
		(p) => !(p as HTMLElement).hidden
	)!;
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const overflows = (el: Element) => {
		const css = getComputedStyle(el);
		return (
			(/(auto|scroll)/.test(css.overflowX) && el.scrollWidth > el.clientWidth + 1) ||
			(/(auto|scroll)/.test(css.overflowY) && el.scrollHeight > el.clientHeight + 1)
		);
	};
	// Its name as heard: the words of the elements naming it, without their aria-hidden parts (a
	// case's box, whose number "Case 2:" says, since pumps-nits.md §11.4, leftover L10).
	const heard = (el: Element | null) => {
		if (!el) return '';
		const copy = el.cloneNode(true) as Element;
		for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
		return copy.textContent ?? '';
	};
	const named = (el: Element) =>
		squash(
			(el.getAttribute('aria-labelledby') ?? '')
				.split(/\s+/)
				.map((id) => heard(document.getElementById(id)))
				.join(' ')
		);
	const read = (box: HTMLElement) => {
		const r = box.getBoundingClientRect();
		return {
			holds: squash(box.querySelector('caption')?.textContent) || box.tagName.toLowerCase(),
			drawn: box.checkVisibility() && r.width > 1 && r.height > 1,
			overflows: overflows(box),
			stop: box.getAttribute('tabindex') === '0',
			role: box.getAttribute('role'),
			name: named(box)
		};
	};
	const NATIVE = 'a[href],button,input,select,textarea,summary,[contenteditable="true"]';
	const focusable = [...tab.querySelectorAll<HTMLElement>('[tabindex="0"]')]
		.filter((el) => !el.matches(NATIVE))
		.map(read);
	const measured = [
		...tab.querySelectorAll('[data-pump-data] table, [data-group-data] table'),
		...tab.querySelectorAll(
			'[data-group-table] table[role="table"], [data-running-combinations] table[role="table"], [data-extremes] > table'
		)
	].map((t) => read(t.parentElement!));
	// A data region or a card's table drawn: S7 has boxes to measure (none in the one-off's
	// defaults, the card closed and no data table shown).
	const tables = !!tab.querySelector(
		'[data-pump-data], [data-group-data], [data-group-table], [data-running-combinations]'
	);
	return { focusable, measured, tables };
}

/**
 * S7 at the size shown (soft): every focusable box overflows and is a region named by what it
 * holds; every box S7 measures is a Tab stop exactly while it overflows (none while folded away);
 * in the lineups, everything open, the count of scroll-region Tab stops is §5.7 row 11's.
 */
async function scrollBoxesPart(page: Page, view: string, where: string) {
	const soft = expect.configure({ soft: true });
	const m = await page.evaluate(readScrollBoxes);
	console.log(
		`${where}: ${m.focusable.length} scroll-region Tab stops (${m.focusable.map((b) => b.holds).join('; ')}); ${m.measured.filter((b) => b.drawn).length} measured boxes drawn, ${m.measured.filter((b) => b.overflows).length} overflowing`
	);
	for (const box of m.focusable) {
		soft(box.overflows, `a focusable box overflows: "${box.holds}", ${where}`).toBe(true);
		soft(box.role, `a focusable box a region: "${box.holds}", ${where}`).toBe('region');
		soft(box.name.length, `a focusable box named: "${box.holds}", ${where}`).toBeGreaterThan(0);
	}
	if (m.tables) soft(m.measured.length, `boxes S7 measures, ${where}`).toBeGreaterThan(0);
	for (const box of m.measured) {
		const stop = box.drawn && box.overflows;
		soft(box.stop, `"${box.holds}" a Tab stop only while it overflows, ${where}`).toBe(stop);
		soft(box.role, `"${box.holds}" a region only while it overflows, ${where}`).toBe(
			stop ? 'region' : null
		);
		if (stop && box.holds !== 'div') {
			// Named by what it holds: the caption, or the group table's and Running combinations'
			// titles, the same words. The group table's title draws the case shown's box, heard
			// "Case 2:", where its caption says "case 2:" in words (pumps-nits.md §11.4, leftover L10).
			soft(
				box.name.replace(/, Case (\d+):/, ', case $1:'),
				`"${box.holds}" named by what it holds, ${where}`
			).toBe(box.holds);
		}
	}
	const size = sizeOf(page);
	if (view === '2-lineups') {
		soft(m.focusable.length, `scroll-region Tab stops, lineups everything open, ${where}`).toBe(
			SCROLL_STOPS[size]
		);
	}
}

/**
 * Check and measure the view at the project's size and, on the phone, at 320×640 too (reflow at
 * 400 % zoom; pump-lineups.e2e.ts resizes the same way). Then axe with every disclosure open at
 * each size, once the measuring is done, so the view is measured as the test set it up: on the
 * phone at 320×640 first, then back at 390×844.
 */
async function atEachSize(page: Page, info: TestInfo, view: string, extra: object) {
	const size = sizeOf(page);
	await noSidewaysScroll(page, `${view} at ${size}`);
	await pageHolds(page, `${view} at ${size}`);
	await pumpChartPart(page, `${view} at ${size}`);
	const data = await measure(page, info, `${view}-${size}`, extra);
	pumpCardPart(page, view, `${view} at ${size}`, data);
	await cardPart(page, view, `${view} at ${size}`, data);
	await groupTablePart(page, `${view} at ${size}`);
	await navPart(page, `${view} at ${size}`);
	await addCasesPart(page, view, `${view} at ${size}`);
	await extremesPart(page, view, `${view} at ${size}`);
	await combinationsPart(page, view, `${view} at ${size}`, data);
	await scrollBoxesPart(page, view, `${view} at ${size}`);
	if (info.project.name !== 'mobile') {
		await axeClean(page, `${view} at ${size}`);
		await scrollBoxesPart(page, '', `${view} at ${size}, every disclosure open`);
		await pageHolds(page, `${view} at ${size}, every disclosure open`);
		return;
	}
	const viewport = page.viewportSize()!;
	await page.setViewportSize({ width: 320, height: 640 });
	await settle(page, 1000);
	await noSidewaysScroll(page, `${view} at 320x640`);
	await pageHolds(page, `${view} at 320x640`);
	await pumpChartPart(page, `${view} at 320x640`);
	const narrow = await measure(page, info, `${view}-320x640`, extra);
	pumpCardPart(page, view, `${view} at 320x640`, narrow);
	await cardPart(page, view, `${view} at 320x640`, narrow);
	await groupTablePart(page, `${view} at 320x640`);
	await navPart(page, `${view} at 320x640`);
	await addCasesPart(page, view, `${view} at 320x640`);
	await extremesPart(page, view, `${view} at 320x640`);
	await combinationsPart(page, view, `${view} at 320x640`, narrow);
	await scrollBoxesPart(page, view, `${view} at 320x640`);
	await axeClean(page, `${view} at 320x640`);
	await scrollBoxesPart(page, '', `${view} at 320x640, every disclosure open`);
	await pageHolds(page, `${view} at 320x640, every disclosure open`);
	await page.setViewportSize(viewport);
	await settle(page, 1000);
	await axeClean(page, `${view} at ${size}`);
	await scrollBoxesPart(page, '', `${view} at ${size}, every disclosure open`);
	await pageHolds(page, `${view} at ${size}, every disclosure open`);
}

// ---- S0: no sideways scroll; S1: the pump chart's budget and outline -----------------------------

test('the condenser example after Add cases, the card open: the Results pane’s scroller does not scroll sideways; the pump chart holds its budget; axe clean, every disclosure open', async ({
	page
}, info) => {
	test.setTimeout(420_000);
	const extra = await condenser(page);
	await atEachSize(page, info, '3-condenser', extra);
});

test('one-off, the Pumps tab’s defaults: nothing scrolls sideways; the pump chart holds its budget; axe clean, every disclosure open', async ({
	page
}, info) => {
	test.setTimeout(240_000);
	const extra = await oneOff(page);
	await atEachSize(page, info, '1-one-off', extra);

	// S8 (§9 S8 Slots, §6.2): while the other cases' system curves are off, a case in which Pump
	// PA is off takes no slot: no box, and the line under the list names it, on screen at each
	// size. The fixture's scenarios set PA off in "Pump PA off" and "Both pumps off"
	// (pump-groups-input.json), its cases 1 and 4 by the Scenarios list: since nit 5 (owner,
	// 2026-11-12; docs/proposals/pumps-nits.md item 5, slice 5b) each case is named by its number,
	// in the line's words and in each box's name ("Case 1: …", heard before its visible words).
	const figure = await pumpFigure(page);
	const cases = figure.getByRole('group', { name: 'Cases on the chart' });
	const offLine = cases.locator('[data-pump-off-cases]');
	await expect(offLine).toHaveText(
		'Off in this case (no operating point): case 1: Pump PA off; case 4: Both pumps off.'
	);
	expect(await seenLine(offLine), `the off line on screen at ${sizeOf(page)}`).toBe(true);
	for (const name of ['Case 1: Pump PA off', 'Case 4: Both pumps off']) {
		await expect(cases.getByRole('checkbox', { name, exact: true })).toHaveCount(0);
	}
	// S1 (§5.3, §10), while the other cases' system curves are on (S8): a case in which Pump PA
	// is off has its box again, and says so in its description, beside the box; the others do not.
	await figure.getByRole('checkbox', { name: "Also show the other cases' system curves" }).check();
	await expect(offLine).toHaveCount(0);
	const NOTE = 'off in this case: no operating point';
	for (const name of ['Case 1: Pump PA off', 'Case 4: Both pumps off']) {
		const box = cases.getByRole('checkbox', { name, exact: true });
		await expect(box).toHaveAccessibleDescription(new RegExp(`\\(${NOTE}\\)`));
	}
	for (const name of ['Case 2: Pump PB off', 'Case 3: Delivery tank 5 m higher']) {
		const box = cases.getByRole('checkbox', { name, exact: true });
		await expect(box).toHaveAccessibleDescription('');
	}
	await expect(cases.getByText(`(${NOTE})`, { exact: true })).toHaveCount(2);
	await expect(cases.getByText(`(${NOTE})`, { exact: true }).first()).toBeVisible();
	// Its own box, not sr-only's 1 px one, which toBeVisible accepts (§5.3).
	for (const note of await cases.getByText(`(${NOTE})`, { exact: true }).all()) {
		expect(await seenBox(note), `the off note's box at ${sizeOf(page)}`).toBe(true);
	}
	// S8 review FID-1: the off notes exist only while the curves are on (§9 S8 Slots), so the
	// per-size check pumpChartPart gave them by default before S8 follows them there: each note in
	// sight at every size atEachSize visits, 320×640 too on the phone (§10: a test reading a moved
	// element gains the step that reaches it), and axe once over the off boxes' descriptions.
	await settle(page);
	await axeClean(page, `1-one-off, the other cases' system curves on, at ${sizeOf(page)}`);
	if (info.project.name === 'mobile') {
		const viewport = page.viewportSize()!;
		await page.setViewportSize({ width: 320, height: 640 });
		await settle(page, 1000);
		const notes = await cases.getByText(`(${NOTE})`, { exact: true }).all();
		expect(notes, 'the off notes at 320x640').toHaveLength(2);
		for (const note of notes) {
			expect(await seenBox(note), `the off note's box at ${sizeOf(page)}`).toBe(true);
		}
		await page.setViewportSize(viewport);
		await settle(page, 1000);
	}
});

test('lineups, every disclosure and data table open: nothing scrolls sideways; the pump chart holds its budget; axe clean', async ({
	page
}, info) => {
	test.setTimeout(420_000);
	const extra = await lineups(page);
	await atEachSize(page, info, '2-lineups', extra);

	// S1 (§5.1, §5.3): the data region opens after the notes and before the other cases, the
	// operating point at its top and the case shown's tables first.
	const figure = await pumpFigure(page);
	const order = await figure.evaluate((f) => {
		const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
		const region = f.querySelector('[data-pump-data]');
		const notes = f.querySelector('[data-pump-notes]');
		const others = f.querySelector('[data-pump-others]');
		const follows = (a: Element | null, b: Element | null) =>
			!!a && !!b && !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
		return {
			afterNotes: follows(notes, region),
			beforeOthers: follows(region, others),
			first: squash(region?.firstElementChild?.textContent),
			tables: [...(region?.querySelectorAll('table') ?? [])].map((t) =>
				squash(t.querySelector('caption')?.textContent)
			)
		};
	});
	expect(order.afterNotes).toBe(true);
	expect(order.beforeOthers).toBe(true);
	expect(order.first).toMatch(/^Operating point: [\d.]+ L\/s at [\d.]+ m/);
	expect(order.tables[0]).toBe('Operating points by case');
	expect(order.tables[1]).toMatch(/^Pump curve at /);
	expect(order.tables[2]).toBe('System curve');
	// The case shown first in "Operating points by case", "Speed (%)" with bare numbers.
	const byCase = figure.getByRole('table', { name: 'Operating points by case' });
	await expect(byCase.getByRole('columnheader')).toHaveText([
		'Case',
		'Flow (L/s)',
		'Head (m)',
		'Speed (%)',
		'State'
	]);
	await expect(byCase.getByRole('rowheader').first()).toHaveText(/\(shown\)$/);
	for (const cell of await byCase.getByRole('row').nth(1).getByRole('cell').all()) {
		await expect(cell).not.toContainText('%');
	}

	// S8 (§9 S8, §10 One choice of cases; the owner's answer 2): a case unticked under "Cases on
	// the chart" is unticked under "Cases on this chart", every other ring staying; the pump
	// chart's list kept over a pump switch; ticked again under the card's list, on both.
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const pumpCases = figure.getByRole('group', { name: 'Cases on the chart' });
	const cardCases = card.getByRole('group', { name: 'Cases on this chart' });
	// Since nit 5 (owner, 2026-11-12; pumps-nits.md item 5, slice 5b) each case is named by its
	// number in both lists, "Case 2: …" (the lineups' S2), and each ring line keeps its case's
	// number in its box whatever is unticked: the rings read as their numbers and names.
	const TWO = '2 of 4 running (Pump P3, Pump P4 off)';
	const TWO_BOX = `Case 2: ${TWO}`;
	const rings = () =>
		card.locator('[data-group-rings] li').evaluateAll((all) =>
			all.map((li) => {
				const tag = li.querySelector('[data-case-tag] > [aria-hidden="true"]');
				return `${tag?.textContent?.trim() ?? '?'} ${li.querySelector('.font-medium')?.textContent}`;
			})
		);
	const ringsBefore = await rings();
	expect(ringsBefore).toContain(`2 ${TWO}`);
	await expect(pumpCases.getByRole('checkbox', { name: TWO_BOX, exact: true })).toBeChecked();
	await pumpCases.getByRole('checkbox', { name: TWO_BOX, exact: true }).uncheck();
	await expect(cardCases.getByRole('checkbox', { name: TWO_BOX, exact: true })).not.toBeChecked();
	await expect.poll(rings).toEqual(ringsBefore.filter((ring) => ring !== `2 ${TWO}`));
	// Pump P3 is off in that case: on its chart the case takes no slot and is named.
	const select = tab.getByRole('combobox', { name: 'Pump chart' });
	await select.selectOption({ label: 'Pump P3' });
	await expect(tab.getByRole('figure', { name: /^Pump and system curves: Pump P3/ })).toBeVisible();
	await expect(pumpCases.locator('[data-pump-off-cases]')).toContainText(`case 2: ${TWO}`);
	// Pump P2 runs in it: its box is there, still unticked.
	await select.selectOption({ label: 'Pump P2' });
	await expect(tab.getByRole('figure', { name: /^Pump and system curves: Pump P2/ })).toBeVisible();
	await expect(pumpCases.getByRole('checkbox', { name: TWO_BOX, exact: true })).not.toBeChecked();
	// Ticked again under "Cases on this chart": on both.
	await cardCases.getByRole('checkbox', { name: TWO_BOX, exact: true }).check();
	await expect(pumpCases.getByRole('checkbox', { name: TWO_BOX, exact: true })).toBeChecked();
	await expect.poll(rings).toEqual(ringsBefore);
});

// ---- S1 review fixes: the live line, the failed request's mark, the lasting reason, the notes ---

/**
 * Logs each live line's words when it is inserted and each time they change, with the frame it
 * happened in (a counter its own animation-frame callback steps, registered before any of the
 * page's), so a test can tell a line drawn empty before it spoke from one inserted speaking.
 */
function liveRecorder() {
	const w = window as unknown as {
		__frame: number;
		__live: { id: string; kind: 'insert' | 'change'; text: string; frame: number }[];
	};
	w.__frame = 0;
	w.__live = [];
	const step = () => {
		w.__frame++;
		requestAnimationFrame(step);
	};
	requestAnimationFrame(step);
	const words = new WeakMap<Element, string>();
	new MutationObserver(() => {
		for (const e of document.querySelectorAll('[aria-live]')) {
			const text = (e.textContent ?? '').replace(/\s+/g, ' ').trim();
			const before = words.get(e);
			if (before === text) continue;
			words.set(e, text);
			w.__live.push({
				id: e.id,
				kind: before === undefined ? 'insert' : 'change',
				text,
				frame: w.__frame
			});
		}
	}).observe(document, { subtree: true, childList: true, characterData: true });
}

/** The recorder's log for one live line, in order. */
async function liveLog(page: Page, id: string) {
	const log = await page.evaluate(() => (window as unknown as { __live: { id: string }[] }).__live);
	return (log as { id: string; kind: string; text: string; frame: number }[]).filter(
		(e) => e.id === id
	);
}

const COMPUTING = 'Computing the system curve for this solve…';

/**
 * §7 Live regions (F17): the line's first progress message is announced, so the line is drawn
 * empty before it speaks, and never inserted already speaking: the frame after the one that first
 * draws it, at the soonest. Both ways a curve starts with a new chart: the tab's opening and a
 * pump chosen.
 */
async function drawnEmptyThenSpoke(page: Page, figure: Locator, where: string) {
	const id = (await figure.locator('[data-pump-strip] [aria-live]').getAttribute('id'))!;
	const log = await liveLog(page, id);
	expect(log[0], `the line inserted, ${where}`).toMatchObject({ kind: 'insert', text: '' });
	const spoke = log.find((e) => e.text === COMPUTING);
	expect(spoke, `the line said "${COMPUTING}", ${where}`).toBeDefined();
	expect(spoke!.kind, `as a change, ${where}`).toBe('change');
	expect(spoke!.frame - log[0]!.frame, `frames from insert to words, ${where}`).toBeGreaterThan(1);
	return id;
}

test('the pump chart’s live line is drawn empty before it speaks: on the tab’s opening and on a pump chosen (§7, F17)', async ({
	page
}) => {
	test.setTimeout(120_000);
	await page.addInitScript(liveRecorder);
	await open(page, projectOf('one-off'));
	await solveConverged(page);
	// Each curve held a moment, so its progress has time to be said.
	await page.route('**/api/v1/system-curve', async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 600));
		await route.continue();
	});
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	const method = figure.locator('[data-pump-method]');
	await expect(method).toBeVisible({ timeout: 60_000 });
	const first = await drawnEmptyThenSpoke(page, figure, 'the Pumps tab opened');

	const select = tab.getByRole('combobox', { name: 'Pump chart' });
	const shown = await select.inputValue();
	const values = await select
		.locator('option')
		.evaluateAll((all) => all.map((o) => (o as HTMLOptionElement).value));
	await select.selectOption(values.find((v) => v !== shown)!);
	await expect(method).toBeVisible({ timeout: 60_000 });
	const second = await drawnEmptyThenSpoke(page, figure, 'another pump chosen');
	expect(second, 'a new chart, a new line').not.toBe(first);
});

test('the card’s live lines are drawn empty before they speak: the group curve’s at Station’s head and the group system curve’s in the strip, the card opened (§7, F17; §9 S3)', async ({
	page
}) => {
	test.setTimeout(120_000);
	await page.addInitScript(liveRecorder);
	await open(page, projectOf('parallel-crane'));
	await solveConverged(page);
	// Each curve held a moment, so its progress has time to be said.
	await page.route('**/api/v1/pump-group-curve', async (route) => {
		await new Promise((resolve) => setTimeout(resolve, 600));
		await route.continue();
	});
	const tab = await pumpsTab(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	await card.getByRole('button', { name: /^Pumps together/ }).click();
	const figure = card.getByRole('figure');
	// Both curves answered: the chart names the group system curve shown, and nothing is busy.
	await expect(figure.getByRole('img')).toHaveAccessibleName(/group system curve shown\.$/, {
		timeout: 60_000
	});
	await expect(figure.getByRole('img')).toHaveAttribute('aria-busy', 'false');
	for (const [hook, words] of [
		['[data-group-station] [data-group-curve-state]', 'Computing the group curve for this solve…'],
		[
			'[data-group-strip] [data-group-system-state]',
			'Computing the group system curve for this solve…'
		]
	] as const) {
		const line = card.locator(hook);
		// Polite and atomic, never role=status, with no busy ancestor, holding no button.
		await expect(line).toHaveAttribute('aria-live', 'polite');
		await expect(line).toHaveAttribute('aria-atomic', 'true');
		await expect(line).not.toHaveAttribute('role', /./);
		expect(
			await line.evaluate((el) => !!el.parentElement?.closest('[aria-busy="true"]')),
			`no busy ancestor, ${hook}`
		).toBe(false);
		await expect(line.locator('button')).toHaveCount(0);
		const id = (await line.getAttribute('id'))!;
		const log = await liveLog(page, id);
		expect(log[0], `the line inserted, ${hook}`).toMatchObject({ kind: 'insert', text: '' });
		const spoke = log.find((e) => e.text === words);
		expect(spoke, `the line said "${words}"`).toBeDefined();
		expect(spoke!.kind, `as a change, ${hook}`).toBe('change');
		expect(spoke!.frame - log[0]!.frame, `frames from insert to words, ${hook}`).toBeGreaterThan(1);
		// Answered: still there, saying nothing.
		await expect(line).toHaveText('');
	}
	// A pane-wide status query still finds the Results header's alone (§5.3 markup rules).
	await expect(resultsPane(page).getByRole('status')).toHaveCount(1);
});

test('the other cases’ live line under their h5 is drawn empty before it speaks, says their progress, and is empty again once they are drawn (§7, F17; §9 S3)', async ({
	page
}) => {
	test.setTimeout(240_000);
	await page.addInitScript(liveRecorder);
	await oneOff(page);
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const card = await openCard(page, tab);
	// Each other case's request held a moment, so its progress has time to be said.
	await page.route('**/api/v1/pump-group-curve', async (route) => {
		const body = route.request().postDataJSON() as { scenarioId?: string | null };
		if (body?.scenarioId) await new Promise((resolve) => setTimeout(resolve, 600));
		await route.continue();
	});
	const section = card.locator('[data-group-others]');
	await expect(
		section.getByRole('heading', { name: 'Other cases on the group chart', level: 5 })
	).toBeVisible();
	const line = section.locator('[data-group-others-state]');
	await expect(line).toHaveText('');
	await section
		.getByRole('checkbox', { name: "Also show the other cases' station duties" })
		.check();
	await expect(line).toHaveText(/^Computing the other cases' station duties: 1 of 4…$/, {
		timeout: 60_000
	});
	await expect(
		section.getByRole('button', { name: "Cancel the other cases' station duties" })
	).toBeVisible();
	await expect(line).toHaveText('', { timeout: 120_000 });
	// Polite and atomic, never role=status, with no busy ancestor, holding no button.
	await expect(line).toHaveAttribute('aria-live', 'polite');
	await expect(line).toHaveAttribute('aria-atomic', 'true');
	await expect(line).not.toHaveAttribute('role', /./);
	await expect(line.locator('button')).toHaveCount(0);
	expect(
		await line.evaluate((el) => !!el.parentElement?.closest('[aria-busy="true"]')),
		'no busy ancestor'
	).toBe(false);
	const log = await liveLog(page, (await line.getAttribute('id'))!);
	expect(log[0], 'the line inserted').toMatchObject({ kind: 'insert', text: '' });
	const spoke = log.find((e) => e.text.startsWith("Computing the other cases' station duties"));
	expect(spoke, 'the line said its progress').toBeDefined();
	expect(spoke!.kind, 'as a change').toBe('change');
	expect(spoke!.frame - log[0]!.frame, 'frames from insert to words').toBeGreaterThan(1);
	// The rings drawn: the ring list, one line per ring, and "How to read the rings" closed. Its
	// lead the pump image's words since nit 5 (pumps-nits.md item 5, slice 5b).
	const rings = section.getByRole('list', {
		name: 'Other cases on the chart (slate rings, each tagged with its case number):'
	});
	await expect(rings.getByRole('listitem')).toHaveCount(4);
	await expect(section.locator('[data-group-rings-how]')).not.toHaveAttribute('open', /.*/);
	// A pane-wide status query still finds the Results header's alone (§5.3 markup rules).
	await expect(resultsPane(page).getByRole('status')).toHaveCount(1);
});

/** The pump example with every note that qualifies a reading (made-up curve data; the API's). */
function notedTransfer(): Project {
	const project = pumpTransferExample();
	const curve = project.pumpLibrary[0]!;
	// The head rises from 26 m at shutoff to 28 m at 10 L/s.
	curve.points[0]!.head = 26;
	// NPSHr climbs to 14 m at 30 L/s, past NPSHa (about 12.4 m there along the system curve).
	curve.npshrCurve = [
		{ flow: 0.005, npshr: 1.5 },
		{ flow: 0.015, npshr: 2.5 },
		{ flow: 0.03, npshr: 14 }
	];
	// A flow control set above the duty: the system curve has no head past its 33 L/s.
	const valve = project.components[2]!;
	project.components[2] = {
		type: 'valve',
		valveType: 'fcv',
		id: valve.id,
		name: 'Flow limiter',
		elevation: valve.elevation,
		status: 'active',
		setpoint: 0.033,
		ports: valve.ports
	} as Project['components'][number];
	return project;
}

test('every note that qualifies a reading is on screen at each size: the rising head, NPSHa below NPSHr, the points without a head (§10 Words on screen)', async ({
	page
}, info) => {
	test.setTimeout(120_000);
	await open(page, notedTransfer());
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await expect(figure.locator('[data-pump-method]')).toBeVisible({ timeout: 60_000 });
	const notes = [
		figure.locator('[data-pump-notes] p').filter({ hasText: /^The head rises with flow/ }),
		figure.locator('[data-pump-notes] p').filter({ hasText: /^NPSHa falls below NPSHr at about/ }),
		figure.locator('[data-pump-strip] p').filter({ hasText: /system-curve points have no head/ })
	];
	const sizes = info.project.name === 'mobile' ? [null, { width: 320, height: 640 }] : [null];
	for (const size of sizes) {
		if (size) await page.setViewportSize(size);
		for (const note of notes) {
			await expect(note).toHaveCount(1);
			expect(await seenBox(note), `${await note.innerText()} at ${sizeOf(page)}`).toBe(true);
		}
	}
});

test('a failed system curve’s mark is set at its first line, however its sentence wraps (§5.2)', async ({
	page
}, info) => {
	test.setTimeout(120_000);
	await page.route('**/api/v1/system-curve', (route) =>
		route.fulfill({
			status: 500,
			contentType: 'application/json',
			body: JSON.stringify({ error: { code: 'INTERNAL', message: 'Made-up failure.' } })
		})
	);
	await open(page, pumpTransferExample());
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await expect(figure.getByRole('button', { name: 'Try again' })).toBeVisible({ timeout: 60_000 });
	const line = figure.locator('[data-pump-strip] [aria-live]');
	await expect(line).toHaveText(/^The system curve could not be computed: /);
	const sizes = info.project.name === 'mobile' ? [null, { width: 320, height: 640 }] : [null];
	for (const size of sizes) {
		if (size) await page.setViewportSize(size);
		const m = await line.evaluate((el) => {
			const mark = el.querySelector('svg')!.getBoundingClientRect();
			const words = [...el.childNodes].find((n) => n.nodeType === 3 && n.textContent!.trim())!;
			const range = document.createRange();
			range.selectNodeContents(words);
			const lines = [...range.getClientRects()].filter((r) => r.width > 0);
			const top = Math.min(...lines.map((r) => r.top));
			const first = lines.find((r) => r.top < top + 1)!;
			return {
				lines: new Set(lines.map((r) => Math.round(r.top))).size,
				mark: mark.top + mark.height / 2,
				first: first.top + first.height / 2
			};
		});
		const where = sizeOf(page);
		if (info.project.name === 'mobile') {
			expect(m.lines, `the sentence wraps at ${where}`).toBeGreaterThan(1);
		}
		expect(
			Math.abs(m.mark - m.first),
			`the mark's middle from its first line's, ${where}`
		).toBeLessThanOrEqual(2);
	}
});

test('a lasting image reason sits with Download image, beside it or under it, never under Show data table (§5.3 Actions, §5.5)', async ({
	page
}, info) => {
	test.setTimeout(120_000);
	await open(page, pumpTransferExample());
	await solveConverged(page);
	let tab = await pumpsTab(page);
	await expect(tab.getByRole('figure').getByRole('img')).toHaveAccessibleName(
		/ and system curve; operating point /,
		{ timeout: 60_000 }
	);
	// The latest solve did not converge: no image is made of its values, a lasting reason. Solve
	// waits while the results are current (the owner, 2026-11-27): a value changed first (a
	// made-up suction-tank level).
	await showPane(page, 'Build');
	await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
	const jump = page.getByRole('dialog', { name: 'Jump to a component' });
	await jump.getByRole('button', { name: /^Suction tank/ }).click();
	await expect(jump).toBeHidden();
	const level = buildPane(page).getByRole('textbox', { name: /^Liquid level/ });
	await setNumber(buildPane(page), /^Liquid level/, String(Number(await level.inputValue()) + 1));
	await page.route('**/api/v1/solve', async (route) => {
		const response = await route.fetch();
		const body = await response.json();
		body.solvedState.converged = false;
		await route.fulfill({ response, json: body });
	});
	await solve(page);
	tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	const download = figure.getByRole('button', { name: /^Download image/ });
	await expect(download).toHaveAttribute('aria-disabled', 'true');
	const reason = page.locator(`[id="${await download.getAttribute('aria-describedby')}"]`);
	await expect(reason).toHaveText(/no image is made/);
	const show = figure.getByRole('button', { name: 'Show data table of the pump chart' });
	const sizes = info.project.name === 'mobile' ? [null, { width: 320, height: 640 }] : [null];
	for (const size of sizes) {
		if (size) await page.setViewportSize(size);
		const where = sizeOf(page);
		expect(await seenBox(reason), `the reason shown, ${where}`).toBe(true);
		const [r, d, s] = await Promise.all([reason, download, show].map((l) => l.boundingBox()));
		const beside = r!.x >= d!.x + d!.width - 1 && r!.y < d!.y + d!.height;
		const under = r!.y >= d!.y + d!.height - 1 && Math.abs(r!.x - d!.x) <= 1;
		expect(beside || under, `the reason beside or under Download image, ${where}`).toBe(true);
		// Under Show data table only where Download image itself is (both at the row's start).
		if (Math.abs(r!.x - s!.x) <= 1) {
			expect(
				Math.abs(d!.x - s!.x),
				`Download image dropped under Show, ${where}`
			).toBeLessThanOrEqual(1);
		}
	}
});

// ---- S2: the section nav where it stays static, and its Tab stop clamped ----------------------

test('the section nav stays static where it would cover too much (844×390, and 320×256 under short:); its stop is clamped to the buttons drawn (§5.4, §5.7)', async ({
	page
}) => {
	test.setTimeout(240_000);
	await oneOff(page);
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const card = await openCard(page, tab);
	const toolbar = tab
		.getByRole('navigation', { name: 'Pumps view sections' })
		.getByRole('toolbar', { name: 'Go to' });
	const hash = await page.evaluate(() => location.hash);
	await page.emulateMedia({ reducedMotion: 'reduce' });

	// The pinned nav never takes a press meant for the header's Scenarios menu, which opens over
	// the pane: each of the menu's controls is what a press at its centre reaches.
	await scrollPane(page, { to: 0 });
	const top = await page.evaluate(readNav);
	await scrollPane(page, { by: top.canvasBottom - top.scrollerTop + 200 });
	expect((await page.evaluate(readNav)).pinned, 'the nav pinned under the menu').toBe(true);
	const menu = await openCases(page);
	const reached = await menu.evaluate((group) =>
		[...group.querySelectorAll<HTMLElement>('button, select')].map((control) => {
			const r = control.getBoundingClientRect();
			const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
			return {
				name: (control.textContent ?? '').trim().slice(0, 30),
				reached: control.contains(hit)
			};
		})
	);
	expect(reached.length, 'the menu’s controls').toBeGreaterThan(1);
	expect(reached.filter((c) => !c.reached)).toEqual([]);
	await page.keyboard.press('Escape');
	await expect(menu).toBeHidden();

	// A landscape phone (a 212 px pane, measured) and a laptop at 400 % zoom, where the workspace
	// scrolls as one page: the nav would take more than 15 %, so it never pins (§5.4 Place).
	const viewport = page.viewportSize()!;
	for (const [width, height] of [
		[844, 390],
		[320, 256]
	] as const) {
		await page.setViewportSize({ width, height });
		await settle(page, 1000);
		await noSidewaysScroll(page, `one-off at ${width}x${height}`);
		await scrollPane(page, { to: 0 });
		let state = await page.evaluate(readNav);
		await scrollPane(page, { by: state.canvasBottom - state.scrollerTop + 200 });
		// Under short: the page scrolls, not the pane: the canvas goes out of the viewport.
		await page.evaluate(() => {
			const fig = [...document.querySelectorAll('figure')].find((f) =>
				(f.querySelector(':scope > figcaption')?.textContent ?? '')
					.trim()
					.startsWith('Pump and system curves')
			)!;
			fig.closest('[data-pump-chart]')!.nextElementSibling?.scrollIntoView({ block: 'start' });
		});
		await page.waitForTimeout(300);
		state = await page.evaluate(readNav);
		console.log(
			`one-off at ${width}x${height}: the nav ${Math.round(state.navHeight)} px in a ${state.clientHeight} px pane, pinned ${state.pinned}`
		);
		expect.soft(state.pinned, `the nav at ${width}x${height}`).toBe(false);
		expect.soft(state.position, `the nav at ${width}x${height}`).toBe('static');
		expect
			.soft(state.scrollPadding, `the pane's scroll padding at ${width}x${height}`)
			.toBe('auto');
		// A press still lands on its target, uncovered (nothing is pinned over it).
		await toolbar.getByRole('button', { name: /^Group chart/ }).press('Enter');
		await expect(card.getByRole('heading', { name: 'Group chart', exact: true })).toBeFocused();
		const top = await card
			.getByRole('heading', { name: 'Group chart', exact: true })
			.evaluate((h) => h.getBoundingClientRect().top);
		expect.soft(top, `the target in the viewport at ${width}x${height}`).toBeGreaterThanOrEqual(0);
		expect
			.soft(await page.evaluate(() => location.hash), `the link at ${width}x${height}`)
			.toBe(hash);
		// From the card's foot, "Back to the sections" gives the nav's current button the focus,
		// in sight: the static nav is brought back into view (§5.4 The way back; S2 review TS-02).
		// Then an arrow key, the nav scrolled out again: the same (S2 review NAV-3).
		const back = card.getByRole('button', { name: 'Back to the sections' });
		for (const key of ['Enter', 'ArrowRight']) {
			if (key === 'Enter') {
				await back.focus();
			} else {
				// The nav 40 px out of sight: above the pane, or under short: above the viewport.
				const before = await page.evaluate(readNav);
				if (height > 320) {
					await scrollPane(page, { by: before.navBottom - before.scrollerTop + 40 });
				} else {
					await page.evaluate((by) => window.scrollBy(0, by), before.navBottom + 40);
					await page.waitForTimeout(150);
				}
				const out = await page.evaluate(readNav);
				expect
					.soft(out.navBottom, `the nav scrolled out of sight at ${width}x${height}`)
					.toBeLessThan(height > 320 ? out.scrollerTop : 0);
			}
			await page.keyboard.press(key);
			await frames(page);
			const after = await page.evaluate(readNav);
			const what = `${key === 'Enter' ? '"Back to the sections"' : 'ArrowRight'} at ${width}x${height}`;
			expect.soft(after.active?.inNav, `the focus after ${what}`).toBe(true);
			const a = after.active!;
			expect.soft(a.top, `the focus's top in the viewport after ${what}`).toBeGreaterThanOrEqual(0);
			expect
				.soft(a.bottom, `the focus's bottom in the viewport after ${what}`)
				.toBeLessThanOrEqual(after.innerHeight);
			if (height > 320) {
				// Not under short:, where the page scrolls: the pane's own view too, the page still.
				focusInSight(after, `after ${what}`);
				await pageStill(page, `after ${what}`);
			}
		}
	}
	await page.setViewportSize(viewport);
	await settle(page, 1000);

	// The stop on Group chart, then every member unticked and the card closed: the station's
	// buttons go, and Tab into the nav lands on one that exists, the nearest earlier (§5.4).
	await toolbar.getByRole('button', { name: /^Group chart/ }).press('Enter');
	await expect(toolbar.getByRole('button', { name: /^Group chart/ })).toHaveAttribute(
		'tabindex',
		'0'
	);
	const members = card.getByRole('group', { name: 'Pumps in the group' });
	for (const box of await members.getByRole('checkbox').all()) {
		if (await box.isChecked()) await box.click();
	}
	await card.getByRole('button', { name: /^Pumps together/ }).click();
	await expect(toolbar.getByRole('button')).toHaveText([
		'Per pump',
		/^Pump chart/,
		/^Pumps together/
	]);
	// The focus outside the toolbar, the stop is the current section (the scroll's; the clamp to
	// the nearest earlier section is PumpsNav.svelte.test.ts's): one that exists, the only stop.
	await resultsPane(page).getByRole('tab', { name: 'Pumps', exact: true }).focus();
	await page.keyboard.press('Tab');
	const focused = await page.evaluate(() => {
		const a = document.activeElement as HTMLElement;
		return {
			inToolbar: !!a.closest('[role="toolbar"]'),
			name: (a.textContent ?? '').trim(),
			stop: a.tabIndex,
			stops: [...(a.closest('[role="toolbar"]')?.querySelectorAll('button') ?? [])].filter(
				(b) => b.tabIndex === 0
			).length
		};
	});
	expect(focused.inToolbar).toBe(true);
	expect(['Per pump', 'Pump chart', 'Pumps together']).toContain(focused.name.split(',')[0]);
	expect(focused.stop).toBe(0);
	expect(focused.stops).toBe(1);
	expect(await page.evaluate(() => location.hash)).toBe(hash);
});

// ---- S2 review fixes: the closed card's heading ------------------------------------------------

test('the closed card’s heading keeps “Pumps together” on one line beside the condenser’s six members, at each size (§5.3 item 3, §5.6; S2 review LAYOUT-3)', async ({
	page
}, info) => {
	test.setTimeout(240_000);
	await open(page, exampleProject('condenser-water')!);
	await solveConverged(page);
	const tab = await pumpsTab(page);
	await settle(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	const viewport = page.viewportSize()!;
	const sizes =
		info.project.name === 'mobile' ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		// The lines the words are drawn on: the distinct tops of a Range's boxes over them.
		const read = await toggle.evaluate((button) => {
			const words = 'Pumps together';
			const walker = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
			let lines = 0;
			for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
				const at = n.data.indexOf(words);
				if (at < 0) continue;
				const range = document.createRange();
				range.setStart(n, at);
				range.setEnd(n, at + words.length);
				lines = new Set(
					[...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top))
				).size;
				break;
			}
			return {
				lines,
				text: (button.textContent ?? '').replace(/\s+/g, ' ').trim(),
				// Nothing of the members cut off (their names shown whole, S1's lesson).
				clipped: button.scrollWidth > button.clientWidth
			};
		});
		console.log(
			`the closed card's heading at ${sizeOf(page)}: ${read.lines} line(s), ${read.text}`
		);
		expect.soft(read.lines, `"Pumps together" on one line at ${sizeOf(page)}`).toBe(1);
		expect.soft(read.clipped, `the toggle's words cut off at ${sizeOf(page)}`).toBe(false);
	}
	await page.setViewportSize(viewport);
});

// ---- S3 review: a 40-character unbroken name in the card (LAYOUT-1, LAYOUT-2) ------------------

/** §9 S5's unbroken-name case, 40 characters and no space: a pump's name and a case's. */
const LONG_PUMP = 'CondenserWaterPrimaryLoopPumpNorthSide01';
const LONG_CASE = 'PumpP1OffForMaintenanceNorthSideWinter01';

test('a 40-character unbroken pump name and case name show their ends in the card at each size: the legend, the members, the cases, the group table a list on phones (§5.3, §5.5; S3 review LAYOUT-1, LAYOUT-2)', async ({
	page
}, info) => {
	test.setTimeout(420_000);
	const project = projectOf('lineups');
	project.components.find((c) => c.id === 'P1')!.name = LONG_PUMP;
	project.scenarios!.find((s) => s.id === 'S4')!.name = LONG_CASE;
	await lineups(page, project);
	const tab = resultsPane(page).getByRole('tabpanel', { name: 'Pumps', exact: true });
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	// The names are drawn where the review found them cut: the legend, the members, the cases on
	// the chart and the group table.
	await expect(card.getByRole('list', { name: 'Legend' })).toContainText(LONG_PUMP);
	await expect(card.getByRole('group', { name: 'Pumps in the group' })).toContainText(LONG_PUMP);
	await expect(card.getByRole('group', { name: 'Cases on this chart' })).toContainText(LONG_CASE);
	await expect(
		card.getByRole('table', { name: 'The pumps in the group' }).getByRole('rowheader').first()
	).toContainText(LONG_PUMP);
	const viewport = page.viewportSize()!;
	// 360×740 since pumps-nits.md §11.4 (leftover L12), where a box and its name are one unit.
	const sizes =
		info.project.name === 'mobile'
			? [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]
			: [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the long names at ${sizeOf(page)}`;
		// Results per pump (pumps-nits.md §11, X1): the long name's words end inside its sticky
		// cell and, where they share a line with it, left of the Status pill.
		const perPump = await tab
			.getByRole('table', { name: 'Results per pump' })
			.evaluate((table, name) => {
				const th = [...table.querySelectorAll('tbody th[role="rowheader"]')].find((h) =>
					(h.textContent ?? '').includes(name)
				)!;
				const words = th.querySelector('button > span')!;
				const range = document.createRange();
				range.selectNodeContents(words);
				const rects = [...range.getClientRects()].filter((r) => r.width > 0.5);
				const pill = th
					.closest('tr')!
					.querySelector('td[data-label="Status"] [data-status-pill]')!
					.getBoundingClientRect();
				const cell = th.getBoundingClientRect();
				return {
					right: Math.max(...rects.map((r) => r.right)),
					cellRight: cell.right,
					// The words' lines level with the pill (a table's row; a phone's list puts the
					// pill on a line of its own below).
					besidePill: rects
						.filter((r) => r.bottom > pill.top + 0.5 && r.top < pill.bottom - 0.5)
						.map((r) => r.right),
					pillLeft: pill.left
				};
			}, LONG_PUMP);
		console.log(`${where}: Results per pump's name ${JSON.stringify(perPump)}`);
		expect
			.soft(perPump.right, `Results per pump's long name inside its cell, ${where}`)
			.toBeLessThanOrEqual(perPump.cellRight + 0.5);
		for (const right of perPump.besidePill) {
			expect
				.soft(right, `Results per pump's long name left of the Status pill, ${where}`)
				.toBeLessThanOrEqual(perPump.pillLeft + 0.5);
		}
		// The card's own checks: Results per pump's table above it is the shared ResultsTable's,
		// outside this slice, and draws a long name of its own.
		const cut = await cutInCard(page);
		console.log(`${where}: cut ${JSON.stringify(cut)}`);
		expect.soft(cut, `names cut short in the card, ${where}`).toEqual([]);
		expect
			.soft(await groupTableSideways(page), `the group table's box scrolls sideways, ${where}`)
			.toBe(false);
		// The group table a ResultsTable (§9 S6a): the long name in sight to its end, a trace
		// button; its title, controls and flag lines as in every view.
		await groupTablePart(page, where);
		// The extremes (§9 S5): the long pump name a row header shown to its end, the long case
		// name in their cells, and their box not scrolling sideways, at 1280×800 a table.
		const extremes = await page.evaluate(readExtremes);
		expect.soft(extremes, `the extremes drawn, ${where}`).not.toBeNull();
		expect.soft(extremes?.rows[0]?.name, `the extremes' first row, ${where}`).toBe(LONG_PUMP);
		expect
			.soft(
				extremes?.rows.some((r) => r.cells.some((c) => c.text.includes(LONG_CASE))),
				`the long case's name in an extremes' cell, ${where}`
			)
			.toBe(true);
		if (size.width === 1280)
			expect.soft(extremes?.list, `the extremes a table, ${where}`).toBe(false);
		await extremesPart(page, '', where);
		// Running combinations (§9 S5): the long pump name in every case's rows and the long case
		// name in its heading, each shown to its end in the box's view, sticky in the table.
		await combinationsPart(page, '', where, null);
		const named = await page.evaluate(readCombinations);
		expect
			.soft(
				named?.atStart.filter((g) => g.members.some((m) => m.name === LONG_PUMP)).length,
				`the long pump name in each case's rows, ${where}`
			)
			.toBe(named?.atStart.filter((g) => g.members.length).length);
		expect
			.soft(
				named?.atStart.some((g) => g.lines[0]?.text.startsWith(LONG_CASE)),
				`the long case name heading its case, ${where}`
			)
			.toBe(true);
		// Sorted (§9 S6b): one table with a Case column, the long case name in its Case cells and
		// the long pump name in its rows, each shown to its end; then the cases back.
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio');
		const flat = await combinationsTablePart(page, `${where}, sorted`, 'flat');
		// Each Case cell's box beside its name's first line (leftover L12).
		await boxedNamesPart(page, `${where}, sorted`);
		expect
			.soft(
				flat?.rows.filter((r) => r.case.startsWith(LONG_CASE)).length,
				`the long case's rows, ${where}`
			)
			.toBeGreaterThan(0);
		expect
			.soft(flat?.rows.filter((r) => r.name === LONG_PUMP).length, `the long pump's rows, ${where}`)
			.toBe(named?.atStart.filter((g) => g.members.length).length);
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio', true);
		// Each line of a long name ends inside the card, outside a box that scrolls (the data
		// tables, and the group table at 640 px and over, whose name column wraps at 12 rem).
		const past = await card.evaluate(namesPast, [LONG_PUMP, LONG_CASE]);
		console.log(`${where}: past the card ${JSON.stringify(past)}`);
		expect.soft(past, `a long name's line past the card's edge, ${where}`).toEqual([]);
		// And inside the pump chart's figure: its caption and, on a phone, the case's row header in
		// the list "Operating points by case" (S7 review LAYOUT-5, PRE-OPPOINTS-LONGCASE). Pump P1 is
		// off in the long-named case, which since S8 takes a slot (and a row there) only while the
		// other cases' system curves are on (§9 S8 Slots): on for these checks, then off again.
		const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
		await expect(figure.locator('figcaption')).toContainText(LONG_PUMP);
		const curves = figure.getByRole('checkbox', {
			name: "Also show the other cases' system curves"
		});
		await curves.check();
		await expect(curveTableFold(figure, `System curve, case 4: ${LONG_CASE}`)).toHaveCount(1, {
			timeout: 120_000
		});
		await settle(page);
		await expect(
			figure.getByRole('table', { name: 'Operating points by case' }).getByRole('rowheader')
		).toContainText([LONG_CASE]);
		// Every case's box in the tab beside its name, with both data tables, the station duties
		// and the other cases' system curves shown (pumps-nits.md §11.4, leftover L12): "Operating
		// points by case", "Other cases' station duties", Running combinations' headings, both
		// "(shown)" tags, both lists of cases and the ring list.
		await boxedNamesPart(page, where);
		const pastFigure = await figure.evaluate(namesPast, [LONG_PUMP, LONG_CASE]);
		console.log(`${where}: past the pump chart ${JSON.stringify(pastFigure)}`);
		expect.soft(pastFigure, `a long name's line past the pump chart's edge, ${where}`).toEqual([]);
		await curves.uncheck();
		await settle(page);
		// S8 (§9 S8, §6.2): Pump P1 is off in the long-named case, so on its chart the case takes
		// no slot and the line under the list names it, every line of it inside the chart's card.
		const offLine = tab.locator('[data-pump-chart] [data-pump-off-cases]');
		await expect(offLine).toContainText(LONG_CASE);
		const offPast = await offLine.evaluate((p) => {
			const edge = p.closest('[data-pump-chart]')!.getBoundingClientRect().right;
			const range = document.createRange();
			range.selectNodeContents(p);
			return Math.max(...[...range.getClientRects()].map((b) => b.right)) - edge;
		});
		expect
			.soft(offPast, `the off line past the pump chart's card, ${where}`)
			.toBeLessThanOrEqual(0.5);
		expect.soft(await seenLine(offLine), `the off line on screen, ${where}`).toBe(true);
	}
	await page.setViewportSize(viewport);
});

// ---- Open defects W1.1, W1.2: the long name outside the card (proposals/open-defects.md) -------

test('open defects W1.1, W1.2: a 40-character unbroken pump name never makes the Results pane’s scroller scroll sideways at 320×640: the Summary’s links, the Pumps tab with Pumps together closed (its members beside the heading) and open (§5.7 row 1; proposals/open-defects.md W1.1, W1.2)', async ({
	page,
	isMobile
}) => {
	test.skip(!isMobile, 'a phone’s narrowest width; 1280 px holds the name');
	test.setTimeout(240_000);
	const project = projectOf('lineups');
	project.components.find((c) => c.id === 'P1')!.name = LONG_PUMP;
	await open(page, project);
	await solveConverged(page);
	await page.setViewportSize({ width: 320, height: 640 });
	const where = `the long pump name at ${sizeOf(page)}`;

	// W1.1: the Summary's links name the pump (its line under Pumps, an extreme's port of it).
	await showPane(page, 'Results');
	const summary = await resultsView(page, 'Summary');
	await expect(
		summary
			.getByRole('region', { name: 'Pumps' })
			.getByRole('button', { name: LONG_PUMP, exact: true })
	).toBeVisible();
	await noSidewaysScroll(page, `the Summary, ${where}`);

	// W1.2: Pumps together closed, its default, names its members beside the heading.
	const tab = await pumpsTab(page);
	await settle(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	await expect(toggle).toContainText(LONG_PUMP);
	await noSidewaysScroll(page, `the Pumps tab, Pumps together closed, ${where}`);

	// And open, where the members are boxes in the card (the long-name test above reads the card's
	// own names, not the scroller).
	await openCard(page, tab);
	await expect(card.getByRole('group', { name: 'Pumps in the group' })).toContainText(LONG_PUMP);
	await noSidewaysScroll(page, `the Pumps tab, Pumps together open, ${where}`);
});

/**
 * Every case's box drawn in the Pumps tab and the name after it (docs/proposals/pumps-nits.md
 * §11.4, leftover L12; ui-guide, "A case is its number": the box beside the name's first line,
 * every line of the name at one edge). A box's holder is its nearest ancestor that is not inline
 * and holds words after it (a CaseNamed unit, a table cell, a label, a list item, a line of a
 * heading, a caption); its words are those after the box inside the holder, read word by word, so
 * a space left at a line's end is not taken for a line. Each is checked: the words' first line
 * shares the box's line (they overlap by half the box's height or more), and every later line
 * starts within 2 px of the first line's left (a line under the box starts 40 px or more left of
 * it, where the name started on the box's line).
 */
function readBoxedNames() {
	const pane = document.querySelector('section[aria-label="Results"]')!;
	const tab = [...pane.querySelectorAll<HTMLElement>('[role="tabpanel"]')].find((p) => !p.hidden);
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const read: {
		where: string;
		words: string;
		lines: number;
		onBoxLine: boolean;
		hang: number;
	}[] = [];
	for (const tag of tab?.querySelectorAll<HTMLElement>('[data-case-tag]') ?? []) {
		const box = (tag.querySelector('[aria-hidden="true"]') ?? tag) as HTMLElement;
		if (!box.checkVisibility({ visibilityProperty: true })) continue;
		const b = box.getBoundingClientRect();
		if (b.width < 1 || b.height < 1) continue;
		// The words after the box inside `holder`: each word's boxes, grouped into lines.
		const wordsAfter = (holder: Element) => {
			const rects: DOMRect[] = [];
			let words = '';
			const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
			for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
				if (tag.contains(n)) continue;
				if (!(tag.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
				const parent = n.parentElement!;
				if (parent.closest('.sr-only, [aria-hidden="true"]')) continue;
				if (!parent.checkVisibility({ visibilityProperty: true })) continue;
				for (const m of n.data.matchAll(/\S+/g)) {
					const range = document.createRange();
					range.setStart(n, m.index);
					range.setEnd(n, m.index + m[0].length);
					rects.push(...[...range.getClientRects()].filter((r) => r.width > 0.5));
				}
				words += n.data;
			}
			return { rects, words: squash(words) };
		};
		let holder: Element | null = tag.parentElement;
		let found: ReturnType<typeof wordsAfter> | null = null;
		for (; holder && holder !== tab; holder = holder.parentElement) {
			const display = getComputedStyle(holder).display;
			if (display === 'inline' || display === 'contents') continue;
			const after = wordsAfter(holder);
			if (after.rects.length) {
				found = after;
				break;
			}
		}
		if (!holder || !found) continue;
		const lines: { top: number; bottom: number; left: number }[] = [];
		for (const r of found.rects) {
			const line = lines.find((l) => Math.abs(l.top - r.top) < 3);
			if (line) {
				line.left = Math.min(line.left, r.left);
				line.bottom = Math.max(line.bottom, r.bottom);
			} else lines.push({ top: r.top, bottom: r.bottom, left: r.left });
		}
		lines.sort((x, y) => x.top - y.top);
		const first = lines[0]!;
		const overlap = Math.min(first.bottom, b.bottom) - Math.max(first.top, b.top);
		const where =
			holder.closest('table')?.querySelector('caption')?.textContent ??
			holder.closest('fieldset')?.querySelector('legend')?.textContent ??
			holder.closest('figure')?.querySelector('figcaption')?.textContent?.slice(0, 30) ??
			holder.tagName;
		read.push({
			where: squash(where),
			words: found.words.slice(0, 50),
			lines: lines.length,
			onBoxLine: overlap >= b.height / 2,
			hang:
				Math.round(Math.max(0, ...lines.slice(1).map((l) => Math.abs(l.left - first.left))) * 10) /
				10
		});
	}
	return read;
}

/**
 * readBoxedNames at the size shown (soft): every box read has its name's first line beside it and
 * every later line at that line's edge; logged with the count (leftover L12).
 */
async function boxedNamesPart(page: Page, where: string) {
	const read = await page.evaluate(readBoxedNames);
	const odd = read.filter((r) => !r.onBoxLine || r.hang > 2);
	console.log(
		`${where}: ${read.length} boxes read, ${read.filter((r) => r.lines > 1).length} names on more than one line${odd.length ? `; off: ${JSON.stringify(odd)}` : ''}`
	);
	if (RECORD) {
		mkdirSync(RECORD, { recursive: true });
		const file = `boxed-names ${where}`.replace(/[^\w×-]+/g, '-');
		writeFileSync(path.join(RECORD, `${file}.json`), JSON.stringify(read, null, 1));
	}
	expect.soft(read.length, `boxes read, ${where}`).toBeGreaterThan(0);
	expect
		.soft(
			odd.map(
				(r) => `${r.where}: "${r.words}" (${r.onBoxLine ? `hang ${r.hang} px` : 'under its box'})`
			),
			`a case's name not beside its box, or a line of it not at the name's edge, ${where}`
		)
		.toEqual([]);
}

/**
 * The lines of `names` drawn past the right edge of `scope`, outside a box that scrolls sideways
 * (where a line may run past the box's view by design), each as "tag "words" to x past edge".
 */
function namesPast(scope: Element, names: string[]): string[] {
	const edge = scope.getBoundingClientRect().right;
	const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
	const found: string[] = [];
	for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
		const el = n.parentElement!;
		if (!names.some((name) => n!.data.includes(name))) continue;
		const r = el.getBoundingClientRect();
		if (!el.checkVisibility() || r.width <= 1 || r.height <= 1) continue;
		let scrolls = false;
		for (let a: Element | null = el; a && a !== scope; a = a.parentElement) {
			if (/(auto|scroll)/.test(getComputedStyle(a).overflowX)) scrolls = true;
		}
		if (scrolls) continue;
		const range = document.createRange();
		range.selectNodeContents(n);
		const right = Math.max(...[...range.getClientRects()].map((b) => b.right));
		if (right > edge + 0.5) {
			found.push(
				`${el.tagName.toLowerCase()} "${n.data.trim().slice(0, 50)}" to ${Math.round(right)} past ${Math.round(edge)}`
			);
		}
	}
	return found;
}

// ---- S6a: the group table's sort, Fields and Flagged only in the browser ------------------------

test('the group table sorts, chooses its fields and shows the flagged pumps only, each flag line under its pump; on a phone its Fields sheet spans the screen from its foot, over the pinned nav (§9 S6a, §5.5; build-density.md §14 to §18)', async ({
	page
}, info) => {
	test.setTimeout(240_000);
	// The ladder (pump-groups-input.json): Pump P1 without a flag, P2 and P3 with a warning each.
	await open(page, projectOf('ladder'));
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const block = card.locator('[data-group-table]');
	// The table's box (a region only while it overflows since S7, §9 S7).
	const region = card.getByRole('table', { name: 'The pumps in the group' }).locator('..');
	await expect(region.getByRole('rowheader')).toHaveCount(3);
	const phone = info.project.name === 'mobile';
	const names = () => region.locator('tbody th[scope="row"] span.min-w-0').allTextContents();
	/** Each flag line, the pump whose row it follows and whether its sentences are in sight. */
	const lines = () =>
		region.locator('[data-row-notes]').evaluateAll((all) =>
			all.map((line) => ({
				id: line.getAttribute('data-row-notes'),
				after: line
					.closest('tr')!
					.previousElementSibling?.querySelector('th span.min-w-0')
					?.textContent?.trim(),
				seen: [...line.querySelectorAll('[data-flag-text]')].every((t) => {
					const r = t.getBoundingClientRect();
					return t.checkVisibility() && r.width > 1 && r.height > 1;
				})
			}))
		);
	// Its title, controls, names and flag lines in sight, each as in every view; here with
	// Flagged only offered and two flag lines drawn.
	await groupTablePart(page, `the ladder at ${sizeOf(page)}`);
	// The record (PUMPS_LAYOUT_RECORD): the table with its flag lines, and the Fields sheet below.
	const shot = async (name: string) => {
		if (!RECORD) return;
		await page.waitForTimeout(300);
		await page.screenshot({
			path: path.join(RECORD, 'segments', `ladder-${sizeOf(page)}-${name}.png`),
			scale: 'css'
		});
	};
	if (RECORD) mkdirSync(path.join(RECORD, 'segments'), { recursive: true });
	await block.scrollIntoViewIfNeeded();
	await shot('group-table');
	const original = await names();
	expect(original).toEqual(['Pump P1', 'Pump P2', 'Pump P3']);
	expect(await lines()).toEqual([
		{ id: 'P2', after: 'Pump P2', seen: true },
		{ id: 'P3', after: 'Pump P3', seen: true }
	]);

	// Sort by flow: from its heading from 640 px, from "Sort by" on a phone (the same sort).
	const flow = region.getByRole('columnheader', { name: /^Flow/ });
	if (phone) await block.getByRole('combobox', { name: 'Sort by' }).selectOption('flow');
	else await flow.getByRole('button', { name: 'Flow L/s' }).click();
	await expect(flow).toHaveAttribute('aria-sort', 'ascending');
	const flows = (await region.locator('tbody td[data-label^="Flow"]').allTextContents()).map(
		Number
	);
	expect(flows).toEqual([...flows].sort((a, b) => a - b));
	expect(await names()).not.toEqual(original);
	// Each flag line still under its own pump.
	for (const line of await lines()) expect(line.after).toBe(`Pump ${line.id}`);

	// Flagged only: the flagged pumps, each with its flag line, its sentences in sight.
	const flagged = block.getByRole('checkbox', { name: 'Flagged only (2 of 3)' });
	await flagged.check();
	await expect(region.getByRole('rowheader')).toHaveCount(2);
	expect(await lines()).toEqual([
		{ id: 'P3', after: 'Pump P3', seen: true },
		{ id: 'P2', after: 'Pump P2', seen: true }
	]);
	await flagged.uncheck();
	await expect(region.getByRole('rowheader')).toHaveCount(3);

	// Fields: a menu under its button from 640 px; on a phone a sheet across the screen from its
	// foot (build-density.md §16), fixed to the screen, no container above it trapping it (§5.5),
	// drawn over the pinned nav and the page.
	const fields = block.getByRole('button', { name: /^Fields/ });
	await fields.click();
	const sheet = page.getByRole('group', { name: 'Fields shown in The pumps in the group' });
	await expect(sheet).toBeVisible();
	await fieldsMenuInPlace(page, sheet, fields, `the ladder's group table at ${sizeOf(page)}`);
	await shot('fields');
	await sheet.getByRole('checkbox', { name: /^Shaft power/ }).uncheck();
	await expect(region.locator('td[data-label^="Shaft power"]')).toHaveCount(0);
	await expect(region.getByRole('columnheader', { name: /^Shaft power/ })).toHaveCount(0);
	await expect(fields).toContainText(/\(\d+ of \d+\)/);
	if (phone) await sheet.getByRole('button', { name: 'Done' }).click();
	else await page.keyboard.press('Escape');
	await expect(sheet).toBeHidden();
	await expect(fields).toHaveAttribute('aria-expanded', 'false');
	// Closed from inside it, its button has the focus back (S6 review A11Y-S6-2).
	await expect(fields).toBeFocused();
	// Its flag lines still span the row, inside the box's visible width.
	const width = (await region.boundingBox())!;
	for (const text of await region.locator('[data-flag-text]').all()) {
		const r = (await text.boundingBox())!;
		expect(r.x).toBeGreaterThanOrEqual(width.x - 0.5);
		expect(r.x + r.width).toBeLessThanOrEqual(width.x + width.width + 0.5);
	}
	await fields.click();
	await sheet.getByRole('button', { name: 'Show all' }).click();
	await expect(region.locator('td[data-label^="Shaft power"]')).toHaveCount(3);
	// "Show all" goes as it is pressed: the focus stays in the menu, which Escape still closes.
	await expect(sheet).toBeVisible();
	expect(await sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
	await page.keyboard.press('Escape');
	await expect(sheet).toBeHidden();
	await expect(fields).toBeFocused();
	await noSidewaysScroll(page, `the ladder's group table at ${sizeOf(page)}`);
});

/**
 * A table's Fields menu where it belongs (§5.5; build-density.md §16): on a phone a sheet fixed to
 * the screen, across its width from its foot, drawn over the pinned nav and the page; from 640 px
 * a menu under its button, inside the window; under no container, transform, filter or
 * will-change that would trap a fixed sheet. S6a's check, for every Fields of the card (S6 review
 * MUT-02: Running combinations' sheet could open 6,300 px down the page with every test green).
 */
async function fieldsMenuInPlace(page: Page, sheet: Locator, fields: Locator, where: string) {
	const phone = (page.viewportSize()?.width ?? 1280) < 640;
	const viewport = page.viewportSize()!;
	const box = (await sheet.boundingBox())!;
	const button = (await fields.boundingBox())!;
	const over = await sheet.evaluate((el) => {
		const r = el.getBoundingClientRect();
		const containers: string[] = [];
		for (let e = el.parentElement; e; e = e.parentElement) {
			const s = getComputedStyle(e);
			if (
				s.containerType !== 'normal' ||
				s.transform !== 'none' ||
				s.filter !== 'none' ||
				s.willChange !== 'auto'
			) {
				containers.push(`<${e.tagName.toLowerCase()} class="${e.className}">`);
			}
		}
		const top = document.elementFromPoint(r.left + r.width / 2, r.top + 12);
		return {
			containers,
			onTop: !!top && el.contains(top),
			position: getComputedStyle(el).position
		};
	});
	expect(over.containers, `containers above the Fields menu, ${where}`).toEqual([]);
	expect(over.onTop, `the Fields menu on top, ${where}`).toBe(true);
	if (phone) {
		expect(over.position, `the Fields sheet fixed, ${where}`).toBe('fixed');
		expect(box.x, `the Fields sheet from the screen's left, ${where}`).toBeCloseTo(0, 0);
		expect(box.width, `the Fields sheet across the screen, ${where}`).toBeCloseTo(
			viewport.width,
			0
		);
		expect(box.y + box.height, `the Fields sheet at the screen's foot, ${where}`).toBeCloseTo(
			viewport.height,
			0
		);
	} else {
		expect(over.position, `the Fields menu under its button, ${where}`).toBe('absolute');
		expect(box.y).toBeGreaterThanOrEqual(button.y + button.height - 0.5);
		expect(box.x + box.width).toBeLessThanOrEqual(viewport.width);
	}
}

// ---- S6b: Running combinations sorted, its fields and its flagged rows, in the browser ---------

/** Sort Running combinations by a column, or clear the sort: its heading from 640 px, "Sort by" below. */
async function sortCombinations(page: Page, column: RegExp, key: string, clear = false) {
	const block = page.locator('[data-pumps-together] [data-running-combinations]');
	const heading = block.getByRole('table').getByRole('columnheader', { name: column });
	if ((page.viewportSize()?.width ?? 1280) < 640) {
		await block.getByRole('combobox', { name: 'Sort by' }).selectOption(clear ? '' : key);
	} else if (clear) {
		// Ascending, descending, then the table's own order.
		while ((await heading.getAttribute('aria-sort')) !== null) {
			await heading.getByRole('button').click();
		}
	} else {
		await heading.getByRole('button').click();
	}
	if (clear) await expect(heading).not.toHaveAttribute('aria-sort');
	else await expect(heading).toHaveAttribute('aria-sort', 'ascending');
}

test('Running combinations sorts into one table with a Case column, its first row the smallest NPSH margin ratio, and back into its cases in S5’s order; Fields and Flagged only in both forms; trace buttons in the shown case’s rows only; its shadow unbroken (§9 S6b, §10 S6b; the owner’s answer 3)', async ({
	page
}, info) => {
	test.setTimeout(420_000);
	await condenser(page);
	const tab = await pumpsTab(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const block = card.locator('[data-running-combinations]');
	// The table's box (a region only while it overflows since S7, §9 S7).
	const region = card.getByRole('table', { name: 'Running combinations' }).locator('..');
	const viewport = page.viewportSize()!;
	const sizes =
		info.project.name === 'mobile' ? [viewport, { width: 320, height: 640 }] : [viewport];
	if (RECORD) mkdirSync(path.join(RECORD, 'segments'), { recursive: true });
	/** The record (PUMPS_LAYOUT_RECORD): Running combinations' top under the nav, as shown. */
	const shot = async (name: string) => {
		if (!RECORD) return;
		// Its controls' row under the pinned nav: the pane scrolled to the block, then, once the
		// nav has pinned, back by its height and a margin.
		await block.evaluate((el) => el.scrollIntoView({ block: 'start' }));
		await page.waitForTimeout(300);
		await block.evaluate((el) => {
			const nav = document.querySelector('[data-pumps-nav][data-pinned]');
			let scroller = el.parentElement;
			while (scroller && !/(auto|scroll)/.test(getComputedStyle(scroller).overflowY)) {
				scroller = scroller.parentElement;
			}
			scroller?.scrollBy(0, -((nav?.getBoundingClientRect().height ?? 0) + 8));
		});
		await page.waitForTimeout(300);
		await page.screenshot({
			path: path.join(RECORD, 'segments', `s6b-condenser-${sizeOf(page)}-${name}.png`),
			scale: 'css'
		});
	};
	const cardHeight = () => card.evaluate((c) => Math.round(c.getBoundingClientRect().height));
	const key = (r: { name: string; case: string }) => `${r.name} | ${r.case}`;
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the condenser at ${sizeOf(page)}`;
		const phone = size.width < 640;

		// In its own order: a row group per case, in S5's order (combinationsPart reads it).
		const before = (await combinationsTablePart(page, `${where}, unsorted`, 'grouped'))!;
		expect(before, `Running combinations drawn, ${where}`).not.toBeNull();
		expect(before.groups.length).toBe(7);
		console.log(`${where}: the open card ${await cardHeight()} px, unsorted`);
		await shot('unsorted');

		// Sorted by NPSH margin ratio, its NPSH reading since nit 4, the margin hidden by default
		// (pumps-nits.md item 4, review E-1-4): one table, every case's pumps, by ratio, those
		// without one last, the smallest first; the same rows as the cases held.
		// By default: at the first size only, since the size before ends with Show all.
		if (size === sizes[0]) {
			expect(
				before.rows.some((r) => r.marginCell),
				`a margin cell, ${where}`
			).toBe(false);
		}
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio');
		const sorted = (await combinationsTablePart(page, `${where}, sorted`, 'flat'))!;
		const values = sorted.rows.map((r) => (/^-?[\d.]+$/.test(r.ratio) ? Number(r.ratio) : null));
		const numbers = values.filter((v): v is number => v !== null);
		expect(numbers.length, `ratios, ${where}`).toBeGreaterThan(1);
		expect(values.slice(0, numbers.length), `the ratios in order, ${where}`).toEqual(
			[...numbers].sort((a, b) => a - b)
		);
		expect(values.slice(numbers.length).every((v) => v === null)).toBe(true);
		expect(values[0], `the smallest ratio first, ${where}`).toBe(Math.min(...numbers));
		expect(sorted.rows.map(key).sort(), `the same rows, ${where}`).toEqual(
			before.rows.map(key).sort()
		);
		// A trace button in each of the shown case's rows, wherever the sort puts them.
		expect(sorted.rows.filter((r) => r.button).map((r) => r.case)).toEqual(
			before.rows.filter((r) => r.button).map(() => before.groups[0])
		);
		console.log(`${where}: the open card ${await cardHeight()} px, sorted`);
		await shot('sorted');

		// Flagged only, still sorted: the flagged rows, each with its flag line; its count the rows.
		const flaggedRows = before.rows.filter((r) => r.flags);
		const flagged = block.getByRole('checkbox', { name: /^Flagged only/ });
		await expect(flagged).toHaveAccessibleName(
			`Flagged only (${flaggedRows.length} of ${before.rows.length})`
		);
		await flagged.check();
		const flatFlagged = (await combinationsTablePart(
			page,
			`${where}, sorted, flagged only`,
			'flat'
		))!;
		expect(flatFlagged.rows.map(key).sort()).toEqual(flaggedRows.map(key).sort());
		expect(flatFlagged.rows.every((r) => !!r.flags)).toBe(true);

		// The sort cleared: the cases with a flagged pump, in S5's order, each such pump's row.
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio', true);
		const groupedFlagged = (await combinationsTablePart(
			page,
			`${where}, flagged only`,
			'grouped'
		))!;
		expect(groupedFlagged.groups).toEqual(
			before.groups.filter((g) => flaggedRows.some((r) => r.case === g))
		);
		expect(groupedFlagged.rows.map(key)).toEqual(flaggedRows.map(key));
		console.log(`${where}: the open card ${await cardHeight()} px, flagged only`);
		await shot('flagged-only');
		await flagged.uncheck();

		// Fields: Head hidden in both forms, then every field back.
		const fields = block.getByRole('button', { name: /^Fields/ });
		const sheet = page.getByRole('group', { name: 'Fields shown in Running combinations' });
		// Closed by Done on a phone, from 640 px by Escape from inside it: its button has the focus
		// back (S6 review A11Y-S6-2).
		const closeSheet = async () => {
			if (phone) await sheet.getByRole('button', { name: 'Done' }).click();
			else await page.keyboard.press('Escape');
			await expect(sheet).toBeHidden();
			await expect(fields).toHaveAttribute('aria-expanded', 'false');
			await expect(fields).toBeFocused();
		};
		await fields.click();
		await expect(sheet).toBeVisible();
		await fieldsMenuInPlace(page, sheet, fields, `Running combinations, ${where}`);
		await sheet.getByRole('checkbox', { name: /^Head/ }).uncheck();
		await closeSheet();
		const noHead = async (form: string) => {
			await expect(region.locator('td[data-label^="Head"]'), `Head cells, ${form}`).toHaveCount(0);
			await expect(region.getByRole('columnheader', { name: /^Head/ })).toHaveCount(0);
			await expect(region.locator('td[data-label^="Flow"]').first()).toBeVisible();
		};
		await noHead(`grouped, ${where}`);
		await sortCombinations(page, /^Flow/, 'flow');
		await noHead(`flat, ${where}`);
		await sortCombinations(page, /^Flow/, 'flow', true);
		await fields.click();
		await sheet.getByRole('button', { name: 'Show all' }).click();
		// "Show all" goes as it is pressed: the focus stays in the menu, never on the page.
		await expect(sheet).toBeVisible();
		expect(await sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
		await closeSheet();

		// Back as it was: every case, in S5's order, every row.
		const after = (await combinationsTablePart(page, `${where}, again`, 'grouped'))!;
		expect(after.groups).toEqual(before.groups);
		expect(after.rows.map(key)).toEqual(before.rows.map(key));
		await noSidewaysScroll(page, `Running combinations, ${where}`);
	}
	await page.setViewportSize(viewport);
});

// ---- S6 review: the card's tables in the browser ----------------------------------------------

/**
 * Running combinations as these S6 tests measured it, before nit 4: "NPSH margin" shown and "NPSH
 * margin ratio" hidden, by its Fields menu (desktop: the menu under its button), closed by Escape.
 * Nit 4 (the owner's Q3, "Ratio everywhere"; pumps-nits.md item 4, review E-1-4) swapped their
 * defaults, and the ratio's heading is 30 px wider than the margin's, which moves the headings
 * these tests press at the end of the box's scroll.
 */
async function marginForRatio(page: Page, combinations: Locator) {
	await combinations.getByRole('button', { name: /^Fields/ }).click();
	await combinations.getByRole('checkbox', { name: /^NPSH margin(?! ratio)/ }).check();
	await combinations.getByRole('checkbox', { name: /^NPSH margin ratio/ }).uncheck();
	await page.keyboard.press('Escape');
	await expect(
		combinations.getByRole('table').getByRole('columnheader', { name: /^NPSH margin ratio/ })
	).toHaveCount(0);
}

/**
 * The focused element against what its table's box pins (ResultsTable: the sticky first column
 * and the sticky heading row): whether the point at its centre is its own, and whether it lies
 * whole in the box's view, right of the first column (but a name or the first heading, which are
 * in it) and below the heading row (but a heading). WCAG 2.4.11 (S6 review A11Y-S6-1,
 * LAYOUT-S6-3, S6-TBL-2).
 */
function focusedInBox() {
	const a = document.activeElement as HTMLElement | null;
	const box = a?.closest<HTMLElement>('.scroll-shadow-x');
	const table = box?.querySelector('table');
	if (!a || !box || !table) return null;
	const r = a.getBoundingClientRect();
	const b = box.getBoundingClientRect();
	const [boxLeft, boxTop] = [b.left + box.clientLeft, b.top + box.clientTop];
	const [boxRight, boxBottom] = [boxLeft + box.clientWidth, boxTop + box.clientHeight];
	const fixed = table.querySelector('thead th')!;
	const inFixed = !!a.closest('th[scope="row"]') || fixed.contains(a);
	const inHead = !!a.closest('thead');
	const left = inFixed ? boxLeft : fixed.getBoundingClientRect().right;
	// The heading row's cells stick, not its row group, which keeps its place in the table.
	const top = inHead ? boxTop : fixed.getBoundingClientRect().bottom;
	const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
	return {
		name: (a.textContent ?? '').replace(/\s+/g, ' ').trim(),
		own: !!hit && a.contains(hit),
		whole:
			r.left >= left - 0.5 &&
			r.right <= boxRight + 0.5 &&
			r.top >= top - 0.5 &&
			r.bottom <= boxBottom + 0.5,
		at: [r.left, r.top, r.right, r.bottom].map(Math.round),
		clear: [left, top].map(Math.round)
	};
}

test('S6 review: in the card’s tables a focus is never under what they pin, a pressed heading stays under the pointer, “Pump” sorts on a phone and the field chosen shows whole, each table’s controls named apart (§5.4, §7; WCAG 2.4.11)', async ({
	page
}, info) => {
	test.setTimeout(480_000);
	await condenser(page);
	const tab = await pumpsTab(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const phone = info.project.name === 'mobile';
	const soft = expect.configure({ soft: true });
	const groupBlock = card.locator('[data-group-table]');
	const combos = card.locator('[data-running-combinations]');
	// The group table's name: its title's words as heard, in the caption's words. Since
	// pumps-nits.md §11.4 (leftover L10) the title draws the case shown's box (the Base box
	// hidden; a scenario's heard "Case 2:"), where the caption says "case 2:" in words; moved from
	// the title's visible text, which held the name alone.
	const groupTitle = (
		await groupBlock
			.locator('p')
			.first()
			.evaluate((p) => {
				const copy = p.cloneNode(true) as HTMLElement;
				for (const hidden of copy.querySelectorAll('[aria-hidden="true"]')) hidden.remove();
				return (copy.textContent ?? '').replace(/\s+/g, ' ').trim();
			})
	).replace(/, Case (\d+):/, ', case $1:');
	expect(groupTitle).toMatch(/^The pumps in the group, /);

	// Each table's Fields and, on a phone, its "Sort by" named apart: the visible words, then the
	// table's name, visually hidden (A11Y-S6-3; ui-guide). Results per pump's count names its
	// fields hidden by default: hydraulic power, NPSHa, NPSHr and the NPSH margin, its ratio shown
	// (pumps-nits.md items 3 and 4); the card's two tables' their NPSH margin, their ratio shown
	// (item 4, review E-1-4): every column drawn, and one more.
	const captions = ['Results per pump', groupTitle, 'Running combinations'];
	const counts: Record<string, string> = { 'Results per pump': ' (7 of 11)' };
	for (const [caption, block] of [
		[groupTitle, groupBlock],
		['Running combinations', combos]
	] as const) {
		const table = block.getByRole('table');
		await expect(table.getByRole('columnheader', { name: /^NPSH margin ratio/ })).toHaveCount(1);
		await expect(table.getByRole('columnheader', { name: /^NPSH margin(?! ratio)/ })).toHaveCount(
			0
		);
		// The headings but "Pump": the columns drawn.
		const drawn = (await table.getByRole('columnheader').count()) - 1;
		counts[caption] = ` (${drawn} of ${drawn + 1})`;
	}
	await expect(tab.getByRole('button', { name: /^Fields/ })).toHaveCount(3);
	for (const caption of captions) {
		await expect
			.soft(
				tab.getByRole('button', {
					name: `Fields${counts[caption] ?? ''}, ${caption}`,
					exact: true
				}),
				`Fields of ${caption}`
			)
			.toHaveCount(1);
		if (phone) {
			await expect
				.soft(
					tab.getByRole('combobox', { name: `Sort by, ${caption}`, exact: true }),
					`"Sort by" of ${caption}`
				)
				.toHaveCount(1);
		}
	}

	if (!phone) {
		const boxes = {
			'Results per pump': tab.getByRole('table', { name: 'Results per pump' }).locator('xpath=..'),
			'the group table': groupBlock.getByRole('region'),
			'Running combinations': combos.getByRole('region')
		};
		// Every heading focused from the last to the first (as Shift+Tab reached them, S6's
		// findings), the box scrolled to its right end: in sight, never under the sticky column.
		const hidden: string[] = [];
		const walk = async (label: string, box: Locator) => {
			await box.evaluate((el) => {
				el.scrollIntoView({ block: 'center' });
				el.scrollLeft = el.scrollWidth;
			});
			const buttons = box.locator('thead button');
			const n = await buttons.count();
			for (let i = n - 1; i >= 0; i--) {
				await buttons.nth(i).evaluate((b) => b.focus());
				await frames(page);
				const f = await page.evaluate(focusedInBox);
				if (!f?.own || !f.whole) hidden.push(`${label}: "${f?.name}" ${JSON.stringify(f)}`);
			}
		};
		for (const [label, box] of Object.entries(boxes)) await walk(label, box);
		// Running combinations sorted (one table with a Case column) too.
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio');
		await walk('Running combinations sorted', boxes['Running combinations']);
		soft(hidden, 'focused headings under the sticky column or out of the box').toEqual([]);

		// The heading row one Tab stop: End and the arrows walk it, each heading in sight.
		const arrows: string[] = [];
		for (const [label, box] of Object.entries(boxes)) {
			const stop = box.locator('thead button:not([tabindex="-1"])');
			soft(await stop.count(), `${label}: its heading row's Tab stops`).toBe(1);
			const names = (await box.locator('thead button').allInnerTexts()).map((t) =>
				t.replace(/\s+/g, ' ').trim()
			);
			await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
			await stop.first().focus();
			await page.keyboard.press('End');
			for (let i = names.length - 1; i >= 0; i--) {
				await frames(page);
				const f = await page.evaluate(focusedInBox);
				if (!f || f.name !== names[i] || !f.own || !f.whole) {
					arrows.push(`${label}: "${names[i]}" ${JSON.stringify(f)}`);
				}
				if (i > 0) await page.keyboard.press('ArrowLeft');
			}
		}
		soft(arrows, 'headings walked by the arrows, from End back to the first').toEqual([]);

		// The trace buttons of the sorted table, Shift+Tab from after its box scrolled to its foot:
		// never under the sticky heading row (S6-TBL-2).
		const box = boxes['Running combinations'];
		await box.evaluate((el) => (el.scrollTop = el.scrollHeight));
		await card.getByRole('button', { name: 'Back to the sections' }).focus();
		const under: string[] = [];
		let traced = 0;
		for (let i = 0; i < 80; i++) {
			await page.keyboard.press('Shift+Tab');
			await frames(page);
			const where = await page.evaluate(() => {
				const a = document.activeElement;
				const block = document.querySelector('[data-running-combinations]');
				return !a || !block?.contains(a) ? 'out' : a.closest('tbody') ? 'body' : 'other';
			});
			if (where !== 'body') {
				if (traced) break;
				continue;
			}
			traced++;
			const f = await page.evaluate(focusedInBox);
			if (!f?.own || !f.whole) under.push(JSON.stringify(f));
		}
		soft(traced, 'trace buttons reached by Shift+Tab').toBeGreaterThan(0);
		soft(under, 'focused trace buttons under the heading row').toEqual([]);
		await sortCombinations(page, /^NPSH margin ratio/, 'npshMarginRatio', true);

		// The ratio's heading on two lines, "NPSH margin" over "ratio" (pumps-nits.md §11,
		// leftover L4): at the end of Running combinations' scroll its words lie wholly right of
		// the sticky Pump column (23.9 px of them under it on main 21230f0), and its button is no
		// taller than Flow's, so the heading row keeps its height. Its width is checked against
		// the margin's below, once the margin is shown.
		const headingAt = (el: HTMLElement) => {
			const table = el.querySelector('table')!;
			const th = [...table.querySelectorAll<HTMLElement>('thead th')];
			const by = (re: RegExp) =>
				th.find((h) => re.test((h.textContent ?? '').replace(/\s+/g, ' ').trim()));
			const ratio = by(/^NPSH margin ratio/);
			const flow = by(/^Flow/);
			const words = ratio?.querySelector('button > span') ?? ratio;
			return {
				table: Math.round(table.getBoundingClientRect().width * 10) / 10,
				row: Math.round(table.querySelector('thead tr')!.getBoundingClientRect().height * 10) / 10,
				ratio: ratio ? Math.round(ratio.getBoundingClientRect().width * 10) / 10 : null,
				wordsLeft: words?.getBoundingClientRect().left ?? null,
				stickyRight: th[0]!.getBoundingClientRect().right,
				ratioButton: ratio?.querySelector('button')?.getBoundingClientRect().height ?? null,
				flowButton: flow?.querySelector('button')?.getBoundingClientRect().height ?? null
			};
		};
		const twoLines: Record<string, ReturnType<typeof headingAt>> = {};
		for (const [label, b] of Object.entries(boxes)) {
			await b.evaluate((el) => {
				el.scrollIntoView({ block: 'center' });
				el.scrollLeft = el.scrollWidth;
			});
			await frames(page);
			twoLines[label] = await b.evaluate(headingAt);
		}
		console.log(`the ratio's heading at each box's end: ${JSON.stringify(twoLines)}`);
		for (const [label, m] of Object.entries(twoLines)) {
			soft(m.ratioButton, `the ratio's heading as tall as Flow's, ${label}`).toBe(m.flowButton);
		}
		const atEnd = twoLines['Running combinations']!;
		soft(
			atEnd.wordsLeft! - atEnd.stickyRight,
			"the ratio's words right of the sticky column at Running combinations' end"
		).toBeGreaterThanOrEqual(-0.5);

		// A heading pressed by the pointer stays under it as the table flattens and groups again:
		// a second press at the same point reverses, a third clears (LAYOUT-S6-2). At the box's end
		// a numeric heading whole in view: "NPSH margin", the column measured here before nit 4,
		// with "Inside curve data" after it. Its ratio, shown in its place by default since nit 4
		// (pumps-nits.md item 4, review E-1-4), has a heading 30 px wider, which lies partly under
		// the sticky first column at the box's end; so the margin is shown and its ratio hidden for
		// this press, by Fields, the table as it was measured.
		const jumps: string[] = [];
		for (const [column, words, end] of [
			[/^Flow/, 'Flow', false],
			[/^NPSH margin(?! ratio)/, 'NPSH margin', true]
		] as const) {
			if (end) await marginForRatio(page, combos);
			const heading = box.getByRole('columnheader', { name: column });
			await box.evaluate((el, toEnd) => {
				el.scrollIntoView({ block: 'center' });
				el.scrollLeft = toEnd ? el.scrollWidth : 0;
			}, end);
			await frames(page);
			const b = (await heading.getByRole('button').boundingBox())!;
			const [x, y] = [b.x + b.width / 2, b.y + b.height / 2];
			for (const sort of ['ascending', 'descending', null]) {
				await page.mouse.click(x, y);
				await frames(page);
				const now = await heading.getAttribute('aria-sort');
				const f = await page.evaluate(focusedInBox);
				const what = `${words} at the box's ${end ? 'end' : 'start'}, pressed to ${sort ?? 'clear'}`;
				if (now !== sort) jumps.push(`${what}: aria-sort ${now}`);
				if (!f?.own || !f.whole || !f.name.startsWith(words)) {
					jumps.push(`${what}: the focus ${JSON.stringify(f)}`);
				}
				if (now !== sort) break;
			}
			if ((await heading.getAttribute('aria-sort')) !== null) {
				await sortCombinations(page, column, '', true);
			}
		}
		soft(jumps, 'a heading pressed three times at one point').toEqual([]);
		// The margin shown (marginForRatio): the ratio's two-line heading is no wider than the
		// margin's, "NPSH margin" over "m" (leftover L4; 138.7 against 104.9 px on main).
		const marginWidth = await boxes['Running combinations'].evaluate((el) => {
			const th = [...el.querySelectorAll<HTMLElement>('thead th')].find((h) =>
				/^NPSH margin(?! ratio)/.test((h.textContent ?? '').replace(/\s+/g, ' ').trim())
			);
			return th ? Math.round(th.getBoundingClientRect().width * 10) / 10 : null;
		});
		console.log(`the margin's heading: ${marginWidth}`);
		soft(atEnd.ratio!, "the ratio's heading no wider than the margin's").toBeLessThanOrEqual(
			marginWidth! + 0.5
		);
	} else {
		// A phone's "Sort by": "Pump" sorts by name in both card tables (STRUCT-3, TBL-1), and
		// every field chosen shows whole beside its direction button, on one line with Fields, at
		// 390 and 320 px (TBL-4). Since pumps-nits.md §11 (leftover L5, a pin) in Results per pump
		// too and at 360 px as well; and while no sort is on, the field shows "Table order", whole
		// in the room Fields' count leaves it (the record said its longest field was cut there,
		// which a closed select never shows).
		const viewport = page.viewportSize()!;
		const cut: string[] = [];
		for (const size of [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]) {
			await page.setViewportSize(size);
			await settle(page, 1000);
			for (const [label, block] of [
				['Results per pump', tab.locator('[data-pump-table]')],
				['the group table', groupBlock],
				['Running combinations', combos]
			] as const) {
				const where = `${label} at ${sizeOf(page)}`;
				const select = block.getByRole('combobox', { name: /^Sort by/ });
				const fields = block.getByRole('button', { name: /^Fields/ });
				const direction = block.getByRole('button', { name: /lowest first|highest first/ });
				soft(await direction.count(), `${where}: no sort on`).toBe(0);
				const unsorted = await select.evaluate((el) => {
					const s = el as HTMLSelectElement;
					const css = getComputedStyle(s);
					const context = document.createElement('canvas').getContext('2d')!;
					context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
					const text = s.selectedOptions[0]?.text ?? '';
					return {
						text,
						width: Math.ceil(context.measureText(text).width),
						room: Math.floor(
							s.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)
						)
					};
				});
				console.log(`"Sort by" unsorted, ${where}: ${JSON.stringify(unsorted)}`);
				soft(unsorted.text, `${where}: "Table order" shown while no sort is on`).toBe(
					'Table order'
				);
				if (unsorted.room - MENULIST_INNER < unsorted.width) {
					cut.push(
						`${where}: "${unsorted.text}" ${unsorted.width} px in ${unsorted.room - MENULIST_INNER}`
					);
				}
				await select.selectOption({ label: 'Pump' });
				await expect
					.soft(
						block.getByRole('columnheader', { name: 'Pump', exact: true }),
						`${where}: sorted by name`
					)
					.toHaveAttribute('aria-sort', 'ascending');
				soft(
					await select.evaluate((el) => (el as HTMLSelectElement).selectedOptions[0]?.text),
					`${where}: "Pump" shown`
				).toBe('Pump');
				soft(await direction.count(), `${where}: "Pump" chosen, its direction`).toBe(1);
				if (label === 'Running combinations') {
					await expect
						.soft(
							block.getByRole('columnheader', { name: 'Case', exact: true }),
							`${where}: one table with a Case column`
						)
						.toHaveCount(1);
				}
				const options = (await select.locator('option').allInnerTexts()).filter(
					(o) => o !== 'Table order'
				);
				for (const option of options) {
					await select.selectOption({ label: option });
					const m = await select.evaluate((el) => {
						const s = el as HTMLSelectElement;
						const css = getComputedStyle(s);
						const context = document.createElement('canvas').getContext('2d')!;
						context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
						const text = s.selectedOptions[0]?.text ?? '';
						return {
							text,
							width: Math.ceil(context.measureText(text).width),
							room: Math.floor(
								s.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)
							)
						};
					});
					if (m.room - MENULIST_INNER < m.width) {
						cut.push(`${where}: "${m.text}" ${m.width} px in ${m.room - MENULIST_INNER}`);
					}
					if (!(await direction.count())) {
						cut.push(`${where}: "${m.text}" chosen, no sort`);
						continue;
					}
					const tops = await Promise.all(
						[select, direction, fields].map(async (c) => (await c.boundingBox())!.y)
					);
					if (Math.max(...tops) - Math.min(...tops) > 2) {
						cut.push(`${where}: "${m.text}" chosen, Sort, its direction and Fields on ${tops}`);
					}
				}
				await select.selectOption({ label: 'Table order' });
				await expect(direction).toHaveCount(0);
			}
		}
		soft(cut, 'a field chosen cut short, or its line broken').toEqual([]);
		await page.setViewportSize(viewport);
	}
});

// ---- S6, the second check: a pressed heading's words stay put; a tap is a press ---------------

/**
 * Heading `i` of a results table's heading row (its sort buttons in order), the box placed so the
 * heading lies whole in its view, 8 px clear of the box's right edge and 32 px clear of the sticky
 * column (room for the arrow and gap a sort adds on a numeric heading's left, 20 px, and its ring,
 * 4 px, so the box need not scroll to show them), as far from the box's start as that allows and
 * at least 24 px from it, so a press that scrolled the box back by the arrow's 20 px would show
 * (S6-FIX-1). `placed` is false where no such place is.
 */
function placeHeading(el: Element, i: number) {
	const box = el as HTMLElement;
	const button = box.querySelectorAll<HTMLElement>('thead button[data-sort-key]')[i]!;
	const name = (button.textContent ?? '').replace(/\s+/g, ' ').trim();
	const numeric = button.classList.contains('flex-row-reverse');
	box.scrollLeft = 0;
	const fixed = box.querySelector('thead th')!.getBoundingClientRect().right;
	const b = box.getBoundingClientRect();
	const right = b.left + box.clientLeft + box.clientWidth;
	const r = button.getBoundingClientRect();
	const hi = Math.min(box.scrollWidth - box.clientWidth, Math.floor(r.left - fixed - 32));
	const lo = Math.max(24, Math.ceil(r.right - right + 8));
	if (hi < lo) return { name, numeric, placed: false };
	box.scrollLeft = hi;
	return { name, numeric, placed: true };
}

/**
 * What a press on heading `i` may move (S6-FIX-1): the left of its words (the button's first
 * child, its label and unit, whose size no sort changes), its column's width, its sort, and the
 * edges of each value's cell in the first row of values, by its column's label, in their order.
 * `own` is the pressed column's label. `hit` says whether the point at the button's centre is the
 * button's (no pinned nav over it); `whole`, whether the button, its arrow with it, lies whole in
 * the box's view right of the sticky column (LAYOUT-S6-2).
 */
function readPress(el: Element, i: number) {
	const button = el.querySelectorAll<HTMLElement>('thead button[data-sort-key]')[i]!;
	const th = button.closest('th')!;
	const row = el.querySelector('tbody tr:has(> td[data-label])')!;
	const tds = [...row.querySelectorAll<HTMLElement>(':scope > td[data-label]')];
	const cells: Record<string, [number, number]> = {};
	for (const td of tds) {
		const r = td.getBoundingClientRect();
		cells[td.dataset.label!] = [r.left, r.right];
	}
	const own = (row.children[[...th.parentElement!.children].indexOf(th)] as HTMLElement).dataset
		.label!;
	const b = button.getBoundingClientRect();
	const at = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
	const box = el as HTMLElement;
	const fixed = box.querySelector('thead th')!.getBoundingClientRect().right;
	const right = box.getBoundingClientRect().left + box.clientLeft + box.clientWidth;
	return {
		words: button.firstElementChild!.getBoundingClientRect().left,
		width: th.getBoundingClientRect().width,
		sort: th.getAttribute('aria-sort'),
		cells,
		order: tds.map((td) => td.dataset.label!),
		own,
		hit: !!at && button.contains(at),
		whole: b.left >= fixed - 0.5 && b.right <= right + 0.5
	};
}

/**
 * A press read against the table before the first press: the heading's words keep their x; only
 * the pressed column may change width, by its arrow and gap (20 px) at most, and then it grows
 * away from its words, so the columns before it move back by as much and those after it stay;
 * every other column stays (S6-FIX-1). The Case column a sort adds is in neither reading's place.
 */
function pressMoves(
	before: ReturnType<typeof readPress>,
	after: ReturnType<typeof readPress>,
	what: string
): string[] {
	const out: string[] = [];
	const words = after.words - before.words;
	if (Math.abs(words) > 0.5) out.push(`${what}: its words moved ${words.toFixed(1)} px`);
	const grew = after.width - before.width;
	if (grew < -0.5 || grew > 20.5) out.push(`${what}: its column grew ${grew.toFixed(1)} px`);
	const at = before.order.indexOf(before.own);
	before.order.forEach((label, k) => {
		const [then, now] = [before.cells[label]!, after.cells[label]];
		if (!now) return;
		const [edge, shift] = k < at ? [0, -grew] : k === at ? [1, 0] : [0, 0];
		const moved = now[edge]! - then[edge]! - shift;
		if (Math.abs(moved) > 0.5) {
			out.push(`${what}: "${label}" ${edge ? 'right' : 'left'} edge moved ${moved.toFixed(1)} px`);
		}
	});
	return out;
}

/** Clear a results table's sort from a script (its sorted heading's button pressed until none). */
async function clearSort(box: Locator) {
	for (let k = 0; k < 3; k++) {
		const sorted = box.locator('thead th[aria-sort] button');
		if (!(await sorted.count())) return;
		await sorted.evaluate((b) => (b as HTMLElement).click());
	}
}

test('S6, the second check: a numeric heading pressed three times at one point, its box scrolled from its start, keeps its words and every other column in place, but for its own column’s growth by its arrow (Links, Nodes and the Pumps tab’s three tables; S6-FIX-1)', async ({
	page
}, info) => {
	test.skip(
		info.project.name === 'mobile',
		'the headings show from 640 px; a phone sorts by Sort by'
	);
	test.setTimeout(480_000);
	const moved: string[] = [];
	const pressed: Record<string, number> = {};
	const pressEach = async (label: string, box: Locator) => {
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await clearSort(box);
		const n = await box.locator('thead button[data-sort-key]').count();
		pressed[label] = 0;
		for (let i = 1; i < n; i++) {
			const place = await box.evaluate(placeHeading, i);
			if (!place.numeric || !place.placed) continue;
			await frames(page);
			const before = await box.evaluate(readPress, i);
			if (!before.hit) {
				moved.push(`${label}, "${place.name}": its button's centre covered`);
				continue;
			}
			pressed[label]++;
			const b = (await box.locator('thead button[data-sort-key]').nth(i).boundingBox())!;
			for (const sort of ['ascending', 'descending', null]) {
				await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
				await frames(page);
				const after = await box.evaluate(readPress, i);
				const what = `${label}, "${place.name}" pressed to ${sort ?? 'clear'}`;
				if (after.sort !== sort) {
					moved.push(`${what}: aria-sort ${after.sort}`);
					break;
				}
				moved.push(...pressMoves(before, after, what));
				if (!after.whole) moved.push(`${what}: the button not whole in the box's view`);
			}
			await clearSort(box);
		}
	};

	await open(page, exampleProject('gravity-branch')!);
	await solveConverged(page);
	await showPane(page, 'Results');
	const links = await resultsView(page, 'Links');
	await pressEach(
		'Links',
		links.getByRole('table', { name: 'Results per pipe connection' }).locator('xpath=..')
	);
	const nodes = await resultsView(page, 'Nodes');
	await pressEach('Nodes', nodes.getByRole('table').first().locator('xpath=..'));

	await condenser(page);
	const tab = await pumpsTab(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	await pressEach(
		'Results per pump',
		tab.getByRole('table', { name: 'Results per pump' }).locator('xpath=..')
	);
	await pressEach('the group table', card.locator('[data-group-table]').getByRole('region'));
	await pressEach(
		'Running combinations',
		card.locator('[data-running-combinations]').getByRole('region')
	);
	expect.soft(moved, 'what a press on a numeric heading moved').toEqual([]);
	// Each table's headings pressed where its box scrolls from its start: at least two in each.
	for (const [label, n] of Object.entries(pressed)) {
		expect.soft(n, `${label}: numeric headings pressed`).toBeGreaterThanOrEqual(2);
	}
	expect(Object.keys(pressed)).toHaveLength(5);
});

/**
 * The end of a box's scroll, a column a sort's arrow widens by a fraction of a pixel (S6, the CI
 * fix; PR #273's desktop run): CI's Chromium drew Nodes' "HGL (m)" in the gravity-branch example
 * 0.8 px narrower than its heading with its arrow and gap, and the table ending more than 0.5 px
 * past a whole pixel, where the box's scroll range is a whole number of pixels. Placed at the end
 * of the box's scroll, the press widened the table 0.8 px but not the range, the box could not
 * follow, and its words and every other column moved 0.8 px (1.0 on the clear).
 *
 * This draws that in any Chromium, by styles on box `el` (`data-fraction`): heading `name`'s
 * words a min-width of its column's width rounded up, so its heading (words, button and cell
 * padding) sets the column's width and a sort's arrow and gap (20 px) widen it; its values cells
 * a min-width `growth` px short of that, so a sort widens the column by exactly `growth`; with
 * `caseWidth`, the Case column a sort adds to a table of row groups that wide; and the first other
 * column's cells a min-width up to 63/64 px over their width, chosen so a table wider by what
 * the sort adds gets the least scroll range (`short`, what it lacks); with `more`, the most (the
 * other way: `short` below 0, the range a whole pixel more than a 13/64 px growth; the CI fix's
 * review CIFIX-1, TEST-CI-1). Widths are in 64ths of a pixel, as layout keeps them. `index` is the
 * heading's among the heading row's sort buttons.
 */
function fractionAtEnd(
	el: Element,
	[name, growth, caseWidth, more = false]: readonly [string, number, number, boolean?]
) {
	const box = el as HTMLElement;
	box.dataset.fraction = '';
	let style = document.getElementById('fraction-at-end') as HTMLStyleElement | null;
	if (!style) {
		style = document.createElement('style');
		style.id = 'fraction-at-end';
		document.head.append(style);
	}
	style.textContent = '';
	const buttons = [...box.querySelectorAll<HTMLElement>('thead button[data-sort-key]')];
	const index = buttons.findIndex((b) => (b.textContent ?? '').trim().startsWith(name));
	const button = buttons[index]!;
	const th = button.closest('th')!;
	const row = box.querySelector('tbody tr:has(> td[data-label])')!;
	const own = (row.children[[...th.parentElement!.children].indexOf(th)] as HTMLElement).dataset
		.label!;
	const knob = [...row.querySelectorAll<HTMLElement>(':scope > td[data-label]')].find(
		(td) => td.dataset.label !== own
	)!;
	const rule = (selector: string, width: number) =>
		`[data-fraction] ${selector} { min-width: ${width}px; }`;
	const cells = (label: string) => `td[data-label="${CSS.escape(label)}"]`;
	const key = CSS.escape(button.dataset.sortKey!);
	const rules = [
		rule(
			`thead button[data-sort-key="${key}"] > span:first-child`,
			Math.ceil(th.getBoundingClientRect().width)
		)
	];
	style.textContent = rules.join('\n');
	const heading = th.getBoundingClientRect().width;
	rules.push(rule(cells(own), heading + 20 - growth));
	if (caseWidth) rules.push(rule(cells('Case'), caseWidth));
	const knobWidth = knob.getBoundingClientRect().width;
	const range = (extra: number) => {
		style.textContent = [...rules, rule(cells(knob.dataset.label!), knobWidth + extra)].join('\n');
		return box.scrollWidth - box.clientWidth;
	};
	const lacks = Array.from({ length: 64 }, (_, k) => {
		const from = range(k / 64);
		return growth + caseWidth - (range(k / 64 + growth + caseWidth) - from);
	});
	const short = more ? Math.min(...lacks) : Math.max(...lacks);
	const ks = lacks.flatMap((s, k) => (s === short ? [k] : []));
	range(ks[Math.floor(ks.length / 2)]! / 64);
	return { index, short, own, column: th.getBoundingClientRect().width, heading };
}

test('S6, the CI fix: a numeric heading pressed three times at one point at the end of its box’s scroll, a column the arrow widens by a fraction of a pixel, keeps its words and every other column in place, but for its own column’s growth by its arrow (Nodes and Running combinations)', async ({
	page
}, info) => {
	test.skip(
		info.project.name === 'mobile',
		'the headings show from 640 px; a phone sorts by Sort by'
	);
	test.setTimeout(480_000);
	const moved: string[] = [];
	const pressAtEnd = async (
		label: string,
		box: Locator,
		name: string,
		growth: number,
		caseWidth = 0
	) => {
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await clearSort(box);
		const set = await box.evaluate(fractionAtEnd, [name, growth, caseWidth] as const);
		const what = `${label}, "${name}" widened ${growth} px${caseWidth ? `, its Case column ${caseWidth} px` : ''}`;
		// The setup: the column `growth` px short of its heading with the arrow, and the scroll
		// range unable to grow by all a sort adds (so on the code before the fix, 0.8 px of it).
		expect(set.index, `${what}: its heading`).toBeGreaterThan(0);
		expect(set.heading + 20 - set.column, `${what}: its column short of its heading`).toBe(growth);
		expect(set.short, `${what}: what the scroll range lacks`).toBeGreaterThan(0);
		const place = await box.evaluate(placeHeading, set.index);
		expect(place.placed && place.numeric, `${what}: placed whole in view`).toBe(true);
		const end = await box.evaluate((el) => {
			const b = el as HTMLElement;
			return b.scrollWidth - b.clientWidth - b.scrollLeft;
		});
		expect(end, `${what}: the box at the end of its scroll`).toBe(0);
		await frames(page);
		const before = await box.evaluate(readPress, set.index);
		expect(before.hit, `${what}: its button's centre its own`).toBe(true);
		const button = box.locator('thead button[data-sort-key]').nth(set.index);
		const b = (await button.boundingBox())!;
		for (const sort of ['ascending', 'descending', null]) {
			await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
			await frames(page);
			const after = await box.evaluate(readPress, set.index);
			const at = `${what}, pressed to ${sort ?? 'clear'}`;
			if (after.sort !== sort) {
				moved.push(`${at}: aria-sort ${after.sort}`);
				break;
			}
			// The setup's arrow and gap: the button 20 px wider while sorted; the Case column as set.
			const grew = (await button.boundingBox())!.width - b.width;
			expect(grew, `${at}: the button's growth`).toBe(sort ? 20 : 0);
			const caseCell = after.cells['Case'];
			if (caseWidth && sort) {
				expect(caseCell![1] - caseCell![0], `${at}: the Case column`).toBe(caseWidth);
			}
			moved.push(...pressMoves(before, after, at));
			if (!after.whole) moved.push(`${at}: the button not whole in the box's view`);
		}
		await clearSort(box);
		await box.evaluate((el) => {
			delete (el as HTMLElement).dataset.fraction;
			document.getElementById('fraction-at-end')?.remove();
		});
	};

	await open(page, exampleProject('gravity-branch')!);
	await solveConverged(page);
	await showPane(page, 'Results');
	const nodes = (await resultsView(page, 'Nodes')).getByRole('table').first().locator('xpath=..');
	// CI's 0.8 px; 19.2 px, whose scroll range lacks 0.2 px of it; 19.8 px, 0.8 px of it. In 64ths.
	for (const growth of [51 / 64, 19 + 13 / 64, 19 + 51 / 64]) {
		await pressAtEnd('Nodes', nodes, 'HGL', growth);
	}

	// A sort that flattens Running combinations' cases adds the Case column before the heading:
	// 208.6 px of it and 0.2 of the arrow's, together 0.8 px past a whole pixel. Its last column,
	// "Inside curve data" (14 rem at least), hidden by Fields, so a numeric heading can lie whole
	// at the end of the box's scroll: "Shaft power", the one before "NPSH margin ratio" (the NPSH
	// margin hidden by default since nit 4, pumps-nits.md item 4).
	// The table as it was measured: "NPSH margin" shown and its ratio hidden (nit 4 swapped their
	// defaults, pumps-nits.md item 4, review E-1-4; the ratio's heading, 30 px wider, leaves
	// "Shaft power" short of the box's end).
	await condenser(page);
	const combinations = (await pumpsTab(page))
		.getByRole('region', { name: /^Pumps together/ })
		.locator('[data-running-combinations]');
	await marginForRatio(page, combinations);
	await combinations.getByRole('button', { name: /^Fields/ }).click();
	await combinations.getByRole('checkbox', { name: 'Inside curve data' }).uncheck();
	await page.keyboard.press('Escape');
	await pressAtEnd(
		'Running combinations',
		combinations.getByRole('region'),
		'Shaft power',
		13 / 64,
		208 + 38 / 64
	);
	expect.soft(moved, 'what a press at the end of the box’s scroll moved').toEqual([]);
});

/**
 * A sort a fraction of a pixel wider than its table unsorted, pressed at the end of its box's
 * scroll (S6, the CI fix's review CIFIX-1, TEST-CI-1): the CI fix held a press's column the rest
 * of a pixel so the table changed by whole pixels, but only on a press that left its column
 * sorted; new results and Flagged only dropped the hold (a case ticked under "Cases on this
 * chart" makes Running combinations' rows anew), and a sort the Summary's link set was never
 * held. With the knob the other way from the CI fix's test (the scroll range a whole pixel more
 * than a 13/64 px growth), the press to clear then narrowed the table by that fraction and the
 * range by a whole pixel, and at the end of the box's scroll its words and every other column
 * moved 0.8 px. Each press is read against the reading just before it (the event between moves
 * the table, not a press); a press to clear is a press to sort read backwards.
 */
test('S6, the CI fix’s review: a sort a fraction of a pixel wider than its table unsorted, its hold dropped by new results, Flagged only or a case ticked on the group chart, or never made by the Summary’s link, pressed to descending and to clear at one point at the end of its box’s scroll, keeps its words and every other column in place (Nodes and Running combinations; CIFIX-1, TEST-CI-1)', async ({
	page
}, info) => {
	test.skip(
		info.project.name === 'mobile',
		'the headings show from 640 px; a phone sorts by Sort by'
	);
	test.setTimeout(480_000);
	const growth = 13 / 64;
	const moved: string[] = [];
	/**
	 * Heading `index` placed by placeHeading (unsorted, room for its arrow) or, sorted, the box
	 * scrolled to its end; either way the box at the end of its scroll and the button whole in
	 * its view. The point a press there is made at: the button's centre.
	 */
	const atEnd = async (box: Locator, index: number, what: string, sorted: boolean) => {
		if (sorted) {
			await box.evaluate((el) => {
				const b = el as HTMLElement;
				b.scrollLeft = b.scrollWidth - b.clientWidth;
			});
		} else {
			const place = await box.evaluate(placeHeading, index);
			expect(place.placed && place.numeric, `${what}: placed whole in view`).toBe(true);
		}
		const end = await box.evaluate((el) => {
			const b = el as HTMLElement;
			return b.scrollWidth - b.clientWidth - b.scrollLeft;
		});
		expect(end, `${what}: the box at the end of its scroll`).toBe(0);
		await frames(page);
		expect((await box.evaluate(readPress, index)).whole, `${what}: its button whole`).toBe(true);
		const b = (await box.locator('thead button[data-sort-key]').nth(index).boundingBox())!;
		return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
	};
	const pressAt = async (
		box: Locator,
		index: number,
		at: { x: number; y: number },
		sort: string | null,
		what: string
	) => {
		const before = await box.evaluate(readPress, index);
		expect(before.hit, `${what}: its button's centre its own`).toBe(true);
		await page.mouse.click(at.x, at.y);
		await frames(page);
		const after = await box.evaluate(readPress, index);
		const pressed = `${what}, pressed to ${sort ?? 'clear'}`;
		if (after.sort !== sort) {
			moved.push(`${pressed}: aria-sort ${after.sort}`);
			return;
		}
		moved.push(
			...(sort
				? pressMoves(before, after, pressed)
				: pressMoves(after, before, `${pressed}, read back from after it`))
		);
		if (!after.whole) moved.push(`${pressed}: the button not whole in the box's view`);
	};
	/**
	 * Heading `name` at the end of box `box`'s scroll, sorted ascending by `sortBy` (a press at the
	 * button's centre, or the caller's: the Summary's link), the event `between` (if any), then
	 * pressed to descending and to clear at one point, the box placed at its end again first. The
	 * event leaves the sort a fraction of a pixel wider than the table unsorted, nothing held.
	 */
	const sortedThenPressed = async (
		label: string,
		box: Locator,
		name: string,
		caseWidth: number,
		sortBy: (() => Promise<void>) | null,
		between: (() => Promise<void>) | null
	) => {
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await clearSort(box);
		const set = await box.evaluate(fractionAtEnd, [name, growth, caseWidth, true] as const);
		const what = `${label}, "${name}" widened 13/64 px${caseWidth ? `, its Case column ${caseWidth} px` : ''}`;
		expect(set.index, `${what}: its heading`).toBeGreaterThan(0);
		expect(set.heading + 20 - set.column, `${what}: its column short of its heading`).toBe(growth);
		expect(set.short, `${what}: the scroll range gains more than the sort adds`).toBeLessThan(0);
		if (sortBy) await sortBy();
		else await pressAt(box, set.index, await atEnd(box, set.index, what, false), 'ascending', what);
		await expect(box.locator('thead th[aria-sort]'), `${what}: sorted`).toHaveAttribute(
			'aria-sort',
			'ascending'
		);
		if (between) await between();
		await expect(box, `${what}: its styles kept`).toHaveAttribute('data-fraction', '');
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		const at = await atEnd(box, set.index, `${what}, sorted`, true);
		await expect(box.locator('thead th[aria-sort]'), `${what}: still sorted`).toHaveAttribute(
			'aria-sort',
			'ascending'
		);
		expect(
			await box.locator('thead th[style*="min-width"]').count(),
			`${what}: nothing held before the presses`
		).toBe(0);
		await pressAt(box, set.index, at, 'descending', what);
		await pressAt(box, set.index, at, null, what);
		// The hold the clear may leave dropped, by a sort by name and its clear.
		await box
			.locator('thead button[data-sort-key]')
			.first()
			.evaluate((b) => (b as HTMLElement).click());
		await clearSort(box);
		await box.evaluate((el) => {
			delete (el as HTMLElement).dataset.fraction;
			document.getElementById('fraction-at-end')?.remove();
		});
	};

	await open(page, exampleProject('gravity-branch')!);
	await solveConverged(page);
	await showPane(page, 'Results');
	const nodesView = await resultsView(page, 'Nodes');
	const nodes = nodesView.getByRole('table').first().locator('xpath=..');
	// New results while sorted: the header's Solve, which waits while the results are current
	// (the owner, 2026-11-27), so first a change that alters no value the table shows: the NPSH
	// margin check switched on in Settings (the example has no pump, and a check never changes a
	// result, D19).
	await sortedThenPressed('Nodes', nodes, 'HGL', 0, null, async () => {
		await page.getByRole('button', { name: 'Settings', exact: true }).click();
		const settings = page.getByRole('dialog', { name: 'Project settings' });
		await settings.getByText('Design checks', { exact: true }).click();
		await settings.getByRole('checkbox', { name: 'NPSH margin' }).check();
		await settings.getByRole('button', { name: 'Done' }).click();
		await expect(settings).toBeHidden();
		await solveConverged(page);
		await frames(page);
	});
	// The Summary's link, "Nodes, lowest first", sorts by "Static pressure": the columns after it
	// hidden by Fields ("Dynamic pressure" by default) and "Elevation" 400 px wide, so "Static
	// pressure" lies at the end of the box's scroll.
	await nodesView.getByRole('button', { name: /^Fields/ }).click();
	for (const field of [/^Total pressure/, /^Absolute pressure/, /^Velocity/, /^HGL/, /^EGL/]) {
		await nodesView.getByRole('checkbox', { name: field }).uncheck();
	}
	await page.keyboard.press('Escape');
	await nodes.evaluate(() => {
		const pad = document.createElement('style');
		pad.id = 'elevation-wide';
		pad.textContent = 'td[data-label="Elevation (m)"] { min-width: 400px; }';
		document.head.append(pad);
	});
	await sortedThenPressed(
		'Nodes',
		nodes,
		'Static pressure',
		0,
		async () => {
			const summary = await resultsView(page, 'Summary');
			await summary.getByRole('button', { name: 'Nodes, lowest first' }).click();
			await expect(nodesView).toBeVisible();
			await frames(page);
		},
		null
	);
	await nodes.evaluate(() => document.getElementById('elevation-wide')?.remove());

	// Running combinations, "Shaft power" with "Inside curve data" hidden, as in the CI fix's test:
	// a sort adds a 208 px Case column, so the table grows 208 + 13/64 px and the range 209. The
	// table as it was measured: "NPSH margin" shown and its ratio hidden (nit 4, pumps-nits.md
	// item 4, review E-1-4).
	await condenser(page);
	const card = (await pumpsTab(page)).getByRole('region', { name: /^Pumps together/ });
	const combinations = card.locator('[data-running-combinations]');
	await marginForRatio(page, combinations);
	await combinations.getByRole('button', { name: /^Fields/ }).click();
	await combinations.getByRole('checkbox', { name: 'Inside curve data' }).uncheck();
	await page.keyboard.press('Escape');
	const box = combinations.getByRole('region');
	const only = combinations.getByRole('checkbox', { name: /^Flagged only/ });
	await sortedThenPressed('Running combinations', box, 'Shaft power', 208, null, async () => {
		await only.check();
		await frames(page);
		await only.uncheck();
		await frames(page);
	});
	const chartCases = card.getByRole('group', { name: 'Cases on this chart' }).getByRole('checkbox');
	expect(await chartCases.count(), 'cases under "Cases on this chart"').toBeGreaterThan(1);
	await sortedThenPressed('Running combinations', box, 'Shaft power', 208, null, async () => {
		const last = chartCases.last();
		const ticked = await last.isChecked();
		await last.setChecked(!ticked);
		await settle(page);
		await last.setChecked(ticked);
		await settle(page);
	});
	expect.soft(moved, 'what a press at the end of the box’s scroll moved').toEqual([]);
});

/**
 * A press moves nothing up or down (S6, the CI fix's review PRE-1; ui-guide, a press moves nothing
 * under the pointer): a numeric heading's arrow sits on its words' left (its button's row
 * reversed), and a browser takes an inline flex box's baseline from its first item along the
 * line, so the sorted heading's button sat on its arrow's foot, 3 px of the line's strut below
 * it, and the heading row grew 53 to 56 px; the rows under it moved down 3 px, and the Results
 * pane, anchored on them, scrolled 3 px to follow, moving the heading under the pointer (Running
 * combinations with its box's top just under the pinned nav, a band of about 40 px). Here each
 * of the Pumps tab's tables keeps its heading row's height through three presses of each numeric
 * heading, and Running combinations, its box's top at each of five places just under the pinned
 * nav, keeps the pane's scroll and the heading's top.
 */
test('S6, the CI fix’s review: a numeric heading pressed three times at one point moves nothing up or down: its heading row keeps its height, and the Results pane keeps its scroll with Running combinations just under the pinned nav (the Pumps tab’s three tables; PRE-1)', async ({
	page
}, info) => {
	test.skip(
		info.project.name === 'mobile',
		'the headings show from 640 px; a phone sorts by Sort by'
	);
	test.setTimeout(480_000);
	const moved: string[] = [];
	/** The heading row's height, the pane's scroll, and heading `i`'s button's top and centre. */
	const readUpright = (el: Element, i: number) => {
		const button = el.querySelectorAll<HTMLElement>('thead button[data-sort-key]')[i]!;
		const b = button.getBoundingClientRect();
		let pane: HTMLElement | null = el.parentElement;
		while (pane && !/(auto|scroll)/.test(getComputedStyle(pane).overflowY)) {
			pane = pane.parentElement;
		}
		return {
			row: el.querySelector('thead tr')!.getBoundingClientRect().height,
			pane: pane!.scrollTop,
			top: b.top,
			x: b.left + b.width / 2,
			y: b.top + b.height / 2,
			numeric: button.classList.contains('flex-row-reverse'),
			name: (button.textContent ?? '').replace(/\s+/g, ' ').trim(),
			sort: button.closest('th')!.getAttribute('aria-sort')
		};
	};
	const pressUpright = async (label: string, box: Locator, i: number) => {
		const before = await box.evaluate(readUpright, i);
		if (!before.numeric) return 0;
		for (const sort of ['ascending', 'descending', null]) {
			await page.mouse.click(before.x, before.y);
			await frames(page);
			const after = await box.evaluate(readUpright, i);
			const what = `${label}, "${before.name}" pressed to ${sort ?? 'clear'}`;
			if (after.sort !== sort) {
				moved.push(`${what}: aria-sort ${after.sort}`);
				break;
			}
			for (const [part, then, now] of [
				['its heading row grew', before.row, after.row],
				['the pane scrolled down', before.pane, after.pane],
				['its button moved down', before.top, after.top]
			] as const) {
				if (Math.abs(now - then) > 0.5)
					moved.push(`${what}: ${part} ${(now - then).toFixed(1)} px`);
			}
		}
		await clearSort(box);
		return 1;
	};

	await condenser(page);
	const tab = await pumpsTab(page);
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const combinations = card.locator('[data-running-combinations]').getByRole('region');
	const tables: [string, Locator][] = [
		['Results per pump', tab.getByRole('table', { name: 'Results per pump' }).locator('xpath=..')],
		['the group table', card.locator('[data-group-table]').getByRole('region')],
		['Running combinations', combinations]
	];
	const pressed: Record<string, number> = {};
	for (const [label, box] of tables) {
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await clearSort(box);
		pressed[label] = 0;
		const n = await box.locator('thead button[data-sort-key]').count();
		for (let i = 1; i < n; i++) {
			const place = await box.evaluate(placeHeading, i);
			if (!place.numeric || !place.placed) continue;
			await frames(page);
			pressed[label] += await pressUpright(label, box, i);
		}
	}
	// Running combinations' box, its top at the pinned nav's foot and 3, 6, 9 and 12 px under it,
	// at its scroll's start, each numeric heading whole in view there pressed.
	await combinations.evaluate((el) => el.scrollIntoView({ block: 'center' }));
	const under: Record<number, number> = {};
	for (const gap of [0, 3, 6, 9, 12]) {
		under[gap] = 0;
		const nav = await page.evaluate(readNav);
		expect(nav.pinned, 'the section nav pinned').toBe(true);
		await combinations.evaluate((el, top) => {
			let pane: HTMLElement | null = el.parentElement;
			while (pane && !/(auto|scroll)/.test(getComputedStyle(pane).overflowY)) {
				pane = pane.parentElement;
			}
			pane!.scrollTop += el.getBoundingClientRect().top - top;
			(el as HTMLElement).scrollLeft = 0;
		}, nav.navBottom + gap);
		await frames(page);
		const n = await combinations.locator('thead button[data-sort-key]').count();
		for (let i = 1; i < n; i++) {
			const whole = await combinations.evaluate((el, k) => {
				const box = el as HTMLElement;
				const r = box.querySelectorAll('thead button[data-sort-key]')[k]!.getBoundingClientRect();
				const fixed = box.querySelector('thead th')!.getBoundingClientRect().right;
				const right = box.getBoundingClientRect().left + box.clientLeft + box.clientWidth;
				return box.scrollLeft === 0 && r.left >= fixed + 24 && r.right <= right - 8;
			}, i);
			if (!whole) continue;
			under[gap] += await pressUpright(
				`Running combinations ${gap} px under the nav`,
				combinations,
				i
			);
		}
	}
	expect.soft(moved, 'what a press moved up or down').toEqual([]);
	for (const [label, n] of Object.entries(pressed)) {
		expect.soft(n, `${label}: numeric headings pressed`).toBeGreaterThanOrEqual(2);
	}
	for (const [gap, n] of Object.entries(under)) {
		expect
			.soft(n, `Running combinations ${gap} px under the nav: headings pressed`)
			.toBeGreaterThan(0);
	}
});

test.describe('a touch screen from 640 px', () => {
	test.use({ hasTouch: true });

	test('S6, the second check: a tap on a heading with 6 px of it showing, beside the sticky column or at the box’s right edge, sorts by it and moves nothing under the finger (Links; S6-FIX-2)', async ({
		page
	}, info) => {
		test.skip(
			info.project.name === 'mobile',
			'the headings show from 640 px; a phone sorts by Sort by'
		);
		test.setTimeout(240_000);
		await open(page, exampleProject('gravity-branch')!);
		await solveConverged(page);
		await showPane(page, 'Results');
		const links = await resultsView(page, 'Links');
		const box = links
			.getByRole('table', { name: 'Results per pipe connection' })
			.locator('xpath=..');
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		const n = await box.locator('thead button[data-sort-key]').count();
		const lost: string[] = [];
		let tapped = 0;
		for (let i = 1; i < n; i++) {
			for (const edge of ['left', 'right'] as const) {
				await clearSort(box);
				await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
				// 6 px of the button in view, right of the sticky column or left of the box's edge.
				const p = await box.evaluate(
					(el, [i, edge]) => {
						const b = el as HTMLElement;
						const button = b.querySelectorAll<HTMLElement>('thead button[data-sort-key]')[
							i as number
						]!;
						b.scrollLeft = 0;
						const fixed = b.querySelector('thead th')!.getBoundingClientRect().right;
						const right = b.getBoundingClientRect().left + b.clientLeft + b.clientWidth;
						const r0 = button.getBoundingClientRect();
						const want = edge === 'left' ? r0.right - fixed - 6 : r0.left + 6 - right;
						if (want < 0 || want > b.scrollWidth - b.clientWidth) return null;
						b.scrollLeft = want;
						const r = button.getBoundingClientRect();
						const [lo, hi] = [Math.max(fixed, r.left), Math.min(right, r.right)];
						return {
							name: (button.textContent ?? '').replace(/\s+/g, ' ').trim(),
							shown: hi - lo,
							x: (lo + hi) / 2,
							y: r.top + r.height / 2
						};
					},
					[i, edge] as const
				);
				if (!p) continue;
				await frames(page);
				const before = await box.evaluate(readPress, i);
				tapped++;
				await page.touchscreen.tap(p.x, p.y);
				await frames(page);
				await frames(page);
				const after = await box.evaluate(readPress, i);
				const what = `"${p.name}", ${p.shown.toFixed(1)} px of it showing at the ${edge}`;
				if (after.sort !== 'ascending') lost.push(`${what}: aria-sort ${after.sort}`);
				const words = after.words - before.words;
				if (Math.abs(words) > 0.5) lost.push(`${what}: its words moved ${words.toFixed(1)} px`);
			}
		}
		await clearSort(box);
		expect.soft(lost, 'a tap on a heading partly in view').toEqual([]);
		// Each side tapped: Links' six headings after the name give both at 1280×800.
		expect(tapped).toBeGreaterThanOrEqual(6);
	});
});

// ---- S5 review: a measure no case gives, the trace's focus, a stale group on a phone ----------

/**
 * The lineups project with Pump P3 on a copy of its curve without efficiencies and Pump P4 on a
 * copy without NPSHr (synthetic), so the extremes hold "no case gives one" for P3's shaft power and
 * P4's NPSH margin ratio (§5.3: a pump with no NPSH data, a measure no case gives).
 */
function lineupsWithoutData(): Project {
	const project = projectOf('lineups');
	const library = project.pumpLibrary!;
	const curve = library.find((c) => c.id === 'PC-A')!;
	library.push(
		{
			...structuredClone(curve),
			id: 'PC-A-NOEFF',
			name: 'Curve PC-A, no efficiencies',
			efficiencyCurve: null
		},
		{ ...structuredClone(curve), id: 'PC-A-NONPSH', name: 'Curve PC-A, no NPSHr', npshrCurve: null }
	);
	for (const [id, curveId] of [
		['P3', 'PC-A-NOEFF'],
		['P4', 'PC-A-NONPSH']
	] as const) {
		const pump = project.components.find((c) => c.id === id)!;
		if (pump.type === 'pump') pump.curveId = curveId;
	}
	return project;
}

/**
 * Open a pump's trace from `opener` by the keyboard, close it by Escape (or its Close button) and
 * expect the focus back on the opener (WCAG 2.4.3; S5 review A11Y-S5-1): on a phone the trace is a
 * dialog, which gives it back; at 1280×800 a panel over the results, inert under it until it goes.
 */
async function traceGivesFocusBack(
	page: Page,
	opener: Locator,
	name: string,
	how: 'Escape' | 'Close',
	where: string
) {
	await opener.scrollIntoViewIfNeeded();
	await opener.focus();
	await page.keyboard.press('Enter');
	const trace = traceOf(page, name);
	await expect(trace, `the trace of ${name} open, ${where}`).toBeVisible();
	if (how === 'Escape') await page.keyboard.press('Escape');
	else await trace.getByRole('button', { name: 'Close', exact: true }).click();
	await expect(traceOf(page, name)).toBeHidden();
	await expect.soft(opener, `the focus back on its opener after ${how}, ${where}`).toBeFocused();
}

/**
 * A stale group in Running combinations as painted (§5.3 Invalid and stale: stale groups amber;
 * §5.5: below 640 px only the layout changes; S5 review LAYOUT-3): each of its cells' background,
 * its own or else the nearest painted one inside its group (its row's, its group's), against the
 * ambers the card paints (amber-50, and at 60 %); in the list one tone over the whole block.
 */
function readStaleGroup() {
	const box = document.querySelector('[data-pumps-together] [data-running-combinations]');
	const tbody = [...(box?.querySelectorAll('table > tbody') ?? [])].find((t) =>
		(t.querySelector('th[scope="rowgroup"]')?.textContent ?? '').includes('(out of date)')
	);
	if (!tbody) return null;
	const clear = (c: string) => c === 'rgba(0, 0, 0, 0)' || c === 'transparent' || /\/ 0\)$/.test(c);
	const painted = (el: Element) => {
		for (let e: Element | null = el; e && e !== tbody.parentElement; e = e.parentElement) {
			const bg = getComputedStyle(e).backgroundColor;
			if (!clear(bg)) return bg;
		}
		return 'none';
	};
	/** The ambers the card paints, as computed: amber-50 and amber-50 at 60 %. */
	const ambers = ['bg-amber-50', 'bg-amber-50/60'].map((name) => {
		const probe = document.createElement('div');
		probe.className = name;
		document.body.append(probe);
		const bg = getComputedStyle(probe).backgroundColor;
		probe.remove();
		return bg;
	});
	const cells = [...tbody.querySelectorAll(':scope > tr > th, :scope > tr > td')]
		.filter((cell) => {
			const r = cell.getBoundingClientRect();
			return cell.checkVisibility() && r.width > 1 && r.height > 1;
		})
		.map((cell) => ({
			what: (cell.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 30),
			bg: painted(cell)
		}));
	// Its heading's words beside its case's number, and the number in the box before them (owner,
	// 2026-11-12, nit 5; docs/proposals/pumps-nits.md item 5, slice 5b).
	const line = tbody.querySelector('th[scope="rowgroup"] > span');
	const words = line?.cloneNode(true) as Element | undefined;
	for (const tag of words?.querySelectorAll('[data-case-tag]') ?? []) tag.remove();
	const tag = line?.querySelector('[data-case-tag] > [aria-hidden="true"]');
	return {
		heading: (words?.textContent ?? '').replace(/\s+/g, ' ').trim(),
		tag: (tag?.textContent ?? '').trim(),
		ambers,
		cells: cells.map((c) => ({ ...c, amber: ambers.includes(c.bg) })),
		tones: [...new Set(cells.map((c) => c.bg))]
	};
}

test('S5 review: the extremes list’s names with a measure no case gives, each value on its line; the trace gives the focus back to its opener; the duties’ words apart from their column’s; a stale group amber whole on a phone (§5.3, §5.5, §7; A11Y-S5-1, EXT-1, EXT-2, LAYOUT-1, LAYOUT-3)', async ({
	page
}, info) => {
	test.setTimeout(420_000);
	const counter = solveCounter(page);
	await open(page, lineupsWithoutData());
	await solveAll(page, counter, 9);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const size = sizeOf(page);

	// The trace's openers: Running combinations' names (S5), the Station's group table's (S3) and
	// Results per pump's (the shared ResultsTable), each closed by Escape, one by Close too.
	// The tables' boxes (regions only while they overflow since S7, §9 S7).
	const combos = card.getByRole('table', { name: 'Running combinations' }).locator('..');
	const station = card.getByRole('table', { name: /^The pumps in the group/ }).locator('..');
	const perPump = tab.getByRole('table', { name: 'Results per pump' });
	await expect(combos.getByRole('button', { name: 'Pump P2', exact: true })).toHaveCount(1);
	await traceGivesFocusBack(
		page,
		combos.getByRole('button', { name: 'Pump P2', exact: true }),
		'Pump P2',
		'Escape',
		`Running combinations at ${size}`
	);
	await traceGivesFocusBack(
		page,
		combos.getByRole('button', { name: 'Pump P3', exact: true }),
		'Pump P3',
		'Close',
		`Running combinations at ${size}`
	);
	await traceGivesFocusBack(
		page,
		station.getByRole('button', { name: 'Pump P2', exact: true }),
		'Pump P2',
		'Escape',
		`the group table at ${size}`
	);
	await traceGivesFocusBack(
		page,
		perPump.getByRole('button', { name: /^Pump P2\b/ }),
		'Pump P2',
		'Escape',
		`Results per pump at ${size}`
	);

	// "Other cases' station duties" drawn and the group chart's data table shown, so their list is
	// read below 640 px (combinationsPart: a cell of words in a number's style; LAYOUT-1).
	await card.getByRole('checkbox', { name: "Also show the other cases' station duties" }).check();
	await card.getByRole('button', { name: 'Show data table of the group chart' }).click();
	await expect(card.getByRole('table', { name: "Other cases' station duties" })).toBeVisible({
		timeout: 240_000
	});
	await settle(page, 2500);

	// "no case gives one" in P3's shaft power and P4's NPSH margin ratio; the extremes' names and lines
	// at each size (extremesPart: in the list, each cell's name its header, a space, its words).
	const sizes =
		info.project.name === 'mobile'
			? [page.viewportSize()!, { width: 320, height: 640 }]
			: [page.viewportSize()!];
	const viewport = page.viewportSize()!;
	for (const s of sizes) {
		await page.setViewportSize(s);
		await settle(page, 1000);
		const where = `no data at ${sizeOf(page)}`;
		const m = await page.evaluate(readExtremes);
		const none = m?.rows.flatMap((r) =>
			r.cells.filter((c) => c.text === 'no case gives one').map((c) => `${r.name}, ${c.label}`)
		);
		expect
			.soft(none, `the measures no case gives, ${where}`)
			.toEqual(['Pump P3, Largest shaft power', 'Pump P4, Smallest NPSH margin ratio']);
		await extremesPart(page, '', where);
		await combinationsPart(page, '', where, null);
	}
	await page.setViewportSize(viewport);
	await settle(page, 1000);

	// A stale case: "Delivery tank 5 m higher" shown and its tank's level edited, then the base
	// case shown again (only that case's results go out of date).
	await chooseCase(page, 'Delivery tank 5 m higher (1 change)');
	await showPane(page, 'Build');
	await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
	const jump = page.getByRole('dialog', { name: 'Jump to a component' });
	const filter = jump.getByRole('searchbox', { name: 'Filter' });
	if (await filter.count()) await filter.fill('Reservoir R2');
	await jump.getByRole('button', { name: /^Reservoir R2/ }).click();
	await expect(jump).toBeHidden();
	await setNumber(buildPane(page), /^Liquid level/, '8');
	await chooseCase(page, 'Base case');
	await showPane(page, 'Results');
	await settle(page, 2000);
	for (const s of sizes) {
		await page.setViewportSize(s);
		await settle(page, 1000);
		const where = `a stale case at ${sizeOf(page)}`;
		const g = await page.evaluate(readStaleGroup);
		expect(g, `a group out of date, ${where}`).not.toBeNull();
		console.log(`${where}: "${g!.heading}", tones ${JSON.stringify(g!.tones)}`);
		expect.soft(g!.heading).toBe('Delivery tank 5 m higher (out of date)');
		// Its case's number before it, the scenario's place in the list (nit 5, slice 5b).
		expect.soft(g!.tag, `the stale case's number, ${where}`).toBe('8');
		for (const cell of g!.cells) {
			expect.soft(cell.amber, `"${cell.what}" amber (${cell.bg}), ${where}`).toBe(true);
		}
		// On a phone one tone over the whole block, as one group (no stripes).
		if (s.width < 640) {
			expect.soft(g!.tones, `the stale block's tones, ${where}`).toHaveLength(1);
		}
		await combinationsPart(page, '', where, null);
	}
	await page.setViewportSize(viewport);
});

// ---- S4: Add cases in one structure (§5.3, §9 S4, §10 S4) --------------------------------------

/** A second 40-character unbroken pump name: with two, the lineups' names write ids (§6.2). */
const LONG_PUMP_2 = 'CondenserWaterPrimaryLoopPumpNorthSide02';
const NOW_TICKED = "Now ticked: “Also show the other cases' station duties” (Group chart).";

test('Add cases in one structure: the plan, its fold and its new lines, no Solve all and the focus kept on Add after Add and through a run started with Ctrl+Shift+Enter from Add, long names inside the frame at each size; axe clean with the plan and the stop order open (§5.3, §9 S4, §10 S4; build-density.md §19)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(420_000);
	// The lineups without their scenarios, two pumps renamed past the names' budget.
	const project = projectOf('lineups');
	delete project.scenarios;
	project.components.find((c) => c.id === 'P1')!.name = LONG_PUMP;
	project.components.find((c) => c.id === 'P2')!.name = LONG_PUMP_2;
	const counter = solveCounter(page);
	await open(page, project);
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	const block = card.getByRole('region', { name: 'Add cases' });
	const plan = block.locator('[data-lineup-plan]');
	const summary = plan.locator(':scope > summary');
	const ids = block.locator('[data-lineup-ids]');
	// None in the block since build-density.md §19: the Scenarios menu's is the page's one.
	const solveAlls = block.getByRole('button', { name: /^Solve all/ });

	// 1. Cases to add: the plan drawn open, its summary saying what it holds; the names write ids,
	// so it says which pump each id is, in the stop order.
	await expect(plan).toHaveAttribute('open', '');
	await expect(summary).toHaveText('The plan: 3 cases by number running: 3 to add');
	await expect(block.getByRole('list', { name: 'Cases:' }).getByRole('listitem')).toHaveText([
		'3 of 4 running (P4 off)',
		'2 of 4 running (P3, P4 off)',
		'1 of 4 running (P2, P3, P4 off)'
	]);
	await expect(ids).toHaveText(
		`In the names, P4 is Pump P4, P3 is Pump P3, P2 is ${LONG_PUMP_2} and P1 is ${LONG_PUMP}.`
	);
	await expect(ids).toBeVisible();
	// On screen as text, not sr-only's 1 px box, which toBeVisible accepts (S4 review MUT-02): the
	// id line, the tag and the summary's clause.
	expect.soft(await seenLine(ids), 'the id line on screen').toBe(true);
	expect
		.soft(await seenLine(block.locator('[data-add-cases-tag]')), 'the tag on screen')
		.toBe(true);
	expect
		.soft(await seenLine(summary.locator(':scope > span > span')), "the summary's clause on screen")
		.toBe(true);
	await expect(solveAlls).toHaveCount(0);
	// The stop order opened too: every line the block draws ends inside its frame, the long names
	// in the sentence, the stop order and the id line among them.
	await block.locator('[data-stop-order] > summary').click();
	await expect(block.getByRole('list', { name: 'Stop order' })).toBeVisible();
	await expect(block.getByRole('list', { name: 'Stop order' })).toContainText(LONG_PUMP);
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `Add cases with long names at ${sizeOf(page)}`;
		const m = await block.evaluate(readAddCases);
		console.log(
			`${where}: ${m.height} px, folded ${m.folded?.height} px; past ${JSON.stringify(m.past)}`
		);
		expect.soft(m.past, `lines past Add cases' frame, ${where}`).toEqual([]);
		expect.soft(await cutInCard(page), `names cut short in the card, ${where}`).toEqual([]);
		expect.soft(m.solveAll, `Solve all in the block, ${where}`).toBe(0);
		expect.soft(m.tagBesideH4, `the tag beside the h4, ${where}`).toBe(true);
		expect.soft(m.segmentsOneRow, `the segments one row, ${where}`).toBe(true);
		expect.soft(m.pad.foot, `the frame's padding at its foot, ${where}`).toBe(m.pad.head);
	}
	await page.setViewportSize(viewport);
	await settle(page, 1000);
	// axe over the whole tab with the plan and the stop order open (every disclosure is).
	await axeClean(page, `Add cases, the plan and the stop order open, at ${sizeOf(page)}`);

	// 2. Add, by the keyboard on desktop and a tap on a phone: the focus stays on Add, the same
	// button, which then reads "Add cases", unavailable and described by its refusal (D24 §7.8's
	// handoff to the block's Solve all superseded by build-density.md §19); "Now ticked" on screen
	// and in the block's polite line, since it is drawn after the control that holds the focus;
	// the plan as the user left it, open; the refusal naming the cases made.
	const add = block.getByRole('button', { name: 'Add 3 cases' });
	if (isMobile) {
		await add.tap();
	} else {
		await add.focus();
		await page.keyboard.press('Enter');
	}
	const added = block.getByRole('button', { name: 'Add cases', exact: true });
	await expect(added).toBeFocused();
	await expect(block.locator('[data-now-ticked]')).toHaveText(NOW_TICKED);
	await expect(block.locator('[data-now-ticked]')).toBeVisible();
	expect
		.soft(await seenLine(block.locator('[data-now-ticked]')), '"Now ticked" on screen')
		.toBe(true);
	await expect(block.locator('[data-stop-status]')).toHaveText(NOW_TICKED);
	await expect(block.locator('[data-stop-status]')).toHaveAttribute('aria-live', 'polite');
	await expect(
		card.getByRole('checkbox', { name: "Also show the other cases' station duties" })
	).toBeChecked();
	await expect(plan).toHaveAttribute('open', '');
	await expect(summary).toHaveText('The plan: 3 cases by number running: all 3 made');
	const refusal = block.getByText(
		'Every case by number running already exists: case 1 «3 of 4 running (P4 off)», case 2 «2 of 4 running (P3, P4 off)» and case 3 «1 of 4 running (P2, P3, P4 off)».',
		{ exact: true }
	);
	await expect(refusal).toBeVisible();
	expect.soft(await seenLine(refusal), 'the refusal on screen').toBe(true);
	await expect(added).toHaveAttribute('aria-disabled', 'true');
	await expect(added).toHaveAccessibleDescription(
		'Every case by number running already exists: case 1 «3 of 4 running (P4 off)», case 2 «2 of 4 running (P3, P4 off)» and case 3 «1 of 4 running (P2, P3, P4 off)».'
	);
	await expect(solveAlls).toHaveCount(0);
	// The Scenarios menu's Solve all counts the three (build-density.md §19).
	await expect(solveAllButton(page)).toHaveText('Solve all (3)');

	// 3. Solve all, by its shortcut from Add (Ctrl+Shift+Enter, build-density.md §19): the three
	// cases solved; the focus stays on Add, in place, through the run and after it; the menu's
	// Solve all then unavailable, its reason, which lasts, its description and on screen in the
	// menu (§5.3 item 5).
	const start = counter.n;
	await page.keyboard.press('Control+Shift+Enter');
	await expect.poll(() => counter.n - start, { timeout: 180_000 }).toBeGreaterThan(0);
	await expect(added).toBeFocused();
	await expect.poll(() => counter.n - start, { timeout: 180_000 }).toBe(3);
	const after = solveAllButton(page);
	await expect(after).toHaveAttribute('aria-disabled', 'true', { timeout: 120_000 });
	await expect(after).toHaveText('Solve all');
	await expect(added).toBeFocused();
	await expect(after).toHaveAccessibleDescription("Every case's results are current.");
	await expect(solveAlls).toHaveCount(0);
	await settle(page);
	await expect(added).toBeFocused();
	const menu = await openCases(page);
	const reason = menu.getByText("Every case's results are current.", { exact: true });
	await expect(reason).toBeVisible();
	expect.soft(await seenLine(reason), "Solve all's lasting reason on screen").toBe(true);
	await page.keyboard.press('Escape');
	await expect(caseGroup(page)).toBeHidden();

	// 4. The card closed and opened: the block is drawn again with every case made, so the plan is
	// folded (§5.3 The fold): the segments, its summary, the row, the refusal and the table button;
	// Solve all's reason is the Scenarios menu's (build-density.md §19), not the block's.
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'false');
	await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	await settle(page);
	await expect(plan).not.toHaveAttribute('open');
	await expect(summary).toHaveText('The plan: 3 cases by number running: all 3 made');
	await expect(ids).toBeHidden();
	await expect(refusal).toBeVisible();
	await expect(block.getByText("Every case's results are current.")).toHaveCount(0);
	expect.soft(await seenLine(refusal), 'the refusal on screen, folded').toBe(true);
	expect
		.soft(
			await seenLine(summary.locator(':scope > span > span')),
			"the summary's clause on screen, folded"
		)
		.toBe(true);
	await expect(block.getByRole('radiogroup', { name: 'Cases to add' })).toBeVisible();
	await expect(block.getByRole('button', { name: 'Pump lineups table…' })).toBeVisible();
	const folded = await block.evaluate(readAddCases);
	console.log(`Add cases folded at ${sizeOf(page)}: ${folded.height} px`);
	expect.soft(folded.planOpen, 'the plan drawn folded').toBe(false);
	expect.soft(folded.past, `lines past Add cases' frame, folded`).toEqual([]);

	// 5. Another preset: cases remain, so the plan opens itself; the focus stays on the segment
	// chosen (one structure: no control is drawn again elsewhere).
	const each = block.getByRole('radio', { name: 'Each pump off' });
	if (isMobile) {
		await each.tap();
	} else {
		await block.getByRole('radio', { name: 'By number running' }).focus();
		await page.keyboard.press('ArrowRight');
	}
	await expect(each).toBeChecked();
	await expect(each).toBeFocused();
	await expect(plan).toHaveAttribute('open', '');
	// S1, "3 of 4 running (P4 off)", is the same case as Each pump off's P4 off (D24 §7.4).
	await expect(summary).toHaveText('The plan: 4 cases with each pump off: 3 to add');
	await expect(ids).toHaveCount(0);
	await expect(solveAlls).toHaveCount(0);
	await noSidewaysScroll(page, `Add cases, Each pump off, at ${sizeOf(page)}`);

	// 6. "Also show …" unticked, then an Add that ticks it again: the polite line is empty at the
	// press and its words come two frames later, so it is drawn empty before it speaks and the
	// words are said though the focus stays on Add, before the line (§5.3, §7 Live regions; S1's
	// rule; S4 review AT-1, ADD-1; build-density.md §19). A frame counter and the line's changes,
	// from here on.
	const box = card.getByRole('checkbox', { name: "Also show the other cases' station duties" });
	const status = block.locator('[data-stop-status]');
	await box.uncheck();
	await expect(box).not.toBeChecked();
	await expect(status).toHaveText('');
	await status.evaluate((line) => {
		const w = window as unknown as {
			__frame: number;
			__press: { frame: number; text: string } | null;
			__changes: { frame: number; text: string }[];
		};
		w.__frame = 0;
		w.__press = null;
		w.__changes = [];
		const step = () => {
			w.__frame++;
			requestAnimationFrame(step);
		};
		requestAnimationFrame(step);
		const text = () => (line.textContent ?? '').trim();
		document.addEventListener('click', () => (w.__press ??= { frame: w.__frame, text: text() }), {
			capture: true
		});
		new MutationObserver(() => w.__changes.push({ frame: w.__frame, text: text() })).observe(line, {
			subtree: true,
			childList: true,
			characterData: true
		});
	});
	const again = block.getByRole('button', { name: 'Add 3 cases' });
	if (isMobile) {
		await again.tap();
	} else {
		await again.focus();
		await page.keyboard.press('Enter');
	}
	await expect(block.getByRole('button', { name: /^Add( \d+)? cases?$/ })).toBeFocused();
	await expect(solveAlls).toHaveCount(0);
	await expect(box).toBeChecked();
	await expect(block.locator('[data-now-ticked]')).toHaveText(NOW_TICKED);
	await expect(status).toHaveText(NOW_TICKED);
	const seen = await page.evaluate(() => {
		const w = window as unknown as {
			__press: { frame: number; text: string } | null;
			__changes: { frame: number; text: string }[];
		};
		return { press: w.__press, changes: w.__changes };
	});
	console.log(`Add cases' polite line after the second ticking Add: ${JSON.stringify(seen)}`);
	expect(seen.press, 'the press seen').not.toBeNull();
	expect.soft(seen.press!.text, 'the line empty at the press').toBe('');
	const spoke = seen.changes.find((c) => c.text === NOW_TICKED);
	expect(spoke, `the line said "${NOW_TICKED}"`).toBeDefined();
	expect
		.soft(spoke!.frame - seen.press!.frame, 'frames from the press to the words')
		.toBeGreaterThan(1);

	// 7. Unticked again: "Now ticked" goes from the screen and from the polite line, which no
	// longer says it (§5.3: the same sentence; S4 review W1, ADD-2).
	await box.uncheck();
	await expect(box).not.toBeChecked();
	await expect(block.locator('[data-now-ticked]')).toHaveCount(0);
	await expect(status).toHaveText('');
});

// ---- Open defects round two, F3: a base solve withdraws the card's sections and gives them back --

/** The control "Stop Pump P4 later" in the stop order (STOP_ORDER_WORDS.later). */
const STOP_P4_LATER = '[data-stop-id="P4"][data-dir="down"]';

/** "Pump lineups table…", at Add cases' foot in every state, gates included (D24 slice L2). */
const LINEUPS_TABLE = '[data-add-cases] [data-focus-key="table"]';

/**
 * The lineups without their scenarios, solved, the Pumps together card open, as the designers'
 * probes set it (proposals/open-defects-2.md §2 F3): the plan open as drawn, the stop order and
 * both "How … is computed" disclosures opened by their summaries, and the focus on "Stop Pump P4
 * later". Since Solve and Ctrl+Enter wait while the results shown are current (the owner,
 * 2026-11-27), the keys there say so and withdraw nothing; then a change that alters no value
 * puts the base's results out of date (the NPSH margin check switched on in Settings: a check
 * never changes a result, D19), so Add cases shows its gate, and the focus goes to "Pump lineups
 * table…", which the gate keeps: the button a base solve's withdrawal now starts from.
 */
async function f3Card(page: Page) {
	const project = projectOf('lineups');
	delete project.scenarios;
	await open(page, project);
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const block = card.getByRole('region', { name: 'Add cases' });
	const figure = card.locator('[data-group-chart] figure');
	const disclosures = {
		plan: block.locator('[data-lineup-plan]'),
		'stop order': block.locator('[data-stop-order]'),
		'How the group curve is computed': card.locator(
			'xpath=.//details[summary[normalize-space()="How the group curve is computed"]]'
		),
		'How the group system curve is computed': card.locator(
			'xpath=.//details[summary[normalize-space()="How the group system curve is computed"]]'
		)
	};
	await expect(disclosures.plan).toHaveAttribute('open', '');
	for (const [name, details] of Object.entries(disclosures)) {
		await expect(details, name).toHaveCount(1);
		if (name !== 'plan') await details.locator(':scope > summary').click();
		await expect(details, `${name} open`).toHaveAttribute('open', '');
	}
	const later = block.locator(STOP_P4_LATER);
	await expect(later).toHaveAccessibleName('Stop Pump P4 later');
	await later.focus();
	await expect(later).toBeFocused();
	await settle(page, 500);
	// The results current: Ctrl+Enter says why (an info notice, pressed away while it is new) and
	// sends nothing; nothing is withdrawn and the focus stays.
	const solves = solveCounter(page);
	await page.keyboard.press('Control+Enter');
	const dismiss = page.getByRole('button', { name: 'Dismiss' });
	const notice = page.getByRole('status').filter({ has: dismiss });
	await expect(notice).toHaveText(
		/^\s*The results are current; solve again after an edit that can change them\.\s*$/
	);
	await expect(later).toBeFocused();
	await expect(card.locator('[data-add-cases]')).toHaveCount(1);
	await notice.getByRole('button', { name: 'Dismiss' }).click({ timeout: 4_000 });
	await expect(dismiss).toHaveCount(0);
	expect(solves.n, 'solves sent while the results are current').toBe(0);
	// Out of date: the gate, under which "Pump lineups table…" takes the focus.
	await page.getByRole('button', { name: 'Settings', exact: true }).click();
	const settings = page.getByRole('dialog', { name: 'Project settings' });
	await settings.getByText('Design checks', { exact: true }).click();
	await settings.getByRole('checkbox', { name: 'NPSH margin' }).check();
	await settings.getByRole('button', { name: 'Done' }).click();
	await expect(settings).toBeHidden();
	await expect(block).toContainText("The base case's results are out of date");
	await expect(block.locator('[data-stop-order]')).toHaveCount(0);
	const button = page.locator(LINEUPS_TABLE);
	await expect(button).toHaveAccessibleName('Pump lineups table…');
	await button.focus();
	await expect(button).toBeFocused();
	await settle(page, 500);
	return { card, block, figure, button, disclosures };
}

/**
 * The Results pane's scroller as an expression for the page: ResultsPanel's `overflow-y-auto`, the
 * first ancestor of the "Results view" row that scrolls, as resultsScroller finds it.
 */
const PANE = `(() => {
	const pane = document.querySelector('section[aria-label="Results"]');
	const row = pane?.querySelector('[role="tablist"][aria-label="Results view"]');
	for (let e = row?.parentElement; e && e !== pane; e = e.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) return e;
	}
	throw new Error("no Results pane's scroller");
})()`;

/** How far the control in `selector` lies below the top of the Results pane's box, px. */
const offsetInPane = (page: Page, selector: string) =>
	page.evaluate(`(() => {
		const el = document.querySelector('[data-pumps-together] ${selector}');
		return el.getBoundingClientRect().top - ${PANE}.getBoundingClientRect().top;
	})()`) as Promise<number>;

/** Where the focus is: the group figure, the body, "Stop Pump P4 later", or another element. */
function focusName(): string {
	const a = document.activeElement;
	const card = document.querySelector('[data-pumps-together]');
	if (!a || a === document.body) return 'BODY';
	if (a === card?.querySelector('[data-group-chart] figure')) return 'figure';
	if (a.matches('[data-stop-id="P4"][data-dir="down"]')) return 'Stop Pump P4 later';
	return `${a.tagName} ${(a.textContent ?? '').trim().slice(0, 40)}`;
}

/**
 * From now on, at every frame: whether Add cases is drawn (`[data-add-cases]`, the block on any
 * build) and where the focus is, each change kept with its time; and at the user's next press or
 * wheel, whether Add cases was drawn then.
 */
async function recordWithdrawal(page: Page) {
	await page.evaluate(`(() => {
		const focusName = ${focusName.toString()};
		const w = window;
		w.__f3 = { frames: [], step: null, stop: false };
		const t0 = performance.now();
		const drawn = () => !!document.querySelector('[data-pumps-together] [data-add-cases]');
		let last = '';
		const frame = () => {
			const now = { block: drawn(), focus: focusName() };
			const key = JSON.stringify(now);
			if (key !== last) w.__f3.frames.push({ ...now, ms: Math.round(performance.now() - t0) });
			last = key;
			if (!w.__f3.stop) requestAnimationFrame(frame);
		};
		requestAnimationFrame(frame);
		for (const type of ['pointerdown', 'wheel']) {
			window.addEventListener(type, () => (w.__f3.step ??= { type, block: drawn() }), {
				capture: true,
				passive: true
			});
		}
	})()`);
}

async function withdrawalRecord(page: Page) {
	return (await page.evaluate(`(() => {
		window.__f3.stop = true;
		return { frames: window.__f3.frames, step: window.__f3.step };
	})()`)) as {
		frames: { block: boolean; focus: string; ms: number }[];
		step: { type: string; block: boolean } | null;
	};
}

/** Press Ctrl+Enter (the solve's shortcut) and wait for the base solve's answer. */
async function ctrlEnterSolve(page: Page) {
	const solved = page.waitForResponse(
		(r) => r.url().endsWith('/api/v1/solve') && r.request().method() === 'POST'
	);
	await page.keyboard.press('Control+Enter');
	expect((await solved).status()).toBe(200);
}

/**
 * The group system curve answered `ms` later than the API answers it, from now on: the card's
 * wait for the case shown's curves (F3) lasts long enough for a press or a wheel to land in it.
 */
async function slowGroupSystemCurve(page: Page, ms: number) {
	await page.route('**/api/v1/pump-group-curve', async (route) => {
		const request = route.request().postDataJSON() as { curve?: string };
		if (request.curve === 'system') await new Promise((done) => setTimeout(done, ms));
		await route.continue();
	});
}

test('open defects F3: Ctrl+Enter with the focus on “Pump lineups table…”, the base out of date: while the card’s sections are withdrawn the focus is on the group figure, then back on the same button at the same offset in the pane, the plan, the stop order and both methods open as left (proposals/open-defects-2.md §2 F3)', async ({
	page
}) => {
	test.setTimeout(240_000);
	const { block, button, disclosures } = await f3Card(page);
	const before = await offsetInPane(page, '[data-focus-key="table"]');
	await recordWithdrawal(page);
	await ctrlEnterSolve(page);
	await expect(block).toBeVisible({ timeout: 120_000 });
	await settle(page);
	const { frames } = await withdrawalRecord(page);
	console.log(`F3 at ${sizeOf(page)}: ${JSON.stringify(frames)}`);
	const withdrawn = frames.filter((f) => !f.block);
	expect(withdrawn.length, 'frames with Add cases withdrawn').toBeGreaterThan(0);
	// Soft from here, so a run reports each of them.
	expect
		.soft(
			withdrawn.filter((f) => f.focus !== 'figure').map((f) => `${f.ms} ms: ${f.focus}`),
			'the focus while Add cases is withdrawn, where it is not the group figure'
		)
		.toEqual([]);
	await expect.soft(button, 'the focus back on "Pump lineups table…"').toBeFocused();
	const after = await offsetInPane(page, '[data-focus-key="table"]');
	console.log(`F3 at ${sizeOf(page)}: "Pump lineups table…" ${before} px, then ${after} px`);
	expect
		.soft(Math.abs(after - before), 'the button at the same offset in the pane, px')
		.toBeLessThanOrEqual(2);
	for (const [name, details] of Object.entries(disclosures)) {
		await expect.soft(details, `${name} open, as left`).toHaveAttribute('open', '');
	}
});

test('open defects F3: a press on the group canvas while the card waits leaves the focus where the press put it, and no later jump scrolls the pane (proposals/open-defects-2.md §2 F3; ui-guide, item 222)', async ({
	page
}) => {
	test.setTimeout(240_000);
	const { card, block, figure, button } = await f3Card(page);
	await slowGroupSystemCurve(page, 4000);
	await recordWithdrawal(page);
	await ctrlEnterSolve(page);
	await expect(card.locator('[data-add-cases]')).toHaveCount(0);
	await expect(
		figure,
		'the group figure holds the focus while Add cases is withdrawn'
	).toBeFocused();
	await card.locator('[data-group-chart] canvas').click();
	const put = await page.evaluate(focusName);
	const scrolled = (await paneScrollTop(page))!;
	await expect(block).toBeVisible({ timeout: 120_000 });
	await settle(page);
	const { frames, step } = await withdrawalRecord(page);
	console.log(
		`F3, a press on the canvas, at ${sizeOf(page)}: ${JSON.stringify(step)}; focus "${put}", pane ${scrolled} px; ${JSON.stringify(frames)}`
	);
	expect(step, 'the press landed while Add cases was withdrawn').toEqual({
		type: 'pointerdown',
		block: false
	});
	expect(await page.evaluate(focusName), 'the focus where the press put it').toBe(put);
	await expect(button).not.toBeFocused();
	expect(
		Math.abs((await paneScrollTop(page))! - scrolled),
		'the pane not scrolled after the press'
	).toBeLessThanOrEqual(1);
});

test('open defects F3: a wheel scroll while the card waits is not scrolled back when its sections return (proposals/open-defects-2.md §2 F3; ui-guide, item 222)', async ({
	page
}) => {
	test.setTimeout(240_000);
	const { card, block, figure, button } = await f3Card(page);
	await slowGroupSystemCurve(page, 4000);
	await recordWithdrawal(page);
	await ctrlEnterSolve(page);
	await expect(card.locator('[data-add-cases]')).toHaveCount(0);
	await expect(
		figure,
		'the group figure holds the focus while Add cases is withdrawn'
	).toBeFocused();
	const start = (await paneScrollTop(page))!;
	// The pointer over the pane's middle, then a wheel up by 400 px.
	const pane = (await page.evaluate(`(() => {
		const r = ${PANE}.getBoundingClientRect();
		return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
	})()`)) as { x: number; y: number };
	await page.mouse.move(pane.x, pane.y);
	await page.mouse.wheel(0, -400);
	await expect.poll(async () => (await paneScrollTop(page))!).toBeLessThan(start);
	// Until the wheel's scroll has ended: the same scrollTop over 300 ms.
	let scrolled = (await paneScrollTop(page))!;
	for (let i = 0; i < 20; i++) {
		await page.waitForTimeout(300);
		const now = (await paneScrollTop(page))!;
		if (now === scrolled) break;
		scrolled = now;
	}
	await expect(block).toBeVisible({ timeout: 120_000 });
	await settle(page);
	const { frames, step } = await withdrawalRecord(page);
	console.log(
		`F3, a wheel, at ${sizeOf(page)}: ${JSON.stringify(step)}; pane ${start} → ${scrolled} px, then ${await paneScrollTop(page)} px; ${JSON.stringify(frames)}`
	);
	expect(step, 'the wheel turned while Add cases was withdrawn').toEqual({
		type: 'wheel',
		block: false
	});
	await expect(figure, 'the focus stays on the figure').toBeFocused();
	await expect(button).not.toBeFocused();
	expect(
		Math.abs((await paneScrollTop(page))! - scrolled),
		'the pane not scrolled back after the wheel'
	).toBeLessThanOrEqual(1);
});

// ---- Open defects round two, F3, the failed-solve path: "Show the earlier results" takes the focus

/** Where the focus is, as a name: the body, or a control's tag and its first words. */
function focusLabel(): string {
	const a = document.activeElement;
	if (!a || a === document.body) return 'BODY';
	return `${a.tagName} ${(a.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40)}`;
}

/** From now on, at every frame, where the focus is, each change kept with its time. */
async function recordFocus(page: Page) {
	await page.evaluate(`(() => {
		const focusLabel = ${focusLabel.toString()};
		const w = window;
		w.__focus = { frames: [], stop: false };
		const t0 = performance.now();
		let last = '';
		const frame = () => {
			const now = focusLabel();
			if (now !== last) w.__focus.frames.push({ focus: now, ms: Math.round(performance.now() - t0) });
			last = now;
			if (!w.__focus.stop) requestAnimationFrame(frame);
		};
		requestAnimationFrame(frame);
	})()`);
}

async function focusRecord(page: Page) {
	return (await page.evaluate(`(() => {
		window.__focus.stop = true;
		return window.__focus.frames;
	})()`)) as { focus: string; ms: number }[];
}

/**
 * Solved, then Reservoir R2's level set to `level` (m): the results shown are out of date. The
 * Pumps view shown, the Pumps together card open and at rest.
 */
async function staleCard(page: Page, level: string): Promise<Locator> {
	await solveConverged(page);
	await showPane(page, 'Build');
	await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
	const jump = page.getByRole('dialog', { name: 'Jump to a component' });
	const filter = jump.getByRole('searchbox', { name: 'Filter' });
	if (await filter.count()) await filter.fill('Reservoir R2');
	await jump.getByRole('button', { name: /^Reservoir R2/ }).click();
	await expect(jump).toBeHidden();
	await setNumber(buildPane(page), /^Liquid level/, level);
	const tab = await pumpsTab(page);
	await expect(
		resultsPane(page).getByText(/^Results are out of date: the project changed after this solve/)
	).toBeVisible();
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
	await expect(toggle).toHaveAttribute('aria-expanded', 'true');
	await settle(page);
	return card;
}

test('open defects F3, the failed-solve path: the results out of date and the focus on “Pump lineups table…”, a Ctrl+Enter whose solve fails (a 500, a network abort) gives the focus to “Show the earlier results”, never the page, and its press to the Pumps tab (proposals/open-defects-2.md §2 F3)', async ({
	page
}) => {
	test.setTimeout(240_000);
	const project = projectOf('lineups');
	delete project.scenarios;
	await open(page, project);
	const earlier = resultsPane(page).getByRole('button', { name: 'Show the earlier results' });
	const pumps = resultsPane(page)
		.getByRole('tablist', { name: 'Results view' })
		.getByRole('tab', { name: 'Pumps', exact: true });
	const failures = [
		[
			'a 500',
			'3',
			(route: Route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{}' })
		],
		['a network abort', '4', (route: Route) => route.abort('failed')]
	] as const;
	for (const [failure, level, answer] of failures) {
		const card = await staleCard(page, level);
		const where = `${failure}, at ${sizeOf(page)}`;
		const table = card
			.getByRole('region', { name: 'Add cases' })
			.getByRole('button', { name: 'Pump lineups table…' });
		await table.focus();
		await expect(table).toBeFocused();
		await page.route('**/api/v1/solve', answer);
		await recordFocus(page);
		await page.keyboard.press('Control+Enter');
		await expect(earlier, where).toBeVisible();
		await expect(card, `the card gone with the view, ${where}`).toHaveCount(0);
		await page.unroute('**/api/v1/solve');
		// Soft from here, so a run reports each of them.
		await expect.soft(earlier, `the focus on “Show the earlier results”, ${where}`).toBeFocused();
		// Its press with Enter, from the button (focused here where the app left the focus elsewhere).
		if (!(await earlier.evaluate((b) => b === document.activeElement))) await earlier.focus();
		const pressed = await page.evaluate(focusLabel);
		await page.keyboard.press('Enter');
		await expect(earlier, where).toHaveCount(0);
		await expect(pumps, where).toHaveAttribute('aria-selected', 'true');
		await expect.soft(pumps, `the focus on the Pumps tab after the press, ${where}`).toBeFocused();
		console.log(
			`F3, the failed-solve path, ${where}: Enter pressed on "${pressed}", the focus then on "${await page.evaluate(focusLabel)}"`
		);
		// The card back without Add cases: it shows nothing from an earlier version of the project
		// after a failed solve, so the control the user was in is not drawn again.
		await expect(card, where).toContainText(
			'The latest solve failed; the card shows nothing from an earlier version of the project.'
		);
		await expect(card.getByRole('region', { name: 'Add cases' }), where).toHaveCount(0);
		await settle(page, 500);
		const frames = await focusRecord(page);
		console.log(`F3, the failed-solve path, ${where}: ${JSON.stringify(frames)}`);
		expect
			.soft(
				frames.filter((f) => f.focus === 'BODY').map((f) => `${f.ms} ms`),
				`frames with the focus on the page, ${where}`
			)
			.toEqual([]);
	}
});

// ---- S7: the curve tables folded, the boxes measured, the choice remembered (§9 S7) -------------

/**
 * Each curve table's disclosure in `scope`: its caption, its summary, its rows, open or not, its
 * summary's words and count in sight, and on how many lines the count is drawn.
 */
function readFolds(scope: Element) {
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	// In sight as text: a box of its own, no sr-only at or above it, 12 px at least.
	const inSight = (el: Element) => {
		const r = el.getBoundingClientRect();
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			!el.closest('.sr-only') &&
			r.width > 1 &&
			r.height >= 12
		);
	};
	return [...scope.querySelectorAll<HTMLDetailsElement>('details[data-curve-table]')].map((d) => {
		const summary = d.querySelector(':scope > summary')!;
		const words = summary.querySelector(':scope > span')!;
		const count = words.querySelector(':scope > span')!;
		const table = d.querySelector('table')!;
		const caption = squash(table.querySelector('caption')?.textContent);
		// A column of a row, '—' where it has no value.
		const none = (column: number) =>
			[...table.querySelectorAll('tbody tr')].some(
				(tr) => squash(tr.querySelectorAll('td')[column]?.textContent) === '—'
			);
		return {
			caption,
			summary: squash(summary.textContent),
			// What its reason column holds (§9 S7): the pump chart's "Why no head", the group
			// system curve's rows without a rise, the group curve's points without a flow (S7
			// review STRUCT-2).
			reasons:
				[...table.querySelectorAll('thead th')].some(
					(th) => squash(th.textContent) === 'Why no head'
				) ||
				(caption.startsWith('Group system curve') && none(1)) ||
				(caption.startsWith('Group curve') && none(1)),
			rows: table.querySelectorAll('tbody tr').length,
			open: d.open,
			// The summary's words and its count in sight, each measured itself: the chevron keeps
			// the summary drawn without them (S7 review W2, MUT-SUMMARY-HIDDEN).
			seen: inSight(words) && inSight(count),
			// The count whole, "(42 points)" on one line (S7 review LAYOUT-4).
			countLines: count.getClientRects().length
		};
	});
}

test('S7: each curve table a disclosure “{caption} ({n} points)” in sight, open where its reasons have entries; a box a Tab stop only while it overflows, resized in the browser; each chart’s data table remembered after a reload (§9 S7, §5.7)', async ({
	page
}) => {
	test.setTimeout(300_000);
	await open(page, projectOf('fcv-outside'));
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await expect(figure.locator('[data-pump-method]')).toBeVisible({ timeout: 60_000 });
	await figure.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	const pumpFolds = await figure.evaluate(readFolds);
	console.log(`the pump chart's curve tables: ${JSON.stringify(pumpFolds)}`);
	expect(pumpFolds.map((f) => f.caption).slice(0, 2)).toEqual([
		'Pump curve at 100 % speed',
		'System curve'
	]);
	for (const f of pumpFolds) {
		expect(f.summary, f.caption).toBe(`${f.caption} (${f.rows} point${f.rows === 1 ? '' : 's'})`);
		expect(f.rows, f.caption).toBeGreaterThan(1);
		expect(f.seen, `"${f.summary}" in sight`).toBe(true);
		expect(f.countLines, `"${f.summary}": its count on one line`).toBe(1);
		// The chart drawn: open exactly where its Why no head column has entries.
		expect(f.open, `"${f.caption}" open`).toBe(f.reasons);
	}

	const card = await openCard(page, tab);
	await card.getByRole('button', { name: 'Show data table of the group chart' }).click();
	const data = card.locator('[data-group-data]');
	const groupFolds = await data.evaluate(readFolds);
	console.log(`the group chart's curve tables: ${JSON.stringify(groupFolds)}`);
	expect(groupFolds.map((f) => [f.caption, f.open, f.reasons])).toEqual([
		["Group curve (station's flow at each rise)", false, false],
		["Group system curve (rise the rest of the network needs at each station's flow)", true, true]
	]);
	for (const f of groupFolds) {
		expect(f.summary).toBe(`${f.caption} (${f.rows} points)`);
		expect(f.seen, `"${f.summary}" in sight`).toBe(true);
		expect(f.countLines, `"${f.summary}": its count on one line`).toBe(1);
	}
	// The rule with the curve tables at their defaults, most folded (§9 S7): only drawn boxes
	// that overflow are Tab stops.
	await scrollBoxesPart(page, '', `the curve tables at their defaults, ${sizeOf(page)}`);
	// The group system curve's reasons in sight, the note pointing to them answered.
	const reason = data
		.getByRole('table', { name: /^Group system curve/ })
		.getByRole('cell', { name: /^No steady state carries this flow/ })
		.first();
	expect(await seenLine(reason), 'a reason without a rise in sight').toBe(true);

	// Real boxes resized: the group curve's table is wider than its box (its member columns), so
	// it is a Tab stop and a region by its caption once its disclosure is open; folded away it is
	// neither, though the browser lays it out still; given room, it fits and is neither; back.
	const box = data.locator('details[data-curve-table="group-curve"] table').locator('..');
	const state = () =>
		box.evaluate((el) => ({
			tabindex: el.getAttribute('tabindex'),
			role: el.getAttribute('role'),
			sideways: el.scrollWidth > el.clientWidth + 1
		}));
	expect(await state()).toEqual({ tabindex: null, role: null, sideways: true });
	await openCurveTable(card, "Group curve (station's flow at each rise)");
	await expect.poll(state).toEqual({ tabindex: '0', role: 'region', sideways: true });
	await expect(
		data.getByRole('region', { name: "Group curve (station's flow at each rise)" })
	).toHaveCount(1);
	// Its right shadow drawn in its first rows, the box full height (S7 review LAYOUT-2).
	const shadow = await edgeShadow(page, box);
	console.log(`the group curve's right shadow in its first row, ${sizeOf(page)}: ${shadow}`);
	expect(shadow, 'the right shadow in the first row').toBeGreaterThan(15);
	// Its keyboard scroll: focused by Tab from its summary, → moves it sideways.
	await card.locator('details[data-curve-table="group-curve"] > summary').focus();
	await page.keyboard.press('Tab');
	await expect(box).toBeFocused();
	await page.keyboard.press('ArrowRight');
	await expect.poll(() => box.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
	await box.evaluate((el) => {
		el.style.maxWidth = 'none';
		el.style.width = `${el.scrollWidth + 400}px`;
	});
	// It fits while it holds the focus: no Tab stop, but still focusable and named, so the focus
	// stays on it rather than falling to the page (S7 review A11Y-1); once the focus leaves, it
	// is neither.
	await expect.poll(state).toEqual({ tabindex: '-1', role: 'region', sideways: false });
	await expect(box).toBeFocused();
	expect(await page.evaluate(() => document.activeElement === document.body)).toBe(false);
	await page.keyboard.press('Shift+Tab');
	await expect(card.locator('details[data-curve-table="group-curve"] > summary')).toBeFocused();
	await expect.poll(state).toEqual({ tabindex: null, role: null, sideways: false });
	await box.evaluate((el) => {
		el.style.maxWidth = '';
		el.style.width = '';
	});
	await expect.poll(state).toEqual({ tabindex: '0', role: 'region', sideways: true });
	// Down too: "Each pump's point" fits; held to 40 px high it overflows, and back.
	const points = data
		.getByRole('table', { name: "Each pump's point (flow through it)" })
		.locator('..');
	const pointsState = () =>
		points.evaluate((el) => ({
			tabindex: el.getAttribute('tabindex'),
			role: el.getAttribute('role'),
			down: el.scrollHeight > el.clientHeight + 1
		}));
	expect(await pointsState()).toEqual({ tabindex: null, role: null, down: false });
	await points.evaluate((el) => (el.style.maxHeight = '40px'));
	await expect.poll(pointsState).toEqual({ tabindex: '0', role: 'region', down: true });
	await expect(
		data.getByRole('region', { name: "Each pump's point (flow through it)" })
	).toHaveCount(1);
	await points.evaluate((el) => (el.style.maxHeight = ''));
	await expect.poll(pointsState).toEqual({ tabindex: null, role: null, down: false });

	// Both choices remembered in this browser: after a reload each chart's data table is shown.
	await page.reload();
	await solveConverged(page);
	const again = await pumpsTab(page);
	await expect(
		again.getByRole('button', { name: 'Hide data table of the pump chart' })
	).toHaveAttribute('aria-expanded', 'true', { timeout: 60_000 });
	const reopened = await openCard(page, again);
	await expect(
		reopened.getByRole('button', { name: 'Hide data table of the group chart' })
	).toHaveAttribute('aria-expanded', 'true');
	await expect(reopened.locator('[data-group-data]')).toBeVisible();
	// Hidden again, it stays hidden after the next reload.
	await reopened.getByRole('button', { name: 'Hide data table of the group chart' }).click();
	await again.getByRole('button', { name: 'Hide data table of the pump chart' }).click();
	await page.reload();
	await solveConverged(page);
	const third = await pumpsTab(page);
	await expect(
		third.getByRole('button', { name: 'Show data table of the pump chart' })
	).toHaveAttribute('aria-expanded', 'false', { timeout: 60_000 });
	const closedAgain = await openCard(page, third);
	await expect(
		closedAgain.getByRole('button', { name: 'Show data table of the group chart' })
	).toHaveAttribute('aria-expanded', 'false');
});

// ---- S7 review: the curve tables with long names, their marks, shadows and focus ----------------

/**
 * The pump-transfer example in US units, its isolation valve an FCV held at 15 L/s and named by
 * a 40-character unbroken name (made-up test inputs, as pump-system.e2e.ts's): every forced flow
 * above 15 L/s has no steady state, so the System curve's Why no head reasons name the valve, and
 * the table is open by default (§9 S7).
 */
const LONG_VALVE = 'FlowLimiterOnTheTransferPumpDischarge001';
function limitedTransfer(): Project {
	const project = pumpTransferExample();
	project.settings.units = { ...IMPERIAL_UNITS };
	project.components[2] = {
		type: 'valve',
		valveType: 'fcv',
		id: 'V1',
		name: LONG_VALVE,
		elevation: 0,
		status: 'active',
		setpoint: 0.015,
		ports: project.components[2]!.ports
	} as Project['components'][number];
	return project;
}

/**
 * The curve tables of a data region at the size shown: each fold's right edge against the
 * region's, its words' end against its summary's, its words and count in sight, the count's
 * lines, its chevron's turn and those of the Details inside its table, and its box: overflowing
 * sideways, a Tab stop, a region.
 */
function readCurveFolds(region: Element) {
	const inSight = (el: Element) => {
		const r = el.getBoundingClientRect();
		return (
			el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) &&
			!el.closest('.sr-only') &&
			r.width > 1 &&
			r.height >= 12
		);
	};
	const turn = (svg: Element | null) => (svg ? getComputedStyle(svg).rotate : 'no chevron');
	return [...region.querySelectorAll<HTMLDetailsElement>('details[data-curve-table]')].map((d) => {
		const summary = d.querySelector(':scope > summary')!;
		const words = summary.querySelector(':scope > span')!;
		const count = words.querySelector(':scope > span')!;
		const box = d.querySelector('table')!.parentElement!;
		const range = document.createRange();
		range.selectNodeContents(words);
		const wordsEnd = Math.max(...[...range.getClientRects()].map((b) => b.right));
		return {
			key: d.dataset.curveTable!,
			open: d.open,
			right: Math.round(d.getBoundingClientRect().right),
			regionRight: Math.round(region.getBoundingClientRect().right),
			wordsInside: wordsEnd <= summary.getBoundingClientRect().right + 0.5,
			seen: inSight(words) && inSight(count),
			countLines: count.getClientRects().length,
			chevron: turn(summary.querySelector('svg')),
			details: [...box.querySelectorAll<HTMLDetailsElement>('details[data-issue-detail]')].map(
				(x) => ({ open: x.open, chevron: turn(x.querySelector(':scope > summary svg')) })
			),
			sideways: box.scrollWidth > box.clientWidth + 1,
			// How far it scrolls sideways, px.
			more: box.scrollWidth - box.clientWidth,
			tabindex: box.getAttribute('tabindex'),
			role: box.getAttribute('role')
		};
	});
}

/**
 * The mean colour of a clip of the screen, in CSS pixels, its screenshot decoded in the page (no
 * image library): [red, green, blue], 0 to 255.
 */
async function meanColour(
	page: Page,
	clip: { x: number; y: number; width: number; height: number }
): Promise<number[]> {
	const png = (await page.screenshot({ clip })).toString('base64');
	return page.evaluate(async (b64) => {
		const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
		const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
		const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
		const context = canvas.getContext('2d')!;
		context.drawImage(bitmap, 0, 0);
		const { data } = context.getImageData(0, 0, bitmap.width, bitmap.height);
		let [red, green, blue] = [0, 0, 0];
		for (let i = 0; i < data.length; i += 4) {
			red += data[i]!;
			green += data[i + 1]!;
			blue += data[i + 2]!;
		}
		const n = data.length / 4;
		return [red / n, green / n, blue / n];
	}, png);
}

/**
 * How much the sideways edge shadow darkens a box that scrolls sideways at its inner right edge,
 * in its first body row, scrolled to its start (§5.3 "Every box gets scroll-shadow-x"; S7 review
 * LAYOUT-2): 255 less the mean of the clip's channels, its words made transparent while read so
 * only the box's background is measured. A white edge gives 0; the shadow about 35.
 */
async function edgeShadow(page: Page, box: Locator): Promise<number> {
	const clip = await box.evaluate((el) => {
		el.querySelector('thead')!.scrollIntoView({
			block: 'center',
			inline: 'start',
			behavior: 'instant'
		});
		el.scrollLeft = 0;
		for (const e of el.querySelectorAll<HTMLElement>('*')) {
			e.style.setProperty('color', 'transparent');
		}
		const row = el.querySelector('tbody tr')!.getBoundingClientRect();
		const r = el.getBoundingClientRect();
		const right = r.left + el.clientLeft + el.clientWidth;
		return { x: right - 3, y: row.top + row.height / 2 - 2, width: 2, height: 4 };
	});
	const colour = await meanColour(page, clip);
	await box.evaluate((el) => {
		for (const e of el.querySelectorAll<HTMLElement>('*')) e.style.removeProperty('color');
	});
	return 255 - colour.reduce((a, b) => a + b, 0) / 3;
}

test('S7 review: a curve table never widens the pane: with a 40-character unbroken name in the System curve’s reasons nothing scrolls sideways and its box scrolls in itself, a named Tab stop that keeps the focus as it stops overflowing; each summary’s words and count whole and in sight; each chevron its own disclosure’s; the edge shadow in the first rows (§7 Targets, §5.3, §9 S7; S7 review STRUCT-1, LAYOUT-1, DATA-2, A11Y-1, A11Y-2, LAYOUT-2, LAYOUT-4, W2)', async ({
	page
}, info) => {
	test.setTimeout(240_000);
	const soft = expect.configure({ soft: true });
	await open(page, limitedTransfer());
	await solveConverged(page);
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await expect(figure.locator('[data-pump-method]')).toBeVisible({ timeout: 60_000 });
	await figure.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	const region = figure.locator('[data-pump-data]');
	// The System curve open by default, its reasons naming the valve.
	const system = curveTableFold(figure, 'System curve');
	await expect(system).toHaveAttribute('open', '');
	await expect(system.getByRole('table', { name: 'System curve', exact: true })).toContainText(
		LONG_VALVE
	);
	const box = system.locator('table').locator('..');
	const viewport = page.viewportSize()!;
	const sizes =
		info.project.name === 'mobile' ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the long valve name at ${sizeOf(page)}`;
		await noSidewaysScroll(page, where);
		const folds = await region.evaluate(readCurveFolds);
		console.log(`${where}: ${JSON.stringify(folds)}`);
		soft(folds.map((f) => f.key).slice(0, 2), where).toEqual(['pump', 'system']);
		for (const f of folds) {
			// Never wider than the data region: a wide table scrolls in its own box.
			soft(f.right, `"${f.key}" inside the data region, ${where}`).toBeLessThanOrEqual(
				f.regionRight
			);
			soft(f.seen, `"${f.key}": its words and count in sight, ${where}`).toBe(true);
			soft(f.wordsInside, `"${f.key}": its words end inside its summary, ${where}`).toBe(true);
			soft(f.countLines, `"${f.key}": its count on one line, ${where}`).toBe(1);
			// Each chevron turns with its own disclosure only.
			soft(f.chevron, `"${f.key}"'s chevron, ${where}`).toBe(f.open ? '90deg' : 'none');
			for (const [i, d] of f.details.entries()) {
				soft(d.chevron, `"${f.key}": Details ${i + 1}'s chevron, ${where}`).toBe(
					d.open ? '90deg' : 'none'
				);
			}
			// A Tab stop and a region only while drawn and overflowing.
			const stop = f.open && f.sideways;
			soft(f.tabindex, `"${f.key}" a Tab stop only while it overflows, ${where}`).toBe(
				stop ? '0' : null
			);
			soft(f.role, `"${f.key}" a region only while it overflows, ${where}`).toBe(
				stop ? 'region' : null
			);
		}
		const curve = folds.find((f) => f.key === 'system')!;
		soft(curve.details.length, `Details in the System curve, ${where}`).toBeGreaterThan(0);
		// On a phone its table is wider than the pane: it scrolls in its box, named by its caption.
		if (size.width < 640) {
			soft(curve.sideways, `the System curve's box scrolls sideways, ${where}`).toBe(true);
			// Far enough for its shadow to be read below.
			soft(curve.more, `how far the System curve's box scrolls, ${where}`).toBeGreaterThanOrEqual(
				40
			);
		}
		if (curve.sideways) {
			await expect(region.getByRole('region', { name: 'System curve', exact: true })).toHaveCount(
				1
			);
		}
		// Its right shadow in its first row, where it scrolls past the end's white cover (2.5 rem,
		// which hides the shadow by design as the table's end comes into view).
		if (curve.more >= 40) {
			const shadow = await edgeShadow(page, box);
			console.log(`${where}: the System curve's right shadow in its first row: ${shadow}`);
			soft(shadow, `the right shadow in the first row, ${where}`).toBeGreaterThan(15);
		}
	}
	// A Details opened turns its own chevron, and only its own.
	const detail = system.locator('details[data-issue-detail]').first();
	const chevrons = () =>
		system.evaluate((d) =>
			[...d.querySelectorAll('details[data-issue-detail]')]
				.slice(0, 2)
				.map((x) => getComputedStyle(x.querySelector(':scope > summary svg')!).rotate)
		);
	expect(await chevrons()).toEqual(['none', 'none']);
	await detail.locator('summary').click();
	await expect.poll(chevrons).toEqual(['90deg', 'none']);
	await detail.locator('summary').click();
	await expect.poll(chevrons).toEqual(['none', 'none']);
	// A box that holds the focus as it stops overflowing keeps it (S7 review A11Y-1): focused by
	// Tab from its summary on a phone, the window widened until the table fits.
	if (info.project.name === 'mobile') {
		const state = () =>
			box.evaluate((el) => ({
				tabindex: el.getAttribute('tabindex'),
				role: el.getAttribute('role'),
				sideways: el.scrollWidth > el.clientWidth + 1
			}));
		await page.setViewportSize({ width: 320, height: 640 });
		await expect.poll(state).toEqual({ tabindex: '0', role: 'region', sideways: true });
		await system.locator(':scope > summary').focus();
		await page.keyboard.press('Tab');
		await expect(box).toBeFocused();
		await page.setViewportSize({ width: 1920, height: 1080 });
		await expect.poll(state).toEqual({ tabindex: '-1', role: 'region', sideways: false });
		await expect(box).toBeFocused();
		expect(await page.evaluate(() => document.activeElement === document.body)).toBe(false);
		await page.keyboard.press('Shift+Tab');
		await expect(system.locator(':scope > summary')).toBeFocused();
		await expect.poll(state).toEqual({ tabindex: null, role: null, sideways: false });
	}
	await page.setViewportSize(viewport);
});

test('S7 review: a 40-character unbroken case name ends inside the pump chart’s data region at each size, in “System curve, {case}”’s summary and in its row of “Operating points by case”, and nothing scrolls sideways (§5.5, §5.7 row 1; S7 review MUT-SUMMARY-NOBREAK, PRE-OPPOINTS-LONGCASE)', async ({
	page
}, info) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	const project = projectOf('one-off');
	project.scenarios!.find((s) => s.id === 'S3')!.name = LONG_CASE;
	const counter = solveCounter(page);
	await open(page, project);
	await solveAll(page, counter, 5);
	const tab = await pumpsTab(page);
	await tab.getByRole('combobox', { name: 'Pump chart' }).selectOption('PA');
	await settle(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await figure.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	await figure.getByRole('checkbox', { name: "Also show the other cases' system curves" }).check();
	const fold = curveTableFold(figure, `System curve, case 3: ${LONG_CASE}`);
	await expect(fold).toHaveCount(1, { timeout: 120_000 });
	await settle(page);
	const header = figure
		.getByRole('table', { name: 'Operating points by case' })
		.getByRole('rowheader')
		.filter({ hasText: LONG_CASE });
	await expect(header).toHaveCount(1);
	const viewport = page.viewportSize()!;
	const sizes =
		info.project.name === 'mobile' ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the long case name at ${sizeOf(page)}`;
		await noSidewaysScroll(page, where);
		const summary = await fold.evaluate((d) => {
			const s = d.querySelector(':scope > summary')!;
			const range = document.createRange();
			range.selectNodeContents(s.querySelector(':scope > span')!);
			return {
				wordsEnd: Math.round(Math.max(...[...range.getClientRects()].map((b) => b.right))),
				right: Math.round(s.getBoundingClientRect().right)
			};
		});
		console.log(`${where}: the summary ${JSON.stringify(summary)}`);
		soft(
			summary.wordsEnd,
			`"System curve, {case}"'s words end inside it, ${where}`
		).toBeLessThanOrEqual(summary.right);
		// Its row header in "Operating points by case" (a list below 640 px, a table that scrolls
		// sideways in its box above) and every other line of the name inside the pump chart.
		const past = await figure.evaluate(namesPast, [LONG_CASE]);
		console.log(`${where}: past the pump chart ${JSON.stringify(past)}`);
		soft(past, `a line of the long case name past the pump chart's edge, ${where}`).toEqual([]);
	}
	await page.setViewportSize(viewport);
});

/**
 * "Also show the other cases' system curves" as read for a press (S8 review LAYOUT-1): its top in
 * the viewport, and whether the element at a point is the switch itself.
 */
function readSwitch(el: Element, point: { x: number; y: number }) {
	return {
		top: el.getBoundingClientRect().top,
		hit: document.elementFromPoint(point.x, point.y) === el
	};
}

test('S8 review: “Also show the other cases’ system curves” stays under the pointer as it is switched on and off, though the boxes above it change (§9 S8 Slots; ui-guide, a press moves nothing under the pointer; S8 review LAYOUT-1)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(240_000);
	const soft = expect.configure({ soft: true });
	await oneOff(page);
	const tab = await pumpsTab(page);
	const figure = await pumpFigure(page);
	const cases = figure.getByRole('group', { name: 'Cases on the chart' });
	const box = figure.getByRole('checkbox', { name: "Also show the other cases' system curves" });
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	// The card closed (the tab's default), then open: below the switch the pane then holds more
	// than the boxes it adds or takes away, so no scroll end keeps it in place.
	for (const card of ['closed', 'open']) {
		if (card === 'open') await openCard(page, tab);
		for (const size of sizes) {
			await page.setViewportSize(size);
			await settle(page, 1000);
			for (const on of [true, false]) {
				const where = `switched ${on ? 'on' : 'off'} at ${sizeOf(page)}, the card ${card}`;
				// The switch in the middle of the pane's scroller, as a user reading the list reaches it.
				await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
				await page.waitForTimeout(200);
				const r = (await box.boundingBox())!;
				const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
				const before = await box.evaluate(readSwitch, point);
				expect(before.hit, `the switch at the point pressed before the press, ${where}`).toBe(true);
				if (isMobile) await page.touchscreen.tap(point.x, point.y);
				else await page.mouse.click(point.x, point.y);
				await expect(box).toBeChecked({ checked: on });
				// Pump PA's two off cases: their boxes above the switch while the curves are on, the
				// line naming them while they are off (§9 S8 Slots); case 1's box named by its
				// number since nit 5 (pumps-nits.md item 5, slice 5b).
				await expect(
					cases.getByRole('checkbox', { name: 'Case 1: Pump PA off', exact: true })
				).toHaveCount(on ? 1 : 0);
				await expect(cases.locator('[data-pump-off-cases]')).toHaveCount(on ? 0 : 1);
				await page.waitForTimeout(300);
				const after = await box.evaluate(readSwitch, point);
				console.log(`${where}: the switch's top ${before.top} -> ${after.top}`);
				soft(Math.abs(after.top - before.top), `the switch moved, ${where}`).toBeLessThanOrEqual(1);
				soft(after.hit, `the switch still under the point pressed, ${where}`).toBe(true);
				await settle(page);
			}
		}
	}
	await page.setViewportSize(viewport);
});

test('S8 second check: “Also show the other cases’ system curves” stays under the pointer with the data table shown, as each curve’s table arrives above it (ui-guide, a press moves nothing under the pointer; S8 second check LAYOUT-2)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(240_000);
	const soft = expect.configure({ soft: true });
	await oneOff(page);
	const figure = await pumpFigure(page);
	const box = figure.getByRole('checkbox', { name: "Also show the other cases' system curves" });
	// The data table shown (remembered in this browser since S7): each other case's system curve
	// has its table there, above the switch, inserted when its curve answers (§5.3 The data
	// region). The curves are asked for by this press, for the first time in this solve.
	await figure.getByRole('button', { name: /^Show data table/ }).click();
	await expect(figure.getByRole('button', { name: /^Hide data table/ })).toBeVisible();
	await settle(page);
	const tables = figure.locator('[data-curve-table^="system-"]');
	await expect(tables).toHaveCount(0);
	for (const on of [true, false]) {
		const where = `switched ${on ? 'on' : 'off'} at ${sizeOf(page)}, the data table shown`;
		await box.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await page.waitForTimeout(200);
		const r = (await box.boundingBox())!;
		const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
		const before = await box.evaluate(readSwitch, point);
		expect(before.hit, `the switch at the point pressed before the press, ${where}`).toBe(true);
		if (isMobile) await page.touchscreen.tap(point.x, point.y);
		else await page.mouse.click(point.x, point.y);
		await expect(box).toBeChecked({ checked: on });
		await page.waitForTimeout(300);
		const soon = await box.evaluate(readSwitch, point);
		console.log(`${where}: the switch's top ${before.top} -> ${soon.top} at 300 ms`);
		soft(
			Math.abs(soon.top - before.top),
			`the switch moved by 300 ms, ${where}`
		).toBeLessThanOrEqual(1);
		soft(soon.hit, `the switch still under the point pressed at 300 ms, ${where}`).toBe(true);
		// Every curve answered, each table drawn: Pump PA's four other cases, its off ones too.
		await settle(page);
		await expect(tables).toHaveCount(on ? 4 : 0);
		const settled = await box.evaluate(readSwitch, point);
		console.log(`${where}: the switch's top ${before.top} -> ${settled.top} once settled`);
		soft(
			Math.abs(settled.top - before.top),
			`the switch moved once the curves settled, ${where}`
		).toBeLessThanOrEqual(1);
		soft(settled.hit, `the switch still under the point pressed once settled, ${where}`).toBe(true);
	}
});

// ---- The owner's nits of 2026-11-12 (docs/proposals/pumps-nits.md) ------------------------------

/**
 * The pump chart's Show row as read for a press (pumps-nits.md item 1): each chip's box, the row's
 * height, the slider's top under it, and the chip at the point pressed.
 */
function readChips(group: Element, point: { x: number; y: number }) {
	const slider = group.closest('figure')!.querySelector('input[type="range"]');
	return {
		row: group.getBoundingClientRect().height,
		chips: [...group.querySelectorAll('button')].map((b) => {
			const r = b.getBoundingClientRect();
			return { name: b.textContent!.trim(), top: r.top, left: r.left, width: r.width };
		}),
		slider: slider ? slider.getBoundingClientRect().top : null,
		hit: document.elementFromPoint(point.x, point.y)?.closest('button')?.textContent?.trim() ?? null
	};
}

test('Nits item 1: no press of a Show chip moves a chip, its row or the slider under it, by pointer or key, at 1280, 390 and 320 px (pumps-nits.md item 1; ui-guide, toggle chips; a press moves nothing under the pointer)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	await oneOff(page);
	const figure = await pumpFigure(page);
	const group = figure.getByRole('group', { name: 'Panels' });
	const chips = group.getByRole('button');
	// Three panel chips, whose presses make the canvas above a panel taller or shorter (96 px on a
	// phone, 112 on a desktop: chartHeightRem), and Design checks, the fourth: on 673d266 a chip
	// pressed off lost its check and 24 px of width, so the row's wrap changed (§15 item 42: 3 rows
	// at 320×640, 2 at 390×844 and 1280×800).
	await expect(chips).toHaveText(['Efficiency', 'Shaft power', 'NPSH', 'Design checks']);
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	const pressAt = async (i: number, where: string, by: 'pointer' | 'key' = 'pointer') => {
		const chip = chips.nth(i);
		const was = await chip.getAttribute('aria-pressed');
		const r = (await chip.boundingBox())!;
		const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
		const before = await group.evaluate(readChips, point);
		const what = `${before.chips[i]!.name} pressed ${was === 'true' ? 'off' : 'on'} by ${by} ${where} at ${sizeOf(page)}`;
		expect(before.hit, `the chip at the point pressed, ${what}`).toBe(before.chips[i]!.name);
		if (by === 'key') {
			await chip.focus();
			await page.keyboard.press('Space');
		} else if (isMobile) await page.touchscreen.tap(point.x, point.y);
		else await page.mouse.click(point.x, point.y);
		await expect(chip).toHaveAttribute('aria-pressed', was === 'true' ? 'false' : 'true');
		await page.waitForTimeout(300);
		const after = await group.evaluate(readChips, point);
		console.log(
			`${what}: row ${before.row} -> ${after.row}; tops ${before.chips.map((c) => c.top).join(' ')} -> ${after.chips.map((c) => c.top).join(' ')}; lefts ${before.chips.map((c) => c.left).join(' ')} -> ${after.chips.map((c) => c.left).join(' ')}; widths ${before.chips.map((c) => c.width).join(' ')} -> ${after.chips.map((c) => c.width).join(' ')}`
		);
		soft(after.row, `the row's height, ${what}`).toBe(before.row);
		for (const [k, c] of after.chips.entries()) {
			const b = before.chips[k]!;
			soft(Math.abs(c.top - b.top), `${c.name}'s top, ${what}`).toBeLessThanOrEqual(0.5);
			soft(Math.abs(c.left - b.left), `${c.name}'s left, ${what}`).toBeLessThanOrEqual(0.5);
			soft(Math.abs(c.width - b.width), `${c.name}'s width, ${what}`).toBeLessThanOrEqual(0.5);
		}
		soft(Math.abs(after.slider! - before.slider!), `the slider's top, ${what}`).toBeLessThanOrEqual(
			0.5
		);
		soft(after.hit, `the chip still under the point pressed, ${what}`).toBe(before.chips[i]!.name);
	};
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		// Each chip off in turn, then on in turn, the row in the middle of the pane as a user
		// reading the chart reaches it; then a panel's chip off and on from the keyboard.
		const centred = async () => {
			await group.evaluate((el) => el.scrollIntoView({ block: 'center' }));
			await page.waitForTimeout(200);
		};
		for (const i of [0, 1, 2, 3, 0, 1, 2, 3]) {
			await centred();
			await pressAt(i, '(the row centred)');
		}
		for (const turn of [1, 2]) {
			await centred();
			await pressAt(1, `(the row centred, turn ${turn})`, 'key');
		}
		// The canvas as near the pane's top as keeps the first chip in view: its row at the pane's
		// foot, the canvas above it nearly whole (at the project's size): where the browser's own
		// scroll anchoring holds the canvas, not the row. Since the reading block (owner,
		// 2026-12-20), the first chip sits under the flow read and the head's row, 72 px below the
		// canvas, so the canvas at the pane's very top leaves it below the pane at 1280×800 and
		// 390×844 (its centre 786 px down at 1280×800, the pane ending at 800).
		if (size !== viewport) continue;
		for (const turn of [1, 2]) {
			await chips.nth(0).evaluate((el) => el.scrollIntoView({ block: 'end' }));
			await page.waitForTimeout(200);
			await pressAt(0, `(the first chip at the pane’s foot, the canvas above it, turn ${turn})`);
		}
	}
	await page.setViewportSize(viewport);
});

test('Nits item 1, the pane at its end: no press of a Show chip moves a chip, its row or the slider under it, though a panel’s note below the row goes with its panel, at 1280×800 and 1280×1000 (pumps-nits.md item 1; review PUMPS-NITS-B1)', async ({
	page,
	isMobile
}) => {
	test.skip(
		isMobile,
		'On a phone the Show row is not in view at the end of the pane (review PUMPS-NITS-B1: 390×844, 360×740 and 320×640, four projects)'
	);
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	// The examples where the review found it, each with its Show row in view at the pane's end:
	// pressed off, a panel's chip takes its panel from the canvas above the row and its note from
	// below it, so the pane's range shrinks by both and the browser pulls the pane back to its new
	// end. On 9016510 that left the row lower by the note: Shaft power 36 px and NPSH 20 px on the
	// transfer example, 52 and 56 px on the condenser's, the first and the last with the canvas
	// then under the point pressed.
	for (const { example, project, size } of [
		{
			example: 'the transfer example',
			project: pumpTransferExample,
			size: { width: 1280, height: 800 }
		},
		{
			example: 'the condenser example',
			project: () => exampleProject('condenser-water')!,
			size: { width: 1280, height: 1000 }
		}
	]) {
		await page.setViewportSize(size);
		await page.goto('/');
		await open(page, project());
		await solveConverged(page);
		const figure = await pumpFigure(page);
		await settle(page, 1000);
		const group = figure.getByRole('group', { name: 'Panels' });
		const chips = group.getByRole('button');
		await expect(chips).toHaveText(['Efficiency', 'Shaft power', 'NPSH']);
		/**
		 * Below the Show row (leftover L8): the figure's words and lines under the row, px, less the
		 * room held at its foot, and that room.
		 */
		const below = () =>
			figure.evaluate((el, row) => {
				const room = parseFloat(getComputedStyle(el).paddingBottom);
				const r = el.querySelector(`[role="group"][aria-label="${row}"]`)!;
				return {
					content: el.getBoundingClientRect().bottom - room - r.getBoundingClientRect().bottom,
					room
				};
			}, 'Panels');
		const pressAt = async (
			i: number,
			where: string,
			by: 'pointer' | 'key' = 'pointer',
			againOn = false
		) => {
			await scrollPane(page, { to: 1e7 });
			await page.waitForTimeout(100);
			const chip = chips.nth(i);
			const was = await chip.getAttribute('aria-pressed');
			const r = (await chip.boundingBox())!;
			const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
			const before = await group.evaluate(readChips, point);
			const what = `${before.chips[i]!.name} pressed ${was === 'true' ? 'off' : 'on'} by ${by} ${where}, ${example} at ${sizeOf(page)}`;
			expect(before.hit, `the chip at the point pressed, ${what}`).toBe(before.chips[i]!.name);
			const underBefore = await below();
			if (by === 'key') {
				await chip.focus();
				await page.keyboard.press('Space');
			} else await page.mouse.click(point.x, point.y);
			await expect(chip).toHaveAttribute('aria-pressed', was === 'true' ? 'false' : 'true');
			await page.waitForTimeout(300);
			const after = await group.evaluate(readChips, point);
			// The room held at the figure's foot, the blank band a press can leave at the pane's end
			// (leftover L8, left: pumps-nits.md §11.4): a press resets it, so the row keeps still
			// only with room for all that left the pane's range below it, its notes and readout lines
			// and the room held before. Never more than that; none after a chip pressed back on
			// straight after its own off press.
			const underAfter = await below();
			const left = underBefore.content - underAfter.content + underBefore.room;
			console.log(
				`${what}: tops ${before.chips.map((c) => c.top).join(' ')} -> ${after.chips.map((c) => c.top).join(' ')}; at the point ${after.hit}; below the row ${underBefore.content} -> ${underAfter.content} px, the room held ${underBefore.room} -> ${underAfter.room} px`
			);
			soft(
				underAfter.room,
				`the room held, no more than what left below the row, ${what}`
			).toBeLessThanOrEqual(Math.max(0, Math.ceil(left)));
			if (againOn) soft(underAfter.room, `no room held, pressed back on, ${what}`).toBe(0);
			soft(after.row, `the row's height, ${what}`).toBe(before.row);
			for (const [k, c] of after.chips.entries()) {
				const b = before.chips[k]!;
				soft(Math.abs(c.top - b.top), `${c.name}'s top, ${what}`).toBeLessThanOrEqual(0.5);
				soft(Math.abs(c.left - b.left), `${c.name}'s left, ${what}`).toBeLessThanOrEqual(0.5);
			}
			soft(
				Math.abs(after.slider! - before.slider!),
				`the slider's top, ${what}`
			).toBeLessThanOrEqual(0.5);
			soft(after.hit, `the chip still under the point pressed, ${what}`).toBe(
				before.chips[i]!.name
			);
		};
		// Each chip off in turn, then on in turn, the pane at its end before each press; then Shaft
		// power off and on from the keyboard.
		for (const i of [0, 1, 2, 0, 1, 2]) await pressAt(i, '(the pane at its end)');
		for (const turn of [1, 2]) {
			await pressAt(1, `(the pane at its end, turn ${turn})`, 'key', turn === 2);
		}
		// What a press held below the chart's notes goes once it is scrolled out of sight below the
		// pane, so no blank band is left at the chart's foot.
		await pressAt(1, '(the pane at its end, then scrolled to its top)');
		await scrollPane(page, { to: 0 });
		await page.waitForTimeout(150);
		soft(
			await figure.evaluate((el) => getComputedStyle(el).paddingBottom),
			`the room held below the chart's notes once out of sight, ${example}`
		).toBe('0px');
		await pressAt(1, '(the pane at its end, after it was scrolled to its top)', 'pointer', true);
	}
});

/** The Results pane's scroller's scroll, in px (scrollPane's scroller). */
async function paneScrollTop(page: Page): Promise<number | null> {
	return page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Results"]')!;
		const row = pane.querySelector('[role="tablist"][aria-label="Results view"]')!;
		for (let e = row.parentElement; e && e !== pane; e = e.parentElement) {
			if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) return e.scrollTop;
		}
		return null;
	});
}

test('Nits item 1, the pane at its top on a tall window: no press of a Show chip moves a chip, its row or the slider under it, the canvas holding what the pane cannot scroll by, at 1280×1560 (pumps-nits.md §11.4, leftover L9)', async ({
	page,
	isMobile
}) => {
	test.skip(
		isMobile,
		'Desktop only, as the pane-at-its-end test (review PUMPS-NITS-B1): a phone’s window is never taller than the pane needs to scroll by a panel'
	);
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	// The transfer example on a tall window, where the pane at its top cannot scroll up by a panel:
	// on 21230f0 Efficiency off lifted the Show row 112 px at the pane's top and 52 px at a scroll
	// of 60 (design B's measure; the tall-window limit of pumps-nits.md §4.5).
	// 1,560 px high, not 1,400 as first written: since the reading block (owner, 2026-12-20) the
	// chips stand one under another, the third's centre 1,486 px down with the pane at its top
	// (CI, 1280×1400), so at 1,400 only the first was in view to press.
	await page.setViewportSize({ width: 1280, height: 1560 });
	await page.goto('/');
	await open(page, pumpTransferExample());
	await solveConverged(page);
	const figure = await pumpFigure(page);
	await settle(page, 1000);
	const group = figure.getByRole('group', { name: 'Panels' });
	const chips = group.getByRole('button');
	await expect(chips).toHaveText(['Efficiency', 'Shaft power', 'NPSH']);
	const canvas = figure.locator('[role="img"]');
	const readCanvas = () =>
		canvas.evaluate((el) => ({
			height: el.getBoundingClientRect().height,
			style: (el as HTMLElement).style.height
		}));
	// Every panel shown: the canvas's natural height (chartHeightRem), in rem.
	const natural = await readCanvas();
	expect(natural.style).toMatch(/rem$/);
	const pressAt = async (i: number, where: string, by: 'pointer' | 'key' = 'pointer') => {
		const chip = chips.nth(i);
		const was = await chip.getAttribute('aria-pressed');
		const r = (await chip.boundingBox())!;
		const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
		const before = await group.evaluate(readChips, point);
		const what = `${before.chips[i]!.name} pressed ${was === 'true' ? 'off' : 'on'} by ${by} ${where}`;
		expect(before.hit, `the chip at the point pressed, ${what}`).toBe(before.chips[i]!.name);
		if (by === 'key') {
			await chip.focus();
			await page.keyboard.press('Space');
		} else await page.mouse.click(point.x, point.y);
		await expect(chip).toHaveAttribute('aria-pressed', was === 'true' ? 'false' : 'true');
		await page.waitForTimeout(300);
		const after = await group.evaluate(readChips, point);
		console.log(
			`${what}: tops ${before.chips.map((c) => c.top).join(' ')} -> ${after.chips.map((c) => c.top).join(' ')}; the pane at ${await paneScrollTop(page)}; the canvas ${JSON.stringify(await readCanvas())}`
		);
		soft(after.row, `the row's height, ${what}`).toBe(before.row);
		for (const [k, c] of after.chips.entries()) {
			const b = before.chips[k]!;
			soft(Math.abs(c.top - b.top), `${c.name}'s top, ${what}`).toBeLessThanOrEqual(0.5);
			soft(Math.abs(c.left - b.left), `${c.name}'s left, ${what}`).toBeLessThanOrEqual(0.5);
			soft(Math.abs(c.width - b.width), `${c.name}'s width, ${what}`).toBeLessThanOrEqual(0.5);
		}
		soft(Math.abs(after.slider! - before.slider!), `the slider's top, ${what}`).toBeLessThanOrEqual(
			0.5
		);
		soft(after.hit, `the chip still under the point pressed, ${what}`).toBe(before.chips[i]!.name);
	};
	/** Pressed back on: the canvas at its natural height again, the pane at its scroll again. */
	const restored = async (start: number, where: string) => {
		const now = await readCanvas();
		soft(
			Math.abs(now.height - natural.height),
			`the canvas's height, ${where}`
		).toBeLessThanOrEqual(0.5);
		soft(now.style, `the canvas's height its natural one, in rem, ${where}`).toBe(natural.style);
		soft(await paneScrollTop(page), `the pane's scroll, ${where}`).toBe(start);
	};
	for (const start of [0, 60]) {
		// Each panel's chip off and on, the pane at `start` before each off press; then Shaft power
		// off and on from the keyboard.
		for (const i of [0, 1, 2]) {
			await scrollPane(page, { to: start });
			expect(await paneScrollTop(page), 'the pane scrolled to the start').toBe(start);
			await pressAt(i, `(the pane at ${start})`);
			await pressAt(i, `(the pane at ${start}, pressed back on)`);
			await restored(start, `chip ${i} back on, the pane at ${start}`);
		}
		await scrollPane(page, { to: start });
		await pressAt(1, `(the pane at ${start})`, 'key');
		await pressAt(1, `(the pane at ${start}, pressed back on)`, 'key');
		await restored(start, `Shaft power back on by key, the pane at ${start}`);
	}
});

/**
 * A chart's Show data table as read for a press (pumps-nits.md item 1): its box, Download image's
 * box beside it, the height of their row, and whether the button is at the point pressed.
 */
function readTableToggle(toggle: Element, point: { x: number; y: number }) {
	const row = toggle.parentElement!;
	const image = row.querySelector('[data-chart-image]');
	const box = (el: Element) => {
		const r = el.getBoundingClientRect();
		return { top: r.top, left: r.left, width: r.width };
	};
	return {
		row: row.getBoundingClientRect().height,
		toggle: box(toggle),
		image: image ? box(image) : null,
		hit: document.elementFromPoint(point.x, point.y)?.closest('button') === toggle
	};
}

test('Nits item 1: neither chart’s Show data table, pressed to Hide data table and back, moves itself or Download image beside it, or rewraps their row, at 1280, 390 and 320 px (pumps-nits.md item 1; ui-guide, a press moves nothing under the pointer)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	await oneOff(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const figure = await pumpFigure(page);
	const toggles = [
		{
			chart: 'the pump chart',
			button: figure.getByRole('button', { name: /^(Show|Hide) data table of the pump chart$/ })
		},
		{
			chart: 'the group chart',
			button: card.getByRole('button', { name: /^(Show|Hide) data table of the group chart$/ })
		}
	];
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		for (const { chart, button } of toggles) {
			for (const shown of [true, false]) {
				const where = `${chart}'s ${shown ? 'Show' : 'Hide'} data table pressed at ${sizeOf(page)}`;
				await button.evaluate((el) => el.scrollIntoView({ block: 'center' }));
				await page.waitForTimeout(200);
				const r = (await button.boundingBox())!;
				const point = { x: r.x + r.width / 2, y: r.y + r.height / 2 };
				const before = await button.evaluate(readTableToggle, point);
				expect(before.hit, `the button at the point pressed, ${where}`).toBe(true);
				expect(before.image, `Download image beside it, ${where}`).not.toBeNull();
				if (isMobile) await page.touchscreen.tap(point.x, point.y);
				else await page.mouse.click(point.x, point.y);
				await expect(button).toHaveAttribute('aria-expanded', String(shown));
				await page.waitForTimeout(300);
				const after = await button.evaluate(readTableToggle, point);
				console.log(
					`${where}: row ${before.row} -> ${after.row}; button ${JSON.stringify(before.toggle)} -> ${JSON.stringify(after.toggle)}; Download image ${JSON.stringify(before.image)} -> ${JSON.stringify(after.image)}`
				);
				soft(after.row, `their row's height, ${where}`).toBe(before.row);
				for (const key of ['top', 'left', 'width'] as const) {
					soft(
						Math.abs(after.toggle[key] - before.toggle[key]),
						`the button's ${key}, ${where}`
					).toBeLessThanOrEqual(0.5);
					soft(
						Math.abs(after.image![key] - before.image![key]),
						`Download image's ${key}, ${where}`
					).toBeLessThanOrEqual(0.5);
				}
				soft(after.hit, `the button still under the point pressed, ${where}`).toBe(true);
			}
		}
	}
	await page.setViewportSize(viewport);
});

/**
 * Results per pump's Status cells as drawn (pumps-nits.md item 2): each row's height and its
 * Status cell's, the cell's padding and words, the pill's box and computed style, and the same row
 * with its status as plain text, as it was before the pill: a clone in the same tbody, measured and
 * removed at once, so a row is compared with itself and "no row grows" needs no recorded number.
 */
function readStatusPills(wrap: Element, opts: { column?: string; caption?: string } | undefined) {
	// The column's label and, where `wrap` holds more than one table, the start of its table's
	// caption (the card's group table, which names the case shown after a comma, and Running
	// combinations; pumps-nits.md §11 leftover L22).
	const column = opts?.column ?? 'Status';
	const table = opts?.caption
		? [...wrap.querySelectorAll('table')].find((t) =>
				(t.querySelector('caption')?.textContent ?? '').trim().startsWith(opts.caption!)
			)!
		: wrap.querySelector('table')!;
	const box = table.parentElement!;
	// A pump's rows only: never a row group's heading (Running combinations' cases).
	const rows = [...table.querySelectorAll('tbody tr')].filter((tr) =>
		tr.querySelector('th[role="rowheader"]:not([scope="rowgroup"])')
	);
	return {
		box: { client: box.clientWidth, scroll: box.scrollWidth },
		rows: rows.map((tr) => {
			const cell = tr.querySelector<HTMLElement>(`td[data-label="${column}"]`)!;
			const pills = cell.querySelectorAll<HTMLElement>('[data-status-pill]');
			const pill = pills[0];
			const style = getComputedStyle(cell);
			// Above and below its content box: its padding, and the divider over every row but the
			// first (a 1 px border).
			const above = parseFloat(style.borderTopWidth) + parseFloat(style.paddingTop);
			const below = parseFloat(style.paddingBottom) + parseFloat(style.borderBottomWidth);
			const plain = tr.cloneNode(true) as HTMLElement;
			const plainCell = plain.querySelector<HTMLElement>(`td[data-label="${column}"]`)!;
			plainCell.textContent = (cell.textContent ?? '').trim();
			tr.after(plain);
			const plainRow = plain.getBoundingClientRect().height;
			const plainStatus = plainCell.getBoundingClientRect().height;
			plain.remove();
			const c = cell.getBoundingClientRect();
			const p = pill?.getBoundingClientRect();
			const ps = pill ? getComputedStyle(pill) : null;
			return {
				name: (tr.querySelector('th [class*="font-medium"]')?.textContent ?? '').trim(),
				text: (cell.textContent ?? '').trim(),
				row: tr.getBoundingClientRect().height,
				plainRow,
				status: c.height - above - below,
				plainStatus: plainStatus - above - below,
				pills: pills.length,
				pill:
					p && ps
						? {
								word: pill!.textContent,
								height: p.height,
								// From the cell's content box: the pill sits on its first line.
								top: p.top - c.top - above,
								right: p.right,
								cellRight: c.right,
								lineHeight: ps.lineHeight,
								fontSize: ps.fontSize,
								background: ps.backgroundColor,
								color: ps.color,
								border: ps.borderTopWidth,
								paddingY: `${ps.paddingTop} ${ps.paddingBottom}`,
								radius: parseFloat(ps.borderTopLeftRadius)
							}
						: null
			};
		})
	};
}

/** The per-pump statuses of the three fixture projects the pill's tints and qualifiers need. */
const STATUS_VIEWS: { view: string; statuses: [string, string, string][] }[] = [
	{
		view: 'controlled',
		statuses: [
			['Pump PA', 'Running', 'Running'],
			['Pump PB', 'Running', 'Running (holding flow setpoint)']
		]
	},
	{
		view: 'dead-headed',
		statuses: [
			['Pump PA', 'Running', 'Running'],
			['Pump PB', 'No flow', 'No flow (system head above shutoff)']
		]
	},
	{
		view: 'off',
		statuses: [
			['Pump PA', 'Running', 'Running'],
			['Pump PB', 'Off', 'Off']
		]
	}
];

test('Nits item 2: each pump’s status a pill of its state word on its row’s 20 px line, tinted by the state, no row grown and nothing sideways, axe clean with the pills’ contrast checked, at 1280, 390 and 320 px (pumps-nits.md item 2; ui-guide, a state is a borderless pill)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	const tints = new Map<string, string>();
	for (const { view, statuses } of STATUS_VIEWS) {
		await page.setViewportSize(viewport);
		await page.goto('/');
		await open(page, projectOf(view));
		await solveConverged(page);
		const tab = await pumpsTab(page);
		const wrap = tab.locator('[data-pump-table]');
		await expect(wrap.getByRole('table', { name: 'Results per pump' })).toBeVisible();
		for (const size of sizes) {
			await page.setViewportSize(size);
			await settle(page, 1000);
			const where = `${view} at ${sizeOf(page)}`;
			await noSidewaysScroll(page, where);
			const read = await wrap.evaluate(readStatusPills, undefined);
			console.log(`${where}: ${JSON.stringify(read)}`);
			// A phone's list never scrolls sideways; from 640 px the table's box may.
			if (isMobile) soft(read.box.scroll, `the table's box, ${where}`).toBe(read.box.client);
			soft(
				read.rows.map((r) => [r.name, r.pill?.word ?? null, r.text]),
				`each pump's pill and its cell's words, ${where}`
			).toEqual(statuses);
			for (const r of read.rows) {
				const what = `${r.name}'s Status, ${where}`;
				soft(r.pills, `one pill, ${what}`).toBe(1);
				if (!r.pill) continue;
				// The pill's line is the row's 20 px line: line-height 20 px, no padding above or
				// below it, so the line is not grown; the state word at 12 px; no border.
				soft(r.pill.height, `the pill's height, ${what}`).toBe(20);
				soft(r.pill.lineHeight, `the pill's line height, ${what}`).toBe('20px');
				soft(r.pill.paddingY, `the pill's padding above and below, ${what}`).toBe('0px 0px');
				soft(r.pill.fontSize, `the pill's font size, ${what}`).toBe('12px');
				soft(r.pill.border, `the pill's border, ${what}`).toBe('0px');
				soft(r.pill.radius, `the pill's rounded ends, ${what}`).toBeGreaterThanOrEqual(10);
				soft(
					Math.abs(r.pill.top),
					`the pill on the cell's first line, ${what}`
				).toBeLessThanOrEqual(0.5);
				soft(r.pill.right, `the pill inside its cell, ${what}`).toBeLessThanOrEqual(
					r.pill.cellRight + 0.5
				);
				// No row grows: the row and its Status line as with the status in plain text.
				soft(
					Math.abs(r.row - r.plainRow),
					`the row's height (${r.row} px), ${what}`
				).toBeLessThanOrEqual(0.5);
				soft(
					Math.abs(r.status - r.plainStatus),
					`the Status line's height (${r.status} px), ${what}`
				).toBeLessThanOrEqual(0.5);
				// On a phone the cell is the Status line, its height its lines': 20 px lines, and one
				// line at 390 px. From 640 px a cell is as tall as its row, which the name sets.
				if (isMobile) {
					soft(r.status % 20 < 0.5 || r.status % 20 > 19.5, `20 px lines, ${what}`).toBe(true);
					if (sizeOf(page) !== '320x640') soft(r.status, `one 20 px line, ${what}`).toBe(20);
				}
				soft(r.pill.background, `the pill's fill, ${what}`).not.toBe('rgba(0, 0, 0, 0)');
				const tint = `${r.pill.background} / ${r.pill.color}`;
				soft(tints.get(r.pill.word!) ?? tint, `one tint per state word, ${what}`).toBe(tint);
				tints.set(r.pill.word!, tint);
			}
			// The pills' contrast checked by axe's own rule, every pill a node it passed (none left
			// incomplete).
			const contrast = await new AxeBuilder({ page })
				.include('[data-pump-table] [data-status-pill]')
				.withRules(['color-contrast'])
				.analyze();
			soft(
				contrast.violations.map((v) => `${v.id} (${v.nodes.length})`),
				`the pills' colour contrast, ${where}`
			).toEqual([]);
			soft(
				contrast.incomplete.map((v) => `${v.id} (${v.nodes.length})`),
				`the pills' colour contrast left incomplete, ${where}`
			).toEqual([]);
			soft(
				contrast.passes.flatMap((v) => v.nodes).length,
				`the pills whose colour contrast passed, ${where}`
			).toBe(statuses.length);
		}
		// The whole tab clean at each size, as every S-slice's views are, after the measurements
		// (axeClean opens every disclosure).
		for (const size of [...sizes].reverse()) {
			await page.setViewportSize(size);
			await settle(page, 1000);
			await axeClean(page, `${view} at ${sizeOf(page)}`);
		}
	}
	// Three states, three tints.
	expect([...tints.keys()].sort()).toEqual(['No flow', 'Off', 'Running']);
	expect(new Set([...tints.values()].map((t) => t.split(' / ')[0])).size).toBe(3);
	await page.setViewportSize(viewport);
});

test('Leftover L22: the card’s group table and Running combinations draw each State as its status pill on its row’s 20 px line, tinted by the state, no row grown and nothing sideways, axe clean with the pills’ contrast checked, at 1280, 390 and 320 px (pumps-nits.md item 2, §11 leftover L22)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	const counter = solveCounter(page);
	await open(page, projectOf('one-off-dead-headed'));
	await solveAll(page, counter, 2);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const TABLES = [
		{
			wrap: card.locator('[data-group-table]'),
			caption: 'The pumps in the group',
			statuses: [
				['Pump PA', 'Running', 'Running'],
				['Pump PB', 'No flow', 'No flow (system head above shutoff)']
			]
		},
		{
			wrap: card.locator('[data-group-combinations]'),
			caption: 'Running combinations',
			// The case shown first, then case 1, Pump PA off.
			statuses: [
				['Pump PA', 'Running', 'Running'],
				['Pump PB', 'No flow', 'No flow (system head above shutoff)'],
				['Pump PA', 'Off', 'Off'],
				['Pump PB', 'Running', 'Running']
			]
		}
	];
	const tints = new Map<string, string>();
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		for (const { wrap, caption, statuses } of TABLES) {
			const where = `${caption}, the dead-headed one-off at ${sizeOf(page)}`;
			await noSidewaysScroll(page, where);
			const read = await wrap.evaluate(readStatusPills, { column: 'State', caption });
			console.log(`${where}: ${JSON.stringify(read)}`);
			if (isMobile) soft(read.box.scroll, `the table's box, ${where}`).toBe(read.box.client);
			soft(
				read.rows.map((r) => [r.name, r.pill?.word ?? null, r.text]),
				`each pump's pill and its cell's words, ${where}`
			).toEqual(statuses);
			for (const r of read.rows) {
				const what = `${r.name}'s State, ${where}`;
				soft(r.pills, `one pill, ${what}`).toBe(1);
				if (!r.pill) continue;
				soft(r.pill.height, `the pill's height, ${what}`).toBe(20);
				soft(r.pill.lineHeight, `the pill's line height, ${what}`).toBe('20px');
				soft(r.pill.paddingY, `the pill's padding above and below, ${what}`).toBe('0px 0px');
				soft(r.pill.fontSize, `the pill's font size, ${what}`).toBe('12px');
				soft(r.pill.border, `the pill's border, ${what}`).toBe('0px');
				soft(
					Math.abs(r.pill.top),
					`the pill on the cell's first line, ${what}`
				).toBeLessThanOrEqual(0.5);
				soft(r.pill.right, `the pill inside its cell, ${what}`).toBeLessThanOrEqual(
					r.pill.cellRight + 0.5
				);
				// No row grows: the row and its State line as with the state in plain text.
				soft(
					Math.abs(r.row - r.plainRow),
					`the row's height (${r.row} px), ${what}`
				).toBeLessThanOrEqual(0.5);
				soft(
					Math.abs(r.status - r.plainStatus),
					`the State line's height (${r.status} px), ${what}`
				).toBeLessThanOrEqual(0.5);
				const tint = `${r.pill.background} / ${r.pill.color}`;
				soft(tints.get(r.pill.word!) ?? tint, `one tint per state word, ${what}`).toBe(tint);
				tints.set(r.pill.word!, tint);
			}
		}
		// The pills' contrast checked by axe's own rule, every pill a node it passed.
		const contrast = await new AxeBuilder({ page })
			.include('[data-pumps-together] [data-status-pill]')
			.withRules(['color-contrast'])
			.analyze();
		soft(
			contrast.violations.map((v) => `${v.id} (${v.nodes.length})`),
			`the pills' colour contrast, at ${sizeOf(page)}`
		).toEqual([]);
		soft(
			contrast.incomplete.map((v) => `${v.id} (${v.nodes.length})`),
			`the pills' colour contrast left incomplete, at ${sizeOf(page)}`
		).toEqual([]);
		soft(
			contrast.passes.flatMap((v) => v.nodes).length,
			`the pills whose colour contrast passed, at ${sizeOf(page)}`
		).toBe(TABLES.reduce((n, t) => n + t.statuses.length, 0));
	}
	for (const size of [...sizes].reverse()) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		await axeClean(page, `the dead-headed one-off's card at ${sizeOf(page)}`);
	}
	expect([...tints.keys()].sort()).toEqual(['No flow', 'Off', 'Running']);
	await page.setViewportSize(viewport);
});

/**
 * Results per pump's size, its table and its box (pumps-nits.md item 3): the wrap's height (on a
 * phone the list), the table's width, the box's, and its column headings' words.
 */
function readPumpTable(wrap: Element) {
	const table = wrap.querySelector('table')!;
	const box = table.parentElement!;
	return {
		height: Math.round(table.getBoundingClientRect().height),
		width: Math.round(table.getBoundingClientRect().width),
		box: { client: box.clientWidth, scroll: box.scrollWidth },
		headings: [...table.querySelectorAll('thead th')].map((th) =>
			(th.textContent ?? '').replace(/\s+/g, ' ').trim()
		)
	};
}

/**
 * Results per pump's list by default on a phone at 390×844, in px (pumps-nits.md item 4,
 * Budgets): the plan's 731 for the condenser (989 with every field), tightened to what was
 * measured with the ratio shown and the margin hidden, 725, the height item 3 left; the off and
 * controlled fixtures as item 3 left them, 201 and 245.
 */
const PUMP_LIST_390: Readonly<Record<string, number>> = {
	off: 201,
	controlled: 245,
	condenser: 725
};

test('Nits items 3 and 4: Results per pump opens without Hydraulic power, NPSHa, NPSHr and NPSH margin, with NPSH margin ratio, Fields counting them; a box shows one, remembered after a reload; Default fields hides it again; the table narrower and a phone’s list shorter, at 1280, 390 and 320 px (pumps-nits.md items 3 and 4)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	// Item 3's three, and the absolute margin once its ratio is shown (item 4, the owner's Q3).
	const hiddenByDefault = /^(Hydraulic power|NPSHa|NPSHr)\b|^NPSH margin(?! ratio)/;
	const DEFAULT_HIDDEN = 4;
	const views = [
		{ view: 'off', count: '7 of 11', all: 11, project: () => projectOf('off') },
		{ view: 'controlled', count: '8 of 12', all: 12, project: () => projectOf('controlled') },
		{
			view: 'condenser',
			count: '7 of 11',
			all: 11,
			project: () => exampleProject('condenser-water')!
		}
	];
	for (const { view, count, all, project } of views) {
		await page.setViewportSize(viewport);
		await page.goto('/');
		await open(page, project());
		await solveConverged(page);
		let tab = await pumpsTab(page);
		let wrap = tab.locator('[data-pump-table]');
		const table = wrap.getByRole('table', { name: 'Results per pump' });
		await expect(table).toBeVisible();
		const fieldsNamed = (n: string) =>
			wrap.getByRole('button', { name: `Fields (${n}), Results per pump`, exact: true });
		await expect(fieldsNamed(count), `Fields' name, ${view}`).toHaveCount(1);
		for (const size of sizes) {
			await page.setViewportSize(size);
			await settle(page, 1000);
			const where = `${view} at ${sizeOf(page)}`;
			const shown = await wrap.evaluate(readPumpTable);
			soft(
				shown.headings.filter((h) => hiddenByDefault.test(h)),
				`defaults, ${where}`
			).toEqual([]);
			soft(shown.headings, `defaults, ${where}`).toHaveLength(all - DEFAULT_HIDDEN + 1);
			soft(
				shown.headings.some((h) => h.startsWith('NPSH margin ratio')),
				`NPSH margin ratio, ${where}`
			).toBe(true);
			// Show all, measured, then Default fields: back to the defaults.
			const fields = wrap.getByRole('button', { name: /^Fields/ });
			await fields.click();
			const menu = page.getByRole('group', { name: 'Fields shown in Results per pump' });
			await expect(menu).toBeVisible();
			await menu.getByRole('button', { name: 'Show all' }).click();
			await expect(menu.getByRole('button', { name: 'Show all' })).toHaveCount(0);
			await expect(
				wrap.getByRole('button', { name: 'Fields, Results per pump', exact: true })
			).toHaveCount(1);
			await page.keyboard.press('Escape');
			await expect(menu).toBeHidden();
			await settle(page, 500);
			const every = await wrap.evaluate(readPumpTable);
			console.log(
				`${where}: Results per pump by default ${shown.height} px high, ${shown.width} px wide (box ${shown.box.client}, holding ${shown.box.scroll}); every field ${every.height} px high, ${every.width} px wide (holding ${every.box.scroll})`
			);
			soft(every.headings, `every field, ${where}`).toHaveLength(all + 1);
			if (isMobile) {
				// A phone's list: shorter by the four fields' lines; never sideways.
				soft(shown.height, `the list's height by default, ${where}`).toBeLessThan(every.height);
				if (sizeOf(page) === '390x844') {
					soft(shown.height, `the list's budget by default, ${where}`).toBeLessThanOrEqual(
						PUMP_LIST_390[view]!
					);
				}
				soft(shown.box.scroll, `the list's box, ${where}`).toBe(shown.box.client);
			} else {
				soft(shown.width, `the table's width by default, ${where}`).toBeLessThan(every.width);
			}
			await fields.click();
			await menu.getByRole('button', { name: 'Default fields' }).click();
			await expect(menu.getByRole('button', { name: 'Default fields' })).toHaveCount(0);
			// It went as it was pressed: the focus on the first box, in the menu.
			await expect(menu.getByRole('checkbox').first()).toBeFocused();
			await page.keyboard.press('Escape');
			await expect(fieldsNamed(count)).toHaveCount(1);
			await noSidewaysScroll(page, where);
		}
		if (isMobile) {
			// A phone's "Sort by": the field chosen shows whole beside its direction and Fields, on
			// one line, whatever Fields' count says, at 390, 360 and 320 px, chosen there or by the
			// Summary's "Pumps, smallest first", which sorts by the ratio since item 4 (S6 review
			// TBL-4; review PUMPS-NITS-A2: the default count, "(7 of 10)", took 54 px from it and cut
			// "NPSH margin (m)" at 360 and 320 px).
			const cut: string[] = [];
			const select = wrap.getByRole('combobox', { name: 'Sort by, Results per pump' });
			const fields = wrap.getByRole('button', { name: /^Fields/ });
			const direction = wrap.getByRole('button', { name: /lowest first|highest first/ });
			const check = async (where: string) => {
				const m = await select.evaluate((el) => {
					const s = el as HTMLSelectElement;
					const css = getComputedStyle(s);
					const context = document.createElement('canvas').getContext('2d')!;
					context.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
					const text = s.selectedOptions[0]?.text ?? '';
					return {
						text,
						width: Math.ceil(context.measureText(text).width),
						room: Math.floor(
							s.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)
						)
					};
				});
				console.log(`${where}: "${m.text}" ${m.width} px in ${m.room - MENULIST_INNER}`);
				if (m.room - MENULIST_INNER < m.width) {
					cut.push(`${where}: "${m.text}" ${m.width} px in ${m.room - MENULIST_INNER}`);
				}
				if (!(await direction.count())) {
					cut.push(`${where}: "${m.text}" chosen, no sort`);
					return;
				}
				const tops = await Promise.all(
					[select, direction, fields].map(async (c) => (await c.boundingBox())!.y)
				);
				if (Math.max(...tops) - Math.min(...tops) > 2) {
					cut.push(`${where}: "${m.text}" chosen, Sort, its direction and Fields on ${tops}`);
				}
			};
			for (const size of [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]) {
				await page.setViewportSize(size);
				await settle(page, 1000);
				const where = `${view} at ${sizeOf(page)}`;
				const link = (await resultsView(page, 'Summary')).getByRole('button', {
					name: 'Pumps, smallest first'
				});
				if (view === 'condenser') await expect(link).toHaveCount(1);
				if (await link.count()) {
					await link.click();
					await expect(select).toHaveValue('npshMarginRatio');
					await check(`${where}, by the Summary's link`);
				} else {
					await resultsView(page, 'Pumps');
				}
				const options = (await select.locator('option').allInnerTexts()).filter(
					(o) => o !== 'Table order'
				);
				soft(options.length, `Sort by's fields, ${where}`).toBeGreaterThanOrEqual(5);
				for (const option of options) {
					await select.selectOption({ label: option });
					await check(where);
				}
				await select.selectOption({ label: 'Table order' });
				await expect(direction).toHaveCount(0);
			}
			soft(cut, `a field chosen cut short, or its line broken, ${view}`).toEqual([]);
		}
		if (view !== 'controlled') continue;
		// NPSHa's box checked: its column shown and counted, the menu axe clean with both its
		// buttons (Show all, Default fields); remembered after a reload; Default fields forgets it.
		const fields = wrap.getByRole('button', { name: /^Fields/ });
		await fields.click();
		const menu = page.getByRole('group', { name: 'Fields shown in Results per pump' });
		await menu.getByRole('checkbox', { name: /^NPSHa/ }).check();
		await expect(table.getByRole('columnheader', { name: /^NPSHa/ })).toHaveCount(1);
		await expect(menu.getByRole('button', { name: 'Default fields' })).toBeVisible();
		await expect(menu.getByRole('button', { name: 'Show all' })).toBeVisible();
		await page.keyboard.press('Escape');
		await expect(fieldsNamed('9 of 12')).toHaveCount(1);
		expect(
			await page.evaluate(() =>
				localStorage.getItem('opensolve-pipe:results-fields:Results per pump')
			)
		).toBe('{"hidden":[],"shown":["npshAvailable"]}');
		await axeClean(page, `${view} at ${sizeOf(page)}, NPSHa shown`);
		await page.reload();
		await solveConverged(page);
		tab = await pumpsTab(page);
		wrap = tab.locator('[data-pump-table]');
		await expect(fieldsNamed('9 of 12')).toHaveCount(1);
		await expect(
			wrap
				.getByRole('table', { name: 'Results per pump' })
				.getByRole('columnheader', { name: /^NPSHa/ })
		).toHaveCount(1);
		await wrap.getByRole('button', { name: /^Fields/ }).click();
		await page
			.getByRole('group', { name: 'Fields shown in Results per pump' })
			.getByRole('button', { name: 'Default fields' })
			.click();
		await page.keyboard.press('Escape');
		await expect(fieldsNamed('8 of 12')).toHaveCount(1);
		await expect(
			wrap
				.getByRole('table', { name: 'Results per pump' })
				.getByRole('columnheader', { name: /^NPSHa/ })
		).toHaveCount(0);
		expect(
			await page.evaluate(() =>
				localStorage.getItem('opensolve-pipe:results-fields:Results per pump')
			)
		).toBeNull();
	}
	await page.setViewportSize(viewport);
});

// ---- Nit 4: a pump that cavitates with no NPSH margin ratio (pumps-nits.md item 4) -------------

/**
 * The pump transfer example made to cavitate with no NPSH margin ratio, from made-up test inputs
 * (apps/api tests/unit/test_npsh_margin_ratio.py's VACUUM): its suction tank 5 m below the pump,
 * 0.5 m of water in it under 80 kPa of vacuum (gauge), so NPSHa is below zero; its discharge tank
 * at the pump's level, so the pump still runs; and NPSHr 0 at every flow, so the API gives no ratio
 * (PumpResult.npshMarginRatio needs NPSHr > 0) while the margin, NPSHa − 0, is negative and
 * CAVITATION is raised: a null ratio is no sign of a safe margin (the API review's A1/B1). Its one
 * scenario opens the suction tank to the air: NPSHa above zero and NPSHr still 0, so no ratio and
 * no cavitation, and nothing to say.
 */
function cavitatingTransfer(): Project {
	const project = pumpTransferExample();
	for (const c of project.components) {
		if (c.type !== 'reservoir') continue;
		if (c.id === 'R1') {
			Object.assign(c, { elevation: -5, liquidLevel: 0.5, surfacePressure: -80e3 });
		} else {
			c.elevation = 0;
		}
	}
	const curve = project.pumpLibrary[0]!;
	curve.npshrCurve = curve.npshrCurve!.map((point) => ({ ...point, npshr: 0 }));
	project.scenarios = [
		{
			id: 'S1',
			name: 'Suction tank open to the air',
			overrides: [{ kind: 'component', componentId: 'R1', field: 'surfacePressure', value: 0 }]
		}
	];
	return project;
}

/**
 * The NPSH margin ratio column's width at 1280 px where a cell holds a note (pumps-nits.md §11,
 * leftover L3), in px: from 640 px the note line wraps at an 11 rem floor (176 px) in a cell with
 * 8 px of padding on each side, 192 px; 313.8 px for the cue, unwrapped, on main 21230f0.
 */
const CUE_COLUMN = 192;

/**
 * Each NPSH margin ratio cell under `scope` that holds a note (a "—" line and a line of words):
 * its table, its width, the "—" line's text and whether it lies above the note, the note's lines
 * as drawn (its visible characters grouped by their top) each with whether it lies inside the
 * cell, and its trailing value and unit: the lines its characters are drawn on (one: never split
 * from its unit) and the `[data-value-unit]` spans with their white-space (pumps-nits.md §11,
 * leftover L3).
 */
function readNoteCells(scope: Element) {
	const out = [];
	for (const td of scope.querySelectorAll<HTMLElement>('td[data-label="NPSH margin ratio"]')) {
		const blocks = [...td.querySelectorAll<HTMLElement>(':scope > span.block')];
		if (blocks.length < 2) continue;
		const [dash, note] = blocks as [HTMLElement, HTMLElement];
		const cell = td.getBoundingClientRect();
		const chars: { ch: string; line: number; left: number; right: number }[] = [];
		let line = -1;
		let lastTop = -1e9;
		const walker = document.createTreeWalker(note, NodeFilter.SHOW_TEXT);
		for (let n = walker.nextNode(); n; n = walker.nextNode()) {
			if (n.parentElement!.closest('.sr-only')) continue;
			const t = n as Text;
			for (let i = 0; i < t.length; i++) {
				const r = document.createRange();
				r.setStart(t, i);
				r.setEnd(t, i + 1);
				const b = r.getBoundingClientRect();
				const ch = t.data[i]!;
				if (/\s/.test(ch) && b.width < 0.5) {
					// A space at a line's end: on the line it ends.
					chars.push({ ch, line: Math.max(line, 0), left: NaN, right: NaN });
					continue;
				}
				if (Math.abs(b.top - lastTop) > 3) line++;
				lastTop = b.top;
				chars.push({ ch, line, left: b.left, right: b.right });
			}
		}
		const lines: { text: string; inside: boolean }[] = [];
		for (const c of chars) {
			const l = (lines[c.line] ??= { text: '', inside: true });
			l.text += c.ch;
			if (!Number.isNaN(c.left)) {
				l.inside &&= c.left >= cell.left - 0.5 && c.right <= cell.right + 0.5;
			}
		}
		const text = chars.map((c) => c.ch).join('');
		const tail = /-?\d[\d.,]*\s+\S+\s*$/.exec(text);
		const tailLines = tail
			? new Set(
					chars
						.slice(tail.index)
						.filter((c) => !/\s/.test(c.ch))
						.map((c) => c.line)
				).size
			: null;
		out.push({
			table: (td.closest('table')?.querySelector('caption')?.textContent ?? '').trim(),
			row: (td.closest('tr')?.querySelector('th')?.textContent ?? '').replace(/\s+/g, ' ').trim(),
			width: Math.round(cell.width * 10) / 10,
			dash: (dash.textContent ?? '').trim(),
			dashAbove: dash.getBoundingClientRect().bottom <= note.getBoundingClientRect().top + 0.5,
			lines: lines.map((l) => ({ text: l.text.replace(/\s+/g, ' ').trim(), inside: l.inside })),
			tail: tail ? tail[0].trim() : null,
			tailLines,
			valueUnits: [...note.querySelectorAll<HTMLElement>('[data-value-unit]')].map((el) => ({
				text: (el.textContent ?? '').trim(),
				whiteSpace: getComputedStyle(el).whiteSpace
			}))
		});
	}
	return out;
}

/**
 * At 1280 px a note's column is CUE_COLUMN wide or less and its note two lines inside its cell
 * after the "—"; on a phone its trailing value is drawn on one line with its unit, in one
 * `[data-value-unit]` span that does not wrap (pumps-nits.md §11, leftover L3). `count` is how
 * many such cells `scope` holds.
 */
async function noteCellsChecked(scope: Locator, count: number, where: string) {
	const read = await scope.evaluate(readNoteCells);
	console.log(`notes, ${where}: ${JSON.stringify(read)}`);
	expect.soft(read.length, `cells with a note, ${where}`).toBe(count);
	const desktop = scope.page().viewportSize()!.width >= 1024;
	for (const c of read) {
		const what = `${c.row}'s note in ${c.table}, ${where}`;
		expect.soft(c.dash, `the "—" line, ${what}`).toBe('—');
		expect
			.soft(
				c.lines.every((l) => l.inside),
				`every line inside its cell, ${what}`
			)
			.toBe(true);
		expect.soft(c.tailLines, `the value on one line with its unit, ${what}`).toBe(1);
		expect
			.soft(c.valueUnits, `one unbreakable value and unit, ${what}`)
			.toEqual([{ text: c.tail, whiteSpace: 'nowrap' }]);
		if (desktop) {
			// A table's cell: the "—" above its note (a phone's list puts it beside, a pair).
			expect.soft(c.dashAbove, `the "—" above the note, ${what}`).toBe(true);
			expect.soft(c.width, `the column's width, ${what}`).toBeLessThanOrEqual(CUE_COLUMN);
			expect.soft(c.lines.length, `the note's lines, ${what}`).toBe(2);
		}
	}
}

/** A cell's or a value's lines as drawn, each squashed, empty ones left out. */
const linesOf = (text: string) =>
	text
		.split('\n')
		.map((line) => line.replace(/\s+/g, ' ').trim())
		.filter(Boolean);

/** Text with its runs of white space as one space, trimmed. */
const squashText = (text: string) => text.replace(/\s+/g, ' ').trim();

/** `text` as a regular expression that matches it literally. */
const literal = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** A Compare card's case names' least width on a phone, 6 rem (review LO-OWNER-3). */
const COMPARE_NAME_MIN = 96;

/**
 * Compare cases' narrow cards (CompareView.svelte, below 28 rem): each card's title, its case
 * names' widths, the lines of its values that end outside the card's content box, the note
 * values split from their units (`[data-value-unit]` on two lines) and those spans' words.
 */
function readCompareCards(region: Element) {
	const squash = (s: string | null | undefined) => (s ?? '').replace(/\s+/g, ' ').trim();
	return [...region.querySelectorAll('section.card')]
		.filter((card) => card.getBoundingClientRect().width > 1)
		.map((card) => {
			const box = card.getBoundingClientRect();
			const css = getComputedStyle(card);
			const inner = {
				left: box.left + parseFloat(css.paddingLeft),
				right: box.right - parseFloat(css.paddingRight)
			};
			const outside: string[] = [];
			for (const dd of card.querySelectorAll('dd')) {
				// Its words as drawn: a visually hidden span's text keeps its width past its 1 px box.
				const walker = document.createTreeWalker(dd, NodeFilter.SHOW_TEXT);
				const rects: DOMRect[] = [];
				for (let n = walker.nextNode(); n; n = walker.nextNode()) {
					if (!n.textContent?.trim() || n.parentElement?.closest('.sr-only')) continue;
					const range = document.createRange();
					range.selectNodeContents(n);
					rects.push(...range.getClientRects());
				}
				for (const r of rects) {
					if (r.width > 0.5 && (r.left < inner.left - 0.5 || r.right > inner.right + 0.5))
						outside.push(
							`"${squash(dd.textContent).slice(0, 50)}" ${r.left.toFixed(1)} to ${r.right.toFixed(1)}`
						);
				}
			}
			const units = [...card.querySelectorAll<HTMLElement>('dd [data-value-unit]')];
			return {
				title: squash(card.querySelector('h4')?.textContent),
				names: [...card.querySelectorAll('dt')].map((dt) => ({
					text: squash(dt.textContent).slice(0, 40),
					width: dt.getBoundingClientRect().width
				})),
				outside,
				split: units
					.filter((u) => {
						const range = document.createRange();
						range.selectNodeContents(u);
						const tops = new Set(
							[...range.getClientRects()].filter((r) => r.width > 0.5).map((r) => Math.round(r.top))
						);
						return tops.size > 1;
					})
					.map((u) => `"${squash(u.textContent)}"`),
				units: units.map((u) => squash(u.textContent))
			};
		});
}

test('Nits item 4: a pump that cavitates with no NPSH margin ratio (NPSHr 0) says so, with its NPSH margin, wherever the ratio stands in for the margin: Results per pump, the Summary, Build’s result strip and Compare, on screen and axe clean at 1280, 390 and 320 px; one with NPSHr 0 that does not cavitate gives its NPSH margin in the same places (pumps-nits.md item 4, §11 leftover L1; the API review’s A1/B1)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	const counter = solveCounter(page);
	await open(page, cavitatingTransfer());
	const solved = await solveConverged(page);
	// The API's answer: running, NPSHr 0, the margin (NPSHa − 0) below zero, no ratio, CAVITATION.
	const p1 = solved.pumpResults.P1!;
	expect(p1.status).toBe('running');
	expect(p1.npshRequired).toBe(0);
	expect(p1.npshMargin).toBe(p1.npshAvailable);
	expect(p1.npshMargin!).toBeLessThan(0);
	expect(p1.npshMarginRatio).toBeNull();
	expect(solved.flags.filter((f) => f.code === 'CAVITATION').map((f) => f.componentId)).toEqual([
		'P1'
	]);
	// The words, with the margin in m as the API gives it to 4 significant figures (between −10 and
	// −1 m it has two decimals or more, so none is padded).
	expect(p1.npshMargin!).toBeGreaterThan(-10);
	expect(p1.npshMargin!).toBeLessThan(-1);
	const cue = `Cavitates (NPSHr 0): NPSH margin ${sig4(p1.npshMargin!)} m`;
	// The scenario solved too: open to the air, no ratio and a margin of zero or more.
	const answered = page.waitForResponse(
		(r) =>
			r.url().endsWith('/api/v1/solve') &&
			(r.request().postDataJSON() as { scenarioId?: string }).scenarioId === 'S1'
	);
	await solveAll(page, counter, 1);
	const open1 = (await (await answered).json()).solvedState.pumpResults.P1;
	expect(open1.npshRequired).toBe(0);
	expect(open1.npshMargin).toBeGreaterThanOrEqual(0);
	expect(open1.npshMarginRatio).toBeNull();
	// Its words (pumps-nits.md §11, leftover L1): the margin in m as the API gives it to 4
	// significant figures (between 1 and 10 m it has three decimals, so none is padded).
	expect(open1.npshMargin).toBeGreaterThan(1);
	expect(open1.npshMargin).toBeLessThan(10);
	const note = `NPSHr 0: NPSH margin ${sig4(open1.npshMargin)} m`;
	const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
	const axeResults = async (where: string) => {
		const scan = await new AxeBuilder({ page })
			.include('section[aria-label="Results"]')
			.withTags(AXE_TAGS)
			.analyze();
		expect
			.soft(
				scan.violations.map((v) => `${v.id} (${v.nodes.length})`),
				`axe, ${where}`
			)
			.toEqual([]);
	};

	for (const size of sizes) {
		await page.setViewportSize(size);
		const where = `at ${sizeOf(page)}`;

		// Results per pump: two lines, "—" (no value, so the row sorts with those that have none)
		// and then the words; drawn on a phone too, where only a bare "—" is left out of a row.
		const tab = await pumpsTab(page);
		await settle(page, 1000);
		const cell = tab
			.getByRole('table', { name: 'Results per pump' })
			.locator('td[data-label="NPSH margin ratio"]');
		await expect(cell).toHaveCount(1);
		expect(linesOf(await cell.innerText()), `the ratio's cell, ${where}`).toEqual(['—', cue]);
		expect(await seenBox(cell), `the ratio's cell on screen, ${where}`).toBe(true);
		expect(
			await seenLine(cell.getByText(cue, { exact: true })),
			`the words on screen, ${where}`
		).toBe(true);
		// pumps-nits.md §11, leftover L3: from 640 px the cue wraps at CUE_COLUMN, its value never
		// split from its unit.
		await noteCellsChecked(tab.getByRole('table', { name: 'Results per pump' }), 1, where);
		await noSidewaysScroll(page, `Results per pump, ${where}`);
		await axeClean(page, `the cavitating pump, ${where}`);

		// The Summary: the words in the ratio's place in the pump's line; and the smallest ratio
		// that pump's, its NPSHa ÷ NPSHr tending to −∞, named with the same words in place of a
		// number (review E-0-1, E-1-1: on main 407dbc4 "Smallest NPSH margin" named it).
		const summary = await resultsView(page, 'Summary');
		const line = summary.getByRole('region', { name: 'Pumps' }).getByRole('listitem');
		await expect(line).toHaveCount(1);
		expect(squashText(await line.innerText()), `the Summary's line, ${where}`).toMatch(
			new RegExp(`^Transfer pump [\\d.]+ L/s at [\\d.]+ m · ${literal(cue)}$`)
		);
		expect(await seenLine(line), `the Summary's line on screen, ${where}`).toBe(true);
		const extremes = summary.getByRole('region', { name: 'Extremes' });
		const npshTerm = extremes.getByRole('term').filter({ hasText: /NPSH/ });
		await expect(npshTerm).toHaveCount(1);
		await expect(npshTerm).toHaveText('Smallest NPSH margin ratio');
		const npshEntry = extremes
			.locator('dl > div')
			.filter({ has: page.getByRole('term').filter({ hasText: /NPSH/ }) });
		await expect(npshEntry).toHaveCount(1);
		expect(
			squashText(await npshEntry.getByRole('definition').innerText()),
			`the Summary's smallest ratio, ${where}`
		).toBe(`${cue} Transfer pump`);
		expect(
			await seenLine(npshEntry.getByText(cue, { exact: true })),
			`the extreme's words on screen, ${where}`
		).toBe(true);
		await expect(
			npshEntry.getByRole('button', { name: 'Transfer pump', exact: true })
		).toBeVisible();
		await noSidewaysScroll(page, `the Summary, ${where}`);
		await axeResults(`the Summary, ${where}`);

		// Build's result strip: the pump's NPSH reading, the same two lines as its cell.
		await showPane(page, 'Build');
		await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
		await page
			.getByRole('dialog', { name: 'Jump to a component' })
			.getByRole('button', { name: /^Transfer pump/ })
			.click();
		await expect(buildPane(page).getByRole('heading', { level: 2 })).toHaveText('Transfer pump');
		const strip = buildPane(page)
			.getByRole('group', { name: /^Last solve/ })
			.first();
		const reading = strip
			.locator('dl > div')
			.filter({ has: page.locator('dt', { hasText: /^NPSH margin ratio$/ }) });
		await expect(reading).toHaveCount(1);
		expect(linesOf(await reading.locator('dd').innerText()), `the strip, ${where}`).toEqual([
			'—',
			cue
		]);
		expect(
			await seenLine(reading.getByText(cue, { exact: true })),
			`the strip's words on screen, ${where}`
		).toBe(true);
		await expect(strip.locator('dt').filter({ hasText: /^NPSH margin\s\(m\)$/ })).toHaveCount(0);
		expect(
			await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
			`the page's width, Build, ${where}`
		).toBe(true);

		// Compare: the ratio's default row, the base case's cell "—" with the words as its note and
		// its invalid mark; the scenario's a bare "—", since its pump does not cavitate.
		await showPane(page, 'Results');
		await resultsPane(page).getByRole('tab', { name: 'Compare cases' }).click();
		const compare = resultsPane(page).getByRole('region', { name: 'Compare cases' });
		const cells =
			size.width >= 1024
				? compare
						.getByRole('table', { name: 'Results by case' })
						.getByRole('row')
						.filter({
							has: page.getByRole('rowheader', {
								name: 'Transfer pump · NPSH margin ratio',
								exact: true
							})
						})
						.getByRole('cell')
				: compare
						.getByRole('region', { name: 'Transfer pump · NPSH margin ratio', exact: true })
						.getByRole('definition');
		await expect(cells).toHaveCount(2);
		// Its invalid mark: an icon and, for screen readers, "physically invalid:".
		await expect(cells.nth(0)).toContainText('physically invalid:');
		expect(
			linesOf(await cells.nth(0).innerText())
				.map((l) => l.replace(/^physically invalid:\s*/, ''))
				.filter(Boolean),
			`Compare's base case, ${where}`
		).toEqual(['—', cue]);
		expect(
			await seenLine(cells.nth(0).getByText(cue, { exact: true })),
			`Compare's words on screen, ${where}`
		).toBe(true);
		// Moved (pumps-nits.md §11, leftover L1): the scenario's cell, a bare "—" before, now "—"
		// and its margin, on screen.
		expect(linesOf(await cells.nth(1).innerText()), `Compare's scenario, ${where}`).toEqual([
			'—',
			note
		]);
		expect(
			await seenLine(cells.nth(1).getByText(note, { exact: true })),
			`Compare's scenario's words on screen, ${where}`
		).toBe(true);
		await expect(cells.nth(1)).not.toContainText('physically invalid:');
		// Review LO-OWNER-3: on a phone each card's case names keep 6 rem at least, its values' notes
		// wrapping beside them, a note's value never apart from its unit. Before, the value column
		// took its note's one line and left a name 10.7 px at 320 (one letter a line), in this card
		// and in "Network · Highest velocity" with its pipe's ends under the value (as on main).
		if (size.width < 1024) {
			const cards = await compare.evaluate(readCompareCards);
			console.log(`Compare's cards, ${where}: ${JSON.stringify(cards)}`);
			expect.soft(cards.length, `Compare's cards, ${where}`).toBeGreaterThan(1);
			expect
				.soft(
					cards.flatMap((c) =>
						c.names
							.filter((n) => n.width < COMPARE_NAME_MIN - 0.5)
							.map((n) => `"${c.title}": "${n.text}" ${n.width.toFixed(1)} px`)
					),
					`case names narrower than ${COMPARE_NAME_MIN} px in Compare's cards, ${where}`
				)
				.toEqual([]);
			expect
				.soft(
					cards.flatMap((c) => c.outside.map((o) => `"${c.title}": ${o}`)),
					`values outside their card, ${where}`
				)
				.toEqual([]);
			expect
				.soft(
					cards.flatMap((c) => c.split.map((s) => `"${c.title}": ${s}`)),
					`a note's value apart from its unit, ${where}`
				)
				.toEqual([]);
			const ratio = cards.find((c) => c.title === 'Transfer pump · NPSH margin ratio');
			expect
				.soft(ratio?.units, `the ratio card's notes' values and units, ${where}`)
				.toEqual([cue.replace(/^.* (\S+ m)$/, '$1'), note.replace(/^.* (\S+ m)$/, '$1')]);
		}
		// Compare has no results view row, so no Results pane scroller of its own: the page's width.
		expect(
			await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
			`the page's width, Compare, ${where}`
		).toBe(true);
		await axeResults(`Compare, ${where}`);
		// Back to the case's results.
		await resultsPane(page)
			.getByRole('tablist', { name: 'Results of' })
			.getByRole('tab')
			.first()
			.click();
	}

	// The scenario shown (pumps-nits.md §11, leftover L1): the pump with NPSHr 0 that does not
	// cavitate gives its margin wherever the ratio stands: Results per pump's two lines, the
	// Summary's line and its extreme, and Build's strip. Before, a bare "—", left out of a phone's
	// row, the Summary's line and the strip, and no NPSH extreme.
	await chooseCase(page, 'Suction tank open to the air (1 change)');
	for (const size of sizes) {
		await page.setViewportSize(size);
		const where = `with the scenario shown, at ${sizeOf(page)}`;
		const tab = await pumpsTab(page);
		await settle(page, 1000);
		const cell = tab
			.getByRole('table', { name: 'Results per pump' })
			.locator('td[data-label="NPSH margin ratio"]');
		await expect(cell).toHaveCount(1);
		expect(linesOf(await cell.innerText()), `the ratio's cell, ${where}`).toEqual(['—', note]);
		expect(await seenBox(cell), `the ratio's cell on screen, ${where}`).toBe(true);
		expect(
			await seenLine(cell.getByText(note, { exact: true })),
			`the words on screen, ${where}`
		).toBe(true);
		await noteCellsChecked(tab.getByRole('table', { name: 'Results per pump' }), 1, where);
		await noSidewaysScroll(page, `Results per pump, ${where}`);
		await axeClean(page, `the pump with NPSHr 0, ${where}`);

		const summary = await resultsView(page, 'Summary');
		const line = summary.getByRole('region', { name: 'Pumps' }).getByRole('listitem');
		await expect(line).toHaveCount(1);
		expect(squashText(await line.innerText()), `the Summary's line, ${where}`).toMatch(
			new RegExp(`^Transfer pump [\\d.]+ L/s at [\\d.]+ m · ${literal(note)}$`)
		);
		expect(await seenLine(line), `the Summary's line on screen, ${where}`).toBe(true);
		const extremes = summary.getByRole('region', { name: 'Extremes' });
		const npshEntry = extremes
			.locator('dl > div')
			.filter({ has: page.getByRole('term').filter({ hasText: /NPSH/ }) });
		await expect(npshEntry).toHaveCount(1);
		await expect(npshEntry.getByRole('term')).toHaveText('Smallest NPSH margin ratio');
		expect(
			squashText(await npshEntry.getByRole('definition').innerText()),
			`the Summary's smallest ratio, ${where}`
		).toBe(`${note} Transfer pump`);
		expect(
			await seenLine(npshEntry.getByText(note, { exact: true })),
			`the extreme's words on screen, ${where}`
		).toBe(true);
		await noSidewaysScroll(page, `the Summary, ${where}`);
		await axeResults(`the Summary, ${where}`);

		await showPane(page, 'Build');
		await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
		await page
			.getByRole('dialog', { name: 'Jump to a component' })
			.getByRole('button', { name: /^Transfer pump/ })
			.click();
		await expect(buildPane(page).getByRole('heading', { level: 2 })).toHaveText('Transfer pump');
		const strip = buildPane(page)
			.getByRole('group', { name: /^Last solve/ })
			.first();
		const terms = strip.locator('dl > div > dt');
		await expect(terms).toHaveCount(4);
		await expect(terms.nth(3)).toHaveText(/^NPSH margin ratio$/);
		const reading = strip.locator('dl > div').nth(3);
		expect(linesOf(await reading.locator('dd').innerText()), `the strip, ${where}`).toEqual([
			'—',
			note
		]);
		expect(
			await seenLine(reading.getByText(note, { exact: true })),
			`the strip's words on screen, ${where}`
		).toBe(true);
		expect(
			await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
			`the page's width, Build, ${where}`
		).toBe(true);
		await showPane(page, 'Results');
	}
	await page.setViewportSize(viewport);
});

// ---- Open defect P1: the base case's system curve beside its one scenario's ---------------------

test('open defect P1: shown on the one scenario, the base case the only other case, “Also show the other cases’ system curves” asks for the base case’s curve on the grid of the curve shown and names it in the canvas’s legend (proposals/open-defects.md P1; pumps-nits.md §11.7, §11.10)', async ({
	page,
	isMobile
}) => {
	test.skip(isMobile, 'at 1280×800 the legend names each case’s curve; a phone’s gathers them');
	test.setTimeout(240_000);
	// Every system curve asked for, and the range each case's own curve (no grid sent) came back on.
	const sent: { scenarioId: string | null; flowMin: number; flowMax: number | null }[] = [];
	const own = new Map<string, { flowMin: number; flowMax: number }>();
	page.on('request', (r) => {
		if (!r.url().endsWith('/api/v1/system-curve') || r.method() !== 'POST') return;
		const body = r.postDataJSON() as SystemCurveRequest;
		sent.push({
			scenarioId: body.scenarioId ?? null,
			flowMin: body.flowMin ?? 0,
			flowMax: body.flowMax ?? null
		});
	});
	page.on('response', async (r) => {
		if (!r.url().endsWith('/api/v1/system-curve') || !r.ok()) return;
		const body = r.request().postDataJSON() as SystemCurveRequest;
		if (body.flowMax !== null && body.flowMax !== undefined) return;
		try {
			const { flowRange } = (await r.json()) as SystemCurveResponse;
			own.set(body.scenarioId ?? '', { flowMin: flowRange.min, flowMax: flowRange.max });
		} catch {
			// The page closed first: nothing more is read.
		}
	});
	const counter = solveCounter(page);
	await open(page, cavitatingTransfer());
	await solveAll(page, counter, 2);
	await chooseCase(page, 'Suction tank open to the air (1 change)');
	const tab = await pumpsTab(page);
	await settle(page);
	await expect.poll(() => own.has('S1'), { timeout: 60_000 }).toBe(true);
	const grid = own.get('S1')!;
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	const curves = figure.getByRole('checkbox', { name: "Also show the other cases' system curves" });
	await expect(curves).not.toBeChecked();
	const from = sent.length;
	await curves.check();
	// The base case's curve asked for, no scenarioId, on the grid of the scenario's curve shown.
	await expect
		.poll(
			() =>
				sent
					.slice(from)
					.filter((s) => s.scenarioId === null)
					.map(({ flowMin, flowMax }) => ({ flowMin, flowMax })),
			{ timeout: 60_000 }
		)
		.toEqual([grid]);
	await settle(page);
	// And drawn: its entry in the canvas's legend, not struck through.
	await expect
		.poll(
			async () =>
				(await page.evaluate(readPumpLegend))?.entries
					.filter((e) => !e.hidden)
					.map((e) => e.text) ?? [],
			{ timeout: 30_000 }
		)
		.toContain('System curve, Base case');
});

/**
 * The one-off with its pumps cavitating with no ratio in every case where they run: R1 5 m below
 * the pumps under −80 kPa, water's vapor pressure 2,339 Pa, and NPSHr 0 at every point of each
 * curve (pumps-nits.md §11, leftover L3; design B's probe).
 */
function cavitatingOneOff(): Project {
	const project = projectOf('one-off');
	for (const c of project.components) {
		if (c.type === 'reservoir' && c.id === 'R1') {
			Object.assign(c, { elevation: -5, liquidLevel: 0.5, surfacePressure: -80e3 });
		}
	}
	if (project.fluid.kind === 'custom') project.fluid.vaporPressure = 2339;
	for (const curve of project.pumpLibrary) {
		if (curve.npshrCurve) curve.npshrCurve = curve.npshrCurve.map((p) => ({ ...p, npshr: 0 }));
	}
	return project;
}

/**
 * Each red octagon in a table's cells (a physically invalid value's mark, §5.2, or an invalid
 * flag's in a flag line), against the first line of the words after it in its line (a note's
 * line, `data-cell-note`, or else its cell): its vertical middle and that line's box, the sr-only
 * "physically invalid:" left out (review LO-CODE-1, LO-OWNER-2).
 */
function readOctagons(table: Element) {
	return [...table.querySelectorAll('td svg.text-red-700')].map((svg) => {
		const icon = svg.getBoundingClientRect();
		const td = svg.closest('td')!;
		const line = svg.closest('[data-cell-note]') ?? td;
		const walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
		let first: DOMRect | null = null;
		let words = '';
		for (let n = walker.nextNode(); n; n = walker.nextNode()) {
			if (!n.textContent?.trim() || n.parentElement?.closest('.sr-only')) continue;
			// After the octagon in the document's order.
			if (!(svg.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
			const range = document.createRange();
			range.selectNodeContents(n);
			first = [...range.getClientRects()].find((r) => r.width > 0.5) ?? null;
			break;
		}
		const shown = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
		for (let n = shown.nextNode(); n; n = shown.nextNode())
			if (!n.parentElement?.closest('.sr-only')) words += n.textContent ?? '';
		return {
			cell: `${td.dataset.label ?? 'a flag line'}: ${words.replace(/\s+/g, ' ').trim().slice(0, 50)}`,
			middle: (icon.top + icon.bottom) / 2,
			line: first ? { top: first.top, bottom: first.bottom } : null,
			lines: Math.round(line.getBoundingClientRect().height / 20)
		};
	});
}

test('Leftover L3: from 640 px a cavitation cue wraps in its numeric cell at an 11 rem floor, the column CUE_COLUMN wide, in Results per pump, the group table and Running combinations; on a phone its value never starts a line without its unit; the trace’s grid untouched (pumps-nits.md §11, leftover L3)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const viewport = page.viewportSize()!;
	const counter = solveCounter(page);
	await open(page, cavitatingOneOff());
	await solveAll(page, counter, 5);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const sizes = isMobile
		? [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]
		: [viewport];
	const combinations = card.getByRole('table', { name: 'Running combinations', exact: true });
	/**
	 * Review LO-CODE-1, LO-OWNER-2: each octagon in Running combinations beside the first line of
	 * its words, the cue's three marked notes among them (at e684679 the cue's wrap centred the
	 * octagon on the two-line block, between its lines, from 640 px; on a phone between them or by
	 * the second of three since slice E); and every marked value on its row's line (EXT-2).
	 */
	const octagonsChecked = async (where: string) => {
		const octagons = await combinations.evaluate(readOctagons);
		console.log(`octagons, ${where}: ${JSON.stringify(octagons)}`);
		const notes = octagons.filter((o) => o.cell.startsWith('NPSH margin ratio:'));
		expect.soft(notes.length, `the cue's marked notes, ${where}`).toBe(3);
		expect
			.soft(
				octagons
					.filter((o) => !o.line || o.middle < o.line.top - 1 || o.middle > o.line.bottom + 1)
					.map(
						(o) =>
							`"${o.cell}": the octagon's middle ${o.middle.toFixed(1)}, its first line ${o.line ? `${o.line.top.toFixed(1)} to ${o.line.bottom.toFixed(1)}` : 'none'}`
					),
				`octagons off their words' first line, ${where}`
			)
			.toEqual([]);
		const read = await page.evaluate(readCombinationsTable);
		expect.soft(read?.offLine, `Running combinations' values off their line, ${where}`).toEqual([]);
		expect
			.soft(read?.pillsOffLine, `Running combinations' status pills off their line, ${where}`)
			.toEqual([]);
	};
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the cavitating one-off at ${sizeOf(page)}`;
		// Pump PA cavitates wherever it runs: the base case, Pump PB off and the higher tank;
		// Pump PB keeps a ratio.
		await noteCellsChecked(tab.getByRole('table', { name: 'Results per pump' }), 1, where);
		await noteCellsChecked(card.locator('[data-group-table] table'), 1, where);
		await noteCellsChecked(combinations, 3, where);
		await octagonsChecked(where);
		await noSidewaysScroll(page, where);
	}
	if (!isMobile) {
		// 1024 px: the cue wraps as at 1280 (the octagon's fault measured there too).
		await page.setViewportSize({ width: 1024, height: 768 });
		await settle(page, 1000);
		await octagonsChecked(`the cavitating one-off at ${sizeOf(page)}`);
	}
	await page.setViewportSize(viewport);
	if (isMobile) return;
	// The trace (a pin, critique CR-ENG-1): its grid of values takes no floor; the cavitating
	// transfer pump made flow-controlled, its trace open beside the results.
	const project = cavitatingTransfer();
	Object.assign(
		project.components.find((c) => c.id === 'P1')!,
		{
			control: { mode: 'flow', setpoint: 0.012, minSpeed: 0.5 }
		}
	);
	await open(page, project);
	await solveConverged(page);
	for (const size of [
		{ width: 1280, height: 800 },
		{ width: 1024, height: 768 }
	]) {
		await page.setViewportSize(size);
		const pumps = await pumpsTab(page);
		await settle(page, 800);
		await pumps
			.getByRole('table', { name: 'Results per pump' })
			.getByRole('button', { name: /^Transfer pump/ })
			.click();
		const trace = traceOf(page, 'Transfer pump');
		await expect(trace).toBeVisible();
		const read = await trace.evaluate((el) => {
			const scroller = el.querySelector<HTMLElement>('.overflow-y-auto')!;
			const dd = [...el.querySelectorAll('dt')].find(
				(dt) => (dt.textContent ?? '').replace(/\s+/g, ' ').trim() === 'NPSH margin ratio'
			)?.nextElementSibling as HTMLElement | undefined;
			const item = dd?.parentElement?.getBoundingClientRect();
			const range = document.createRange();
			if (dd) range.selectNodeContents(dd);
			const right = Math.max(...[...range.getClientRects()].map((r) => r.right));
			return {
				scroll: scroller.scrollWidth,
				client: scroller.clientWidth,
				text: (dd?.textContent ?? '').replace(/\s+/g, ' ').trim(),
				inside: !!item && right <= item.right + 0.5
			};
		});
		const where = `the trace at ${sizeOf(page)}`;
		expect.soft(read.text, `the ratio's words, ${where}`).toMatch(/^—\s?Cavitates \(NPSHr 0\)/);
		expect.soft(read.scroll, `the trace's scroller, ${where}`).toBeLessThanOrEqual(read.client);
		expect.soft(read.inside, `the cue inside its grid cell, ${where}`).toBe(true);
		await trace.getByRole('button', { name: 'Close', exact: true }).click();
		await expect(traceOf(page, 'Transfer pump')).toBeHidden();
	}
	await page.setViewportSize(viewport);
});

// ---- Nit 5, slice 5b: one number per case (pumps-nits.md item 5) -------------------------------

/**
 * Every place on the Pumps tab that lists cases, each case as it is drawn there (owner,
 * 2026-11-12, nit 5: "I don't like the use of special characters to designate pumps and groups";
 * Q2 "By list place"; docs/proposals/pumps-nits.md item 5, rule 4): its words beside its CaseTag
 * and the number in the tag's box. For the two case lists and the ring list, the box's reserved
 * column (2.5 rem), whether the box sits inside it, where the name starts and, in the lists, how
 * far the box's middle is from its checkbox's. For the pump chart's "Cases on the chart", its
 * height and each name inside it (names moved 24 px right, from a 1 rem column, at 320 px too).
 */
function readCaseNumbers() {
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const tenth = (n: number) => Math.round(n * 10) / 10;
	const panel = document.querySelector('[role="tabpanel"][id$="-panel-pumps"]')!;
	const figure = [...panel.querySelectorAll('figure')].find((f) =>
		squash(f.querySelector(':scope > figcaption')?.textContent).startsWith('Pump and system curves')
	);
	const card = panel.querySelector('[data-pumps-together]');
	/** The box seen: the tag itself for "Base" (aria-hidden whole), else its aria-hidden child. */
	const boxOf = (el: Element | null | undefined) => {
		const tag = el?.querySelector('[data-case-tag]');
		if (!tag) return null;
		return tag.getAttribute('aria-hidden') === 'true'
			? tag
			: tag.querySelector(':scope > [aria-hidden="true"]');
	};
	const beside = (el: Element) => {
		const copy = el.cloneNode(true) as Element;
		for (const tag of copy.querySelectorAll('[data-case-tag]')) tag.remove();
		return squash(copy.textContent);
	};
	/** Its box's column: the element that holds the tag (`w-10`, 2.5 rem), and the box in it. */
	const column = (el: Element) => {
		const box = boxOf(el);
		const held = el.querySelector('[data-case-tag]')?.parentElement ?? null;
		if (!box || !held) return { width: null, inside: false };
		const b = box.getBoundingClientRect();
		const c = held.getBoundingClientRect();
		return {
			width: tenth(c.width),
			inside: b.left >= c.left - 0.5 && b.right <= c.right + 0.5 && b.width > 1
		};
	};
	const fieldset = (scope: Element | null | undefined, legend: string) =>
		[...(scope?.querySelectorAll('fieldset') ?? [])].find(
			(f) => squash(f.querySelector(':scope > legend')?.textContent) === legend
		) ?? null;
	const list = (set: HTMLFieldSetElement | null) =>
		set
			? {
					shown: (() => {
						const tag = set.querySelector(':scope > div > span');
						return tag ? { name: beside(tag), tag: squash(boxOf(tag)?.textContent) } : null;
					})(),
					entries: [...set.querySelectorAll('label')].map((label) => {
						const input = label.querySelector('input')!.getBoundingClientRect();
						const name = label.querySelector('span.min-w-0');
						const box = boxOf(label)?.getBoundingClientRect();
						const n = name?.getBoundingClientRect();
						// An off case's note under it (the pump chart's list): where its words start.
						const note = label.nextElementSibling;
						const range = document.createRange();
						if (note?.tagName === 'P') range.selectNodeContents(note);
						const noteAt = note?.tagName === 'P' ? range.getClientRects()[0] : undefined;
						return {
							name: squash(name?.textContent),
							tag: squash(boxOf(label)?.textContent) || null,
							column: column(label),
							// From the checkbox's right edge to the name's start: its gap, the column, a gap.
							nameFrom: n ? tenth(n.left - input.right) : null,
							// The box's middle against its checkbox's (a box set level with it).
							level: box
								? tenth((box.top + box.bottom) / 2 - (input.top + input.bottom) / 2)
								: null,
							nameInside: !!n && n.right <= set.getBoundingClientRect().right + 0.5,
							// Its off note's words from its name's start (none: null).
							noteFromName: noteAt && n ? tenth(noteAt.left - n.left) : null,
							nameWhole: !!name && name.scrollWidth <= name.clientWidth + 1
						};
					}),
					height: Math.round(set.getBoundingClientRect().height)
				}
			: null;
	const ringList = card?.querySelector('[data-group-rings] ul');
	const tableNamed = (scope: Element | null | undefined, caption: string) =>
		[...(scope?.querySelectorAll('table') ?? [])].find(
			(t) =>
				squash(t.querySelector('caption')?.textContent) === caption ||
				t.getAttribute('aria-label') === caption
		) ?? null;
	const rowHeaders = (table: HTMLTableElement | null) =>
		table
			? [...table.querySelectorAll('tbody th')].map((th) => ({
					name: beside(th),
					tag: squash(boxOf(th)?.textContent) || null,
					column: column(th)
				}))
			: null;
	return {
		pumpList: list(fieldset(figure, 'Cases on the chart')),
		cardList: list(fieldset(card, 'Cases on this chart')),
		rings: ringList
			? [...ringList.querySelectorAll(':scope > li')].map((li) => {
					const words = li.querySelector('span.min-w-0');
					return {
						name: squash(li.querySelector('.font-medium')?.textContent),
						tag: squash(boxOf(li)?.textContent) || null,
						column: column(li),
						nameFrom: words
							? tenth(words.getBoundingClientRect().left - li.getBoundingClientRect().left)
							: null
					};
				})
			: null,
		byCase: rowHeaders(tableNamed(figure, 'Operating points by case')),
		duties: rowHeaders(tableNamed(card, "Other cases' station duties"))
	};
}

test('Nit 5, slice 5b: one number per case in the one-off, the same in both charts’ lists, the ring list and both data tables, kept over an untick; each in a 2.5 rem box column; nothing sideways; axe clean (pumps-nits.md item 5, rule 4)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(360_000);
	const soft = expect.configure({ soft: true });
	await oneOff(page);
	const tab = await pumpsTab(page);
	const figure = await pumpFigure(page);
	// The fixture's scenarios in the Scenarios list's order (pump-groups-input.json): each case's
	// number its place there, the base case "Base" (Q2 "By list place").
	const CASES = [
		{ name: 'Pump PA off', tag: '1' },
		{ name: 'Pump PB off', tag: '2' },
		{ name: 'Delivery tank 5 m higher', tag: '3' },
		{ name: 'Both pumps off', tag: '4' }
	];
	// Every case in every place: on the pump chart Pump PA's off cases take a slot only while the
	// other cases' system curves are on (§9 S8 Slots); on the card the station duties drawn; both
	// data tables shown.
	await figure.getByRole('checkbox', { name: "Also show the other cases' system curves" }).check();
	await settle(page);
	const card = await openCard(page, tab);
	await card.getByRole('checkbox', { name: "Also show the other cases' station duties" }).check();
	const ringList = card.getByRole('list', {
		name: 'Other cases on the chart (slate rings, each tagged with its case number):'
	});
	await expect(ringList.getByRole('listitem')).toHaveCount(4, { timeout: 120_000 });
	await settle(page);
	await figure.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	await card.getByRole('button', { name: 'Show data table of the group chart' }).click();
	await settle(page);
	const pumpCases = figure.getByRole('group', { name: 'Cases on the chart' });
	const cardCases = card.getByRole('group', { name: 'Cases on this chart' });
	const byCase = figure.getByRole('table', { name: 'Operating points by case' });
	const duties = card.getByRole('table', { name: "Other cases' station duties" });

	// Each case found by its number's words, once in each place (WCAG 2.5.3: the box's number is
	// heard before the name the checkbox shows).
	for (const { name, tag } of CASES) {
		const said = `Case ${tag}: ${name}`;
		await expect(pumpCases.getByRole('checkbox', { name: said, exact: true })).toHaveCount(1);
		await expect(cardCases.getByRole('checkbox', { name: said, exact: true })).toHaveCount(1);
		await expect(byCase.getByRole('rowheader', { name: said, exact: true })).toHaveCount(1);
		await expect(duties.getByRole('rowheader', { name: said, exact: true })).toHaveCount(1);
		await expect(ringList.getByRole('listitem').filter({ hasText: name })).toHaveCount(1);
		await expect(caseTagBoxes(ringList.getByRole('listitem').filter({ hasText: name }))).toHaveText(
			tag
		);
	}

	const pick = (entries: { name: string; tag: string | null }[] | null | undefined) =>
		entries?.map(({ name, tag }) => ({ name, tag })) ?? null;
	const viewport = page.viewportSize()!;
	const sizes = isMobile ? [viewport, { width: 320, height: 640 }] : [viewport];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the one-off at ${sizeOf(page)}`;
		const m = await page.evaluate(readCaseNumbers);
		// One number per case, the same everywhere, every list and table in number order: the two
		// case lists (the case shown first, "Base"), the ring list, and both data tables.
		soft(m.pumpList?.shown, `"Cases on the chart": the case shown, ${where}`).toEqual({
			name: 'Base case (shown)',
			tag: 'Base'
		});
		soft(m.cardList?.shown, `"Cases on this chart": the case shown, ${where}`).toEqual({
			name: 'Base case (shown)',
			tag: 'Base'
		});
		soft(pick(m.pumpList?.entries), `"Cases on the chart", ${where}`).toEqual(CASES);
		soft(pick(m.cardList?.entries), `"Cases on this chart", ${where}`).toEqual(CASES);
		soft(pick(m.rings), `the ring list, ${where}`).toEqual(CASES);
		soft(pick(m.byCase), `"Operating points by case", ${where}`).toEqual([
			{ name: 'Base case (shown)', tag: 'Base' },
			...CASES
		]);
		soft(pick(m.duties), `"Other cases' station duties", ${where}`).toEqual(CASES);

		// The reserved columns (pumps-nits.md item 5, Budgets): 2.5 rem for the box in both case
		// lists, the ring list and both tables, the box inside it, so every name starts at one
		// edge: in the lists 8 px after the checkbox, the column, 8 px; in the ring list the
		// column and 4 px. Each box level with its checkbox.
		for (const [what, cases] of [
			['"Cases on the chart"', m.pumpList],
			['"Cases on this chart"', m.cardList]
		] as const) {
			const entries = cases?.entries ?? [];
			console.log(
				`${where}: ${what} ${cases?.height} px high; names ${[...new Set(entries.map((e) => e.nameFrom))].join(', ')} px after their checkboxes; each box ${[...new Set(entries.map((e) => e.level))].join(', ')} px from its checkbox's middle`
			);
			for (const e of entries) {
				soft(e.column.width, `${what}: "${e.name}"'s column, ${where}`).toBe(40);
				soft(e.column.inside, `${what}: "${e.name}"'s box inside its column, ${where}`).toBe(true);
				soft(e.nameFrom, `${what}: where "${e.name}" starts, ${where}`).toBe(56);
				soft(
					Math.abs(e.level ?? 99),
					`${what}: "${e.name}"'s box level with its checkbox, ${where}`
				).toBeLessThanOrEqual(1);
				soft(e.nameInside, `${what}: "${e.name}" inside its list, ${where}`).toBe(true);
				soft(e.nameWhole, `${what}: "${e.name}" shown to its end, ${where}`).toBe(true);
				// An off case's note starts under its name, past the column (pl-18 since 5b).
				if (e.noteFromName !== null) {
					soft(
						Math.abs(e.noteFromName),
						`${what}: "${e.name}"'s off note under its name, ${where}`
					).toBeLessThanOrEqual(0.5);
				}
			}
		}
		const notes = (m.pumpList?.entries ?? []).filter((e) => e.noteFromName !== null);
		soft(
			notes.map((e) => e.name),
			`the off notes under "Cases on the chart", ${where}`
		).toEqual(['Pump PA off', 'Both pumps off']);
		for (const r of m.rings ?? []) {
			soft(r.column.width, `the ring list: "${r.name}"'s column, ${where}`).toBe(40);
			soft(r.column.inside, `the ring list: "${r.name}"'s box inside its column, ${where}`).toBe(
				true
			);
			soft(r.nameFrom, `the ring list: where "${r.name}" starts, ${where}`).toBe(44);
		}
		for (const [what, rows] of [
			['"Operating points by case"', m.byCase ?? []],
			['"Other cases\' station duties"', m.duties ?? []]
		] as const) {
			for (const r of rows) {
				soft(r.column.width, `${what}: "${r.name}"'s column, ${where}`).toBe(40);
				soft(r.column.inside, `${what}: "${r.name}"'s box inside its column, ${where}`).toBe(true);
			}
		}
		await noSidewaysScroll(page, where);
	}
	await page.setViewportSize(viewport);
	await settle(page, 1000);

	// Numbers fixed by case (rule 4): case 1 unticked under "Cases on this chart", which unticks it
	// on the pump chart too (§9 S8, one choice of cases); every case keeps its number in both lists
	// (case 1's box too, unticked) and in the station duties' table, which lists every case drawn
	// or not; the ring list and "Operating points by case" lose case 1 alone. Ticked again, all
	// as before.
	const before = await page.evaluate(readCaseNumbers);
	const one = cardCases.getByRole('checkbox', { name: 'Case 1: Pump PA off', exact: true });
	await one.uncheck();
	await expect(
		pumpCases.getByRole('checkbox', { name: 'Case 1: Pump PA off', exact: true })
	).not.toBeChecked();
	await expect(ringList.getByRole('listitem')).toHaveCount(3);
	await settle(page);
	const unticked = await page.evaluate(readCaseNumbers);
	expect(pick(unticked.pumpList?.entries), 'case 1 unticked: "Cases on the chart"').toEqual(CASES);
	expect(pick(unticked.cardList?.entries), 'case 1 unticked: "Cases on this chart"').toEqual(CASES);
	expect(pick(unticked.rings), 'case 1 unticked: the ring list').toEqual(CASES.slice(1));
	expect(pick(unticked.byCase), 'case 1 unticked: "Operating points by case"').toEqual([
		{ name: 'Base case (shown)', tag: 'Base' },
		...CASES.slice(1)
	]);
	expect(pick(unticked.duties), `case 1 unticked: "Other cases' station duties"`).toEqual(CASES);
	await one.check();
	await expect(ringList.getByRole('listitem')).toHaveCount(4, { timeout: 120_000 });
	await settle(page);
	const again = await page.evaluate(readCaseNumbers);
	for (const place of ['pumpList', 'cardList'] as const) {
		expect(pick(again[place]?.entries), `case 1 ticked again: ${place}`).toEqual(
			pick(before[place]?.entries)
		);
	}
	for (const place of ['rings', 'byCase', 'duties'] as const) {
		expect(pick(again[place]), `case 1 ticked again: ${place}`).toEqual(pick(before[place]));
	}

	// axe over the changed lists and tables, every disclosure open (the boxes' hidden words, the
	// checkboxes' names, the tables' row headers).
	await axeClean(page, `the one-off, every case drawn, at ${sizeOf(page)}`);
});

// ---- Nit 5, slice 5c: the guard at zero ---------------------------------------------------------

/**
 * Every text the page draws on a canvas outside the document (the images' plot and their header
 * and footer, export/chart-image.ts renderChartImage), recorded from the page's start: the words
 * of both images' footers and their charts (pumps-nits.md item 5, rule 1).
 */
async function recordImageTexts(page: Page) {
	await page.addInitScript(() => {
		const w = window as unknown as { __imageTexts: string[] };
		w.__imageTexts = [];
		const fill = CanvasRenderingContext2D.prototype.fillText;
		CanvasRenderingContext2D.prototype.fillText = function (
			this: CanvasRenderingContext2D,
			text: string,
			x: number,
			y: number,
			maxWidth?: number
		) {
			if (!this.canvas.isConnected) w.__imageTexts.push(String(text));
			return maxWidth === undefined
				? fill.call(this, text, x, y)
				: fill.call(this, text, x, y, maxWidth);
		};
	});
}

/** Press a figure's Download image and read the texts its image drew. */
async function imageTexts(page: Page, figure: Locator): Promise<string[]> {
	await page.evaluate(() => {
		(window as unknown as { __imageTexts: string[] }).__imageTexts = [];
	});
	const button = figure.locator('[data-chart-image]').first();
	await expect(button).not.toHaveAttribute('aria-disabled', 'true', { timeout: 120_000 });
	await Promise.all([page.waitForEvent('download'), button.click()]);
	return page.evaluate(() => [...(window as unknown as { __imageTexts: string[] }).__imageTexts]);
}

/**
 * The designator characters in the Pumps tab (testing/helpers.ts designators, read in the page):
 * every character of Unicode's Geometric Shapes, Miscellaneous Symbols and Dingbats, and
 * Miscellaneous Symbols and Arrows blocks, a mark in parentheses ("(+)", "(–)"), and the words of
 * an aria-hidden span that is a lone × or +; each with the words around it. Allowed (the plan's
 * list): ✓ and ✕ in a design check's note, ▸ in a disclosure's summary; ⌘ is outside the blocks.
 */
function tabDesignators() {
	const panel = document.querySelector('[role="tabpanel"][id$="-panel-pumps"]')!;
	const block = /[\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF]/u;
	const found: string[] = [];
	const walker = document.createTreeWalker(panel, NodeFilter.SHOW_TEXT);
	for (let n = walker.nextNode(); n; n = walker.nextNode()) {
		const text = n.textContent ?? '';
		const at = n.parentElement!;
		/** Where it is: its row, item or paragraph's words. */
		const place = () =>
			(at.closest('li, th, td, p, label, summary, legend') ?? at)
				.textContent!.replace(/\s+/g, ' ')
				.trim()
				.slice(0, 60);
		const allowed = (c: string) =>
			(/[✓✕]/u.test(c) && !!at.closest('[data-pump-checks], [data-group-check]')) ||
			(c === '▸' && !!at.closest('summary'));
		for (const c of text) {
			if (block.test(c) && !allowed(c)) found.push(`${c} in “${place()}”`);
		}
		for (const m of text.matchAll(
			/\((?:[+×–-]|[\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF]\uFE0E?)\)/gu
		))
			found.push(`${m[0]} in “${place()}”`);
	}
	for (const hidden of panel.querySelectorAll('[aria-hidden="true"]')) {
		const words = (hidden.textContent ?? '').trim();
		if (words === '×' || words === '+')
			found.push(
				`${words} (aria-hidden) beside “${(hidden.parentElement?.textContent ?? '').trim().slice(0, 40)}”`
			);
	}
	return found;
}

/** The designators in an image's texts (no exception: an image has no check note or summary). */
const imageDesignators = (texts: readonly string[]) =>
	texts.flatMap((t) => [
		...[...t]
			.filter((c) => /[\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF]/u.test(c))
			.map((c) => `${c} in “${t}”`),
		...[...t.matchAll(/\((?:[+×–-]|[\u25A0-\u25FF\u2600-\u27BF\u2B00-\u2BFF]\uFE0E?)\)/gu)].map(
			(m) => `${m[0]} in “${t}”`
		)
	]);

/**
 * Everything the Pumps tab can show at once: the card open with the other cases' station duties
 * drawn, the pump chart's other cases' system curves on, both data tables shown and every
 * disclosure opened as a user would.
 */
async function showEverything(page: Page, tab: Locator) {
	const card = tab.getByRole('region', { name: /^Pumps together/ });
	const toggle = card.getByRole('button', { name: /^Pumps together/ });
	if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
	await settle(page);
	const rings = card.getByRole('checkbox', { name: "Also show the other cases' station duties" });
	if (!(await rings.isChecked())) await rings.check();
	const curves = tab.getByRole('checkbox', { name: "Also show the other cases' system curves" });
	if ((await curves.count()) && !(await curves.isChecked())) await curves.check();
	await settle(page, 2500);
	for (let i = 0; i < 4; i++) {
		const show = tab.getByRole('button', { name: /^Show data table/ });
		if (!(await show.count())) break;
		await show.first().click();
	}
	const panel = '[role="tabpanel"][id$="-panel-pumps"]';
	const closed = page.locator(`${panel} details:not([open]) > summary`);
	const firstShown = () =>
		closed.evaluateAll((all) =>
			all.findIndex((s) => {
				const r = s.getBoundingClientRect();
				return s.checkVisibility() && r.width > 1 && r.height > 1;
			})
		);
	for (let round = 0; round < 60; round++) {
		const index = await firstShown();
		if (index < 0) break;
		await closed.nth(index).click();
	}
	await settle(page, 1500);
	return card;
}

for (const [view, setUp] of [
	['the one-off', oneOff],
	['lineups', lineups],
	['the condenser', condenser]
] as const) {
	test(`Nit 5, slice 5c: no character designates a pump, the group, a case or a ring anywhere in the Pumps tab or either image, ${view} (pumps-nits.md item 5, rule 1: the guard at zero)`, async ({
		page
	}) => {
		test.setTimeout(420_000);
		await recordImageTexts(page);
		await setUp(page);
		const tab = await pumpsTab(page);
		const card = await showEverything(page, tab);
		const where = `${view} at ${sizeOf(page)}`;
		// The whole tab, every part of it shown: "Pumps in the group", the Station table, Running
		// combinations, the duty sentence, both case lists, the ring list, the legend, "Each pump's
		// point" and every other table and note.
		expect.soft(await page.evaluate(tabDesignators), `the Pumps tab, ${where}`).toEqual([]);
		// Both images, each read from its own drawing: its chart's text and its footer.
		const pump = await imageTexts(
			page,
			tab.getByRole('figure', { name: /^Pump and system curves/ })
		);
		expect(pump.length, `the pump chart's image drew its words, ${where}`).toBeGreaterThan(10);
		expect.soft(imageDesignators(pump), `the pump chart's image, ${where}`).toEqual([]);
		const group = await imageTexts(page, card);
		expect(group.length, `the group chart's image drew its words, ${where}`).toBeGreaterThan(10);
		expect.soft(imageDesignators(group), `the group chart's image, ${where}`).toEqual([]);
	});
}

// ---- Nit 5, slice 5c: the placed point labels, read in the browser ----------------------------

/** What one chart's canvas keeps of its last drawing, and the notes beside it (readPointLabels). */
interface PlacedRead {
	canvas: { width: number; height: number };
	points: PointLabelsDrawn | null;
	curves: Omit<CurveLabelsDrawn, 'points'> | null;
	/** Each point label's words measured here in the canvas's font (12 px on screen). */
	widths: number[];
	/** The notes' "Not labelled on the chart: …" sentences, each with whether it is on screen. */
	notes: { text: string; seen: boolean }[];
	/**
	 * The page's legend under the chart (the group chart's; none for the pump chart's canvas
	 * legend): each entry's words, its swatch's mark (a line, or `data-mark`), its swatch's colour
	 * (a line's stroke, a mark's fill), and whether it is on screen (leftover L13's key by name).
	 */
	legend: { text: string; mark: string | null; color: string | null; seen: boolean }[];
}

/**
 * Both charts' point labels as their last drawing placed them (owner, 2026-11-12, nit 5;
 * docs/proposals/pumps-nits.md item 5, rule 7; slice 5c): each canvas's `data-point-labels`
 * (pump-chart-config.ts PointLabelsDrawn: the plot, each point with its mark's extent, the other
 * marks kept clear of, the labels and the points left out as the notes name them), the group
 * chart's `data-curve-labels` (D24's curve labels, placed after the points'), each point label's
 * words measured here in the font the canvas draws them in (12 px system-ui on screen), and the
 * chart's notes that say what is not labelled. The group chart is the card's figure; null while
 * the card is closed.
 */
function readPointLabels(): { pump: PlacedRead | null; group: PlacedRead | null } {
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const panel = document.querySelector('[role="tabpanel"][id$="-panel-pumps"]')!;
	const measure = document.createElement('canvas').getContext('2d')!;
	measure.font = '12px system-ui, sans-serif';
	const seen = (el: Element) => {
		const r = el.getBoundingClientRect();
		return el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) && r.width > 1;
	};
	const read = (figure: Element | undefined, notesAt: string): PlacedRead | null => {
		const canvas = figure?.querySelector('canvas');
		if (!figure || !canvas) return null;
		const json = (s: string | undefined) => (s ? JSON.parse(s) : null);
		const points = json(canvas.dataset.pointLabels) as PointLabelsDrawn | null;
		return {
			canvas: { width: canvas.clientWidth, height: canvas.clientHeight },
			points,
			curves: json(canvas.dataset.curveLabels),
			widths: (points?.labels ?? []).map((l) => measure.measureText(l.text).width),
			notes: [...(figure.querySelector(notesAt)?.querySelectorAll('p') ?? [])]
				.filter((p) => squash(p.textContent).startsWith('Not labelled on the chart'))
				.map((p) => ({ text: squash(p.textContent), seen: seen(p) })),
			legend: [
				...(figure.querySelector('[aria-label="Legend"]')?.querySelectorAll('li') ?? [])
			].map((li) => {
				const line = li.querySelector('svg line');
				const mark = li.querySelector('svg [data-mark]');
				return {
					text: squash(li.textContent),
					mark: line ? 'line' : (mark?.getAttribute('data-mark') ?? null),
					color: line?.getAttribute('stroke') ?? mark?.getAttribute('fill') ?? null,
					seen: seen(li)
				};
			})
		};
	};
	const figures = [...panel.querySelectorAll('figure')];
	const card = panel.querySelector('[data-pumps-together]');
	return {
		pump: read(
			figures.find((f) =>
				squash(f.querySelector(':scope > figcaption')?.textContent).startsWith(
					'Pump and system curves'
				)
			),
			'[data-pump-notes]'
		),
		group: read(
			[...(card?.querySelectorAll('figure') ?? [])].find((f) => f.querySelector('canvas')),
			'[data-group-notes]'
		)
	};
}

type Box = { left: number; right: number; top: number; bottom: number };
const boxesOverlap = (a: Box, b: Box) =>
	a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
/** The space between two boxes (px): 0 or less where they overlap. */
const boxGap = (a: Box, b: Box) =>
	Math.max(a.left - b.right, b.left - a.right, a.top - b.bottom, b.top - a.bottom);
/** A point's distance to a box (0 inside it or on its edge). */
const toBox = (b: Box, x: number, y: number) =>
	Math.hypot(Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom));
/** A segment passes through a box's inside (Liang–Barsky; one along an edge does not). */
function segmentCrosses(s: { x1: number; y1: number; x2: number; y2: number }, b: Box) {
	const e = 1e-6;
	const dx = s.x2 - s.x1;
	const dy = s.y2 - s.y1;
	let t0 = 0;
	let t1 = 1;
	for (const [p, q] of [
		[-dx, s.x1 - (b.left + e)],
		[dx, b.right - e - s.x1],
		[-dy, s.y1 - (b.top + e)],
		[dy, b.bottom - e - s.y1]
	] as const) {
		if (p === 0) {
			if (q < 0) return false;
			continue;
		}
		const t = q / p;
		if (p < 0) t0 = Math.max(t0, t);
		else t1 = Math.min(t1, t);
		if (t0 > t1) return false;
	}
	return t0 < t1;
}

/**
 * What is wrong with one chart's point labels as drawn (rule 7), each finding in words; [] when
 * nothing is. Every label inside the plot, its box as wide as its words measure and 1.25 times
 * the font high (12 px on screen: the box the placer kept clear covers the words drawn); at least
 * 4 px from every other label (POINT_LABEL_GAP, so two 3 px halos never touch); over no mark but
 * its own and no point's centre; strictly nearer its own point than any other of its kind; a far
 * label's leader inside the plot, from its box to its own mark's edge, crossing no other mark or
 * label, and no label placed later across it (review DOTS-LABELS-A1: `j !== k`, either order).
 * Each point named by one label at most. The curve labels (the group chart's) over no point
 * label, leader or mark: point labels come first. The group system curve's tag last (rule 7;
 * review DOTS-LABELS-B1): inside the plot, over no point label, leader, mark or curve label, and
 * no tag among the boxes the points' labels kept clear of. The points without a label are those
 * the notes name, in the chart's order (the Group and members, then the rings: a ring of several
 * cases is named once per case), then a tag left out, by its curve's end, in one sentence on
 * screen ("Not labelled on the chart: case 2, Pump PB off, its ring at 40.75 L/s and 23.68 m."),
 * and no such sentence when every point and tag is labelled.
 */
function pointLabelFindings(m: PlacedRead | null): string[] {
	if (!m) return ['the chart is not drawn'];
	const placed = m.points;
	if (!placed) return ['the canvas has no data-point-labels'];
	const found: string[] = [];
	const { plot, items, obstacles, labels } = placed;
	const fix = (n: number) => n.toFixed(1);
	const boxText = (b: Box) => `(${fix(b.left)}, ${fix(b.top)})–(${fix(b.right)}, ${fix(b.bottom)})`;
	const within = (b: Box) =>
		b.left >= plot.left - 0.01 &&
		b.right <= plot.right + 0.01 &&
		b.top >= plot.top - 0.01 &&
		b.bottom <= plot.bottom + 0.01;
	if (plot.left < 0 || plot.top < 0 || plot.right > m.canvas.width + 0.5)
		found.push(`the plot ${boxText(plot)} outside its ${m.canvas.width} px canvas`);
	if (plot.bottom > m.canvas.height + 0.5)
		found.push(`the plot ${boxText(plot)} below its ${m.canvas.height} px canvas`);
	const mark = (i: number): Box => {
		const it = items[i]!;
		return { left: it.x - it.r, right: it.x + it.r, top: it.y - it.r, bottom: it.y + it.r };
	};
	const named = new Map<number, string>();
	labels.forEach((label, k) => {
		const what = `"${label.text}" at ${boxText(label.box)}`;
		if (!within(label.box)) found.push(`${what} leaves the plot ${boxText(plot)}`);
		const width = label.box.right - label.box.left;
		if (Math.abs(width - m.widths[k]!) > 0.5)
			found.push(`${what} is ${fix(width)} px wide, its words ${fix(m.widths[k]!)} px`);
		if (Math.abs(label.box.bottom - label.box.top - 15) > 0.01)
			found.push(`${what} is ${fix(label.box.bottom - label.box.top)} px high, not 15`);
		if (!label.items.length) found.push(`${what} names no point`);
		for (const i of label.items) {
			if (!items[i]) found.push(`${what} names point ${i}, which is not drawn`);
			else if (items[i]!.kind !== label.kind)
				found.push(`${what} is a ${label.kind} label naming a ${items[i]!.kind}`);
			if (named.has(i)) found.push(`${what} names point ${i}, as "${named.get(i)}" does`);
			named.set(i, label.text);
		}
		const own = label.items.filter((i) => items[i]);
		items.forEach((it, i) => {
			if (toBox(label.box, it.x, it.y) <= 0)
				found.push(`${what} covers the centre of point ${i} (${it.kind})`);
			if (!own.includes(i) && boxesOverlap(label.box, mark(i)))
				found.push(`${what} is over the mark of point ${i} (${it.kind}) ${boxText(mark(i))}`);
		});
		for (const o of obstacles)
			if (boxesOverlap(label.box, o)) found.push(`${what} is over the mark at ${boxText(o)}`);
		const mine = Math.min(...own.map((i) => toBox(label.box, items[i]!.x, items[i]!.y)));
		items.forEach((it, i) => {
			if (it.kind === label.kind && !own.includes(i) && toBox(label.box, it.x, it.y) <= mine)
				found.push(`${what} is as near point ${i} (${it.kind}) as its own`);
		});
		labels.forEach((other, j) => {
			if (j > k && boxGap(label.box, other.box) < 4 - 0.01)
				found.push(
					`${what} is ${fix(boxGap(label.box, other.box))} px from "${other.text}" at ${boxText(other.box)}`
				);
		});
		const leader = label.leader;
		if (leader) {
			const ends = [
				[leader.x1, leader.y1],
				[leader.x2, leader.y2]
			] as const;
			if (ends.some(([x, y]) => x < plot.left || x > plot.right || y < plot.top || y > plot.bottom))
				found.push(`${what}: its leader leaves the plot`);
			if (toBox(label.box, leader.x1, leader.y1) > 0.01)
				found.push(`${what}: its leader does not start on its box`);
			if (
				!own.some(
					(i) =>
						Math.abs(Math.hypot(leader.x2 - items[i]!.x, leader.y2 - items[i]!.y) - items[i]!.r) <=
						0.5
				)
			)
				found.push(`${what}: its leader does not end on its own mark's edge`);
			items.forEach((it, i) => {
				if (!own.includes(i) && segmentCrosses(leader, mark(i)))
					found.push(`${what}: its leader crosses the mark of point ${i} (${it.kind})`);
			});
			for (const o of obstacles)
				if (segmentCrosses(leader, o))
					found.push(`${what}: its leader crosses the mark at ${boxText(o)}`);
			labels.forEach((other, j) => {
				if (j !== k && segmentCrosses(leader, other.box))
					found.push(`${what}: its leader crosses "${other.text}"`);
			});
		}
	});
	// The curve labels, placed after the points' (rule 7): over no point label, leader or mark.
	for (const curve of m.curves?.labels ?? []) {
		const what = `the curve label "${curve.text}" at ${boxText(curve.box)}`;
		for (const label of labels) {
			if (boxesOverlap(curve.box, label.box)) found.push(`${what} is over "${label.text}"`);
			if (label.leader && segmentCrosses(label.leader, curve.box))
				found.push(`${what} is crossed by the leader of "${label.text}"`);
		}
		items.forEach((it, i) => {
			if (boxesOverlap(curve.box, mark(i)))
				found.push(`${what} is over the mark of point ${i} (${it.kind})`);
		});
	}
	// The curves' tags, placed last (rule 7): over nothing placed before them, inside the plot.
	for (const tag of m.curves?.tags ?? []) {
		const what = `the tag "${tag.text}" at ${boxText(tag.box)}`;
		if (!within(tag.box)) found.push(`${what} leaves the plot ${boxText(plot)}`);
		for (const label of labels) {
			if (boxesOverlap(tag.box, label.box)) found.push(`${what} is over "${label.text}"`);
			if (label.leader && segmentCrosses(label.leader, tag.box))
				found.push(`${what} is crossed by the leader of "${label.text}"`);
		}
		items.forEach((it, i) => {
			if (boxesOverlap(tag.box, mark(i)))
				found.push(`${what} is over the mark of point ${i} (${it.kind})`);
		});
		for (const curve of m.curves?.labels ?? [])
			if (boxesOverlap(tag.box, curve.box)) found.push(`${what} is over "${curve.text}"`);
		for (const o of obstacles)
			if (boxesOverlap(tag.box, o))
				found.push(`${what} was in the points' labels' way at ${boxText(o)}`);
	}
	// The points left out (rule 7: never dropped silently): those the notes name, in order.
	const without = items.map((it, i) => ({ ...it, i })).filter((it) => !named.has(it.i));
	const points = without.filter((it) => it.kind !== 'ring').length;
	const rings = without.length - points;
	const marks = placed.leftOut.map((p) => p.mark);
	const expected = [
		...Array<string>(points).fill('point'),
		...Array<string>(Math.max(0, marks.length - points)).fill('ring')
	];
	if (
		marks.join() !== expected.join() ||
		marks.length - points < rings ||
		(rings === 0) !== (marks.length === points)
	)
		found.push(
			`the points without a label (${without.map((it) => `${it.i} ${it.kind}`).join(', ') || 'none'}) are not those the notes name (${marks.join(', ') || 'none'})`
		);
	if (!items.some((it) => it.kind !== 'ring') && placed.leftOut.length !== rings)
		found.push(`${rings} rings without a label, ${placed.leftOut.length} named in the notes`);
	// Leftover L13: a point of this case (a pump, the Group: its mark a point, not a ring) is
	// named in the legend's key, with its own mark and its values, a running pump's entry right
	// after its line's; the notes name only the rest (the rings, a curve's tag).
	const keyed = placed.leftOut.filter((p) => p.mark === 'point');
	for (const p of keyed) {
		const values = `at ${p.flow} and ${p.head}`;
		const k = m.legend.findIndex(
			(e) =>
				(e.text.endsWith(`its point ${values}`) || e.text.endsWith(`their points ${values}`)) &&
				(p.name === 'Group' ? e.text.startsWith('Group') : e.text.includes(p.name))
		);
		const entry = m.legend[k];
		if (!entry) {
			found.push(`${p.name}, its point ${values}, is in no legend entry`);
			continue;
		}
		if (!entry.seen) found.push(`"${entry.text}" is not on screen`);
		const want =
			p.name === 'Group' ? 'group' : p.name.endsWith('held at zero flow') ? 'held' : 'member';
		if (entry.mark !== want)
			found.push(`"${entry.text}" has the swatch ${entry.mark}, not ${want}`);
		if (want === 'member') {
			const line = m.legend.slice(0, k).findLast((e) => e.mark === 'line');
			const between = m.legend.slice(m.legend.indexOf(line!) + 1, k);
			if (!line || !line.text.includes(p.name) || between.some((e) => e.mark !== 'member'))
				found.push(`"${entry.text}" is not right after its line's entry`);
			else if (line.color !== entry.color)
				found.push(`"${entry.text}"'s dot ${entry.color} is not its line's ${line.color}`);
		}
	}
	const notLabelled = [
		...placed.leftOut.filter((p) => p.mark !== 'point'),
		...(m.curves?.tagsLeftOut ?? [])
	];
	if ((m.curves?.tagsLeftOut ?? []).some((t) => t.mark !== 'end'))
		found.push(`a tag left out is not named by its curve's end`);
	const sentence = notLabelled.length
		? [
				`Not labelled on the chart: ${notLabelled.map((p) => `${p.name}, its ${p.mark} at ${p.flow} and ${p.head}`).join('; ')}.`
			]
		: [];
	const notes = m.notes.map((n) => n.text);
	if (notes.join('\n') !== sentence.join('\n'))
		found.push(`the notes say ${JSON.stringify(notes)}, not ${JSON.stringify(sentence)}`);
	for (const note of m.notes) if (!note.seen) found.push(`"${note.text}" is not on screen`);
	return found;
}

/**
 * Each member line's swatch in the group chart's legend in greyscale, column by column along its
 * line: its screenshot at CSS pixels decoded in the page (no image library), each pixel's luma
 * (0.2126 R + 0.7152 G + 0.0722 B), the darkest in each column, then each column inked or not at
 * half way between its line's grey (the darkest column's) and the paper's (the lightest pixel, the
 * background above and below the line), so the grey of its colour plays no part: only its pattern.
 */
async function swatchPattern(
	page: Page,
	swatch: Locator
): Promise<{ grey: number; inked: boolean[] }> {
	const png = (await swatch.screenshot({ scale: 'css' })).toString('base64');
	return page.evaluate(async (b64) => {
		const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
		const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
		const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
		const context = canvas.getContext('2d')!;
		context.drawImage(bitmap, 0, 0);
		const { data, width, height } = context.getImageData(0, 0, bitmap.width, bitmap.height);
		const columns: number[] = [];
		let paper = 0;
		for (let x = 0; x < width; x++) {
			let darkest = 255;
			for (let y = 0; y < height; y++) {
				const at = (y * width + x) * 4;
				const luma = 0.2126 * data[at]! + 0.7152 * data[at + 1]! + 0.0722 * data[at + 2]!;
				darkest = Math.min(darkest, luma);
				paper = Math.max(paper, luma);
			}
			columns.push(darkest);
		}
		const ink = Math.min(...columns);
		return { grey: Math.round(ink), inked: columns.map((c) => c < (ink + paper) / 2) };
	}, png);
}

for (const [view, setUp] of [
	['the one-off', oneOff],
	['lineups', lineups],
	['the condenser', condenser]
] as const) {
	test(`Nit 5, slice 5c: both charts' point labels as placed, read from data-point-labels at 1280×800, 390×844, 360×740 and 320×640, ${view}: inside the plot, apart, off every mark but their own, the group system curve's tag last, those left out named in the notes; slots 1 and 2 apart in greyscale by their pattern; nothing sideways; axe clean (pumps-nits.md item 5, rules 2 and 7)`, async ({
		page,
		isMobile
	}) => {
		test.setTimeout(420_000);
		const soft = expect.configure({ soft: true });
		await setUp(page);
		const tab = await pumpsTab(page);
		// The card open and the other cases' station duties drawn, so the group chart has its rings
		// (the lineups' and the condenser's views have them already; the one-off opens it here).
		const card = tab.getByRole('region', { name: /^Pumps together/ });
		const toggle = card.getByRole('button', { name: /^Pumps together/ });
		if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
		await expect(toggle).toHaveAttribute('aria-expanded', 'true');
		await settle(page);
		const duties = card.getByRole('checkbox', {
			name: "Also show the other cases' station duties"
		});
		if (!(await duties.isChecked())) await duties.check();
		await settle(page, 2500);
		const legend = card.getByRole('list', { name: 'Legend' });
		const memberLines = legend
			.getByRole('listitem')
			.filter({ hasText: /speed \((own|each one's) flow\)$/ });
		const viewport = page.viewportSize()!;
		// 360×740 (review DOTS-LABELS-B1): a common phone's width, where the lineups' pumps lost
		// their name to the group system curve's tag at 7b36d82, as at 320.
		const sizes = isMobile
			? [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]
			: [viewport];
		for (const size of sizes) {
			await page.setViewportSize(size);
			await settle(page, 1500);
			const where = `${view} at ${sizeOf(page)}`;
			// The last drawing's, once both charts are drawn at this width.
			await expect
				.poll(
					async () => {
						const read = await page.evaluate(readPointLabels);
						return [read.pump, read.group].every(
							(c) => !!c?.points && c.points.plot.right <= c.canvas.width + 0.5
						);
					},
					{ timeout: 30_000 }
				)
				.toBe(true);
			const m = await page.evaluate(readPointLabels);
			for (const [chart, read] of [
				['the pump chart', m.pump],
				['the group chart', m.group]
			] as const) {
				const placed = read?.points;
				console.log(
					`${where}, ${chart}: ${placed?.items.length} points, labelled ${JSON.stringify(placed?.labels.map((l) => `${l.text}${l.leader ? ' (leader)' : ''}`))}; left out ${JSON.stringify(placed?.leftOut.map((p) => p.name))}${read?.curves ? `; curve labels ${JSON.stringify(read.curves.labels.map((l) => l.text))}, ${read.curves.leftOut} left out` : ''}`
				);
				soft(pointLabelFindings(read), `${chart}'s point labels, ${where}`).toEqual([]);
				// Something to read: every view draws other cases' rings on both charts, and the
				// group chart its members and the Group.
				soft(placed?.labels.length, `${chart}'s point labels drawn, ${where}`).toBeGreaterThan(0);
			}
			// Leftover L21b (pumps-nits.md §11.5): curve labels on one row 6 px apart or more; at
			// 3 px they read as one ("[1, 2] 1 running" 4.2 px from "2 running (this case)").
			const curveLabels = m.group?.curves?.labels ?? [];
			const tooClose = curveLabels.flatMap((a, i) =>
				curveLabels
					.slice(i + 1)
					.filter(
						(b) =>
							a.box.top < b.box.bottom &&
							b.box.top < a.box.bottom &&
							boxGap(a.box, b.box) < 6 - 0.01
					)
					.map((b) => `"${a.text}" ${boxGap(a.box, b.box).toFixed(1)} px from "${b.text}"`)
			);
			soft(tooClose, `curve labels on one row 6 px apart, ${where}`).toEqual([]);
			// Leftover L14 (pumps-nits.md §11.5): the group system curve's tag walks back along its
			// curve where the spots by its end are taken; it was left out in the condenser at 1280 and
			// the lineups at 390 (the condenser at 320 may still leave it out, named in the notes).
			const tagsOut = m.group?.curves?.tagsLeftOut.map((t) => t.name) ?? [];
			console.log(
				`${where}: tags ${JSON.stringify(m.group?.curves?.tags.map((t) => t.text))}; left out ${JSON.stringify(tagsOut)}`
			);
			if (
				(view === 'the condenser' && sizeOf(page) === '1280x800') ||
				(view === 'lineups' && sizeOf(page) === '390x844')
			)
				soft(tagsOut, `the group system curve's tag left out, ${where}`).toEqual([]);
			// Leftover L15: the card's longest run of notes within LONGEST_RUN.card at every size.
			const notesRun = await cardNotesRun(page);
			console.log(`${where}: the card's runs of notes ${JSON.stringify(notesRun.runs)}`);
			soft(notesRun.run, `the card's longest run of notes, ${where}`).toBeLessThanOrEqual(
				LONGEST_RUN.card
			);
			const pumpPlot = m.pump?.points?.plot;
			console.log(
				`${where}: the pump chart's plot ${pumpPlot?.left.toFixed(1)}..${pumpPlot?.right.toFixed(1)} (${((pumpPlot?.right ?? 0) - (pumpPlot?.left ?? 0)).toFixed(1)} px) of ${m.pump?.canvas.width}`
			);
			soft(
				[...new Set(m.group?.points?.items.map((it) => it.kind))].sort(),
				`the group chart's points, ${where}`
			).toEqual(['group', 'member', 'ring']);
			const groupLeftOut = m.group?.points?.leftOut.map((p) => p.name) ?? [];
			// Review DOTS-LABELS-B1 (rule 7: the tag comes last): the lineups' four pumps share one
			// label at every size; at 7b36d82 the tag took its one place at 360 and 320 px.
			if (view === 'lineups')
				soft(
					groupLeftOut.filter((name) => name.startsWith('Pump')),
					`the lineups' pumps named on the group chart, ${where}`
				).toEqual([]);
			// Review DOTS-LABELS-B6 (rule 3): the Group named on the chart at every size, "Group"
			// where "Group (crossing)" has no place; at 7b36d82 it was left out at 320 px.
			if (view === 'the one-off')
				soft(groupLeftOut, `the Group named on the group chart, ${where}`).not.toContain('Group');

			// Rule 2: slots 1 and 2, blue against aqua (1.30:1), differ by more than hue: in greyscale
			// their legend swatches differ by pattern. Only the one-off draws a second member line
			// (Pump PB at 85 % speed); the lineups' and the condenser's members share one curve at
			// one speed, one line in slot 1's look naming every member.
			const lines = await memberLines.allInnerTexts();
			if (view === 'the one-off') {
				soft(
					lines.map((t) => t.trim()),
					`the member lines in the legend, ${where}`
				).toEqual(['Pump PA, 100 % speed (own flow)', 'Pump PB, 85 % speed (own flow)']);
				const one = await swatchPattern(page, memberLines.nth(0).locator('svg'));
				const two = await swatchPattern(page, memberLines.nth(1).locator('svg'));
				const apart = one.inked.filter((inked, x) => inked !== two.inked[x]).length;
				const draw = (p: { inked: boolean[] }) => p.inked.map((i) => (i ? '█' : '·')).join('');
				console.log(
					`${where}: slot 1 grey ${one.grey} ${draw(one)}; slot 2 grey ${two.grey} ${draw(two)}; ${apart} columns apart`
				);
				// Both swatches 24 px wide in one column of the legend (read a column wider where
				// they start part way into a pixel), so they compare column by column.
				const [at1, at2] = [
					await memberLines.nth(0).locator('svg').boundingBox(),
					await memberLines.nth(1).locator('svg').boundingBox()
				];
				soft(at1?.width, `slot 1's swatch, ${where}`).toBe(24);
				soft(at2?.x, `slot 2's swatch under slot 1's, ${where}`).toBe(at1?.x);
				soft(one.inked.length, `slot 1's swatch read, ${where}`).toBeGreaterThanOrEqual(24);
				soft(two.inked.length, `slot 2's swatch read as wide, ${where}`).toBe(one.inked.length);
				// Slot 1 solid: no gap along its line; slot 2 dashed 8 on, 3 off: two gaps of 3 px in
				// its 24 px (a gap is a run of paper with ink on both sides, so the swatch's ends,
				// which may start or end part way into a pixel, play no part).
				const gaps = (p: { inked: boolean[] }) =>
					(
						p.inked
							.map((i) => (i ? '1' : '0'))
							.join('')
							.match(/(?<=1)0+(?=1)/g) ?? []
					).map((g) => g.length);
				soft(gaps(one), `slot 1's gaps, ${where}`).toEqual([]);
				soft(gaps(two), `slot 2's gaps, ${where}`).toEqual([3, 3]);
				soft(apart, `slots 1 and 2 apart by pattern in greyscale, ${where}`).toBeGreaterThanOrEqual(
					3
				);
			} else {
				soft(lines.length, `one member line in the legend, ${where}`).toBe(1);
				soft(lines[0], `the one member line names each one's flow, ${where}`).toMatch(
					/, 100 % speed \(each one's flow\)$/
				);
			}
			await noSidewaysScroll(page, where);
			await axeClean(page, `${where}, the labels read`);
		}
		await page.setViewportSize(viewport);
	});
}

// Review DOTS-LABELS-B7 (rule 7; Q1: each pump "named beside it"): the placer is greedy, so in
// the one-off-dead-headed fixture Pump PA's label, placed first, took both places Pump PB's
// diamond has at the plot's left edge, and Pump PB, held at zero flow, was left out at 1024×768,
// 1152×864, 390×844 and 360×740 although both labels fit there: the placer tries once more with a
// pump left out first among the pumps.
test('Review DOTS-LABELS-B7: the dead-headed group chart names both pumps, the held one too, where both labels fit, at 1024×768 and 1280×800, 390×844 and 360×740; at 320×640 a pump left out keyed by name in the legend (pumps-nits.md item 5, rule 7; §11.5, leftover L13)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	const counter = solveCounter(page);
	await open(page, projectOf('one-off-dead-headed'));
	await solveAll(page, counter, 2);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	const duties = card.getByRole('checkbox', { name: "Also show the other cases' station duties" });
	if (!(await duties.isChecked())) await duties.check();
	await settle(page, 2500);
	// Leftover L13: 320×640 added, where Pump PB, held at zero flow, was named only in the notes
	// (design C): every point left out is keyed in the legend by name (pointLabelFindings).
	const sizes = isMobile
		? [
				{ width: 390, height: 844 },
				{ width: 360, height: 740 },
				{ width: 320, height: 640 }
			]
		: [
				{ width: 1024, height: 768 },
				{ width: 1280, height: 800 }
			];
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1500);
		const where = `the dead-headed group chart at ${sizeOf(page)}`;
		const small = size.width === 320;
		await expect
			.poll(
				async () => {
					const read = (await page.evaluate(readPointLabels)).group;
					return !!read?.points && read.points.plot.right <= read.canvas.width + 0.5;
				},
				{ timeout: 30_000 }
			)
			.toBe(true);
		const read = (await page.evaluate(readPointLabels)).group;
		const placed = read?.points;
		console.log(
			`${where}: labelled ${JSON.stringify(placed?.labels.map((l) => l.text))}; left out ${JSON.stringify(placed?.leftOut.map((p) => p.name))}`
		);
		soft(pointLabelFindings(read), `the point labels, ${where}`).toEqual([]);
		// Each pump named on the chart, or, at 320 px, in the legend's key (pointLabelFindings).
		const named = [
			...(placed?.labels.filter((l) => l.kind === 'member').map((l) => l.text) ?? []),
			...(small
				? (placed?.leftOut.map((p) => p.name.replace(/, held at zero flow$/, '')) ?? [])
				: [])
		];
		soft(named, `both pumps named, ${where}`).toEqual(
			expect.arrayContaining(['Pump PA', 'Pump PB'])
		);
		if (!small)
			soft(
				placed?.leftOut.map((p) => p.name),
				`no pump left out, ${where}`
			).toEqual([]);
		// Leftover L15: the card's longest run of notes within LONGEST_RUN.card.
		const notesRun = await cardNotesRun(page);
		console.log(`${where}: the card's runs of notes ${JSON.stringify(notesRun.runs)}`);
		soft(notesRun.run, `the card's longest run of notes, ${where}`).toBeLessThanOrEqual(
			LONGEST_RUN.card
		);
	}
});

/**
 * The lineups fixture with its four pumps at 100, 95, 90 and 85 % speed and no scenarios, solved:
 * four member lines on the group chart, slots 1 to 4 (review DOTS-LABELS-B4, B5).
 */
async function fourSpeeds(page: Page) {
	const project = projectOf('lineups');
	const speeds: Record<string, number> = { P1: 1, P2: 0.95, P3: 0.9, P4: 0.85 };
	for (const c of project.components)
		if (c.type === 'pump') (c as { speed?: number }).speed = speeds[c.id]!;
	project.scenarios = [];
	await open(page, project);
	await solveConverged(page);
}

// Review DOTS-LABELS-B5 (rule 2: slots differ by more than hue; WCAG 1.4.1): a swatch shows its
// pattern's first 24 px, and slot 3 ([12, 3, 3, 3]) and slot 4 ([12, 3, 3, 3, 3, 3]) first
// differed at 24 px, so in greyscale "Pump P3, 90 % speed" and "Pump P4, 85 % speed" read alike.
// Review DOTS-LABELS-B4: forced colours painted every legend line in the text colour though the
// canvas, never forced, keeps its lines' colours, so the pumps' lines, the group curve and the
// group system curve read alike in the legend; the lines keep their colours now, as drawn.
test('Reviews DOTS-LABELS-B4 and B5: four member lines, every two swatches apart by their pattern in greyscale; under forced colours each legend line keeps the colour the canvas draws it in (pumps-nits.md item 5, rules 2 and 8)', async ({
	page
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	await fourSpeeds(page);
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	await settle(page, 2500);
	const where = `four speeds at ${sizeOf(page)}`;
	// Leftover L13: Pump P4, held at zero flow, left out at every size (design C), keyed in the
	// legend by name with its values, the notes naming no pump (pointLabelFindings).
	await expect
		.poll(async () => !!(await page.evaluate(readPointLabels)).group?.points, { timeout: 30_000 })
		.toBe(true);
	const labels = (await page.evaluate(readPointLabels)).group;
	console.log(`${where}: left out ${JSON.stringify(labels?.points?.leftOut.map((p) => p.name))}`);
	soft(pointLabelFindings(labels), `the point labels, ${where}`).toEqual([]);
	// Leftover L15: three pumps' notes as one list; the card's longest run within LONGEST_RUN.card.
	const notesRun = await cardNotesRun(page);
	console.log(`${where}: the card's runs of notes ${JSON.stringify(notesRun.runs)}`);
	soft(notesRun.run, `the card's longest run of notes, ${where}`).toBeLessThanOrEqual(
		LONGEST_RUN.card
	);
	const legend = card.getByRole('list', { name: 'Legend' });
	const memberLines = legend
		.getByRole('listitem')
		.filter({ hasText: /speed \((own|each one's) flow\)$/ });
	await expect(memberLines).toHaveCount(4);
	const patterns: { text: string; inked: boolean[] }[] = [];
	for (let i = 0; i < 4; i++) {
		const svg = memberLines.nth(i).locator('svg');
		await svg.scrollIntoViewIfNeeded();
		patterns.push({
			text: (await memberLines.nth(i).innerText()).trim(),
			inked: (await swatchPattern(page, svg)).inked
		});
	}
	const draw = (p: { inked: boolean[] }) => p.inked.map((i) => (i ? '█' : '·')).join('');
	for (const p of patterns) console.log(`${where}: ${draw(p)} ${p.text}`);
	soft(
		patterns.map((p) => p.text),
		`the member lines, ${where}`
	).toEqual([
		'Pump P1, 100 % speed (own flow)',
		'Pump P2, 95 % speed (own flow)',
		'Pump P3, 90 % speed (own flow)',
		'Pump P4, 85 % speed (own flow)'
	]);
	for (let a = 0; a < patterns.length; a++)
		for (let b = a + 1; b < patterns.length; b++) {
			const [one, two] = [patterns[a]!, patterns[b]!];
			soft(two.inked.length, `${two.text}'s swatch read as wide as ${one.text}'s`).toBe(
				one.inked.length
			);
			const apart = one.inked.filter((inked, x) => inked !== two.inked[x]).length;
			soft(
				apart,
				`slots ${a + 1} and ${b + 1} apart by pattern in greyscale, ${where}`
			).toBeGreaterThanOrEqual(3);
		}
	// Forced colours: each legend line as the canvas draws it, its own colour, not the text colour.
	await page.emulateMedia({ forcedColors: 'active' });
	expect(await page.evaluate(() => matchMedia('(forced-colors: active)').matches)).toBe(true);
	const lines = await legend.evaluate((ul) => {
		const rgb = (hex: string) => {
			const n = parseInt(hex.slice(1), 16);
			return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
		};
		return [...ul.querySelectorAll('li')].flatMap((li) => {
			const line = li.querySelector('svg line');
			if (!line) return [];
			return [
				{
					text: (li.textContent ?? '').replace(/\s+/g, ' ').trim(),
					authored: rgb(line.getAttribute('stroke')!),
					stroke: getComputedStyle(line).stroke
				}
			];
		});
	});
	await page.emulateMedia({ forcedColors: 'none' });
	for (const line of lines)
		soft(line.stroke, `"${line.text}" under forced colours, ${where}`).toBe(line.authored);
	const strokeOf = (start: string) => lines.find((l) => l.text.startsWith(start))?.stroke;
	const three = [strokeOf('Pump P1, '), strokeOf('Group curve'), strokeOf('Group system curve')];
	soft(
		three.every(Boolean),
		`Pump P1's, the group curve's and the group system curve's lines, ${where}`
	).toBe(true);
	soft(new Set(three).size, `their colours apart under forced colours, ${where}`).toBe(3);
});

// ---- Leftover L10: every case named by its number (pumps-nits.md §11.4) -------------------------

/**
 * The places on the Pumps tab that named a case in words before leftover L10, each with the
 * CaseNamed units it holds: both figcaptions, the group table's title, each extreme with a case
 * (a cell with an amount), each other case's system curve's summary; the captions' and the
 * title's heights and lines.
 */
function readCaseUnits() {
	const pane = document.querySelector('section[aria-label="Results"]')!;
	const units = (e: Element | null | undefined) =>
		e ? e.querySelectorAll('[data-case-named]').length : null;
	const height = (e: Element | null | undefined) =>
		e ? Math.round(e.getBoundingClientRect().height * 10) / 10 : null;
	// Its lines of words: each text node's boxes seen (none in a visually hidden one), one line per
	// run of boxes whose middles lie within 6 px (a line is 16 px; the box's number sits in its
	// line's middle, and a flex item's box starts at its own top, not the line's).
	const lines = (e: Element | null) => {
		if (!e) return null;
		const middles: number[] = [];
		const walker = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
		for (let n = walker.nextNode(); n; n = walker.nextNode()) {
			if (n.parentElement?.closest('.sr-only')) continue;
			const range = document.createRange();
			range.selectNodeContents(n);
			for (const r of range.getClientRects()) {
				if (r.width > 0.5 && r.height > 1) middles.push(r.top + r.height / 2);
			}
		}
		middles.sort((a, b) => a - b);
		let count = 0;
		let last = -Infinity;
		for (const y of middles) {
			if (y - last > 6) count += 1;
			last = y;
		}
		return count;
	};
	const pump = [...pane.querySelectorAll('figure')].find((f) =>
		/^Pump and system curves/.test(f.querySelector('figcaption')?.textContent?.trim() ?? '')
	);
	const group = pane.querySelector('[data-pumps-together] figure');
	const title = pane.querySelector('[data-pumps-together] [data-group-table] > p');
	const cells = [
		...pane.querySelectorAll('[data-pumps-together] [data-combination-extremes] td')
	].filter((td) => !/no case gives one/.test(td.textContent ?? ''));
	const summaries = [...pane.querySelectorAll('details[data-curve-table^="system-"] > summary')];
	return {
		pumpCaption: {
			units: units(pump?.querySelector('figcaption')),
			height: height(pump?.querySelector('figcaption'))
		},
		groupCaption: {
			units: units(group?.querySelector('figcaption')),
			height: height(group?.querySelector('figcaption'))
		},
		title: { units: units(title), height: height(title), lines: lines(title) },
		extremes: cells.map((td) => units(td)),
		// An extreme's unit holds its box and the first word of its case's name, the rest of the
		// name running on with the cell's words (PumpGroupCombinations nameLead): one word each.
		extremeLeads: cells.map((td) =>
			(td.querySelector('[data-case-named] > :last-child')?.textContent ?? '').trim()
		),
		summaries: summaries.map((s) => units(s))
	};
}

/**
 * readCaseUnits at the size shown (soft): one unit in each place, and every box beside its name
 * (readBoxedNames). An extreme's unit is its box and its name's first word, so its box never ends
 * a line apart from its name and an unbroken name wraps beside it at one edge; the rest of the
 * name runs on as the cell's sentence wraps (EXTREMES_HEIGHT; PumpGroupCombinations nameLead).
 */
async function caseUnitsPart(page: Page, where: string, summaries: boolean) {
	const m = await page.evaluate(readCaseUnits);
	console.log(`${where}: ${JSON.stringify(m)}`);
	expect.soft(m.pumpCaption.units, `the pump chart's caption's unit, ${where}`).toBe(1);
	expect.soft(m.groupCaption.units, `the group chart's caption's unit, ${where}`).toBe(1);
	expect.soft(m.title.units, `the group table's title's unit, ${where}`).toBe(1);
	expect.soft(m.extremes.length, `the extremes with a case, ${where}`).toBeGreaterThan(0);
	expect
		.soft(
			m.extremes.every((n) => n === 1),
			`one unit in each extreme with a case, ${where}`
		)
		.toBe(true);
	expect
		.soft(
			m.extremeLeads.filter((lead) => !lead || /\s/.test(lead)),
			`each extreme's unit its box and one word of its case's name, ${where}`
		)
		.toEqual([]);
	if (summaries) {
		expect.soft(m.summaries.length, `the other cases' curve tables, ${where}`).toBeGreaterThan(0);
		expect
			.soft(
				m.summaries.every((n) => n === 1),
				`one unit in each other case's curve table's summary, ${where}`
			)
			.toBe(true);
	}
	// A box on a 12 px text's 16 px line grows no line (the title).
	expect
		.soft(m.title.height, `the group table's title 16 px a line, ${where}`)
		.toBe(16 * (m.title.lines ?? 0));
	await boxedNamesPart(page, where);
	await noSidewaysScroll(page, where);
	return m;
}

test('Leftover L10: the Pumps tab names each case by its number, its box beside its name as one unit: both figcaptions, the group table’s title, the extremes and the other cases’ curve tables; captions as tall as before, the title 16 px a line, nothing sideways, axe clean (pumps-nits.md §11.4, leftover L10)', async ({
	page
}, info) => {
	test.setTimeout(900_000);
	const viewport = page.viewportSize()!;
	const sizes =
		info.project.name === 'mobile'
			? [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]
			: [viewport];
	// The one-off, "Delivery tank 5 m higher" (case 3) shown, its other cases' station duties and
	// system curves and the pump chart's data table shown.
	await oneOff(page);
	await chooseCase(page, 'Delivery tank 5 m higher (1 change)');
	const tab = await pumpsTab(page);
	const card = await openCard(page, tab);
	await card.getByRole('checkbox', { name: "Also show the other cases' station duties" }).check();
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	await figure.getByRole('checkbox', { name: "Also show the other cases' system curves" }).check();
	await tab.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	await settle(page, 2500);
	// The captions as tall as with the case's name alone (measured on 25b45c5): one line at 1280,
	// two on a phone.
	const CAPTION: Readonly<Record<string, number>> = {
		'1280x800': 20,
		'390x844': 40,
		'360x740': 40,
		'320x640': 40
	};
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		const where = `the one-off, case 3 shown, at ${sizeOf(page)}`;
		const m = await caseUnitsPart(page, where, true);
		expect
			.soft(m.pumpCaption.height, `the pump chart's caption, ${where}`)
			.toBe(CAPTION[sizeOf(page)]);
		expect
			.soft(m.groupCaption.height, `the group chart's caption, ${where}`)
			.toBe(CAPTION[sizeOf(page)]);
	}
	await page.setViewportSize(viewport);
	await axeClean(page, `the one-off, case 3 shown, at ${sizeOf(page)}`);

	// The lineups, the 40-character case name shown (case 4).
	const project = projectOf('lineups');
	project.scenarios!.find((s) => s.id === 'S4')!.name = LONG_CASE;
	await lineups(page, project);
	await chooseCase(page, `${LONG_CASE} (1 change)`);
	await settle(page, 2500);
	for (const size of sizes) {
		await page.setViewportSize(size);
		await settle(page, 1000);
		await caseUnitsPart(page, `the lineups, the long case shown, at ${sizeOf(page)}`, false);
	}
	await page.setViewportSize(viewport);
	await axeClean(page, `the lineups, the long case shown, at ${sizeOf(page)}`);
});

// ---- Group C: canvases, labels and legends (pumps-nits.md §11.5) -------------------------------

/** The sizes each group C test reads: 1280×800 on the desktop, 390, 360 and 320 on the phone. */
function groupCSizes(page: Page, isMobile: boolean) {
	const viewport = page.viewportSize()!;
	return isMobile
		? [viewport, { width: 360, height: 740 }, { width: 320, height: 640 }]
		: [viewport];
}

// Leftover L19 (pumps-nits.md §8.14 bullet 7): pumps sharing a label were named in the pumps'
// order, so in the four-speeds view "Pump P1, Pump P2, Pump P3" read over dots lying P3, P2, P1
// from left to right (x 81.5, 92.6 and 102.0 at 1280). Now in the dots' order, from left to right;
// dots 3 px apart or closer (from the first of their run) keep the pumps' order.
test('Leftover L19: a label the pumps share names them in their dots’ order from left to right, in the four-speeds view at 1280×800, 390×844, 360×740 and 320×640 (pumps-nits.md §11.5)', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	const soft = expect.configure({ soft: true });
	await fourSpeeds(page);
	const tab = await pumpsTab(page);
	await openCard(page, tab);
	await settle(page, 2500);
	// The members, in the placer's items in the pumps' order (the group chart's datasets').
	const pumps = ['Pump P1', 'Pump P2', 'Pump P3', 'Pump P4'];
	let read = 0;
	for (const size of groupCSizes(page, isMobile)) {
		await page.setViewportSize(size);
		await settle(page, 1500);
		const where = `four speeds at ${sizeOf(page)}`;
		await expect
			.poll(
				async () => {
					const g = (await page.evaluate(readPointLabels)).group;
					return !!g?.points && g.points.plot.right <= g.canvas.width + 0.5;
				},
				{ timeout: 30_000 }
			)
			.toBe(true);
		const placed = (await page.evaluate(readPointLabels)).group!.points!;
		const members = placed.items.flatMap((it, i) => (it.kind === 'member' ? [i] : []));
		soft(members.length, `four members on the group chart, ${where}`).toBe(4);
		const nameOf = (i: number) => pumps[members.indexOf(i)]!;
		for (const label of placed.labels.filter((l) => l.kind === 'member')) {
			// Written out here: the dots from left to right, a run of dots within 3 px of its first
			// in the pumps' order.
			const runs: number[][] = [];
			for (const i of [...label.items].sort(
				(a, b) => placed.items[a]!.x - placed.items[b]!.x || a - b
			)) {
				const run = runs[runs.length - 1];
				if (run && placed.items[i]!.x - placed.items[run[0]!]!.x <= 3) run.push(i);
				else runs.push([i]);
			}
			const expected = runs.flatMap((run) => [...run].sort((a, b) => a - b)).map(nameOf);
			const xs = label.items.map((i) => `${nameOf(i)} ${placed.items[i]!.x.toFixed(1)}`);
			console.log(`${where}: "${label.text}" over ${xs.join(', ')}`);
			if (label.items.length < 2 || !label.text.startsWith('Pump ')) continue;
			read++;
			soft(label.text, `the names in the dots' order, ${where} (${xs.join(', ')})`).toBe(
				expected.join(', ')
			);
		}
	}
	// A shared label of names is read at one size at least (the four-speeds view's three running
	// pumps share one at every size measured).
	expect(read, 'a shared label of names read').toBeGreaterThan(0);
});

/** The pump chart's canvas legend as its last drawing laid it out (`data-legend`), or null. */
function readPumpLegend(): LegendDrawn | null {
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const panel = document.querySelector('[role="tabpanel"][id$="-panel-pumps"]')!;
	const figure = [...panel.querySelectorAll('figure')].find((f) =>
		squash(f.querySelector(':scope > figcaption')?.textContent).startsWith('Pump and system curves')
	);
	const json = figure?.querySelector('canvas')?.dataset.legend;
	return json ? (JSON.parse(json) as LegendDrawn) : null;
}

// Leftovers L16 to L18 (pumps-nits.md §8.14 bullets 4 to 6; §11.5), read from the pump chart's
// `data-legend`: Chart.js cut an entry wider than the canvas (the lineups' "Case 3: 1 of 4 running
// (…)" at 390 and 360 px) and drew none past half the canvas (the condenser's rings at 320 px);
// its swatches drew dashed curves solid. On a phone the other cases are now two entries, each
// toggling all its datasets; from 640 px a long entry wraps; every swatch has its curve's dashes.
for (const [view, setUp] of [
	['the one-off', oneOff],
	['lineups', lineups],
	['the condenser', condenser]
] as const) {
	test(`Group C, the charts as drawn, ${view}: the pump chart's canvas legend whole inside its canvas and its box, the other cases two entries on a phone, each swatch its curve's dashes; "BEP" drawn clear of every mark, ring, label and leader; at 1280×800, 390×844, 360×740 and 320×640 (pumps-nits.md §11.5, leftovers L16 to L18, L20)`, async ({
		page,
		isMobile
	}) => {
		test.setTimeout(420_000);
		const soft = expect.configure({ soft: true });
		await setUp(page);
		await pumpsTab(page);
		await settle(page, 2500);
		for (const size of groupCSizes(page, isMobile)) {
			await page.setViewportSize(size);
			await settle(page, 1500);
			const where = `${view} at ${sizeOf(page)}`;
			await expect
				.poll(
					async () => {
						const legend = await page.evaluate(readPumpLegend);
						return !!legend && legend.canvas.width <= size.width;
					},
					{ timeout: 30_000 }
				)
				.toBe(true);
			const legend = (await page.evaluate(readPumpLegend))!;
			const placed = (await page.evaluate(readPointLabels)).pump?.points;
			const fix = (n: number) => n.toFixed(1);
			const rings = placed?.items.filter((it) => it.kind === 'ring').length ?? 0;
			console.log(
				`${where}: the legend ${fix(legend.box.bottom - legend.box.top)} px high of ${legend.canvas.height}, ${legend.entries.length} entries; the head panel's plot ${fix((placed?.plot.bottom ?? 0) - (placed?.plot.top ?? 0))} px high; ${rings} rings; ${JSON.stringify(legend.entries.map((e) => e.text))}`
			);
			// L17, L18: every entry whole, inside the canvas and inside the legend's box.
			const out = legend.entries.filter(
				(e) =>
					e.box.left < Math.max(0, legend.box.left) - 0.5 ||
					e.box.right > Math.min(legend.canvas.width, legend.box.right) + 0.5 ||
					e.box.top < legend.box.top - 0.5 ||
					e.box.bottom > legend.box.bottom + 0.5
			);
			soft(
				out.map((e) => `"${e.text}" ${JSON.stringify(e.box)}`),
				`entries outside the canvas (${legend.canvas.width} px) or the legend's box ${JSON.stringify(legend.box)}, ${where}`
			).toEqual([]);
			// L16: each swatch with its curve's own dashes.
			soft(
				legend.entries
					.filter((e) => e.swatch && JSON.stringify(e.dash) !== JSON.stringify(e.own))
					.map((e) => `"${e.text}" ${JSON.stringify(e.dash)} for ${JSON.stringify(e.own)}`),
				`swatches without their curve's dashes, ${where}`
			).toEqual([]);
			// L20: each short label drawn ("BEP", "70 %") clear of every mark but its own point's,
			// every point label and leader (data-point-labels' `short`). Which of its four places it
			// takes, the first clear, is pinned in pump-chart-config.test.ts, each place drawn there
			// (review LO-CODE-3; the title said "at the first of four clear places", which this test
			// does not read).
			const short = placed?.short ?? [];
			console.log(
				`${where}: short labels ${JSON.stringify(short.map((l) => `${l.text}${l.drawn ? '' : ' (left out)'}`))}`
			);
			const drawnBep = short.find((l) => l.text === 'BEP')?.drawn;
			if (
				(view === 'lineups' && ['1280x800', '390x844'].includes(sizeOf(page))) ||
				(view === 'the one-off' && isMobile)
			)
				soft(drawnBep, `"BEP" drawn, ${where}`).toBe(true);
			for (const l of short.filter((x) => x.drawn)) {
				const own = (b: Box) =>
					Math.abs((b.left + b.right) / 2 - l.at.x) < 0.01 &&
					Math.abs((b.top + b.bottom) / 2 - l.at.y) < 0.01;
				const over = [
					...placed!.obstacles.filter((b) => !own(b) && boxesOverlap(b, l.box)).map(() => 'a mark'),
					...placed!.items
						.filter((it) =>
							boxesOverlap(l.box, {
								left: it.x - it.r,
								right: it.x + it.r,
								top: it.y - it.r,
								bottom: it.y + it.r
							})
						)
						.map((it) => `a ${it.kind}`),
					...placed!.labels.filter((p) => boxesOverlap(p.box, l.box)).map((p) => `"${p.text}"`),
					...placed!.labels
						.filter((p) => p.leader && segmentCrosses(p.leader, l.box))
						.map((p) => `the leader of "${p.text}"`)
				];
				soft(over, `"${l.text}" at ${JSON.stringify(l.box)} over, ${where}`).toEqual([]);
			}
			// L17: on a phone's screen the other cases' rings one entry toggling every ring.
			if (isMobile && rings >= 2) {
				const entry = legend.entries.find((e) => e.text === 'Other cases (a numbered ring each)');
				soft(entry?.datasets.length, `the rings' one entry, ${where}`).toBe(rings);
				soft(
					legend.entries.filter((e) => /^Case \d+: /.test(e.text)).map((e) => e.text),
					`no entry per case on a phone, ${where}`
				).toEqual([]);
			}
		}
	});
}

// ---- Review LO-OWNER-1, LO-CODE-2: the pump chart's stacked titles apart ------------------------

/** Adjacent stacked y-axis titles of the pump chart at least this far apart, more than a space. */
const TITLES_APART = 8;

/**
 * Record the rotated y-axis titles each canvas in the document draws (the pump chart's "Head (…)",
 * "η (…)", "P (…)" and "NPSH (…)"): each one's extent along its axis in CSS px from the canvas's
 * top, from its text's measured width, its alignment and the transform it is written under,
 * kept from the canvas's last clearing, so the last drawing's (review LO-OWNER-1).
 */
async function recordAxisTitles(page: Page) {
	await page.addInitScript(() => {
		type Title = { text: string; top: number; bottom: number };
		const w = window as unknown as { __axisTitles: WeakMap<HTMLCanvasElement, Title[]> };
		w.__axisTitles = new WeakMap();
		const proto = CanvasRenderingContext2D.prototype;
		const clear = proto.clearRect;
		proto.clearRect = function (
			this: CanvasRenderingContext2D,
			x: number,
			y: number,
			width: number,
			height: number
		) {
			if (this.canvas.isConnected) w.__axisTitles.set(this.canvas, []);
			return clear.call(this, x, y, width, height);
		};
		const fill = proto.fillText;
		proto.fillText = function (
			this: CanvasRenderingContext2D,
			text: string,
			x: number,
			y: number,
			maxWidth?: number
		) {
			const m = this.getTransform();
			// A quarter turn: a and d zero, b ±1 times the pixel ratio.
			if (
				this.canvas.isConnected &&
				Math.abs(m.a) < 1e-6 &&
				Math.abs(m.b) > 1e-6 &&
				/^(Head|η|P|NPSH) \(/.test(String(text))
			) {
				const width = this.measureText(String(text)).width;
				const align = this.textAlign;
				const start =
					align === 'center' ? x - width / 2 : align === 'right' || align === 'end' ? x - width : x;
				const scale = Math.hypot(m.a, m.b);
				const ys = [start, start + width].map((u) => (m.b * u + m.d * y + m.f) / scale);
				const list = w.__axisTitles.get(this.canvas) ?? [];
				list.push({ text: String(text), top: Math.min(...ys), bottom: Math.max(...ys) });
				w.__axisTitles.set(this.canvas, list);
			}
			return maxWidth === undefined
				? fill.call(this, text, x, y)
				: fill.call(this, text, x, y, maxWidth);
		};
	});
}

/** The pump chart's rotated titles as its canvas last drew them, from the top down. */
function readPumpAxisTitles() {
	const squash = (t: string | null | undefined) => (t ?? '').replace(/\s+/g, ' ').trim();
	const panel = document.querySelector('[role="tabpanel"][id$="-panel-pumps"]')!;
	const figure = [...panel.querySelectorAll('figure')].find((f) =>
		squash(f.querySelector(':scope > figcaption')?.textContent).startsWith('Pump and system curves')
	);
	const canvas = figure?.querySelector('canvas');
	const w = window as unknown as {
		__axisTitles: WeakMap<HTMLCanvasElement, { text: string; top: number; bottom: number }[]>;
	};
	return canvas ? [...(w.__axisTitles.get(canvas) ?? [])].sort((a, b) => a.top - b.top) : [];
}

// Review LO-OWNER-1, LO-CODE-2: each stacked panel's title is drawn centred on its panel, and a
// panel is its stack weight's share of the plot, so where a phone's canvas legend took the plot's
// height a lower panel was shorter than its title: in the one-off with its design checks, "P (kW)"
// ran into "NPSH (m)" at 320×640 with the other cases' system curves on (−1.6 px; −9.3 on main),
// 2.4 px apart at 390 and 360 (and at 320 with them off), less than a space.
test('Review LO-OWNER-1: the pump chart’s stacked axis titles 8 px apart or more, in the one-off with its design checks, the other cases’ system curves off and on, at 1280×800, 390×844, 360×740 and 320×640', async ({
	page,
	isMobile
}) => {
	test.setTimeout(300_000);
	await recordAxisTitles(page);
	await oneOff(page);
	const tab = await pumpsTab(page);
	const figure = tab.getByRole('figure', { name: /^Pump and system curves/ });
	const sizes = groupCSizes(page, isMobile);
	for (const curves of [false, true]) {
		if (curves) {
			await figure
				.getByRole('checkbox', { name: "Also show the other cases' system curves" })
				.check();
			await settle(page);
		}
		for (const size of sizes) {
			await page.setViewportSize(size);
			await settle(page, 1500);
			const where = `the one-off, the other cases' system curves ${curves ? 'on' : 'off'}, at ${sizeOf(page)}`;
			await expect
				.poll(async () => (await page.evaluate(readPumpAxisTitles)).length, { timeout: 30_000 })
				.toBe(4);
			const titles = await page.evaluate(readPumpAxisTitles);
			const gaps = titles.slice(1).map((t, i) => ({
				between: `${titles[i]!.text} / ${t.text}`,
				gap: t.top - titles[i]!.bottom
			}));
			console.log(
				`${where}: ${titles.map((t) => `"${t.text}" ${t.top.toFixed(1)} to ${t.bottom.toFixed(1)}`).join(', ')}; gaps ${gaps.map((g) => `${g.between} ${g.gap.toFixed(1)}`).join(', ')}`
			);
			expect
				.soft(
					titles.map((t) => t.text.replace(/ \(.*$/, '')),
					`the four titles from the top, ${where}`
				)
				.toEqual(['Head', 'η', 'P', 'NPSH']);
			expect
				.soft(
					gaps
						// To 0.1 px, as measured: the floor's 8 px is met exactly where it binds.
						.filter((g) => Math.round(g.gap * 10) / 10 < TITLES_APART)
						.map((g) => `${g.between} ${g.gap.toFixed(1)} px`),
					`titles less than ${TITLES_APART} px apart, ${where}`
				)
				.toEqual([]);
		}
		await page.setViewportSize(sizes[0]!);
	}
});
