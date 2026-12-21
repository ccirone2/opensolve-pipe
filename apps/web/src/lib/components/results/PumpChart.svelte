<!--
	Pump chart (design §5): the pump curve at the operating speed (solid inside its data, dashed
	where extrapolated), the system curve and the operating point, with axes in display units.
	Below the head, on the same flow axis, the panels the pump has data for (proposal
	pump-chart.md §4): efficiency, shaft power, and NPSHr against NPSHa along the system curve,
	each with its duty value and a vertical line at the duty through them all. Under it, the
	reading block (owner, 2026-12-20): a row per panel, its toggle chip (remembered in this browser)
	and its values at one flow, every field always there; the pointer over the chart sets the flow,
	else the duty, and a slider out of sight until focused serves the keyboard. For
	a speed-controlled pump (CLAUDE.md D11) the operating speed is the one it was solved to run at,
	and the labels say so.
	The system curve is computed on demand for the same solve (D10): while it is computed (with
	Cancel), when it fails or was cancelled and where points have no head (no steady state, an
	undetermined head, no convergence, not computed), the chart says so; once shown, it says how it
	was computed and links to the pump's trace, which defines it. A data table under the chart lists
	the same points, and why each without a head has none, told with element names and in display
	units (with the server's sentence under Details) when `names` are given. The focus follows the control a keyboard
	user pressed from Cancel to the button that computes the curve again, and back. Chart.js is
	loaded only when a chart is shown.

	Other cases (proposal scenario-manager.md §6.13): the case shown keeps this encoding; every
	other solved case with a result for this pump is drawn in slate, a ring tagged with its case's
	number (`tags`, pump-chart.ts caseTags: "Base", then 1 to n by the Scenarios list; owner,
	2026-11-12, nit 5, Q1 "Shapes go too", Q2 "By list place"; docs/proposals/pumps-nits.md item 5,
	slice 5b): its operating point and, where the pump runs at another speed, its pump curve. Their system curves are computed only on request (each costs about 41 solves), one
	at a time, with Cancel. Checkboxes choose the cases shown (at most six at once); the data table
	lists the operating points by case. The choice is the page's, one for this list and the Pumps
	together card's (proposal pumps-results-layout.md §9 S8): `unticked` and `ontick`. A case in
	which this pump is off takes no slot while their system curves are not asked for: it has no box,
	and a line under the list names it. Every list and table shows each case's number in a box
	(CaseTag), the case shown's too (`caseTag`); no character designates a case.

	Design checks (CLAUDE.md D19): with checks on, a chip shows their limits: the preferred and
	allowable operating regions shaded under the curves, the minimum flow, the NPSHa the NPSH margin
	check requires and the motor's rating, each told in a note. Never the verdicts: Results →
	Checks has those.
-->
<script lang="ts">
	import { tick, untrack } from 'svelte';
	import type { PumpResult, UnitPreferences } from '$lib/api/types';
	import type { SystemCurveState } from '$lib/state/project.svelte';
	import type { ChartImageSource } from '$lib/utils/export/chart-image';
	import { DISCLAIMER } from '$lib/components/links';
	import { STALE_CHUNK_MESSAGE } from '$lib/utils/export/load';
	import type { Chart as ChartInstance } from 'chart.js';
	import { notLabelledNote, type NotLabelledPoint } from '$lib/utils/point-labels';
	import type {
		CursorReading,
		LegendDrawn,
		PanelsLaid,
		PointLabelsDrawn
	} from '$lib/utils/pump-chart-config';
	import {
		chartHeightRem,
		chartNotes,
		chartReadout,
		readoutRows,
		bepPercent,
		checksDrawn,
		loadFoldedPanels,
		loadTableShown,
		caseNamed,
		caseStateWords,
		caseTagOf,
		MAX_CHART_CASES,
		offCasesNote,
		otherCasesData,
		pumpChartCases,
		PANEL_LABELS,
		PANEL_WEIGHTS,
		STRIP_REM,
		pumpChartData,
		pumpLine,
		saveFoldedPanels,
		saveTableShown,
		valueNotes,
		type CaseNumber,
		type FoldKey,
		type OtherCaseInput,
		type PanelKey,
		type PumpChecksInput,
		type SystemCurveNames
	} from '$lib/utils/pump-chart';
	import { mediaQuery } from '$lib/utils/media.svelte';
	import { scrollRegion } from '$lib/utils/scroll-focus';
	import {
		boundWords,
		lineDrawn,
		verticalSummary,
		type RayBound
	} from '$lib/utils/system-curve-line';
	import CaseNamed from '$lib/components/ui/CaseNamed.svelte';
	import CaseTag from '$lib/components/ui/CaseTag.svelte';
	import Icon from '$lib/components/ui/Icon.svelte';
	import CurveTable from './CurveTable.svelte';
	import IssueDetail from './IssueDetail.svelte';
	import { formatNumber } from '$lib/utils/units';

	interface Props {
		result: PumpResult;
		/** Pump name, for the chart's title and accessible description. */
		name: string;
		prefs: UnitPreferences;
		/** Flow range of the curve's points at rated speed (m³/s), from the solved project. */
		ratedRange?: [number, number] | null;
		/** Names (and kinds as solved) to tell why a system-curve point has no head. */
		names?: SystemCurveNames | null;
		/** The design checks as solved (D19), whose limits the chart can show. */
		checks?: PumpChecksInput | null;
		/** The pump's system curve for the same solve (undefined: not requested). */
		system?: SystemCurveState;
		/** Compute the system curve (again, after a failure or a cancellation). */
		onretry?: () => void;
		/** Cancel the system curve while it is computed. */
		oncancel?: () => void;
		/** Open the pump's trace, which defines the system curve (H_sys) among its equations. */
		ontrace?: () => void;
		/**
		 * Show the Results view Checks, with the focus on its tab: the verdicts of the design
		 * checks whose limits the chart draws (pumps-results-layout.md §5.3, D19).
		 */
		onchecks?: () => void;
		/** Another pump of the solve is speed-controlled and on: it keeps regulating in the system curve. */
		othersControlled?: boolean;
		/** The case shown, in a project with scenarios ("Winter"): the caption names it. */
		caseName?: string;
		/** The case shown's number (pump-chart.ts caseTags): its "(shown)" tag and table row. */
		caseTag?: CaseNumber;
		/** Other cases with a result for this pump (their system curve when computed). */
		others?: readonly OtherCaseInput[];
		/**
		 * The other cases not to draw (keys): those the user unticked, under this list or the card's,
		 * and those past this chart's cap at an untick (pumps-results-layout.md §9 S8, page state).
		 */
		unticked?: readonly string[];
		/**
		 * Every case's number (pump-chart.ts caseTags of the project), one for the whole Pumps tab:
		 * each other case's ring, box and words (nit 5, slice 5b). Every case of `others` has one.
		 */
		tags?: Readonly<Record<string, CaseNumber>>;
		/** Tick or untick another case: the page's one choice of cases (§9 S8). */
		ontick?: (key: string, on: boolean) => void;
		/** The other cases' system curves: requested (true) or not. */
		overlayCurves?: boolean;
		/** Request or drop the other cases' system curves, for the other cases the chart draws. */
		onoverlay?: (on: boolean) => void;
		/** Overlay curves being computed: how many of how many (null: none). */
		overlayProgress?: { done: number; total: number } | null;
		/** Cancel the overlay curves still being computed. */
		oncanceloverlay?: () => void;
		/**
		 * What an image of the chart names and whether one can be made of these results (proposal
		 * export.md §5.5): without it, no Download image is offered.
		 */
		image?: ChartImageSource;
		/**
		 * The canvas, or what stands in its place (bindable): the Pumps tab's section nav pins only
		 * once it has scrolled out (proposal pumps-results-layout.md §5.4 Place).
		 */
		canvasArea?: HTMLElement | null;
	}

	let {
		result,
		name,
		prefs,
		ratedRange = null,
		names = null,
		checks = null,
		system,
		onretry,
		oncancel,
		ontrace,
		onchecks,
		othersControlled = false,
		caseName,
		caseTag = 'Base',
		others = [],
		unticked = [],
		tags = { '': 'Base' },
		ontick,
		overlayCurves = false,
		onoverlay,
		overlayProgress = null,
		oncanceloverlay,
		image,
		canvasArea = $bindable(null)
	}: Props = $props();
	const id = $props.id();

	/**
	 * The cases with a box, those drawn (at most MAX_CHART_CASES - 1) and those that take no slot,
	 * by the page's choice (pumps-results-layout.md §9 S8 Slots).
	 */
	const cases = $derived(pumpChartCases(others, unticked, overlayCurves));
	const shownOthers = $derived(cases.shown);
	const shownKeys = $derived(new Set(shownOthers.map((o) => o.key)));
	/** A case's number (caseTags): fixed by case, whatever is ticked or drawn (nit 5, rule 4). */
	const tagOf = (key: string) => caseTagOf(tags, key);
	const otherData = $derived(
		otherCasesData(
			shownOthers,
			prefs,
			ratedRange?.[0] != null && ratedRange?.[1] != null ? [ratedRange[0], ratedRange[1]] : null,
			result.speed,
			names,
			tags
		)
	);
	/**
	 * "Off in this case (no operating point): case 1: …", for the cases that take no slot (§6.2
	 * S8), each by its number: under the list on screen, and in the image's footer.
	 */
	const offNote = $derived(
		offCasesNote(
			cases.off.map((o) => ({
				tag: tagOf(o.key),
				label: o.stale ? `${o.name} (out of date)` : o.name
			}))
		)
	);

	/** The nearest ancestor that scrolls down (the Results pane's scroller), else the page's. */
	function scrollerOf(node: HTMLElement): Element {
		for (let el = node.parentElement; el; el = el.parentElement) {
			const y = getComputedStyle(el).overflowY;
			if ((y === 'auto' || y === 'scroll') && el.scrollHeight > el.clientHeight) return el;
		}
		return document.scrollingElement ?? document.documentElement;
	}
	/**
	 * The switch held at the place it was pressed while the curves that press asked for arrive
	 * (S8 second check LAYOUT-2): `keep` scrolls it back, `end` lets it go. Not reactive.
	 */
	let held: { keep: () => void; end: () => void } | null = null;
	/** The user's own next step, whatever it is: a press, a key, a wheel or a touch ends a hold. */
	const OWN_STEPS = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const;
	/**
	 * "Also show the other cases' system curves" keeps its place under the pointer (ui-guide, a
	 * press moves nothing under the pointer; S8 review LAYOUT-1): switching the curves changes the
	 * boxes above it, since a case in which this pump is off has a box and a slot only while they
	 * are on (pumps-results-layout.md §9 S8 Slots). So its scroller scrolls by what it moved, as a
	 * pressed heading's box does (ResultsTable pressHeading); where the browser already kept it in
	 * place (scroll anchoring) it moved nothing, and nothing scrolls. With the data table shown,
	 * each curve the press asked for adds its table above the switch as it answers (§5.3 The data
	 * region), so while they are computed the switch is held (S8 second check LAYOUT-2): the
	 * update that changes what is drawn above it scrolls it back (`aboveSwitch` below: a table, a
	 * case's box, its words, its off line or its row, the note naming the rings left out), and so
	 * does each change of the figure's size before it is painted, until the last curve has answered
	 * or the user takes a step of their own (then a press lands where they aim).
	 */
	async function switchOverlay(input: HTMLInputElement) {
		const before = input.getBoundingClientRect().top;
		const keep = () => {
			if (!input.isConnected) return;
			const moved = input.getBoundingClientRect().top - before;
			if (Math.abs(moved) > 0.5) scrollerOf(input).scrollTop += moved;
		};
		onoverlay?.(input.checked);
		await tick();
		keep();
		const figure = input.closest('figure');
		if (!input.checked || !overlayProgress || !figure || !input.isConnected) return;
		if (typeof ResizeObserver === 'undefined') return;
		const observer = new ResizeObserver(keep);
		observer.observe(figure);
		const end = () => {
			observer.disconnect();
			for (const type of OWN_STEPS) window.removeEventListener(type, end, true);
			if (held?.end === end) {
				held = null;
				closing = false;
			}
		};
		for (const type of OWN_STEPS)
			window.addEventListener(type, end, { capture: true, passive: true });
		held = { keep, end };
		closing = false;
	}
	/**
	 * The other cases the chart shown was last drawn with (`otherData` at its drawing), set as each
	 * drawing is made (pumps-nits.md §11.4, leftover L25).
	 */
	let drawnWith = $state.raw<unknown>(null);
	/**
	 * Every curve has answered, and the hold waits for the chart to be drawn with the cases now
	 * current before it lets go (leftover L25). Not reactive.
	 */
	let closing = false;
	/** No chart can be drawn: the hold has no drawing to wait for. */
	const noDrawing = () => cannotDraw || !canvas;
	// The last curve answered (or the rest cancelled): its table is drawn, so keep the switch in
	// place once more. The notes' line naming the rings left out stays as it was until the chart
	// is drawn again (`notLabelled`), and that drawing can change it (the last curve rescaling the
	// axes: other rings left out, or none): so the hold lets go at the drawing of whatever cases
	// are current once the last answer is in, never at the answer itself (pumps-nits.md §11.4,
	// leftover L25; review RACE-2's limit), or at once where the chart shown was already drawn with
	// them or none can be drawn. Waiting for the cases current, not those of the last answer, lets
	// go too where they change again before any drawing (critique CR-ENG-5).
	$effect(() => {
		if (overlayProgress) return;
		untrack(() => {
			if (!held) return;
			held.keep();
			if (drawnWith === otherData || noDrawing()) held.end();
			else closing = true;
		});
	});
	// A drawing of the cases current (or no drawing possible) while the hold waits: the switch kept
	// in place once more as that drawing changes what is above it, then let go (leftover L25).
	$effect(() => {
		const drawnCases = drawnWith;
		const current = otherData;
		const none = noDrawing();
		untrack(() => {
			if (!closing || !held || (drawnCases !== current && !none)) return;
			held.keep();
			held.end();
		});
	});
	// Another pump shown, or the chart gone: nothing more to hold.
	$effect(() => () => held?.end());
	/** The other cases with a system curve: each has its table last in the data region (§5.3). */
	const othersWithCurves = $derived(otherData.filter((o) => o.system));
	/**
	 * The case shown in words, by its number: "case 2: Winter", the base case its name alone
	 * (caseNamed): the image's title and Download image's name, where the caption draws its box
	 * beside its name (docs/proposals/pumps-nits.md §11.4, leftover L10).
	 */
	const caseTitle = $derived(caseName ? caseNamed(caseTag, caseName) : undefined);
	/**
	 * What is drawn above the switch that the other cases can change while it is held, as one
	 * string, so it changes only as that layout does, not at every state of a case's curve: each
	 * listed case's box with its words (its name, "(out of date)") and its off line, the line naming
	 * the cases that take no slot, the notes' line naming the rings left out (`notLabelled`, below),
	 * and, with the data region shown, each case's row in "Operating points by case" and each
	 * system curve's table (review RACE-1, RACE-2). A Solve all run that overlaps the hold adds,
	 * removes or changes cases as it answers, with no table drawn (ProjectStore.loadSystemCurve
	 * waits for it).
	 */
	const aboveSwitch = $derived.by(() =>
		[
			...cases.listed.map((o) => [o.key, o.name, o.stale, o.result.status].join('\u0001')),
			offNote ?? '',
			notLabelled ?? '',
			...(tableShown
				? [
						'\u0002',
						...otherData.map((o) => o.key),
						'\u0002',
						...othersWithCurves.map((o) => o.key)
					]
				: [])
		].join('\u0000')
	);
	// What is drawn above the switch changes in an update: a curve that answers draws its table, a
	// case the run solves comes, goes or changes, a drawing of the chart names other rings. Keep the
	// switch in place in that same update (S8 second check LAYOUT-2). A browser runs the
	// ResizeObserver above only at its next frame, and a press or a read in a task before it found
	// the switch 56 px lower (CI run 43438550309). An update that moves nothing above it keeps
	// nothing (review RACE-3); no hold, nothing kept.
	$effect(() => {
		void aboveSwitch;
		untrack(() => held?.keep());
	});

	// The range as numbers, so a new array with the same values does not rebuild the chart.
	const low = $derived(ratedRange?.[0] ?? null);
	const high = $derived(ratedRange?.[1] ?? null);
	const curve = $derived(system?.status === 'ready' ? system.curve : null);
	const data = $derived(
		pumpChartData(
			result,
			prefs,
			low !== null && high !== null ? [low, high] : null,
			curve,
			names,
			checks
		)
	);
	const loading = $derived(system?.status === 'loading');

	/**
	 * The panels below the head that the user folded (this browser), and what is shown: the head
	 * panel and the other panels with data, each open or folded to a strip inside the plot (owner,
	 * 2026-12-20: "integrate the toggles into the chart area", then "take a fresh approach to how
	 * to progressively disclose the different chart areas"). A speed-controlled pump's speed range
	 * and the design checks' limits are always drawn; their legend entries hide each line or region
	 * (the legend's buttons below).
	 */
	let foldedKeys = $state<FoldKey[]>(loadFoldedPanels());
	const shown = $derived(
		data.panels.filter((p): p is PanelKey => p === 'head' || !foldedKeys.includes(p))
	);
	const folded = $derived(
		data.panels.filter((p): p is FoldKey => p !== 'head' && foldedKeys.includes(p))
	);
	const speedShown = $derived(!!data.facts.speedRange);
	const checksShown = $derived(!!data.checks);
	/**
	 * Room held at the figure's foot (px, below its last note) by the last panel opened or folded,
	 * so the panel stays where it was pressed with the pane at its end too (review PUMPS-NITS-B1;
	 * below).
	 */
	let tail = $state(0);
	/**
	 * A panel opened or folded stays under the pointer (ui-guide, a press moves nothing under the
	 * pointer; the owner's nits of 2026-11-12, item 1, docs/proposals/pumps-nits.md): its control is
	 * on the canvas, at the panel's top, and every panel above it keeps its height (panelFloors'
	 * `fixed`), so the canvas only grows or shrinks below that panel and nothing at or above its top
	 * moves. At the pane's end the browser pulls the pane back to its new end as the canvas
	 * shrinks (review PUMPS-NITS-B1): what it pulled is held as room at the figure's foot and
	 * scrolled back, so the canvas stays put; each press sets it anew, and it goes as it is scrolled
	 * out of sight below the pane (the effect below).
	 */
	async function toggleFold(key: FoldKey) {
		const area = canvasArea;
		const before = area?.getBoundingClientRect().top ?? 0;
		tail = 0;
		const opening = foldedKeys.includes(key);
		foldedKeys = opening ? foldedKeys.filter((p) => p !== key) : [...foldedKeys, key];
		saveFoldedPanels(foldedKeys);
		await tick();
		if (area?.isConnected) {
			const moved = area.getBoundingClientRect().top - before;
			if (Math.abs(moved) > 0.5) scrollerOf(area).scrollTop += moved;
			const left = area.getBoundingClientRect().top - before;
			if (left > 0.5) {
				tail = Math.ceil(left);
				await tick();
				if (area.isConnected) {
					scrollerOf(area).scrollTop += area.getBoundingClientRect().top - before;
				}
			}
		}
		// From the keyboard the focus stays on the panel's control: one button, kept as it folds.
	}
	// The room held goes as it leaves the pane's view below, as far as it is out of sight: what lies
	// after it is out of sight too, so nothing in view moves and the pane is never pulled back.
	$effect(() => {
		const el = figure;
		if (!tail || !el) return;
		const scroller = scrollerOf(el);
		const whole = scroller === document.scrollingElement;
		const target: EventTarget = whole ? window : scroller;
		const trim = () => {
			const bottom = whole
				? scroller.clientHeight
				: scroller.getBoundingClientRect().top + scroller.clientTop + scroller.clientHeight;
			const top = el.getBoundingClientRect().bottom - tail;
			const keep = Math.max(0, Math.min(tail, Math.ceil(bottom - top)));
			if (keep < tail) tail = keep;
		};
		target.addEventListener('scroll', trim, { passive: true });
		return () => target.removeEventListener('scroll', trim);
	});
	const phone = mediaQuery('(max-width: 639px)');
	const heightRem = $derived(chartHeightRem(data.panels, phone.current));
	/** The root font's size in px: a rem as the canvas's height is drawn. */
	const rootFontPx = () => parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
	/** Where the last drawing on screen laid the panels (their controls go over them). */
	let panelsLaid = $state.raw<PanelsLaid | null>(null);
	/**
	 * Each panel's floor as drawings measured it while open (its title's length; kept while
	 * folded), so a panel is never set shorter than its title.
	 */
	let titleFloors = $state.raw<Partial<Record<PanelKey, number>>>({});
	/** A drawing on screen laid out its panels: kept, its floors added to those known. */
	function panelsDrawn(laid: PanelsLaid) {
		panelsLaid = laid;
		const next = { ...titleFloors, ...laid.floors };
		if (JSON.stringify(next) !== JSON.stringify(titleFloors)) titleFloors = next;
	}
	/**
	 * What the canvas takes below the plot (px): the flow axis's labels and the legend, as the
	 * last drawing laid them out (6 rem before the first). Folding or opening a panel leaves it as
	 * it was (checkDatasets keeps a folded panel's legend entries).
	 */
	const belowPlot = $derived.by(() => {
		const laid = panelsLaid;
		if (!laid || !Number.isFinite(laid.height)) return 6 * rootFontPx();
		return Math.round(laid.height - (laid.plot.bottom - laid.plot.top));
	});
	/**
	 * Each panel below the head at its height with every panel open (px): its weight's share of
	 * the plot (PANEL_WEIGHTS), as the panels shared it before they folded (owner, 2026-12-20), so
	 * with every panel open the chart is as it was. Fixed while the legend is (panelFloors'
	 * `fixed`): a panel folded gives the canvas back its height less its strip's, and nothing
	 * above it moves.
	 */
	const lowerPx = $derived.by(() => {
		const plot = Math.max(0, heightRem * rootFontPx() - belowPlot);
		const total = data.panels.reduce((sum, p) => sum + PANEL_WEIGHTS[p], 0);
		return Object.fromEntries(
			data.panels
				.filter((p) => p !== 'head')
				.map((p) => [
					p,
					// Never shorter than its title (review LO-OWNER-1), where a long legend leaves a
					// phone's plot short.
					Math.max(Math.round((plot * PANEL_WEIGHTS[p] * 100) / total) / 100, titleFloors[p] ?? 0)
				])
		) as Partial<Record<PanelKey, number>>;
	});
	/** The canvas's height: every panel open's (rem), less each folded panel's height past its strip. */
	const canvasHeight = $derived.by(() => {
		if (!folded.length) return `${heightRem}rem`;
		const strip = STRIP_REM * rootFontPx();
		const less = folded.reduce((sum, p) => sum + (lowerPx[p] ?? strip) - strip, 0);
		return `${Math.round((heightRem * rootFontPx() - less) * 100) / 100}px`;
	});
	/** The canvas legend's entries as last drawn (each one a button over it). */
	let legendLaid = $state.raw<LegendDrawn | null>(null);
	/**
	 * A button over each legend entry that names datasets, named by its whole words: a wrapped
	 * entry's later rows (no swatch) add theirs to its first's, and get a button for the pointer
	 * only.
	 */
	const legendButtons = $derived(
		(legendLaid?.entries ?? []).flatMap((entry, k, all) => {
			if (!entry.datasets.some((i) => i >= 0)) return [];
			let name = entry.text;
			for (let j = k + 1; j < all.length && !all[j]!.swatch; j++) name += ` ${all[j]!.text}`;
			return [{ ...entry, name, k }];
		})
	);

	/** The flow the readout reads (display unit): the pointer's or the slider's, else the duty. */
	let cursor = $state<number | null>(null);
	const readAt = $derived(cursor ?? data.operating?.x ?? null);
	const readout = $derived(readAt === null ? [] : chartReadout(data, shown, readAt));
	/** The flow read as a percentage of the BEP's flow (the design review's item 3), if known. */
	const bepAt = $derived(bepPercent(data, readAt));
	/** The readout's rows: every field always there, its value where a line is drawn (readoutRows). */
	const rows = $derived(readoutRows(data, readAt));
	const xMax = $derived(
		Math.max(
			0,
			...pumpLine(data).map((p) => p.x),
			...(data.system ?? []).map((p) => p.x),
			data.operating?.x ?? 0
		)
	);
	// At a vertical part the system head is a range, never a bare head (open-defects-2.md C1), and
	// where any head holds "any", never the API's openHead (solver-limits.md §6.2).
	// A field without a unit (the NPSH margin ratio) reads its number alone.
	const readValue = (item: { bound?: RayBound; value: number | null; unit: string }) =>
		item.value === null
			? ''
			: item.bound === 'both'
				? 'any'
				: `${item.bound === 'lower' ? '≥ ' : item.bound === 'upper' ? '≤ ' : ''}${fmt(item.value)}${
						item.unit ? ` ${item.unit}` : ''
					}`;
	const readoutText = $derived(
		readout
			.map((r) =>
				r.bound === 'both'
					? `${r.label} any`
					: `${r.label} ${r.bound ? `${boundWords(r.bound)} ` : ''}${fmt(r.value)} ${r.unit}`
			)
			.join(', ')
	);
	/** The chart drawn on screen (not reactive): the cursor redraws it, the pointer reads it. */
	let drawnChart: ChartInstance<'line'> | null = null;
	let cursorNow: number | null = null;
	/**
	 * The readout drawn on the canvas (owner, 2026-12-20: "you cant see the pump curve and the data
	 * at the same time", then "put the dynamic numbers on the top right, and stack them vertical"):
	 * each shown panel's line values one under another in its top-right corner, at the duty or the
	 * flow read, and a dot on each line at the cursor; never in the image.
	 */
	let readingNow: CursorReading | null = null;
	const READING_AXES: Readonly<Record<PanelKey, string>> = {
		head: 'y',
		efficiency: 'yEfficiency',
		power: 'yPower',
		npsh: 'yNpsh'
	};
	$effect(() => {
		cursorNow = cursor;
		readingNow =
			readAt === null
				? null
				: {
						flow: `${fmt(readAt)} ${data.flowUnit}`,
						atCursor: cursor !== null,
						...(bepAt !== null ? { note: `${formatNumber(bepAt, 3)} % of BEP` } : {}),
						panels: rows
							.filter((row) => row.panel === 'head' || shown.includes(row.panel))
							.map((row) => ({
								axis: READING_AXES[row.panel],
								items: row.fields.map((field) => ({
									// "Power", so the name and its value fit the column beside the chart.
									label: field.key === 'power' ? 'Power' : field.short,
									text: field.value === null ? '—' : readValue(field),
									y: field.value !== null && field.bound !== 'both' ? field.value : null,
									...(field.swatch
										? {
												color: field.swatch.color,
												...(field.swatch.dash ? { dash: field.swatch.dash } : {})
											}
										: {})
								}))
							}))
					};
		drawnChart?.draw();
	});
	/**
	 * A legend entry's button pressed: what it names hidden, or shown where all of it is hidden (a
	 * collapsed entry's datasets together, as the canvas legend's own click; legendClick).
	 */
	function toggleLegend(datasets: readonly number[]) {
		const chart = drawnChart;
		if (!chart) return;
		const indices = datasets.filter((i) => i >= 0 && i < chart.data.datasets.length);
		const show = indices.every((i) => !chart.isDatasetVisible(i));
		for (const i of indices) chart.setDatasetVisibility(i, show);
		chart.update();
	}
	/**
	 * The head panel's card of values on a canvas too narrow for the reading's column (px from the
	 * panel's top to the card's foot: pump-chart-config's flowLines), so Back to the duty stands
	 * under it.
	 */
	const headCardPx = $derived(
		4 +
			6 +
			17 *
				(1 +
					(bepAt !== null ? 1 : 0) +
					(rows.find((row) => row.panel === 'head')?.fields.length ?? 0))
	);
	function pointerRead(event: PointerEvent) {
		const chart = drawnChart;
		const scale = chart?.scales.x;
		if (!chart || !scale) return;
		const { left, right } = chart.chartArea;
		if (event.offsetX < left || event.offsetX > right) return;
		const flow = scale.getValueForPixel(event.offsetX);
		if (flow !== undefined) cursor = Math.min(xMax, Math.max(0, flow));
	}
	let figure: HTMLElement | undefined = $state();
	let readSlider: HTMLInputElement | undefined = $state();
	/**
	 * Back to the duty: the button goes out of sight as it is pressed, so the focus moves to the
	 * slider it belongs to (pumps-results-layout.md F40, §7 Focus), as on the group chart, when it
	 * was pressed from the keyboard; pressed with a pointer, to the figure, so the slider (out of
	 * sight until focused) does not appear under a tap.
	 */
	function backToDuty(event: MouseEvent) {
		cursor = null;
		const keyboard = event.detail === 0;
		void tick().then(() => (keyboard ? readSlider : figure)?.focus({ preventScroll: true }));
	}
	let cancelButton: HTMLButtonElement | undefined = $state();
	/** The button that computes the curve again (failed, cancelled or not computed). */
	let retryButton: HTMLButtonElement | undefined = $state();
	/** Cancel the other cases' system curves, and the switch it belongs to (open-defects.md F1). */
	let overlayCancel: HTMLButtonElement | undefined = $state();
	let overlaySwitch: HTMLInputElement | undefined = $state();
	let canvas: HTMLCanvasElement | undefined = $state();
	let unavailable = $state(false);
	/** The data table shown: remembered in this browser (pumps-results-layout.md §9 S7). */
	let showTable = $state(loadTableShown('pump'));
	function toggleTable() {
		showTable = !showTable;
		saveTableShown('pump', showTable);
	}

	/** The chart chunk could not be loaded (a redeploy, or a dropped connection): the table is shown. */
	let loadFailed = $state(false);
	/** No chart: the data region is shown, and every curve table in it open (§9 S7). */
	const cannotDraw = $derived(unavailable || loadFailed);
	const tableShown = $derived(showTable || cannotDraw);
	/**
	 * The curve tables the user opened or closed, by table: kept while the data region is hidden
	 * and shown again (§9 S7).
	 */
	let tablesOpen = $state<Record<string, boolean | undefined>>({});

	const fmt = (v: number) => formatNumber(v, 4);
	/** The flow read, in words (the reading block's first line, and its rows' group's name). */
	const readAtWords = $derived(
		readAt === null
			? 'Point at the chart to read its lines at a flow'
			: `${cursor === null ? 'At the duty' : 'At'} ${fmt(readAt)} ${data.flowUnit}`
	);
	const off = $derived(result.status === 'off');
	/**
	 * "Operating points by case" (pumps-results-layout.md §5.3, the data region): the case shown
	 * first, then the other cases drawn, each with its case's number (a box in its row header);
	 * the speed a bare number under "Speed (%)" ("—" for an off pump).
	 */
	const caseRows = $derived([
		{
			key: '',
			shown: true,
			tag: caseTag,
			label: `${caseName ?? 'This case'} (shown)`,
			flow: data.operating ? fmt(data.operating.x) : data.held ? '0' : '—',
			head: data.operating ? fmt(data.operating.y) : data.held ? fmt(data.held.y) : '—',
			speed: off ? '—' : formatNumber(result.speed * 100, 4),
			state: caseStateWords(result)
		},
		...otherData.map((o) => ({
			key: o.key,
			shown: false,
			tag: o.tag,
			label: o.label,
			...o.row
		}))
	]);
	/** An element id for another case ('' is the base case). */
	const caseId = (key: string) => key || 'base';
	const controlled = $derived(!!result.control);
	/** How a speed-controlled pump's speed was set: solved for its setpoint, or a drive limit. */
	const controlNote = $derived.by(() => {
		switch (result.control?.state) {
			case 'active':
				return ' (flow control)';
			case 'max_speed':
			case 'no_flow':
				return ' (flow control, at maximum speed)';
			case 'min_speed':
				return ' (flow control, at minimum speed)';
			default:
				return '';
		}
	});
	/**
	 * "100 % speed", "87.32 % speed (flow control)", or for an off pump "its set speed (100 %)"
	 * ("its maximum speed" for a speed-controlled one).
	 */
	const speedText = $derived(
		off
			? `its ${controlled ? 'maximum' : 'set'} speed (${formatNumber(result.speed * 100, 4)} %)`
			: `${formatNumber(result.speed * 100, 4)} % speed${controlNote}`
	);

	const summary = $derived.by(() => {
		const parts = [
			`Pump curve of ${name} at ${speedText}${off ? ', for reference: the pump is off' : ''}`
		];
		// Drawn where some point is, a vertical part's foot too, each vertical part said (C1), and a
		// vertical where any head holds (solver-limits.md §6.2).
		if (data.system && lineDrawn(data.system))
			parts.push(`system curve${verticalSummary(data.systemRays, data.flowUnit, data.headUnit)}`);
		const op = data.operating;
		const held = data.held;
		const at = op
			? `; operating point ${fmt(op.x)} ${data.flowUnit} at ${fmt(op.y)} ${data.headUnit}`
			: held
				? `; held at zero flow, ${fmt(held.y)} ${data.headUnit} across the pump`
				: '';
		const extrapolated = data.extrapolated.length
			? '; dashed: extrapolated beyond the curve data'
			: '';
		// Each by the number its ring is tagged with on the canvas, "case 3: Winter", the base case
		// by its name, as the group chart's says them (nit 5, slice 5b, rule 4).
		const otherPoints = otherData.length
			? `; other cases' operating points: ${otherData
					.map((o) =>
						o.operating
							? `${caseNamed(o.tag, o.label)} ${fmt(o.operating.x)} ${data.flowUnit} at ${fmt(o.operating.y)} ${data.headUnit}`
							: `${caseNamed(o.tag, o.label)} ${o.row.state.toLowerCase()}`
					)
					.join('; ')}`
			: '';
		const below = shown.filter((p) => p !== 'head').map((p) => PANEL_LABELS[p].toLowerCase());
		const panels = below.length ? `; below, on the same flow axis: ${below.join(', ')}` : '';
		const bep = data.facts.bep;
		const best = bep
			? `; best efficiency point ${fmt(bep.efficiency.y)} % at ${fmt(bep.head.x)} ${data.flowUnit}`
			: '';
		const range = data.facts.speedRange;
		const speeds =
			speedShown && range
				? `; speed range from ${fmt(range.min.speed)} % to ${fmt(range.max.speed)} % speed${
						range.iso.length ? ', with lines of constant efficiency' : ''
					}`
				: '';
		const limits =
			checksShown && checksDrawn(data, shown)
				? "; with the design checks' limits, which the notes below list"
				: '';
		return `${parts.join(' and ')}${at}${extrapolated}${best}${panels}${speeds}${limits}${otherPoints}.`;
	});

	/** The panels' curves as tables (the chart's long description), for the panels shown. */
	const curveTables = $derived(
		[
			shown.includes('efficiency') && data.efficiency
				? {
						key: 'efficiency',
						caption: `Efficiency curve at ${speedText}`,
						column: 'Efficiency (%)',
						rows: data.efficiency.curve
					}
				: null,
			shown.includes('power') && data.power
				? {
						key: 'power',
						caption: `Shaft power curve at ${speedText}`,
						column: `Shaft power (${data.powerUnit})`,
						rows: data.power.curve
					}
				: null,
			shown.includes('npsh') && data.npsh?.required
				? {
						key: 'npshr',
						caption: `NPSHr curve at ${speedText}`,
						column: `NPSHr (${data.headUnit})`,
						rows: data.npsh.required
					}
				: null,
			...(speedShown && data.facts.speedRange
				? (['min', 'max'] as const).map((limit) => {
						const line = data.facts.speedRange![limit];
						return {
							key: `speed-${limit}`,
							caption: `Pump curve at ${fmt(line.speed)} % speed (${limit === 'min' ? 'minimum' : 'maximum'})`,
							column: `Head (${data.headUnit})`,
							rows: line.curve
						};
					})
				: [])
		].filter((table) => table !== null)
	);
	/** The figure's sentences under the chart, which the image's footer repeats (export.md §3.4). */
	const notes = $derived(
		chartNotes({
			data,
			result,
			system,
			othersControlled,
			shown,
			speedShown,
			checksShown,
			others: otherData
		})
	);
	/** The notes about the values, in the screen's order (pumps-results-layout.md §5.3). */
	const valued = $derived(valueNotes(notes, data));
	/** The system curve's request line: being computed, failed, or not computed (the strip's). */
	const curveState = $derived(notes.curve?.kind === 'missing' ? null : notes.curve);
	/**
	 * The live lines are drawn empty before their progress is said (pumps-results-layout.md §7 Live
	 * regions, F17): PumpsView mounts the chart in the flush that starts its system curve (the
	 * Pumps tab opened, a pump chosen), and a polite line inserted already holding its words is not
	 * announced. Two frames: the first one's callbacks run before it draws the empty lines.
	 */
	let linesDrawn = $state(false);
	$effect(() => {
		let frame = requestAnimationFrame(() => {
			frame = requestAnimationFrame(() => (linesDrawn = true));
		});
		return () => cancelAnimationFrame(frame);
	});
	/** What the system curve's line says: its progress once the line has been drawn empty. */
	const curveLine = $derived(curveState?.kind === 'loading' && !linesDrawn ? null : curveState);
	/** What the other cases' line says, on the same rule. */
	const overlayLine = $derived(linesDrawn ? overlayProgress : null);
	/** The points without a head, a plain line after the request's (§5.2: no mark on a fact). */
	const coverage = $derived(notes.curve?.kind === 'missing' ? notes.curve.text : null);
	/** The strip has nothing to show: it takes no room (its live line stays, empty). */
	const stripIdle = $derived(!notes.pump && !curveLine && !coverage);

	// Before the DOM drops Cancel when the curve stops loading (cancelled, computed or failed): if
	// it has the focus, what replaces it takes it: the button to compute it again, else the chart.
	$effect.pre(() => {
		if (loading) return;
		const cancel = untrack(() => cancelButton);
		if (!cancel || document.activeElement !== cancel) return;
		void tick().then(() => (retryButton ?? figure)?.focus());
	});

	// And back: before the DOM drops the button that computes the curve again (Compute the system
	// curve, Try again) as the curve starts loading, if it has the focus, Cancel takes it, else the
	// chart.
	$effect.pre(() => {
		if (!loading) return;
		const retry = untrack(() => retryButton);
		if (!retry || document.activeElement !== retry) return;
		void tick().then(() => (cancelButton ?? figure)?.focus());
	});

	// Before the DOM drops Cancel the other cases' system curves as their progress ends (cancelled
	// or every curve answered): if it has the focus, the switch it belongs to takes it, still
	// ticked, else the chart; the handover above (docs/proposals/open-defects.md F1).
	$effect.pre(() => {
		if (overlayProgress) return;
		const cancel = untrack(() => overlayCancel);
		if (!cancel || document.activeElement !== cancel) return;
		void tick().then(() => (overlaySwitch ?? figure)?.focus());
	});

	/**
	 * The chart chunk: Chart.js and the image renderer, kept once loaded, so the image never waits
	 * for it again (export.md §5.5). Not reactive: `drawn` says when it is there.
	 */
	let chartModule: typeof import('./chart-setup') | null = null;
	/**
	 * The chart chunk's import while it is in flight: a drawing asked for meanwhile (the cases
	 * changing twice in one go) waits on that one import, never a second one of the same chunk.
	 * The same module either way in a browser; Vitest's module runner hands a second import of a
	 * mocked module, made while the first is pending, the real module (pumps-nits.md §11.4,
	 * leftover L25). Not reactive.
	 */
	let chunkLoading: Promise<typeof import('./chart-setup')> | null = null;
	/** The chart shown has been drawn: an image can be made of it. */
	let drawn = $state(false);

	$effect(() => {
		const element = canvas;
		const d = data;
		const speed = speedText;
		const drawnCases = otherData;
		const panels = shown;
		const strips = folded;
		const root = rootFontPx();
		const panelPx = { panels: lowerPx, strip: STRIP_REM * root };
		const speedRange = speedShown;
		const checkLimits = checksShown;
		// A phone's screen: each ring labelled by its number alone (the list names it; rule 4).
		const compact = phone.current;
		if (!element) return;
		let cancelled = false;
		let chart: ChartInstance<'line'> | null = null;
		drawn = false;
		const chunk = (chunkLoading ??= import('./chart-setup'));
		const loaded = () => {
			if (chunkLoading === chunk) chunkLoading = null;
		};
		chunk.then(loaded, loaded);
		void chunk.then(
			(module) => {
				if (cancelled) return;
				chartModule = module;
				const { Chart, pumpChartConfig } = module;
				const context = element.getContext('2d');
				if (!context) {
					unavailable = true;
					return;
				}
				chart = new Chart(
					context,
					pumpChartConfig(d, drawnCases, {
						speedText: speed,
						legendLabels: Chart.defaults.plugins.legend.labels.generateLabels,
						format: fmt,
						panels,
						folded: strips,
						panelPx,
						onpanels: panelsDrawn,
						speedRange,
						checks: checkLimits,
						compactLabels: compact,
						cursor: () => cursorNow,
						cursorReading: () => readingNow,
						onlabels: (placed) => ringsDrawn(element, d, drawnCases, placed),
						// The canvas legend as laid out, for measuring the layout (leftovers L16 to L18) and
						// for its buttons, kept when it changes (a drawing per hover).
						onlegend: (laid) => {
							const text = JSON.stringify(laid);
							if (element.dataset.legend === text) return;
							element.dataset.legend = text;
							legendLaid = laid;
						},
						// The system curves' vertical parts as drawn (open-defects-2.md C1).
						onrays: (rays) => (element.dataset.systemRays = JSON.stringify(rays))
					})
				);
				drawnChart = chart;
				drawn = true;
				drawnWith = drawnCases;
			},
			() => {
				// A tab opened before a redeploy asks for a chunk the new deployment no longer has, or
				// the connection dropped while it loaded (the browser then keeps the failed module).
				if (!cancelled) loadFailed = true;
			}
		);
		return () => {
			cancelled = true;
			if (drawnChart === chart) drawnChart = null;
			chart?.destroy();
		};
	});

	/**
	 * The other cases' rings whose labels the chart on screen left out (nit 5, rule 7; slice 5c),
	 * as its drawing of `data` with `cases` told them; the image names its own.
	 */
	let ringsLeftOut = $state.raw<{ data: unknown; cases: unknown; points: NotLabelledPoint[] }>({
		data: null,
		cases: null,
		points: []
	});
	/**
	 * A drawing on screen placed the rings' labels: the canvas keeps the placement for measuring
	 * the layout (`data-point-labels`), the notes name the rings left out (kept when it changes: a
	 * drawing per hover).
	 */
	function ringsDrawn(
		element: HTMLCanvasElement,
		drawnData: unknown,
		drawnCases: unknown,
		placed: PointLabelsDrawn
	) {
		element.dataset.pointLabels = JSON.stringify(placed);
		const same =
			ringsLeftOut.data === drawnData &&
			ringsLeftOut.cases === drawnCases &&
			JSON.stringify(ringsLeftOut.points) === JSON.stringify(placed.leftOut);
		if (!same) ringsLeftOut = { data: drawnData, cases: drawnCases, points: placed.leftOut };
	}
	/**
	 * "Not labelled on the chart: case 2, Winter, its ring at …" for the chart's last drawing, or
	 * null: kept from a change of the cases until the drawing it brings replaces it, so the line
	 * above "Also show the other cases' system curves" is not taken away and drawn again at every
	 * answer, the last one's too, which ends the switch's hold (review RACE-2). None while no chart
	 * can be drawn.
	 */
	const notLabelled = $derived(cannotDraw || !canvas ? null : notLabelledNote(ringsLeftOut.points));

	/** The case shown's other cases' system curves, or this pump's, are being computed. */
	const curvesLoading = $derived(loading || !!overlayProgress);
	/** Why no image can be made now ('' when it can, export.md §5.5). */
	const imageReason = $derived(
		!image
			? ''
			: image.unavailable ||
					(curvesLoading
						? 'Wait until the system curve is computed, or cancel it.'
						: !drawn
							? 'The chart is being drawn.'
							: '')
	);
	/**
	 * The results' own reason (not converged, a failed solve shown, a calculation), which lasts:
	 * shown beside the button. A passing one (a curve computed, the chart drawn) changes on every
	 * redraw, so it stays visually hidden and in the title (pumps-results-layout.md §5.3, Actions).
	 */
	const imageLasting = $derived(!!image?.unavailable);
	let makingImage = false;

	/**
	 * Draw the chart again at a fixed size with its caption (the pump, the case, the solve and its
	 * status, the figure's notes) and save it as a PNG (export.md §3.4), in the chart's chunk.
	 */
	async function downloadImage() {
		const module = chartModule;
		if (!image || !module || imageReason || makingImage) return;
		makingImage = true;
		const { Chart, downloadChartImage, IMAGE_REASONS_IN, pumpChartConfig } = module;
		/** The image's own rings left unlabelled (nit 5, rule 7), told as it is drawn. */
		let imagePoints: NotLabelledPoint[] = [];
		await downloadChartImage(Chart, {
			config: pumpChartConfig(data, otherData, {
				speedText,
				legendLabels: Chart.defaults.plugins.legend.labels.generateLabels,
				format: fmt,
				forImage: true,
				panels: shown,
				speedRange: speedShown,
				checks: checksShown,
				onlabels: (placed) => (imagePoints = placed.leftOut)
			}),
			notLabelled: () => notLabelledNote(imagePoints),
			notes: chartNotes({
				data,
				result,
				system,
				othersControlled,
				reasonsIn: IMAGE_REASONS_IN,
				shown,
				speedShown,
				checksShown,
				others: otherData
			}),
			others: otherData,
			offCases: offNote,
			pumpName: name,
			...(caseName ? { caseName } : {}),
			...(caseTitle ? { caseTitle } : {}),
			disclaimer: DISCLAIMER,
			source: image
		});
		makingImage = false;
	}
</script>

<!--
	One anatomy (proposal pumps-results-layout.md §5.1, §5.3 item 2): the caption, the canvas, the
	reading controls, the strip of the system curve's request, the actions, the notes about the
	values, the data region, then the other cases under their own heading. `aria-busy` is the
	canvas's, the part that is redrawn, so no live line below has a busy ancestor (§5.3 markup
	rules, §7).
-->
<figure
	bind:this={figure}
	class="space-y-2"
	style:padding-bottom={tail ? `${tail}px` : undefined}
	aria-labelledby="{id}-caption"
	tabindex="-1"
>
	<!-- Its words wrap, a 40-character unbroken name too, as the group chart's figcaption (§7
		Targets: text reflows at 320 px; S7 review LAYOUT-5). The case shown by its number, its box
		beside its name, one unit (CaseNamed; pumps-nits.md §11.4, leftover L10). -->
	<figcaption id="{id}-caption" class="text-sm font-medium wrap-break-word">
		Pump and system curves: {name}{#if caseName},
			<CaseNamed tag={caseTag} name={caseName} />{/if}
	</figcaption>
	{#if loadFailed}
		<p bind:this={canvasArea} class="text-sm text-slate-700" role="alert">
			{STALE_CHUNK_MESSAGE} The table below lists its points.
		</p>
	{:else if !unavailable}
		<!--
			The chart and its controls on it (owner, 2026-12-20: "integrate the toggles into the chart
			area", then "take a fresh approach to how to progressively disclose the different chart
			areas"): each panel below the head opens from its strip and folds from its axis, each legend
			entry hides or shows what it names, and Back to the duty stands in the reading's column. The
			controls are buttons over the canvas, beside its image (an image's children are not read),
			placed where the last drawing laid out its panels and its legend.
		-->
		<div class="relative">
			<div
				bind:this={canvasArea}
				class="relative w-full touch-pan-y"
				style:height={canvasHeight}
				role="img"
				aria-label={summary}
				aria-busy={loading}
				onpointermove={pointerRead}
				onpointerdown={pointerRead}
				onpointerleave={(event) => {
					// A mouse that leaves the chart gives the readout back to the duty; a touch stays where
					// it was lifted (its leave comes with the lift), with Back to the duty.
					if (event.pointerType === 'mouse') cursor = null;
				}}
			>
				<canvas bind:this={canvas} aria-hidden="true"></canvas>
			</div>
			{#if panelsLaid}
				{@const plot = panelsLaid.plot}
				<div class="pointer-events-none absolute inset-0" data-chart-controls>
					{#each panelsLaid.panels.filter((p) => p.key !== 'head') as panel (panel.key)}
						{@const key = panel.key as FoldKey}
						{@const open = !folded.includes(key)}
						<!-- One button per panel below the head, kept as it opens and folds (so the focus
							stays on it): folded, the whole strip, its name and the chevron that opens it at
							its left, over the strip's faint curves; open, the whole of its axis, the chevron
							that folds it at its top. Placed as the last drawing laid the panel out; its state
							(aria-expanded, its name) at once. -->
						<button
							type="button"
							class={[
								'group pointer-events-auto absolute rounded-sm text-left outline-offset-1',
								panel.folded ? 'hover:bg-blue-50/60' : 'hover:bg-slate-100/70'
							]}
							style:left="0px"
							style:top="{panel.top}px"
							style:width="{panel.folded ? plot.right : Math.max(0, plot.left - 2)}px"
							style:height="{panel.bottom - panel.top}px"
							aria-expanded={open}
							aria-label="{open ? 'Fold' : 'Open'} the {PANEL_LABELS[key].toLowerCase()} panel"
							data-panel-control={key}
							onclick={() => void toggleFold(key)}
						>
							{#if panel.folded}
								<span
									class="absolute top-1/2 inline-flex -translate-y-1/2 items-center gap-1 rounded-sm bg-white/85 px-1.5 text-xs font-medium text-slate-600 group-hover:text-blue-800"
									style:left="{plot.left + 6}px"
									><Icon name="down" class="size-3.5" />{PANEL_LABELS[key]}</span
								>
							{:else}
								<Icon
									name="up"
									class="absolute top-0.5 left-0.5 size-3.5 text-slate-500 group-hover:text-blue-800"
								/>
							{/if}
						</button>
					{/each}
					{#each legendButtons as entry (entry.k)}
						<!-- A legend entry: hides or shows what it names (its datasets, every one of a
									collapsed entry's); a wrapped entry's later rows repeat its first's button for the
									pointer only. -->
						<!-- At least 24 px each way, centred on the entry (WCAG 2.5.8): the legend's rows
							are 24 px apart on screen. -->
						<button
							type="button"
							class="pointer-events-auto absolute rounded-sm outline-offset-1 hover:bg-slate-100/60"
							style:left="{(entry.box.left + entry.box.right) / 2 -
								Math.max(24, entry.box.right - entry.box.left) / 2}px"
							style:top="{(entry.box.top + entry.box.bottom) / 2 -
								Math.max(24, entry.box.bottom - entry.box.top) / 2}px"
							style:width="{Math.max(24, entry.box.right - entry.box.left)}px"
							style:height="{Math.max(24, entry.box.bottom - entry.box.top)}px"
							aria-pressed={!entry.hidden}
							aria-label={entry.name}
							aria-hidden={entry.swatch ? undefined : true}
							tabindex={entry.swatch ? undefined : -1}
							data-legend-control
							onclick={() => toggleLegend(entry.datasets)}
						></button>
					{/each}
					{#if data.operating && xMax > 0}
						{@const head = panelsLaid.panels.find((p) => p.key === 'head')}
						{#if head}
							<button
								type="button"
								class={[
									'btn btn-quiet btn-tight pointer-events-auto absolute px-2 text-xs text-blue-800',
									cursor === null && 'invisible'
								]}
								style:left={panelsLaid.gutter ? `${plot.right + 8}px` : undefined}
								style:right={panelsLaid.gutter ? undefined : `calc(100% - ${plot.right - 4}px)`}
								style:top={panelsLaid.gutter
									? `${head.bottom - 34}px`
									: `${head.top + headCardPx + 8}px`}
								aria-hidden={cursor === null}
								tabindex={cursor === null ? -1 : undefined}
								onclick={backToDuty}>Back to the duty</button
							>
						{/if}
					{/if}
				</div>
			{/if}
		</div>
		{#if xMax > 0}
			<!-- The reading for screen readers (owner, 2026-12-20: the rows under the chart removed,
				its values drawn in the column beside the plot): the flow read and each panel's values,
				out of sight; the slider for the keyboard and screen readers, out of sight until it has
				the focus. -->
			<div class="sr-only" data-pump-reading>
				<p id="{id}-read-at">
					{readAtWords}{#if bepAt !== null}<span data-bep-percent
							>{` · ${formatNumber(bepAt, 3)} % of BEP flow`}</span
						>{/if}
				</p>
				<p data-pump-readout>
					{#each rows as row (row.panel)}
						{#if row.panel === 'head' || shown.includes(row.panel)}
							<span>{PANEL_LABELS[row.panel]}</span>{#each row.fields as field (field.key)}<span
									class="sr-only">&nbsp;</span
								><span data-readout-field
									>{#if row.fields.length > 1}{field.short}&nbsp;{/if}{field.value === null
										? 'none'
										: readValue(field)}</span
								>{/each}<span class="sr-only">&nbsp;</span>
						{/if}
					{/each}
				</p>
			</div>
			<div
				class="sr-only flex-wrap items-center gap-x-3 focus-within:not-sr-only focus-within:flex"
			>
				<label for="{id}-read" class="text-xs font-medium text-slate-700">Read at flow</label>
				<input
					bind:this={readSlider}
					id="{id}-read"
					type="range"
					class="min-h-11 min-w-40 flex-1 accent-slate-700"
					min="0"
					max={xMax}
					step={xMax / 400}
					value={readAt ?? 0}
					aria-valuetext="{fmt(readAt ?? 0)} {data.flowUnit}{readoutText ? `: ${readoutText}` : ''}"
					oninput={(event) => (cursor = Number(event.currentTarget.value))}
					onkeydown={(event) => {
						if (event.key === 'Escape' && cursor !== null) {
							event.preventDefault();
							cursor = null;
						}
					}}
				/>
			</div>
		{/if}
	{:else}
		<p bind:this={canvasArea} class="text-sm text-slate-700">
			The chart cannot be drawn in this browser. The table below lists its points.
		</p>
	{/if}
	<!--
		The strip (§5.3, The strip): the pump's state, then the system curve's request, one row: an
		always-present polite line, empty when idle and never role=status (a pane-wide status query
		finds the Results header's alone, §5.3 markup rules), drawn empty before its first progress
		(linesDrawn, §7), its mark at its first line however its sentence wraps (§5.2), its button
		after it and described by it; then the points' coverage, plain. Visually hidden while it has
		nothing to say, so it takes no room, its line still in the accessibility tree.
	-->
	<div data-pump-strip class={['space-y-1', stripIdle && 'sr-only']}>
		{#if notes.pump}
			<p class="text-xs text-slate-700">{notes.pump}</p>
		{/if}
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<span
				id="{id}-curve-state"
				aria-live="polite"
				aria-atomic="true"
				class={[
					'inline-flex items-start gap-1.5 text-xs',
					curveLine?.kind === 'error' ? 'text-red-800' : 'text-slate-700'
				]}
				>{#if curveLine?.kind === 'loading'}<Icon
						name="spinner"
						class="mt-px size-3.5 shrink-0 text-slate-500 motion-safe:animate-spin"
					/>{:else if curveLine?.kind === 'error'}<Icon
						name="octagon"
						class="mt-px size-3.5 shrink-0 text-red-700"
					/>{/if}{curveLine?.text ?? ''}</span
			>
			{#if curveState?.kind === 'loading' && oncancel}
				<button
					bind:this={cancelButton}
					type="button"
					class="btn btn-quiet px-2 text-blue-800"
					aria-label="Cancel the system curve"
					aria-describedby="{id}-curve-state"
					onclick={oncancel}
				>
					Cancel
				</button>
			{:else if (curveState?.kind === 'error' || curveState?.kind === 'cancelled') && onretry}
				<button
					bind:this={retryButton}
					type="button"
					class="btn btn-quiet px-2 text-blue-800"
					aria-describedby="{id}-curve-state"
					onclick={onretry}
				>
					{curveState.kind === 'error' ? 'Try again' : 'Compute the system curve'}
				</button>
			{/if}
		</div>
		{#if coverage}
			<p class="text-xs text-slate-700">{coverage}</p>
		{/if}
	</div>
	{#if !unavailable && !loadFailed}
		<!-- Actions (§5.3): the names told apart from the group chart's by a visually hidden
			suffix; a lasting reason why no image can be made shown, a passing one hidden. -->
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<button
				type="button"
				class="btn btn-quiet px-2 text-blue-800"
				aria-expanded={tableShown}
				aria-controls="{id}-table"
				onclick={toggleTable}
			>
				<!-- One width for both words (pumps-nits.md item 1): Show and Hide stacked in one
					grid cell, the one not said invisible and aria-hidden, so the swap moves nothing beside
					it (it moved Download image 6.5 px at 390 and 1280 px). The space outside the hidden
					suffix, so every name computation keeps it. -->
				<span class="grid" data-table-words>
					<span
						class={['col-start-1 row-start-1', tableShown && 'invisible']}
						aria-hidden={tableShown || undefined}>Show data table</span
					>
					<span
						class={['col-start-1 row-start-1', !tableShown && 'invisible']}
						aria-hidden={!tableShown || undefined}>Hide data table</span
					>
				</span>
				<span class="sr-only">of the pump chart</span>
			</button>
			{#if image}
				<!-- Download image and its reason, one item (§5.3 Actions, §5.5): a lasting reason beside
					the button where the row has room for it, under it where not, never under Show data
					table. Its least width is the button's, so the item drops under as the button did. -->
				<div class="flex flex-1 flex-wrap items-center gap-x-3 gap-y-1">
					<!-- The chart drawn again at a fixed size, with its caption, as a PNG (export.md §5.5). -->
					<button
						type="button"
						class="btn btn-quiet px-2 text-blue-800"
						data-chart-image
						aria-label="Download image of the pump and system curves: {name}{caseTitle
							? `, ${caseTitle}`
							: ''}"
						aria-disabled={!!imageReason}
						aria-describedby={imageReason ? `${id}-image-reason` : undefined}
						title={(!imageLasting && imageReason) || undefined}
						onclick={() => void downloadImage()}
					>
						<Icon name="download" class="size-4" /> Download image
					</button>
					{#if imageReason}<span
							id="{id}-image-reason"
							class={imageLasting ? 'text-xs text-slate-700' : 'sr-only'}>{imageReason}</span
						>{/if}
				</div>
			{/if}
		</div>
	{/if}
	<!-- Notes about the values (§5.3): facts first, unmarked (§5.2), chartNotes' words. -->
	<div class="space-y-1" data-pump-notes>
		{#each [...valued.first, ...valued.facts, ...valued.panels] as note (note)}
			<p class="text-xs text-slate-700">{note}</p>
		{/each}
		{#if valued.extrapolated}
			<p class="text-xs text-slate-700">{valued.extrapolated}</p>
		{/if}
		{#if notLabelled}
			<!-- Another case's ring whose label the chart left out, named with its values (nit 5,
				rule 7: never only counted). -->
			<p class="text-xs text-slate-700">{notLabelled}</p>
		{/if}
		{#if notes.belowZero}
			<!-- What lies below zero flow and is not drawn, with its values (open-defects-2.md X). -->
			<p class="text-xs text-slate-700">{notes.belowZero}</p>
		{/if}
		{#if valued.method}
			<!-- How the curve shown was computed, where it is shown (GOALS §4.2): the request
				(POST /api/v1/system-curve) returns points without a trace; the pump's trace defines it.
				The link is inline in its sentence (WCAG 2.5.8's inline exception, §5.3). -->
			<p class="text-xs text-slate-700" data-pump-method>
				{valued.method}
				{#if ontrace}
					<button
						type="button"
						class="text-left text-blue-800 underline underline-offset-2 hover:text-blue-900"
						onclick={ontrace}>Trace of {name}</button
					>
				{/if}
			</p>
		{/if}
		{#if valued.checks.length}
			<!-- The design checks' limits drawn (D19), never a verdict: Checks has those. The limits
				a list named by its label, as the group chart's ring list is named by its lead
				(pumps-results-layout.md §5.3, S3), so the notes are no wall: §5.7 row 7's longest run
				(S1's 9 paragraphs in the one-off, §15 item 43). The closing sentence after the list. -->
			<div class="space-y-1 pt-1" data-pump-checks>
				<p id="{id}-limits" class="text-xs font-medium text-slate-700">Design-check limits drawn</p>
				<ul class="space-y-1" aria-labelledby="{id}-limits">
					{#each valued.checks.slice(0, -1) as note (note)}
						<li><p class="text-xs text-slate-700">{note}</p></li>
					{/each}
				</ul>
				<p class="text-xs text-slate-700">{valued.checks.at(-1)}</p>
				{#if onchecks}
					<button type="button" class="btn btn-quiet px-2 text-blue-800" onclick={onchecks}
						>Go to Checks</button
					>
				{/if}
			</div>
		{/if}
	</div>
	<!--
		The data region (pumps-results-layout.md §5.1 item 9, §5.3 The data region), after the
		notes, so a table shown never pushes a note away from its chart. The case shown first: its
		operating point at the top (the table is the chart's long description, pump-chart.md §4.4),
		"Operating points by case", then its curves, two-up only from a 40 rem container (§5.5); the
		other cases' system curves last. Each curve table is a disclosure, "{caption} ({n} points)",
		full height when open, and open by default where the chart cannot be drawn or its Why no
		head column has entries (§9 S7: CurveTable). Every box shades its edges when it scrolls
		sideways, and is a Tab stop and a named region only while it overflows (scrollRegion, §5.7).
	-->
	{#if tableShown}
		<div id="{id}-table" class="space-y-3" data-pump-data>
			{#if data.operating}
				<p class="text-sm">
					Operating point: <span class="tabular-nums">{fmt(data.operating.x)} {data.flowUnit}</span>
					at <span class="tabular-nums">{fmt(data.operating.y)} {data.headUnit}</span>
					{#if !data.inCurveRange}(extrapolated){/if}
				</p>
			{:else if data.held}
				<p class="text-sm">
					Held at zero flow: <span class="tabular-nums">{fmt(data.held.y)} {data.headUnit}</span>
					across the pump
				</p>
			{/if}
			{#if otherData.length}
				<!-- A list below 640 px (ui-guide, Phones): explicit roles, so CSS never unmakes the
					table for screen readers; each row its case, then "Flow (L/s) 21.58" pairs. -->
				<div
					class="scroll-shadow-x relative max-w-full overflow-auto rounded-md border border-slate-200 bg-white max-sm:overflow-visible"
					use:scrollRegion={`${id}-cases-caption`}
				>
					<!-- svelte-ignore a11y_no_redundant_roles -->
					<table role="table" class="w-full text-sm max-sm:block">
						<caption
							id="{id}-cases-caption"
							class="px-2 py-1 text-left text-xs font-semibold text-slate-700 max-sm:block"
						>
							Operating points by case
						</caption>
						<!-- svelte-ignore a11y_no_redundant_roles -->
						<thead role="rowgroup" class="bg-slate-50 max-sm:sr-only">
							<!-- svelte-ignore a11y_no_redundant_roles -->
							<tr role="row">
								<th role="columnheader" scope="col" class="px-2 py-1 text-left font-medium">Case</th
								>
								<th role="columnheader" scope="col" class="px-2 py-1 text-right font-medium"
									>Flow ({data.flowUnit})</th
								>
								<th role="columnheader" scope="col" class="px-2 py-1 text-right font-medium"
									>Head ({data.headUnit})</th
								>
								<th role="columnheader" scope="col" class="px-2 py-1 text-right font-medium"
									>Speed (%)</th
								>
								<th role="columnheader" scope="col" class="px-2 py-1 text-left font-medium"
									>State</th
								>
							</tr>
						</thead>
						<!-- svelte-ignore a11y_no_redundant_roles -->
						<tbody role="rowgroup" class="max-sm:block">
							{#each caseRows as row (row.shown ? '\u0000shown' : row.key)}
								{@const cells = [
									{ label: `Flow (${data.flowUnit})`, value: row.flow, numeric: true },
									{ label: `Head (${data.headUnit})`, value: row.head, numeric: true },
									{ label: 'Speed (%)', value: row.speed, numeric: true },
									{ label: 'State', value: row.state, numeric: false }
								]}
								<!-- svelte-ignore a11y_no_redundant_roles -->
								<tr
									role="row"
									class="border-t border-slate-100 max-sm:flex max-sm:flex-wrap max-sm:items-baseline max-sm:gap-x-3 max-sm:gap-y-0.5 max-sm:px-2 max-sm:pb-1.5"
								>
									<!-- Below 640 px the case's name heads its block, wrapping anywhere (a name
										with no space too), as "Other cases' station duties" (S7 review
										PRE-OPPOINTS-LONGCASE). -->
									<th
										role="rowheader"
										scope="row"
										class="px-2 py-1 text-left font-normal max-sm:block max-sm:w-full max-sm:px-0 max-sm:pt-1 max-sm:font-medium max-sm:wrap-anywhere"
										><!-- Its case's number in a reserved column (2.5 rem), so every name starts
											at one edge (nit 5, slice 5b); the box and the name one unit, the box
											beside the name's first line and every line of the name at one edge
											(pumps-nits.md §11.4, leftover L12). --><CaseNamed
											tag={row.tag}
											name={row.label}
											form="column"
										/></th
									>
									{#each cells as cell (cell.label)}
										<td
											role="cell"
											data-label={cell.label}
											class={[
												'px-2 py-1',
												cell.numeric ? 'text-right tabular-nums' : 'text-xs text-slate-600',
												'max-sm:flex max-sm:items-baseline max-sm:gap-1 max-sm:p-0 max-sm:text-left',
												'max-sm:before:text-xs max-sm:before:text-slate-600 max-sm:before:content-[attr(data-label)]',
												// A phone's row leaves out what it has no value for, out of sight only.
												cell.value === '—' && 'max-sm:sr-only'
											]}>{cell.value}</td
										>
									{/each}
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
			<!-- A container (§5.5): the shown case's tables two-up only where two fit, from 40 rem. -->
			<div class="@container">
				<div class="grid items-start gap-3 @min-[40rem]:grid-cols-2">
					<CurveTable
						key="pump"
						caption="Pump curve at {speedText}"
						points={data.curveRows.length}
						openByDefault={cannotDraw}
						bind:choice={tablesOpen.pump}
					>
						<thead class="bg-slate-50">
							<tr>
								<th scope="col" class="px-2 py-1 text-right font-medium">Flow ({data.flowUnit})</th>
								<th scope="col" class="px-2 py-1 text-right font-medium">Head ({data.headUnit})</th>
								<th scope="col" class="px-2 py-1 text-left font-medium">Data</th>
							</tr>
						</thead>
						<tbody>
							{#each data.curveRows as row, i (i)}
								<tr class="border-t border-slate-100">
									<td class="px-2 py-1 text-right tabular-nums">{row.flow}</td>
									<td class="px-2 py-1 text-right tabular-nums">{row.head}</td>
									<td class="px-2 py-1 text-xs text-slate-600"
										>{row.extrapolated ? 'Extrapolated' : 'Curve'}</td
									>
								</tr>
							{/each}
						</tbody>
					</CurveTable>
					{#if data.system}
						<!-- Open by default when a point has no head: the reasons the strip's line points
							to ("the data table says why") one press away (§5.3, D10's owner rule). -->
						<CurveTable
							key="system"
							caption="System curve"
							points={data.systemRows.length}
							openByDefault={cannotDraw || data.systemMissing > 0}
							bind:choice={tablesOpen.system}
						>
							<thead class="bg-slate-50">
								<tr>
									<th scope="col" class="px-2 py-1 text-right font-medium"
										>Flow ({data.flowUnit})</th
									>
									<th scope="col" class="px-2 py-1 text-right font-medium"
										>Head ({data.headUnit})</th
									>
									{#if data.npsh?.available}
										<th scope="col" class="px-2 py-1 text-right font-medium"
											>NPSHa ({data.headUnit})</th
										>
									{/if}
									{#if data.systemMissing}
										<th scope="col" class="px-2 py-1 text-left font-medium">Why no head</th>
									{/if}
								</tr>
							</thead>
							<tbody>
								{#each data.systemRows as row, i (i)}
									<tr class="border-t border-slate-100">
										<!-- A limit point (open-defects-2.md C3), in flow order, marked. -->
										<td class="px-2 py-1 text-right tabular-nums"
											>{row.atLimit ? `${row.flow} ` : row.flow}{#if row.atLimit}<span
													class="text-xs text-slate-600">(limit point)</span
												>{/if}</td
										>
										<td class="px-2 py-1 text-right tabular-nums">{row.head}</td>
										{#if data.npsh?.available}
											<td class="px-2 py-1 text-right tabular-nums">{row.npsha}</td>
										{/if}
										{#if data.systemMissing}
											<td class="px-2 py-1 text-xs text-slate-600"
												>{row.note}{#if row.detail}<IssueDetail
														detail={row.detail}
														subject="the point at {row.flow} {data.flowUnit}"
													/>{/if}</td
											>
										{/if}
									</tr>
								{/each}
							</tbody>
						</CurveTable>
					{/if}
					{#each curveTables as table (table.key)}
						<CurveTable
							key={table.key}
							caption={table.caption}
							points={table.rows.length}
							openByDefault={cannotDraw}
							bind:choice={tablesOpen[table.key]}
						>
							<thead class="bg-slate-50">
								<tr>
									<th scope="col" class="px-2 py-1 text-right font-medium"
										>Flow ({data.flowUnit})</th
									>
									<th scope="col" class="px-2 py-1 text-right font-medium">{table.column}</th>
								</tr>
							</thead>
							<tbody>
								{#each table.rows as row, i (i)}
									<tr class="border-t border-slate-100">
										<td class="px-2 py-1 text-right tabular-nums">{fmt(row.x)}</td>
										<td class="px-2 py-1 text-right tabular-nums">{fmt(row.y)}</td>
									</tr>
								{/each}
							</tbody>
						</CurveTable>
					{/each}
				</div>
			</div>
			<!-- The other cases' system curves, on this chart's flow grid, last (§5.3, F33); each open
				by default when one of its points has no head (§9 S7). Each named by its case's number:
				its box beside its name in the summary, "case 2: Winter" in the table's name, as the
				legend and the tooltip say "System curve, case 2" (pumps-nits.md §11.4, leftover L10). -->
			{#each othersWithCurves as other (other.key)}
				{#snippet systemLabel()}System curve, <CaseNamed
						tag={other.tag}
						name={other.label}
					/>{/snippet}
				<CurveTable
					key="system-{caseId(other.key)}"
					caption="System curve, {caseNamed(other.tag, other.label)}"
					label={systemLabel}
					points={other.systemRows.length}
					openByDefault={cannotDraw ||
						other.systemRows.some((row) => row.head === '—' || !!row.note)}
					bind:choice={tablesOpen[`system-${caseId(other.key)}`]}
				>
					<thead class="bg-slate-50">
						<tr>
							<th scope="col" class="px-2 py-1 text-right font-medium">Flow ({data.flowUnit})</th>
							<th scope="col" class="px-2 py-1 text-right font-medium">Head ({data.headUnit})</th>
							<th scope="col" class="px-2 py-1 text-left font-medium">Why no head</th>
						</tr>
					</thead>
					<tbody>
						{#each other.systemRows as row, i (i)}
							<tr class="border-t border-slate-100">
								<td class="px-2 py-1 text-right tabular-nums"
									>{row.atLimit ? `${row.flow} ` : row.flow}{#if row.atLimit}<span
											class="text-xs text-slate-600">(limit point)</span
										>{/if}</td
								>
								<td class="px-2 py-1 text-right tabular-nums">{row.head}</td>
								<td class="px-2 py-1 text-xs text-slate-600"
									>{row.note}{#if row.detail}<IssueDetail
											detail={row.detail}
											subject="the point at {row.flow} {data.flowUnit}, {caseNamed(
												other.tag,
												other.label
											)}"
										/>{/if}</td
								>
							</tr>
						{/each}
					</tbody>
				</CurveTable>
			{/each}
		</div>
	{/if}
	<!--
		Other cases (§5.3, "Other cases on the pump chart"), under their own heading at the figure's
		end, so every figure-scoped test still finds them: the cases drawn, then the switch for
		their system curves with its cost kept visible (§6.4 item 8), then its live line.
	-->
	{#if others.length}
		<div class="space-y-2 border-t border-slate-200 pt-3" data-pump-others>
			<h4 class="text-sm font-semibold text-slate-900">Other cases on the pump chart</h4>
			<!-- The legend the fieldset's first child, so the group keeps its name (§5.3 markup). -->
			<fieldset>
				<legend class="text-xs font-medium text-slate-700">Cases on the chart</legend>
				<!-- An auto-fill grid, 13 rem at least: two columns in a 480 px pane, one on a phone. -->
				<div class="grid grid-cols-[repeat(auto-fill,minmax(13rem,1fr))] gap-x-3">
					<!-- The case shown: a tag, not a control (§5.2 Tags); its number in a box, then its
						words, no ● before them (owner, 2026-11-12, nit 5; docs/proposals/pumps-nits.md
						item 5, slice 5b), the box and the words one unit (§11.4, leftover L12). -->
					<span
						class="col-span-full mt-1 justify-self-start rounded bg-slate-100 px-1.5 text-xs text-slate-700"
						><CaseNamed tag={caseTag} name="{caseName ?? 'This case'} (shown)" /></span
					>
					{#each cases.listed as other (other.key)}
						{@const on = shownKeys.has(other.key)}
						{@const full = !on && shownOthers.length >= MAX_CHART_CASES - 1}
						{@const tag = tagOf(other.key)}
						{@const offHere = other.result.status === 'off'}
						{@const described = [offHere && `${id}-off-${caseId(other.key)}`, full && `${id}-full`]
							.filter(Boolean)
							.join(' ')}
						<div>
							<!-- Capped (§5.3): the box greyed, the name kept readable (slate-600). -->
							<label
								class={[
									'flex min-h-11 items-start gap-2 py-3 text-sm',
									full && 'cursor-not-allowed text-slate-600'
								]}
							>
								<input
									type="checkbox"
									class={['mt-0.5 size-4 shrink-0', full && 'opacity-45']}
									checked={on}
									aria-disabled={full}
									aria-describedby={described || undefined}
									onclick={(event) => {
										if (full) {
											event.preventDefault();
											return;
										}
										ontick?.(other.key, event.currentTarget.checked);
									}}
								/>
								<!-- Its case's number in a reserved column (2.5 rem: nit 5, slice 5b), the
									same ticked or not, so a name never moves on tick; its words heard
									before the name (CaseTag). -->
								<span class="w-10 shrink-0"><CaseTag {tag} /></span>
								<span class="min-w-0 break-words"
									>{other.name}{other.stale ? ' (out of date)' : ''}</span
								>
							</label>
							{#if offHere}
								<!-- Beside its box, outside its label, and in its description (§5.3). -->
								<p
									id="{id}-off-{caseId(other.key)}"
									class="-mt-2 pb-2 pl-18 text-xs text-slate-600"
								>
									(off in this case: no operating point)
								</p>
							{/if}
						</div>
					{/each}
				</div>
				{#if offNote}
					<!-- The cases that take no slot, named under the list (§9 S8, §6.2): no box. An
						unbroken name wraps inside the card. -->
					<p class="hint wrap-break-word" data-pump-off-cases>{offNote}</p>
				{/if}
				{#if cases.listed.length > MAX_CHART_CASES - 1}
					<p id="{id}-full" class="hint">At most {MAX_CHART_CASES} cases at once.</p>
				{/if}
			</fieldset>
			{#if onoverlay}
				<div>
					<label class="flex min-h-11 items-center gap-2 text-sm">
						<input
							bind:this={overlaySwitch}
							type="checkbox"
							class="size-4 shrink-0"
							checked={overlayCurves}
							aria-describedby="{id}-overlay-hint"
							onchange={(event) => switchOverlay(event.currentTarget)}
						/>
						Also show the other cases' system curves
					</label>
					<!-- A cost: kept visible, since on touch the tap that focuses it starts the solves. -->
					<p id="{id}-overlay-hint" class="-mt-1 pl-6 text-xs text-slate-600">
						Each is computed on request, one at a time, for that case's last solve; a curve costs
						about 41 solves of the network.
					</p>
				</div>
				<!-- Its live line (§5.3 markup rules, §7 Live regions): always there, polite, never
					role=status, empty while idle (and then out of sight); Cancel after it, outside it,
					described by it. -->
				<div
					class={['flex flex-wrap items-center gap-x-3 gap-y-1', !overlayLine && 'sr-only']}
					data-overlay-row
				>
					<span
						id="{id}-overlay-state"
						data-overlay-state
						aria-live="polite"
						aria-atomic="true"
						class="inline-flex items-start gap-1.5 text-xs text-slate-700"
						>{#if overlayLine}<Icon
								name="spinner"
								class="mt-px size-3.5 shrink-0 text-slate-500 motion-safe:animate-spin"
							/>Computing system curves: {Math.min(overlayLine.done + 1, overlayLine.total)}
							of
							{overlayLine.total}…{/if}</span
					>
					{#if overlayProgress && oncanceloverlay}
						<button
							bind:this={overlayCancel}
							type="button"
							class="btn btn-quiet px-2 text-blue-800"
							aria-label="Cancel the other cases' system curves"
							aria-describedby="{id}-overlay-state"
							onclick={oncanceloverlay}>Cancel</button
						>
					{/if}
				</div>
			{/if}
		</div>
	{/if}
</figure>
