/**
 * Results for display (design §5): the solver's SI values arranged as tables, in the project's
 * display units, with element names and the physics flags that belong to each row.
 *
 * Nothing here computes a hydraulic value. Every number shown comes from the SolvedState the API
 * returned; this module only selects, orders, converts units (units.ts) and labels them. Names
 * come from the current project; an element that no longer exists (results kept after an edit)
 * is shown by its id. A connection's "From → To" (its ends and their names) comes from the project
 * the results belong to (resultsProject): the project as solved once they are out of date, as the
 * sign of its flow does. Where out-of-date values are shown against a connection as it is now
 * (Build's strip and pipe hints, Compare cases), linkReading finds the direction and the pipes
 * they refer to, exactly or not at all: a value in the other direction is given with the other
 * sign (the one change made to a number here), and one it cannot place is left out.
 */
import type {
	BoundaryResult,
	BranchResult,
	Component,
	EquipmentResult,
	Flag,
	LinkResult,
	NodeResult,
	OrificeResult,
	PipeConnection,
	Project,
	PumpResult,
	ReliefValveResult,
	SegmentResult,
	SolvedState,
	UnitPreferences,
	ValveResult
} from '../api/types';
import { DIRECTION_NAMES, flowDirection } from './assigned-flow';
import { reversePiping } from './edit';
import { componentById, connectionById } from './graph';
import { originOf } from './identity';
import { canonicalJson } from './json';
import {
	fittingFallbackName,
	humanize,
	kindLabel,
	portLabel,
	PUMP_CONTROL_MODE_NAMES,
	PUMP_CONTROL_STATE_LABELS
} from './labels';
import { reliefStateLabel } from './relief';
import {
	digitsApart,
	displayUnit,
	formatNumber,
	fromSI,
	SI_UNITS,
	STANDARD_GRAVITY,
	toSI,
	unitLabel,
	type LabelOptions,
	type UnitCategory,
	type UnitId
} from './units';

/** Significant figures shown in results (design §5). */
export const RESULT_DIGITS = 4;

/**
 * m. Heads, elevations and lengths are shown to at least this resolution (D6: results are
 * checked to 0.01 m of head), and to 4 significant figures where that is finer. Four
 * significant figures alone resolve only 1 m on a grade line 1000 m above the datum, which
 * hides the loss across a valve or the velocity head (design §5 note: "4 s.f., or 0.01 m for
 * lengths and heads, whichever is finer").
 */
export const HEAD_RESOLUTION = 0.01;

/**
 * m. Head differences smaller than the solver's energy tolerance (API solver/gga.py ENERGY_TOL)
 * are not resolved by the solve: they are round-off, shown as "≈ 0" (the exact value is kept in
 * the cell's title).
 */
export const HEAD_NOISE = 1e-7;

/**
 * The solve's continuity test (API solver/gga.py CONTINUITY_RTOL, CONTINUITY_ATOL): a flow is
 * balanced to RTOL of the network's flows plus ATOL, m³/s; a boundary's outflow smaller than
 * that is round-off, shown as "≈ 0" (the exact value in the cell's title).
 */
export const CONTINUITY_RTOL = 1e-9;
export const CONTINUITY_ATOL = 1e-14;

/** Branch K values converge to this tolerance (API solver/status.py K_TOL); smaller is "≈ 0". */
export const K_NOISE = 1e-4;

const SUPERSCRIPT: Readonly<Record<string, string>> = {
	'-': '⁻',
	'0': '⁰',
	'1': '¹',
	'2': '²',
	'3': '³',
	'4': '⁴',
	'5': '⁵',
	'6': '⁶',
	'7': '⁷',
	'8': '⁸',
	'9': '⁹'
};

/**
 * A result number: 4 significant figures, or `digits` (at least `decimals` decimals when given),
 * and very small or large numbers as 2.555×10⁻⁶ instead of "2.555e-6".
 */
export function formatResultNumber(value: number, decimals = 0, digits = RESULT_DIGITS): string {
	if (!Number.isFinite(value)) return '—';
	if (value === 0) return '0';
	const text = formatNumber(value, digits);
	const exponent = /^(-?[\d.]+)e([+-]?\d+)$/.exec(text);
	if (exponent) {
		const power = (exponent[2] ?? '').replace('+', '');
		return `${exponent[1]}×10${[...power].map((c) => SUPERSCRIPT[c] ?? c).join('')}`;
	}
	if (decimals > 0 && (text.split('.')[1]?.length ?? 0) < decimals) {
		return String(Number(value.toFixed(decimals)));
	}
	return text;
}

/** Decimals that resolve HEAD_RESOLUTION in a length unit (m: 2, ft: 2, in: 1, mm: 0). */
function headDecimals(unit: UnitId): number {
	const resolution = HEAD_RESOLUTION / (toSI(1, unit) - toSI(0, unit));
	return Math.max(0, Math.ceil(-Math.log10(resolution) - 1e-9));
}

export type ElementKind = 'component' | 'connection';

/** An element of the network that results, flags and traces refer to. */
export interface ElementRef {
	kind: ElementKind;
	id: string;
}

export type Severity = Flag['severity'];

/** Severity order of the flags summary: physically invalid first. */
export const SEVERITIES: readonly Severity[] = ['invalid', 'warning', 'info'];

export const SEVERITY_LABELS: Readonly<Record<Severity, string>> = {
	invalid: 'Invalid',
	warning: 'Warning',
	info: 'Info'
};

/**
 * A flag pill's tint by its severity (border, fill and text), FlagBadge's: red for invalid, amber
 * for a warning, slate for information. A pure helper, so a component that reads no workspace
 * (the Pumps together card's flag lines, proposal pumps-results-layout.md §5.3 Station) tints
 * its pills as FlagBadge does.
 */
export function flagTone(severity: Severity): string {
	return severity === 'invalid'
		? 'border-red-300 bg-red-50 text-red-900'
		: severity === 'warning'
			? 'border-amber-300 bg-amber-50 text-amber-900'
			: 'border-slate-300 bg-slate-50 text-slate-700';
}

/**
 * A pump's solved state as its status pill names it (pumpStatusParts; docs/proposals/pumps-nits.md
 * item 2): the API's `PumpResult.status`, or 'unknown' for one this app does not know.
 */
export type PumpStatusState = PumpResult['status'] | 'unknown';

/**
 * A status pill's tint by the pump's state (pumps-nits.md item 2; contrast 7.49, 8.40 and 11.14
 * to 1): green running, slate off, red no flow, which the API always flags invalid
 * (PUMP_FLOW_REVERSAL); slate for a state this app does not know. By the state alone, never by the
 * row's flags: a cavitating pump is still running, its flag on the line under its row, and a
 * running pump short of its setpoint is flagged at info, so amber would invent a severity. The
 * pill has no border, unlike flagTone's, so it never reads as a flag or a control.
 */
export const PUMP_STATUS_TONES: Readonly<Record<PumpStatusState, string>> = {
	running: 'bg-green-200 text-green-900',
	off: 'bg-slate-200 text-slate-700',
	no_flow: 'bg-red-200 text-red-950',
	unknown: 'bg-slate-200 text-slate-700'
};

export const SEVERITY_TITLES: Readonly<Record<Severity, string>> = {
	invalid: 'Physically invalid',
	warning: 'Warnings',
	info: 'Information'
};

export interface FlagGroup {
	severity: Severity;
	flags: Flag[];
}

/** Flags grouped by severity (invalid, warning, info), keeping their order; empty groups left out. */
export function groupFlags(flags: readonly Flag[]): FlagGroup[] {
	return SEVERITIES.map((severity) => ({
		severity,
		flags: flags.filter((f) => f.severity === severity)
	})).filter((g) => g.flags.length > 0);
}

/** The element a flag is about: its component, else its connection; null for a network-wide flag. */
export function flagElement(flag: Flag): ElementRef | null {
	if (flag.componentId) return { kind: 'component', id: flag.componentId };
	if (flag.connectionId) return { kind: 'connection', id: flag.connectionId };
	return null;
}

export function sameElement(a: ElementRef | null | undefined, b: ElementRef | null | undefined) {
	return !!a && !!b && a.kind === b.kind && a.id === b.id;
}

/** Flags about one element (for a component: any of its ports). */
export function flagsForElement(flags: readonly Flag[], element: ElementRef): Flag[] {
	return flags.filter((f) =>
		element.kind === 'component'
			? f.componentId === element.id
			: f.connectionId === element.id && !f.componentId
	);
}

/** What each solve's results belong to, recorded by the store (see recordResultsProject). */
const resultsProjects = new WeakMap<SolvedState, () => Project | null>();

/**
 * Record the project a solve's results belong to once they are out of date: `outOfDate` gives
 * null while they are current, else the project exactly as sent for that solve. The store calls it
 * for every response it keeps. A getter, so a table derived from it follows its results going out
 * of date (it reads the store's state).
 */
export function recordResultsProject(solved: SolvedState, outOfDate: () => Project | null): void {
	resultsProjects.set(solved, outOfDate);
}

/**
 * The project that labels a solve's connections, "From → To" (proposal export.md decision 8):
 * `current` while its results are current (their staleness key, names left out, equals the current
 * project's, so every connection joins the same ends), else the project as sent for that solve. So
 * after a reversal made since the solve, a row names the ends its flow sign refers to, and an id
 * given since to another element does not lend that element's name. `current` for a solve the
 * store did not record (a table built outside it).
 */
export function resultsProject(current: Project, solved: SolvedState): Project {
	return outOfDateProject(solved) ?? current;
}

/**
 * The project exactly as sent for a solve whose results are out of date; null while they are
 * current, and for a solve the store did not record (see recordResultsProject).
 */
export function outOfDateProject(solved: SolvedState): Project | null {
	return resultsProjects.get(solved)?.() ?? null;
}

/** A pipe of the current project as a pipe of a solve (identity.ts). */
export interface PipeReading {
	/** The connection it was in for the solve, and its index there (SegmentResult.index). */
	connectionId: string;
	index: number;
	/** -1 where it now runs the other way in its connection: its signed values are negated. */
	sign: 1 | -1;
}

/**
 * How a solve's values of a connection read on that connection as it is now. The API signs a
 * connection's flow, velocities and head losses from its 'from' end to its 'to' end, and numbers
 * its pipes and fittings in its order, as it was solved; an edit since may have reversed it (an
 * insertion turns a connection drawn against the flow, a join may turn either side), moved an end
 * (an insertion, a join), added or removed pipes, or given its id to a new connection.
 */
export interface LinkReading {
	/**
	 * The sign that gives its flow at the solve in its current direction: from its ends when it is
	 * the connection solved between the same two ports (`ends`), else from its pipes when it holds
	 * pipes solved in it and none solved in another connection (an insertion moved an end); null
	 * when neither tells (a join of two, an id used again).
	 */
	flow: 1 | -1 | null;
	/**
	 * The sign of values between its ends (head loss): null unless it joins the same two ports as
	 * solved and is the connection solved there, holding pipes solved in it and none solved in
	 * another connection. Ids are used again (the first free one), so a new connection can join
	 * the solved ports under the solved id: its pipes tell it apart.
	 */
	ends: 1 | -1 | null;
	/**
	 * Why `ends` is null: 'ends', an end moved (an insertion, a join, an id used again with other
	 * ends); 'pipes', it joins the same two ports but holds no pipe solved in it, or one solved in
	 * another connection (an id and its ends used again by a new connection). Null with `ends`.
	 */
	changed: 'ends' | 'pipes' | null;
	/**
	 * Each of its pipes as solved, found by identity (never by position) in any connection of the
	 * solve, the sign from the ends that connection shares with this one (or the order of the
	 * pipes they share); null for a pipe added since, or one whose direction neither tells.
	 */
	pipes: (PipeReading | null)[];
	/**
	 * Its pipes are the pipes solved in it, every one and no other (in any order or direction), so
	 * a value over all of them (its largest velocity) refers to its pipes now.
	 */
	samePipes: boolean;
	/** Its fittings are the ones solved, at the same indexes (only with every pipe in place). */
	fittings: boolean;
}

const sameEnd = (
	a: PipeConnection,
	aEnd: 'from' | 'to',
	b: PipeConnection,
	bEnd: 'from' | 'to'
): boolean =>
	a[`${aEnd}ComponentId`] === b[`${bEnd}ComponentId`] && a[`${aEnd}PortId`] === b[`${bEnd}PortId`];

/** 1: both ends as solved; -1: both swapped (a reversal); null: an end moved. */
function bothEnds(now: PipeConnection, then: PipeConnection): 1 | -1 | null {
	if (sameEnd(now, 'from', then, 'from') && sameEnd(now, 'to', then, 'to')) return 1;
	if (sameEnd(now, 'from', then, 'to') && sameEnd(now, 'to', then, 'from')) return -1;
	return null;
}

/**
 * The direction of `now` relative to `then` for the pipes they share: every edit keeps a pipe on
 * the same side of each end it keeps (it splits or joins connections only at their ends, and a
 * reversal swaps both), so an end at the same side gives 1 and one at the other side -1. Without a
 * shared end, the order of two or more shared pipes tells. Null when nothing tells, or the two
 * disagree (an edit outside the app's own).
 */
function direction(
	now: PipeConnection,
	then: PipeConnection,
	order: readonly (readonly [number, number])[]
): 1 | -1 | null {
	const atEnds =
		sameEnd(now, 'from', then, 'from') || sameEnd(now, 'to', then, 'to')
			? 1
			: sameEnd(now, 'from', then, 'to') || sameEnd(now, 'to', then, 'from')
				? -1
				: null;
	let byOrder: 1 | -1 | null = null;
	if (order.length > 1) {
		const steps = order.slice(1).map(([, j], k) => j - (order[k]?.[1] ?? j));
		if (steps.every((d) => d > 0)) byOrder = 1;
		else if (steps.every((d) => d < 0)) byOrder = -1;
		else return null;
	}
	if (atEnds !== null && byOrder !== null && atEnds !== byOrder) return null;
	return atEnds ?? byOrder;
}

/** Each pipe of a solve's project by its origin (identity.ts): where it was solved. */
const solvedPipes = new WeakMap<Project, Map<object, { connectionId: string; index: number }>>();

function pipesOf(project: Project): Map<object, { connectionId: string; index: number }> {
	let map = solvedPipes.get(project);
	if (!map) {
		const found = new Map<object, { connectionId: string; index: number }>();
		for (const c of project.connections) {
			c.piping.pipes.forEach((pipe, index) =>
				found.set(originOf(pipe), { connectionId: c.id, index })
			);
		}
		solvedPipes.set(project, found);
		map = found;
	}
	return map;
}

/**
 * How `solved`'s values of connection `id` read on it in `structure` (the stored project, whose
 * pipes carry their identity), given `sent`, the project as sent for that solve once its results
 * are out of date (null while they are current: then every value reads as solved). Null when the
 * solve or the project has no such connection.
 */
export function linkReading(
	structure: Project,
	sent: Project | null,
	solved: SolvedState,
	id: string
): LinkReading | null {
	const link = solved.linkResults[id];
	const now = connectionById(structure, id);
	if (!link || !now) return null;
	const count = now.piping.pipes.length;
	const then = sent ? connectionById(sent, id) : undefined;
	if (!sent || !then) {
		// Current: the project is the one solved (its staleness key), each pipe the one in its place.
		const inPlace = link.segments.length === count;
		return {
			flow: 1,
			ends: 1,
			changed: null,
			pipes: now.piping.pipes.map((_, i) =>
				inPlace && link.segments.some((s) => s.index === i)
					? { connectionId: id, index: i, sign: 1 }
					: null
			),
			samePipes: true,
			fittings: true
		};
	}
	const at = pipesOf(sent);
	const found = now.piping.pipes.map((pipe) => at.get(originOf(pipe)) ?? null);
	const signs = new Map<string, 1 | -1 | null>();
	const signOf = (connectionId: string): 1 | -1 | null => {
		if (!signs.has(connectionId)) {
			const was = connectionById(sent, connectionId);
			const order = found.flatMap((f, i) =>
				f?.connectionId === connectionId ? [[i, f.index] as const] : []
			);
			signs.set(connectionId, was ? direction(now, was, order) : null);
		}
		return signs.get(connectionId) ?? null;
	};
	const pipes = found.map((f): PipeReading | null => {
		const sign = f ? signOf(f.connectionId) : null;
		return f && sign !== null ? { ...f, sign } : null;
	});
	// The connection solved here holds pipes solved in it, and none solved in another connection
	// (a join): a new connection that took its id and ends holds only new pipes.
	const own = found.flatMap((f) => (f?.connectionId === id ? [f.index] : []));
	const solvedHere = own.length > 0 && found.every((f) => !f || f.connectionId === id);
	const same = bothEnds(now, then);
	const ends = solvedHere ? same : null;
	const flow = ends ?? (solvedHere ? signOf(id) : null);
	const n = then.piping.pipes.length;
	const samePipes = own.length === count && count === n && new Set(own).size === n;
	const inPlace =
		ends !== null &&
		count === n &&
		pipes.every(
			(p, i) =>
				p?.connectionId === id && p.index === (ends === 1 ? i : n - 1 - i) && p.sign === ends
		);
	const solvedFittings = (ends === -1 ? reversePiping(then.piping) : then.piping).fittings;
	return {
		flow,
		ends,
		changed: ends !== null ? null : same === null ? 'ends' : 'pipes',
		pipes,
		samePipes,
		fittings: inPlace && canonicalJson(now.piping.fittings) === canonicalJson(solvedFittings)
	};
}

/** Whether a reading is the connection as solved: every value reads as the results tables show it. */
export function readsAsSolved(reading: LinkReading): boolean {
	return reading.ends === 1 && reading.fittings;
}

/**
 * Pipe `index` of connection `id` in `structure` as a pipe of the solve (its segment result and
 * the sign of its values in the connection's current direction), or null (see linkReading). The
 * project as sent is the store's record for the solve.
 */
export function solvedPipe(
	structure: Project,
	solved: SolvedState,
	id: string,
	index: number
): { segment: SegmentResult; sign: 1 | -1 } | null {
	const pipe = linkReading(structure, outOfDateProject(solved), solved, id)?.pipes[index];
	const segment = pipe
		? solved.linkResults[pipe.connectionId]?.segments.find((s) => s.index === pipe.index)
		: undefined;
	return pipe && segment ? { segment, sign: pipe.sign } : null;
}

/** "Suction tank → Transfer pump", or the connection id when it no longer exists. */
export function connectionName(project: Project, connectionId: string): string {
	const connection = connectionById(project, connectionId);
	if (!connection) return connectionId;
	const from =
		componentById(project, connection.fromComponentId)?.name ?? connection.fromComponentId;
	const to = componentById(project, connection.toComponentId)?.name ?? connection.toComponentId;
	return `${from} → ${to}`;
}

/** Display name of an element: the component's name, or "from → to" for a connection. */
export function elementName(project: Project, element: ElementRef): string {
	return element.kind === 'component'
		? (componentById(project, element.id)?.name ?? element.id)
		: connectionName(project, element.id);
}

/** "Pump · P1", "Pipe connection · L1". */
export function elementDescription(project: Project, element: ElementRef): string {
	if (element.kind === 'connection') return `Pipe connection · ${element.id}`;
	const component = componentById(project, element.id);
	return component ? `${kindLabel(component)} · ${element.id}` : element.id;
}

/** A quantity with its unit, or a range with one unit for both ends ("0.0508 to 0.6096 m"). */
const SI_QUANTITY =
	/(?:(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?) to )?(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?) (m³\/s|m\/s|Pa|m)(?![\w²³⁴/])/g;

const SI_CATEGORY: Readonly<Record<string, UnitCategory>> = {
	'm³/s': 'flow',
	'm/s': 'velocity',
	Pa: 'pressure',
	m: 'head'
};

/**
 * What a number of metres is, by the last of these words before it in its clause: a diameter (a bore, "the inlet
 * pipe's 0.1 m", a nominal size, a table's sizes and its end), a length (a pipe's, an elevation, a liquid surface's),
 * or else a head, as nearly every "m" in the API's text is: an EGL, a loss, a rise, an NPSH, a
 * residual, a tolerance. The words of a head are here so that one nearer than a diameter's tells.
 */
const METRE_WORDS =
	/(?<diameter>D_\w|diameters?|bores?|sizes?|table's|pipe's (?=$)|roughness)|(?<length>lengths?|elevations?|surfaces?)|(?<head>heads?|EGLs?|HGLs?|loss(?:es)?|rises?|NPSH\w?|residuals?|tolerances?|margin|peak)/gi;

/** How far back siText looks for a METRE_WORDS word, characters. */
const METRE_REACH = 120;

function metreCategory(text: string, index: number): UnitCategory {
	const before = text.slice(Math.max(0, index - METRE_REACH), index);
	const clause = before.slice(before.lastIndexOf(';') + 1);
	const groups = [...clause.matchAll(METRE_WORDS)].at(-1)?.groups;
	return groups?.diameter ? 'diameter' : groups?.length ? 'length' : 'head';
}

/**
 * The most significant figures siText shows of a value converted to a display unit: the decimal
 * digits a double holds (IEEE 754 binary64, C's DBL_DIG: every decimal of 15 figures reads back
 * from the double nearest it), the API's own bound on its prints (status._window: "no print of 15
 * digits or fewer").
 */
const SHOWN_DIGITS_MAX = 15;

/** A superscript digit or minus sign as the plain character (SUPERSCRIPT's inverse). */
const FROM_SUPERSCRIPT: Readonly<Record<string, string>> = Object.fromEntries(
	Object.entries(SUPERSCRIPT).map(([plain, superscript]) => [superscript, plain])
);

/** The number a result number shows, read back: "1.235×10⁻⁵" is 1.235e-5 (formatResultNumber). */
function shownNumber(text: string): number {
	const [mantissa = '', power] = text.split('×10');
	if (power === undefined) return Number(mantissa);
	return Number(`${mantissa}e${[...power].map((c) => FROM_SUPERSCRIPT[c] ?? c).join('')}`);
}

/**
 * Text from the API with SI quantities ("0.0475 m³/s", "-52340.5 Pa", "0.1023 m") shown in the
 * display units. The unit symbol decides the conversion; metres are shown in the head unit, or in
 * the diameter or length unit after a word of either (metreCategory; all are lengths, so the
 * number is right whichever it is). A pressure keeps the gauge or absolute wording of the text: no marker is added. A
 * quantity whose value in the display unit is not a finite number (a head near the largest
 * double, -1.79769e+308 m, is -5.9e308 ft) is kept as the text quotes it, never shown as "—".
 *
 * Each quantity is shown to 4 significant figures, or, where 4 would show it as the same number
 * as another quantity of its kind in the text that the text writes as another number, to the
 * fewest more at which it reads apart from every such quantity (units.ts digitsApart, the numbers
 * shown compared as numbers). Rounding to a common number of figures is monotone, and a quantity
 * told apart from another at some number of figures stays on its side when either is shown to
 * more, so the text keeps the order and the separation of the numbers it quotes: a window the
 * convergence words say fell, from 1.2349e-05 m³/s to 1.23478e-05 m³/s, never reads as no fall in
 * L/s or gpm, nor a last value above its stop tolerance (1.23477e-05 m³/s) as at it
 * (status._window, proposal solver-limits.md §3 D6a; the review of slice D, D-web-2). Every other
 * quantity reads as at 4 figures. A converted value is shown to at most SHOWN_DIGITS_MAX figures:
 * past them its figures are the rounding of the conversion, not the API's number (0.808 m reads
 * 31.81102362204725 in at 16, where 0.808/0.0254 is 31.811023622047244…). Where those cannot tell
 * two apart (prints of 15 figures or more, the API's own last resort beside a value a few doubles
 * away), the text's quantities of that kind keep the numbers and the unit it quotes.
 */
export function siText(text: string, prefs: UnitPreferences): string {
	const f = new Formatter(prefs);
	// Each quantity the text quotes, with its kind, a range as its two ends; null where it is kept
	// as quoted.
	const matches = [...text.matchAll(SI_QUANTITY)].map((match) => {
		const [, low, high = '', unit = ''] = match;
		const category = unit === 'm' ? metreCategory(text, match.index) : SI_CATEGORY[unit];
		const ends = (low === undefined ? [high] : [low, high]).map(Number);
		if (!category || !ends.every(Number.isFinite)) return null;
		if (!ends.every((si) => Number.isFinite(fromSI(si, displayUnit(category, prefs))))) return null;
		return { ends, category };
	});
	const quantities = matches.flatMap((m) =>
		m ? m.ends.map((si) => ({ si, category: m.category })) : []
	);
	const kept = new Set<UnitCategory>();
	const read = new Map<string, string>();
	const digits = quantities.map(({ si, category }) => {
		const others = quantities.flatMap((q) => (q.category === category ? [q.si] : []));
		/** The number shown, read back, as text: equal for one number however it is written. */
		const show = (value: number, sig: number) => {
			const key = `${category} ${value} ${sig}`;
			let shown = read.get(key);
			if (shown === undefined) {
				shown = String(shownNumber(f.num(value, category, sig)));
				read.set(key, shown);
			}
			return shown;
		};
		const sig = digitsApart(si, others, show);
		if (
			sig > SHOWN_DIGITS_MAX ||
			others.some((other) => other !== si && show(other, sig) === show(si, sig))
		) {
			kept.add(category);
		}
		return sig;
	});
	let index = 0;
	let end = 0; // the next end's place in `quantities` and `digits`
	return text.replace(SI_QUANTITY, (whole) => {
		const match = matches[index++];
		if (!match) return whole;
		const { ends, category } = match;
		const figures = ends.map(() => digits[end++]);
		if (kept.has(category)) return whole;
		const high = f.value(ends.at(-1)!, category, { digits: figures.at(-1) });
		return ends.length === 1 ? high : `${f.num(ends[0]!, category, figures[0])} to ${high}`;
	});
}

/** A column of a results table. */
export interface Column {
	key: string;
	label: string;
	/** Display unit label ("kPa(g)"); absent for text and pure numbers. */
	unit?: string;
	/** Numbers are right-aligned. */
	numeric?: boolean;
	/** Long text (a citation): wraps in a wider cell. */
	wrap?: boolean;
	/**
	 * Left out of the table until the user shows it in its Fields menu (ResultsTable): a hint for
	 * the screen's table only. The trace view and the export read every column
	 * (docs/proposals/pumps-nits.md item 3).
	 */
	hiddenByDefault?: true;
	/**
	 * Its heading on two lines, in place of the label on one, where the label is the widest
	 * thing in its column: the NPSH margin ratio's "NPSH margin" over "ratio", no wider than the
	 * margin's own heading (docs/proposals/pumps-nits.md §11, leftover L4). The table's heading
	 * only: Fields, Sort by, a phone's pair, the trace and the export keep `label`, whose words
	 * these are.
	 */
	heading?: readonly [string, string];
}

/** Text with a note shown on hover, e.g. "≈ 0" with the exact value the solver returned. */
export interface NotedText {
	text: string;
	title: string;
}

/** One value: text, or text with a note. */
export type Value = string | NotedText;

export function valueText(value: Value): string {
	return typeof value === 'string' ? value : value.text;
}

/** A labelled value inside a cell (e.g. one port of a tee, one pipe of a connection). */
export interface CellPart {
	label: string;
	value: Value;
}

/** A cell: one value, several lines, or labelled values (one per port of a tee). */
export type Cell = Value | string[] | CellPart[];

/** A cell as lines of text ("Run inlet: 50.12"), e.g. for copying or for tests. */
export function cellLines(cell: Cell): string[] {
	if (!Array.isArray(cell)) return [valueText(cell)];
	return cell.map((part) =>
		typeof part === 'string' ? part : `${part.label}: ${valueText(part.value)}`
	);
}

export interface Row {
	key: string;
	element: ElementRef;
	/** Element name (first column). */
	name: string;
	/** Second line of the first column: the port, the id, or the kind. */
	detail: string;
	cells: Record<string, Cell>;
	flags: Flag[];
	/**
	 * The key of the row's group, in a table of row groups (`Table.groups`): its key need then be
	 * unique only within its group (the same pump in each case).
	 */
	group?: string;
	/**
	 * A cell's sort value where its text does not carry it, by column key, read before sortValue:
	 * a pump that cavitates with no NPSH margin ratio shows "—" and its words, and sorts as −∞,
	 * below every ratio (npshRatioSortKeys; docs/proposals/pumps-nits.md item 4, review E-0-1); a
	 * connection's velocity, signed like its flow, sorts by its speed (linkSpeed;
	 * proposals/open-defects.md S1).
	 */
	sortKeys?: Readonly<Record<string, number>>;
	/**
	 * What breaks a tie between equal sort keys, by column key, before the table's order: the NPSH
	 * margin of a pump whose NPSH margin ratio sorts as ±∞ (npshRatioSortKeys), so two pumps that
	 * cavitate with no ratio rank by their margins, as the card's extremes rank them
	 * (docs/proposals/pumps-nits.md §11, leftover L1; critique CR-OWNER-3); a port's pressure, so
	 * two shown alike rank by the pressures the API returned (proposals/open-defects.md S1).
	 */
	sortTies?: Readonly<Record<string, number>>;
}

/**
 * A group of a table's rows (Running combinations: a case; proposal pumps-results-layout.md §9
 * S6b): its rows are those whose `group` is its key, in the table's order.
 */
export interface RowGroup {
	key: string;
	/** Its name in the column a sort adds, where the groups are flattened into one table. */
	label: string;
	/** Its values are out of date: tinted amber (§5.3 Invalid and stale). */
	stale?: boolean;
}

export interface Table {
	columns: Column[];
	rows: Row[];
	/**
	 * Row groups, in order: in the table's own order a row group each, headed by its lines; a sort
	 * flattens them into one table with a column naming each row's group (§9 S6b).
	 */
	groups?: RowGroup[];
}

/** How a value is shown: its unit label's marker, and its significant figures (default 4). */
export interface ValueOptions extends LabelOptions {
	digits?: number;
}

/** Formats SI values in the display units of a project. */
export class Formatter {
	readonly prefs: UnitPreferences;

	constructor(prefs: UnitPreferences) {
		this.prefs = prefs;
	}

	/**
	 * Number only, in the category's display unit: 4 significant figures, or `digits`, and for
	 * lengths and heads at least HEAD_RESOLUTION; "—" for none.
	 */
	num(si: number | null | undefined, category: UnitCategory, digits = RESULT_DIGITS): string {
		if (si === null || si === undefined || !Number.isFinite(si)) return '—';
		const unit = displayUnit(category, this.prefs);
		const decimals = category === 'head' || category === 'length' ? headDecimals(unit) : 0;
		return formatResultNumber(fromSI(si, unit), decimals, digits);
	}

	/**
	 * A difference the solver resolves only to `noise` (SI, same unit as `si`): smaller values
	 * are round-off and shown as "≈ 0", with the exact value as the note.
	 */
	diff(si: number | null | undefined, category: UnitCategory, noise: number): Value {
		if (si !== null && si !== undefined && si !== 0 && Math.abs(si) < noise) {
			return {
				text: '≈ 0',
				title: `${this.value(si, category)}: round-off, below the solver's resolution`
			};
		}
		return this.num(si, category);
	}

	/** Number with its unit label: "245.2 kPa(g)"; to `options.digits` significant figures. */
	value(si: number | null | undefined, category: UnitCategory, options: ValueOptions = {}): string {
		const text = this.num(si, category, options.digits);
		if (text === '—') return text;
		const unit = displayUnit(category, this.prefs);
		const label = unitLabel(category, unit, options);
		if (!label) return text;
		return unit === 'deg' ? `${text}${label}` : `${text} ${label}`;
	}

	/** Unit label of a category in the display units: "kPa(g)", "psia", "L/s". */
	unit(category: UnitCategory, options: LabelOptions = {}): string {
		return unitLabel(category, displayUnit(category, this.prefs), options);
	}

	/** A pure number (Re, f, K), 4 significant figures. */
	plain(value: number | null | undefined): string {
		return value === null || value === undefined ? '—' : formatResultNumber(value);
	}

	column(key: string, label: string, category?: UnitCategory, options: LabelOptions = {}): Column {
		const unit = category ? this.unit(category, options) : undefined;
		return { key, label, ...(unit ? { unit } : {}), numeric: true };
	}
}

function text(key: string, label: string, wrap = false): Column {
	return wrap ? { key, label, wrap } : { key, label };
}

/**
 * A column the table leaves out until the user shows it (`Column.hiddenByDefault`): Results per
 * pump's, and the NPSH margin in the Pumps together card's group table and Running combinations
 * (docs/proposals/pumps-nits.md items 3 and 4), and the Nodes table's dynamic pressure (the owner,
 * 2026-12-06).
 */
export function hiddenByDefault(column: Column): Column {
	return { ...column, hiddenByDefault: true };
}

/**
 * While rowsForElement() builds its tables, the element whose rows they hold (null: all rows). Each
 * row is built as in the whole table, in the same order; the other rows are not built (on a large
 * network, formatting every row of every table for one element took most of an edit).
 */
let rowsOf: ElementRef | null = null;

/** Whether the tables being built hold the row of `element` (rowsOf). */
function holdsRowOf(element: ElementRef): boolean {
	return rowsOf === null || sameElement(rowsOf, element);
}

/** Component ids in project order, then ids of results whose component no longer exists. */
function orderedIds(project: Project, keys: readonly string[]): string[] {
	const present = new Set(keys);
	const known = project.components.map((c) => c.id).filter((id) => present.has(id));
	const listed = new Set(known);
	const ids = [...known, ...keys.filter((k) => !listed.has(k))];
	return rowsOf ? ids.filter((id) => holdsRowOf({ kind: 'component', id })) : ids;
}

function componentRow(
	project: Project,
	flags: readonly Flag[],
	id: string,
	cells: Record<string, Cell>
): Row {
	const element: ElementRef = { kind: 'component', id };
	const component = componentById(project, id);
	return {
		key: id,
		element,
		name: component?.name ?? id,
		detail: component ? `${kindLabel(component)} · ${id}` : id,
		cells,
		flags: flagsForElement(flags, element)
	};
}

export const REGIME_LABELS: Readonly<Record<LinkResult['flowRegime'], string>> = {
	none: 'No flow',
	laminar: 'Laminar',
	transitional: 'Transitional',
	turbulent: 'Turbulent'
};

/**
 * Nodes: one row per component port, in project order. Only flags naming that port are shown on
 * the row; flags about a whole component are shown in that component's own table. The API's
 * `pressure` is the static pressure (gauge), so its column is named so, as PRD §3.2.1 lists it;
 * dynamic pressure is hidden by default (Fields shows it; the owner, 2026-12-06).
 */
export function nodeTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		f.column('elevation', 'Elevation', 'length'),
		f.column('pressure', 'Static pressure', 'pressure', { gauge: true }),
		// ½ρv²: a pressure difference, so neither gauge nor absolute.
		hiddenByDefault(f.column('dynamicPressure', 'Dynamic pressure', 'pressure')),
		f.column('totalPressure', 'Total pressure', 'pressure', { gauge: true }),
		f.column('absolutePressure', 'Absolute pressure', 'pressure', { absolute: true }),
		f.column('velocity', 'Velocity', 'velocity'),
		f.column('hgl', 'HGL', 'head'),
		f.column('egl', 'EGL', 'head')
	];
	const results = solved.nodeResults;
	const keys = nodeKeys(project, results);
	const shown = rowsOf
		? keys.filter((key) =>
				holdsRowOf({ kind: 'component', id: (results[key] as NodeResult).componentId })
			)
		: keys;
	const rows = shown.map((key): Row => {
		const node = results[key] as NodeResult;
		const element: ElementRef = { kind: 'component', id: node.componentId };
		return {
			key,
			element,
			name: componentById(project, node.componentId)?.name ?? node.componentId,
			detail: portLabel(node.portId),
			cells: {
				elevation: f.num(node.elevation, 'length'),
				pressure: pressureCell(f, node),
				dynamicPressure: f.num(node.dynamicPressure, 'pressure'),
				totalPressure: f.num(node.totalPressure, 'pressure'),
				absolutePressure: f.num(node.absolutePressure, 'pressure'),
				velocity: f.num(node.velocity, 'velocity'),
				hgl: f.num(node.hgl, 'head'),
				egl: f.num(node.egl, 'head')
			},
			flags: solved.flags.filter(
				(flag) => flag.componentId === node.componentId && flag.portId === node.portId
			),
			sortTies: pressureTies(node)
		};
	});
	return { columns, rows };
}

/**
 * The Nodes table's rows in its order: each component's ports in project order, then the results
 * of no port in the project, in the API's order.
 */
function nodeKeys(project: Project, results: SolvedState['nodeResults']): string[] {
	const keys: string[] = [];
	for (const component of project.components) {
		for (const port of component.ports) {
			const key = `${component.id}:${port.id}`;
			if (results[key]) keys.push(key);
		}
	}
	const listed = new Set(keys);
	for (const key of Object.keys(results)) {
		if (!listed.has(key)) {
			keys.push(key);
			listed.add(key);
		}
	}
	return keys;
}

/** A port's cell in the Nodes table's Pressure column. */
function pressureCell(f: Formatter, node: NodeResult): Cell {
	return f.num(node.pressure, 'pressure');
}

/**
 * What breaks a tie of the Pressure column's text: two pressures shown alike rank by the API's
 * values, so the order is the same in every unit and the Summary's extremes are this table's
 * first rows (open-defects.md S1).
 */
function pressureTies(node: NodeResult): Readonly<Record<string, number>> {
	return { pressure: node.pressure };
}

/**
 * Links: one row per connection, in project order, named "From → To" from the project the results
 * belong to (resultsProject), so that the name and the sign of the flow refer to the same ends.
 * Velocity, Re, f and regime are per pipe: a connection of one pipe shows its values; a
 * connection of several shows each pipe's ("Pipe 1", "Pipe 2", ...), since one value (the API's
 * top-level LinkResult values are the first pipe's) would hide a faster or transitional pipe
 * further on. Velocity is shown signed like the flow and sorts by speed (linkSpeed; the owner,
 * 2026-11-25: "Use absolute value of velocity"; proposals/open-defects.md S1): its pipes carry one
 * flow, so one sign.
 */
export function linkTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const columns = linkColumns(f);
	const results = solved.linkResults;
	const ids = linkIds(project, results);
	const labels = resultsProject(project, solved);
	const shown = rowsOf ? ids.filter((id) => holdsRowOf({ kind: 'connection', id })) : ids;
	const rows = shown.map((id): Row => {
		const link = results[id] as LinkResult;
		const element: ElementRef = { kind: 'connection', id };
		const perPipe = link.segments.length > 1;
		const pipeValues = (single: Value, value: (segment: SegmentResult) => Value): Cell =>
			perPipe ? link.segments.map((s) => ({ label: pipeLabel(s.index), value: value(s) })) : single;
		return {
			key: id,
			element,
			name: connectionName(labels, id),
			detail: perPipe ? `${id} · ${link.segments.length} pipes` : id,
			cells: {
				flow: f.num(link.flow, 'flow'),
				velocity: pipeValues(f.num(link.velocity, 'velocity'), (s) =>
					f.num(s.velocity, 'velocity')
				),
				headLoss: f.diff(link.headLoss, 'head', HEAD_NOISE),
				reynoldsNumber: pipeValues(f.plain(link.reynoldsNumber), (s) => f.plain(s.reynoldsNumber)),
				frictionFactor: pipeValues(f.plain(link.frictionFactor), (s) => f.plain(s.frictionFactor)),
				flowRegime: pipeValues(regimeLabel(link.flowRegime), (s) => regimeLabel(s.flowRegime))
			},
			flags: flagsForElement(solved.flags, element),
			sortKeys: linkSortKeys(link)
		};
	});
	return { columns, rows };
}

/** The Links table's rows in its order: connections in project order, then the rest, in the API's. */
function linkIds(project: Project, results: SolvedState['linkResults']): string[] {
	const resultKeys = Object.keys(results);
	const present = new Set(resultKeys);
	const known = project.connections.map((c) => c.id).filter((id) => present.has(id));
	const listed = new Set(known);
	return [...known, ...resultKeys.filter((k) => !listed.has(k))];
}

/** A Links row's sort keys: its Velocity column ranks by speed (linkSpeed). */
function linkSortKeys(link: LinkResult): Readonly<Record<string, number>> {
	return { velocity: linkSpeed(link) };
}

/**
 * A connection's speed: the largest |v| of its pipes, m/s, what the Links table's Velocity column
 * and the Summary's highest velocity rank by (the owner, 2026-11-25: "Use absolute value of
 * velocity"; proposals/open-defects.md S1). The API signs a velocity like the flow.
 */
export function linkSpeed(link: LinkResult): number {
	return Math.max(...[link.velocity, ...link.segments.map((s) => s.velocity)].map(Math.abs));
}

/** The Links table's columns (also the strip's labels for a connection). */
function linkColumns(f: Formatter): Column[] {
	return [
		f.column('flow', 'Flow', 'flow'),
		f.column('velocity', 'Velocity', 'velocity'),
		f.column('headLoss', 'Head loss', 'head'),
		f.column('reynoldsNumber', 'Re'),
		f.column('frictionFactor', 'f (Darcy)'),
		text('flowRegime', 'Regime')
	];
}

export function regimeLabel(regime: LinkResult['flowRegime']): string {
	return REGIME_LABELS[regime] ?? humanize(regime);
}

/** The UI numbers the pipes of a connection from 1 (the API's segment index is 0-based). */
export function pipeLabel(index: number): string {
	return `Pipe ${index + 1}`;
}

function detailIndex(flag: Flag, key: string): number | null {
	const value = flag.details[key];
	return typeof value === 'number' && Number.isInteger(value) ? value : null;
}

/** Flags of connection `id` about one of its pipes (details.segmentIndex, 0-based). */
export function segmentFlags(flags: readonly Flag[], id: string, index: number): Flag[] {
	return flags.filter(
		(f) => f.connectionId === id && !f.componentId && detailIndex(f, 'segmentIndex') === index
	);
}

/** Flags of connection `id` about one of its fittings (details.fittingIndex). */
export function fittingFlags(flags: readonly Flag[], id: string, index: number): Flag[] {
	return flags.filter(
		(f) => f.connectionId === id && !f.componentId && detailIndex(f, 'fittingIndex') === index
	);
}

/** The pipe segments of connection `id`, as a table, each with the flags about it. */
export function segmentTable(
	id: string,
	link: LinkResult,
	prefs: UnitPreferences,
	flags: readonly Flag[] = []
): Table {
	const f = new Formatter(prefs);
	return {
		columns: [
			f.column('innerDiameter', 'Inner diameter', 'diameter'),
			f.column('length', 'Length', 'length'),
			f.column('roughness', 'Roughness', 'diameter'),
			f.column('velocity', 'Velocity', 'velocity'),
			f.column('reynoldsNumber', 'Re'),
			f.column('frictionFactor', 'f (Darcy)'),
			text('flowRegime', 'Regime'),
			f.column('headLoss', 'Friction loss', 'head')
		],
		rows: link.segments.map((s) => ({
			key: `${id}:segment:${s.index}`,
			element: { kind: 'connection', id },
			name: pipeLabel(s.index),
			detail: '',
			cells: {
				innerDiameter: f.num(s.innerDiameter, 'diameter'),
				length: f.num(s.length, 'length'),
				roughness: f.num(s.roughness, 'diameter'),
				velocity: f.num(s.velocity, 'velocity'),
				reynoldsNumber: f.plain(s.reynoldsNumber),
				frictionFactor: f.plain(s.frictionFactor),
				flowRegime: regimeLabel(s.flowRegime),
				headLoss: f.diff(s.headLoss, 'head', HEAD_NOISE)
			},
			flags: segmentFlags(flags, id, s.index)
		}))
	};
}

/** The fittings of connection `id`, with the K the solver used, its source and its flags. */
export function fittingTable(
	id: string,
	link: LinkResult,
	prefs: UnitPreferences,
	fittingName: (type: string) => string = fittingFallbackName,
	flags: readonly Flag[] = []
): Table {
	const f = new Formatter(prefs);
	return {
		columns: [
			f.column('quantity', 'Quantity'),
			f.column('k', 'K (each)'),
			f.column('referenceDiameter', 'K referred to diameter', 'diameter'),
			f.column('headLoss', 'Head loss (all)', 'head'),
			text('source', 'Source', true)
		],
		rows: link.fittings.map((fitting) => ({
			key: `${id}:fitting:${fitting.index}`,
			element: { kind: 'connection', id },
			name: fittingName(fitting.type),
			detail: `Fitting ${fitting.index + 1}`,
			cells: {
				quantity: f.plain(fitting.quantity),
				k: f.plain(fitting.k),
				referenceDiameter: f.num(fitting.referenceDiameter, 'diameter'),
				headLoss: f.diff(fitting.headLoss, 'head', HEAD_NOISE),
				source: fitting.source
			},
			flags: fittingFlags(flags, id, fitting.index)
		}))
	};
}

/** A pump's status in two parts: the state word its pill holds and the qualifier after it. */
export interface PumpStatusParts {
	/** The pill's tint (PUMP_STATUS_TONES). */
	state: PumpStatusState;
	/** The state word: 'Running', 'Off', 'No flow', or a status this app does not know humanized. */
	word: string;
	/** What qualifies it, as plain text after the pill ('' for nothing): '(holding flow setpoint)'. */
	detail: string;
}

/**
 * A pump's solved status, as its pill and the words after it (docs/proposals/pumps-nits.md item 2).
 * 'no_flow' covers cases the API tells apart in its PUMP_FLOW_REVERSAL flag: a side closed off
 * (details.closedOff 'suction' or 'discharge', e.g. behind a closed foot valve or check valve), so
 * the pump runs dead-headed at its shutoff head, or both sides ('both'; such a pump has no result,
 * so only a reader passing one sees it); or the system head across the pump exceeds its shutoff
 * head (headRise above shutoffHead), with details.peakHead where the curve's peak (its highest
 * point, above its shutoff head) is not exceeded (loose ends CS-1, CS-2). From an API without
 * closedOff, a head rise not above the shutoff head is a dead-head on a side it does not name.
 * Without that flag the words stay neutral. A 'running' pump at exactly zero flow is qualified
 * AT_SHUTOFF_DETAIL, after a speed-controlled pump's own words: "Running (no flow: at its shutoff
 * head)", "Running at maximum speed (setpoint not met) (no flow: at its shutoff head)".
 */
export function pumpStatusParts(result: PumpResult, flags: readonly Flag[] = []): PumpStatusParts {
	if (result.status === 'running') {
		const words = [runningDetail(result.control)];
		if (runsAtShutoff(result.status, result.operatingFlow)) words.push(AT_SHUTOFF_DETAIL);
		return { state: 'running', word: 'Running', detail: words.filter(Boolean).join(' ') };
	}
	if (result.status === 'off') return { state: 'off', word: 'Off', detail: '' };
	if (result.status !== 'no_flow') {
		return { state: 'unknown', word: humanize(result.status), detail: '' };
	}
	return { state: 'no_flow', word: 'No flow', detail: noFlowDetail(flags) };
}

/**
 * What qualifies a pump that runs and carries no flow: "no flow: at its shutoff head". The API
 * reports such a pump 'running' (EPANET 2.2 keeps it open, CLAUDE.md D9; a zero-flow label is the
 * same answer, D13) at exactly zero flow with its shutoff head s²H₀(0) across it: behind a closed
 * valve, in series with a pump that is off, or where its flow is at round-off (the API reports
 * dead-end and round-off flows as exactly 0). The words say what holds in every such case, never
 * why: a response does not tell a closed line from a round-off zero, so they never say "its line is
 * closed" (docs/proposals/pump-lineups.md §3.5 and §12). Its state stays running, its pill green.
 */
export const AT_SHUTOFF_WORDS = 'no flow: at its shutoff head';
/** AT_SHUTOFF_WORDS as a qualifier after a state word: '(no flow: at its shutoff head)'. */
export const AT_SHUTOFF_DETAIL = `(${AT_SHUTOFF_WORDS})`;

/**
 * Whether a pump, or a group member at a point of its group curve, runs at exactly zero flow
 * (AT_SHUTOFF_DETAIL): status 'running' and a flow of 0 (-0 included), never a small one.
 */
export function runsAtShutoff(status: string, flow: number | null | undefined): boolean {
	return status === 'running' && flow === 0;
}

/** What qualifies a pump held at no flow, from its PUMP_FLOW_REVERSAL flag (pumpStatusParts). */
function noFlowDetail(flags: readonly Flag[]): string {
	const reversal = flags.find((f) => f.code === 'PUMP_FLOW_REVERSAL');
	const closedOff = reversal?.details.closedOff;
	if (closedOff === 'both') return '(both sides closed off)';
	if (closedOff === 'suction' || closedOff === 'discharge') {
		return `(${closedOff} closed off: dead-headed at shutoff head)`;
	}
	const rise = reversal?.details.headRise;
	const shutoff = reversal?.details.shutoffHead;
	if (closedOff !== undefined || typeof rise !== 'number' || typeof shutoff !== 'number') {
		return '(held at zero by its check)';
	}
	if (rise <= shutoff) return '(a side closed off: dead-headed at shutoff head)';
	return typeof reversal?.details.peakHead === 'number'
		? "(system head above shutoff, not above the curve's peak)"
		: '(system head above shutoff)';
}

/**
 * A pump's solved status in words: pumpStatusParts' word and qualifier joined ('No flow (system
 * head above shutoff)'). The words every reader has: the export, Compare, the Summary, the group
 * tables, and the per-pump table's rows, which the trace and the results strip read; the table's
 * own cell draws the word as a pill and says the same words (PumpsView's statusCell).
 */
export function pumpStatusLabel(result: PumpResult, flags: readonly Flag[] = []): string {
	const { word, detail } = pumpStatusParts(result, flags);
	return detail ? `${word} ${detail}` : word;
}

/**
 * What qualifies a running pump's status: nothing at a fixed speed; for a speed-controlled pump
 * (CLAUDE.md D11), whether its speed holds the setpoint or it runs at a limit of its drive. At a
 * limit the flow can still equal the setpoint (within the solver's flow tolerance;
 * setpointAchieved).
 */
function runningDetail(control: PumpResult['control']): string {
	if (!control) return '';
	const held = control.setpointAchieved === true;
	switch (control.state) {
		case 'active':
			return '(holding flow setpoint)';
		case 'max_speed':
			return held
				? 'at maximum speed (holding flow setpoint)'
				: 'at maximum speed (setpoint not met)';
		case 'min_speed':
			return held
				? 'at minimum speed (holding flow setpoint)'
				: 'at minimum speed (above setpoint)';
		default:
			return '';
	}
}

/**
 * A pump's control in results: 'Fixed speed', or the mode and setpoint with what the control
 * achieved ("Flow 12 L/s: held", "Flow 12 L/s: 9.8 L/s at maximum speed"). Every value comes
 * from the result; only units change.
 */
export function pumpControlText(result: PumpResult, prefs: UnitPreferences): string {
	const control = result.control;
	if (!control) return 'Fixed speed';
	const f = new Formatter(prefs);
	const mode = PUMP_CONTROL_MODE_NAMES[control.mode] ?? humanize(control.mode);
	const state = PUMP_CONTROL_STATE_LABELS[control.state] ?? humanize(control.state);
	const limit = control.state === 'max_speed' || control.state === 'min_speed';
	const achieved =
		limit && control.setpointAchieved === false
			? `${f.value(result.operatingFlow, 'flow')} ${state}`
			: limit
				? `${PUMP_CONTROL_STATE_LABELS.active} ${state}`
				: state;
	return `${mode} ${f.value(control.setpoint, 'flow')}: ${achieved}`;
}

/**
 * Words for a pump with no NPSH margin ratio that cavitates all the same: "Cavitates (NPSHr 0): NPSH
 * margin -2.521 m". The API gives no ratio where NPSHr is 0 at the operating flow, or the quotient
 * is not finite; with a negative NPSHa the margin is then negative and CAVITATION is raised
 * (PumpResult.npshMarginRatio, TSD §5.5; corpus unit_rich1090 PU2). A null ratio is no sign of a
 * safe margin, so wherever the ratio is shown in the margin's place these words stand in for it:
 * Results per pump's cell, Build's strip, the Summary and Compare (the owner's nit 4 and Q3,
 * 2026-11-12; docs/proposals/pumps-nits.md item 4). Every number is the API's, in the display
 * units. Null where the ratio is given, or the margin is none or not negative.
 */
export function npshRatioCue(pump: PumpResult, f: Formatter): string | null {
	if (!cavitatesWithoutRatio(pump)) return null;
	const why = pump.npshRequired === 0 ? ' (NPSHr 0)' : '';
	return `Cavitates${why}: NPSH margin ${f.value(pump.npshMargin!, 'head')}`;
}

/**
 * The pump has no NPSH margin ratio and a negative margin: it cavitates all the same (npshRatioCue).
 * Its NPSHa ÷ NPSHr, NPSHa below zero over an NPSHr of 0 (or one the quotient overflows), tends to
 * −∞, so it ranks below every ratio given: first in a sort smallest first, and the Summary's
 * smallest (review E-0-1, E-1-1).
 */
function cavitatesWithoutRatio(pump: PumpResult): boolean {
	const margin = pump.npshMargin;
	if (pump.npshMarginRatio !== null && pump.npshMarginRatio !== undefined) return false;
	return margin !== null && margin !== undefined && margin < 0;
}

/**
 * The pump has no NPSH margin ratio because its NPSHr is 0 at its flow, and a margin of 0 or more:
 * it does not cavitate, and its NPSHa ÷ NPSHr, NPSHa over NPSHr → 0⁺, tends to +∞ (exactly 1 with
 * a margin of 0, the ratio at which any pump's margin is 0). Off pumps, a missing NPSHr curve or
 * vapor pressure, and a quotient the API finds not finite with NPSHr above 0 are not this
 * (docs/proposals/pumps-nits.md §7.1, §11 leftover L1).
 */
function npshrZeroWithoutRatio(pump: PumpResult): boolean {
	const margin = pump.npshMargin;
	if (pump.npshMarginRatio !== null && pump.npshMarginRatio !== undefined) return false;
	return pump.npshRequired === 0 && margin !== null && margin !== undefined && margin >= 0;
}

/**
 * Words for a pump with no NPSH margin ratio where none is no sign of a safe one or of nothing to
 * say: where it cavitates, npshRatioCue's; where its NPSHr is 0 and it does not cavitate, its
 * margin, "NPSHr 0: NPSH margin 5.196 m" (docs/proposals/pumps-nits.md §11, leftover L1). Every
 * number is the API's, in the display units. Null otherwise: a ratio given, or a bare "—" (no NPSHr
 * curve, no vapor pressure, an off pump, a quotient not finite with NPSHr above 0). Wherever the
 * ratio stands in for the margin: Results per pump, the card's two tables and extremes, Build's
 * strip, the Summary, Compare and the workbook's Compare cases.
 */
export function npshRatioNote(pump: PumpResult, f: Formatter): string | null {
	const cue = npshRatioCue(pump, f);
	if (cue) return cue;
	return npshrZeroWithoutRatio(pump)
		? `NPSHr 0: NPSH margin ${f.value(pump.npshMargin!, 'head')}`
		: null;
}

/**
 * The NPSH margin ratio's column: NPSHa ÷ NPSHr from the API (PumpResult.npshMarginRatio), a pure
 * number with no unit, its heading "NPSH margin" over "ratio" (§11, leftover L4). Results per pump,
 * the group table and Running combinations.
 */
export function npshRatioColumn(f: Formatter): Column {
	return {
		...f.column('npshMarginRatio', 'NPSH margin ratio', 'dimensionless'),
		heading: ['NPSH margin', 'ratio']
	};
}

/**
 * The classes a results table's numeric cell takes so a note line under its value (CellValue's
 * `data-cell-note` lines: npshRatioCell's words) wraps from 640 px at an 11 rem floor, rather than
 * widening its column to the words' one line (docs/proposals/pumps-nits.md §11, leftover L3: the
 * cue had made the NPSH margin ratio column 313.8 px at 1280). Only on ResultsTable's numeric
 * cell: the trace's grid and Build's strip draw the same lines unfloored (critique CR-ENG-1); a
 * phone's list wraps them already.
 */
export const CELL_NOTE_WRAP =
	'sm:[&_[data-cell-note]]:whitespace-normal sm:[&_[data-cell-note]]:min-w-44';

/**
 * A note line split before its trailing value and unit ("Cavitates (NPSHr 0): NPSH margin ",
 * "-2.521 m"), so the two are drawn as one unbreakable span and a unit never starts a line
 * (§11, leftover L3; critique CR-OWNER-6). Render-only: the words are the line's. A line with no
 * trailing number and unit gives itself and ''.
 */
export function noteParts(line: string): [string, string] {
	const tail = /-?\d+(?:\.\d+)?(?:e-?\d+)? \S+$/.exec(line);
	return tail ? [line.slice(0, tail.index), tail[0]] : [line, ''];
}

/**
 * A pump's NPSH margin ratio cell: the API's NPSHa ÷ NPSHr, a pure number to 4 significant figures,
 * or "—" without one. A pump with no ratio that cavitates, or whose NPSHr is 0, keeps the "—" as
 * its first line, never text among the ratios, and its second line says why (npshRatioNote), so
 * the cell is never a bare "—" and a phone shows it; it sorts by its row's key (npshRatioSortKeys),
 * below every ratio or above. A bare "—" sorts as no value, last either way
 * (docs/proposals/pumps-nits.md item 4, §11 leftover L1). Results per pump, the group table and
 * Running combinations (the owner's Q3, "Ratio everywhere").
 */
export function npshRatioCell(pump: PumpResult, f: Formatter): string | string[] {
	const note = npshRatioNote(pump, f);
	return note ? ['—', note] : f.plain(pump.npshMarginRatio);
}

/**
 * The sort key of a pump with no NPSH margin ratio that npshRatioNote speaks for, its NPSHa ÷ NPSHr
 * as it tends: −∞ where it cavitates (NPSHa below zero over NPSHr → 0⁺), +∞ where its NPSHr is 0
 * and its margin above 0, and 1 where that margin is exactly 0; null for any other pump (a ratio
 * given, or a bare "—").
 */
export function npshRatioLimit(pump: PumpResult): number | null {
	if (cavitatesWithoutRatio(pump)) return Number.NEGATIVE_INFINITY;
	if (npshrZeroWithoutRatio(pump)) return pump.npshMargin! > 0 ? Number.POSITIVE_INFINITY : 1;
	return null;
}

/**
 * The sort keys of a row whose NPSH margin ratio cell is `npshRatioCell`'s: under `key`, its
 * npshRatioLimit, so a sort smallest first puts a pump that cavitates first and one with NPSHr 0
 * after every ratio, and largest first the reverse; and its margin as its tie, so equal keys rank
 * by margin, the smaller first smallest first, before the table's order (review E-0-1, E-1-1;
 * docs/proposals/pumps-nits.md §11, leftover L1, critique CR-OWNER-3). None for any other pump.
 */
export function npshRatioSortKeys(
	pump: PumpResult,
	key = 'npshMarginRatio'
): { sortKeys?: Readonly<Record<string, number>>; sortTies?: Readonly<Record<string, number>> } {
	const limit = npshRatioLimit(pump);
	return limit === null
		? {}
		: { sortKeys: { [key]: limit }, sortTies: { [key]: pump.npshMargin! } };
}

/**
 * Pumps: operating point, power and NPSH. An off pump has no speed ("—"). A Control column is
 * shown only when a pump of the solve is speed-controlled (it keeps narrow tables narrow).
 * Hydraulic power, NPSHa, NPSHr and the NPSH margin are hidden until the user shows them in
 * Fields, so the table opens with one NPSH reading, the NPSH margin ratio (the owner, 2026-11-12,
 * nits 3 and 4: "add NPSH margin as a ratio and make it a default in the results table. Don't make
 * absolute margin a default."; docs/proposals/pumps-nits.md items 3 and 4); a cavitating pump's
 * flag still states NPSHa, NPSHr and the margin, and one with no ratio says so in its ratio cell
 * (npshRatioCue).
 */
export function pumpTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const results = solved.pumpResults;
	const controlled = Object.values(results).some((pump) => pump?.control);
	const columns: Column[] = [
		text('status', 'Status'),
		...(controlled ? [text('control', 'Control')] : []),
		f.column('flow', 'Flow', 'flow'),
		f.column('head', 'Head', 'head'),
		f.column('speed', 'Speed', 'fraction'),
		f.column('efficiency', 'Efficiency', 'fraction'),
		hiddenByDefault(f.column('hydraulicPower', 'Hydraulic power', 'power')),
		f.column('shaftPower', 'Shaft power', 'power'),
		hiddenByDefault(f.column('npshAvailable', 'NPSHa', 'head')),
		hiddenByDefault(f.column('npshRequired', 'NPSHr', 'head')),
		hiddenByDefault(f.column('npshMargin', 'NPSH margin', 'head')),
		npshRatioColumn(f)
	];
	const rows = orderedIds(project, Object.keys(results)).map((id) => {
		const pump = results[id] as PumpResult;
		const flags = flagsForElement(solved.flags, { kind: 'component', id });
		const row = componentRow(project, solved.flags, id, {
			status: pumpStatusLabel(pump, flags),
			...(controlled ? { control: pumpControlText(pump, prefs) } : {}),
			flow: f.num(pump.operatingFlow, 'flow'),
			head: f.num(pump.operatingHead, 'head'),
			speed: pump.status === 'off' ? '—' : f.num(pump.speed, 'fraction'),
			efficiency: f.num(pump.efficiency, 'fraction'),
			hydraulicPower: f.num(pump.hydraulicPower, 'power'),
			shaftPower: f.num(pump.shaftPower, 'power'),
			npshAvailable: f.num(pump.npshAvailable, 'head'),
			npshRequired: f.num(pump.npshRequired, 'head'),
			npshMargin: f.num(pump.npshMargin, 'head'),
			npshMarginRatio: npshRatioCell(pump, f)
		});
		return { ...row, ...npshRatioSortKeys(pump) };
	});
	return { columns, rows };
}

const VALVE_STATE: Readonly<Record<ValveResult['state'], string>> = {
	open: 'Open',
	closed: 'Closed',
	active: 'Active (throttling)'
};

const VALVE_TYPES: Readonly<Record<string, string>> = {
	gate: 'Gate',
	ball: 'Ball',
	butterfly: 'Butterfly',
	globe: 'Globe',
	check: 'Check',
	stop_check: 'Stop-check',
	prv: 'PRV',
	psv: 'PSV',
	fcv: 'FCV'
};

/** A valve's solved state in words ('Open', 'Closed', 'Active (throttling)'). */
export function valveStateLabel(state: ValveResult['state']): string {
	return VALVE_STATE[state] ?? humanize(state);
}

export function valveTypeLabel(type: string): string {
	return VALVE_TYPES[type] ?? humanize(type);
}

/** A control valve's setpoint in its own unit: pressure (gauge) for PRV/PSV, flow for FCV. */
export function setpointText(valve: ValveResult, prefs: UnitPreferences): string {
	if (valve.setpoint === null) return '—';
	const f = new Formatter(prefs);
	if (valve.valveType === 'fcv') return f.value(valve.setpoint, 'flow');
	if (valve.valveType === 'prv' || valve.valveType === 'psv') {
		return f.value(valve.setpoint, 'pressure', { gauge: true });
	}
	return f.plain(valve.setpoint);
}

/** Valves: solved state, loss and resistance, setpoint. */
export function valveTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		text('type', 'Type'),
		text('state', 'State'),
		f.column('flow', 'Flow (+ inlet → outlet)', 'flow'),
		f.column('headLoss', 'Head loss', 'head'),
		f.column('pressureDrop', 'Pressure drop', 'pressure'),
		f.column('kOpen', 'K (open)'),
		f.column('kEffective', 'K effective'),
		f.column('cvEffective', 'Cv effective'),
		{ key: 'setpoint', label: 'Setpoint', numeric: true },
		text('setpointAchieved', 'Setpoint met')
	];
	const results = solved.valveResults;
	// The head tolerance as a pressure, at the solved fluid's density and standard gravity.
	const pressureNoise = solved.fluid.density * STANDARD_GRAVITY * HEAD_NOISE;
	const rows = orderedIds(project, Object.keys(results)).map((id) => {
		const valve = results[id] as ValveResult;
		return componentRow(project, solved.flags, id, {
			type: valveTypeLabel(valve.valveType),
			state: VALVE_STATE[valve.state] ?? humanize(valve.state),
			flow: f.num(valve.flow, 'flow'),
			headLoss: f.diff(valve.headLoss, 'head', HEAD_NOISE),
			pressureDrop: f.diff(valve.pressureDrop, 'pressure', pressureNoise),
			kOpen: f.plain(valve.kOpen),
			kEffective: f.plain(valve.kEffective),
			cvEffective: f.plain(valve.cvEffective),
			setpoint: setpointText(valve, prefs),
			setpointAchieved:
				valve.setpointAchieved === null ? '—' : valve.setpointAchieved ? 'Yes' : 'No'
		});
	});
	return { columns, rows };
}

/** A relief valve with no result: closed, with a side closed off or floating (RELIEF_VALVE_CLOSED). */
export const RELIEF_NO_RESULT = 'Closed (no result)';

/**
 * Relief valves (proposal pressure-relief-valve.md §6 W4): the state, the flow, the capacity at
 * full lift for the case fluid and the flow as a fraction of it, the inlet's static pressure
 * (gauge), the total-pressure difference as a fraction of the set (above 100 %, an active valve
 * relieves and the rise is its overpressure; a locked-closed one stays closed), the lift, the back
 * pressure (gauge), the static pressure drop, inlet minus outlet, as for valves, and the head
 * loss; "—" for none (a pressure in a floating section). The state of a valve locked closed in the
 * case as solved (`inputs`, see assignedFlowTable) reads "Closed (locked)" (relief.ts
 * reliefStateLabel). A relief valve with no result (a side closed off or floating) is listed by
 * its RELIEF_VALVE_CLOSED flag, with "—" for every value. Differences the solver resolves only to
 * its head tolerance read "≈ 0".
 */
export function reliefTable(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences,
	inputs: Project | null = null
): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		text('state', 'State'),
		f.column('flow', 'Flow (+ inlet → outlet)', 'flow'),
		f.column('fullLiftFlow', 'Capacity (full lift)', 'flow'),
		f.column('flowRatio', 'Flow ÷ capacity', 'fraction'),
		f.column('inletPressure', 'Inlet pressure', 'pressure', { gauge: true }),
		f.column('setRatio', 'Δp ÷ set', 'fraction'),
		f.column('lift', 'Lift', 'fraction'),
		f.column('backPressure', 'Back pressure', 'pressure', { gauge: true }),
		f.column('pressureDrop', 'Pressure drop (static)', 'pressure'),
		f.column('headLoss', 'Head loss', 'head')
	];
	// An older response may have no map at all.
	const results = solved.reliefValveResults ?? {};
	const closed = solved.flags
		.filter((flag) => flag.code === 'RELIEF_VALVE_CLOSED' && flag.componentId)
		.map((flag) => flag.componentId as string)
		.filter((id) => !(id in results));
	// The head tolerance as a pressure, at the solved fluid's density and standard gravity.
	const pressureNoise = solved.fluid.density * STANDARD_GRAVITY * HEAD_NOISE;
	const rows = orderedIds(project, [...Object.keys(results), ...new Set(closed)]).map((id) => {
		const valve = results[id] as ReliefValveResult | undefined;
		if (!valve) {
			return componentRow(project, solved.flags, id, {
				state: RELIEF_NO_RESULT,
				...Object.fromEntries(columns.slice(1).map((c) => [c.key, '—']))
			});
		}
		return componentRow(project, solved.flags, id, {
			state: reliefStateLabel(valve.state, id, inputs),
			flow: f.num(valve.flow, 'flow'),
			fullLiftFlow: f.num(valve.fullLiftFlow, 'flow'),
			flowRatio: f.num(valve.flowRatio, 'fraction'),
			inletPressure: f.num(valve.inletPressure, 'pressure'),
			setRatio: f.num(valve.setRatio, 'fraction'),
			lift: f.num(valve.lift, 'fraction'),
			backPressure: f.num(valve.backPressure, 'pressure'),
			pressureDrop: f.diff(valve.pressureDrop, 'pressure', pressureNoise),
			headLoss: f.diff(valve.headLoss, 'head', HEAD_NOISE)
		});
	});
	return { columns, rows };
}

/** Whether a solve has a relief valve to show: a result, or one with none (RELIEF_VALVE_CLOSED). */
export function hasReliefValves(solved: SolvedState): boolean {
	return (
		Object.keys(solved.reliefValveResults ?? {}).length > 0 ||
		solved.flags.some((flag) => flag.code === 'RELIEF_VALVE_CLOSED')
	);
}

/**
 * Equipment (proposal equipment-pressure-drop.md §6.3): flow, flow ÷ rated flow ("—" for a Cv or
 * Kv rating, which has no rated flow), the pressure loss (the rating scaled to the solved flow and
 * density, ρg × head loss), the head loss and the static pressure drop, inlet minus outlet, as for
 * valves. Differences the solver resolves only to its head tolerance read "≈ 0".
 */
export function equipmentTable(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences
): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		f.column('flow', 'Flow (+ inlet → outlet)', 'flow'),
		f.column('flowRatio', 'Flow ÷ rated flow', 'fraction'),
		f.column('pressureLoss', 'Pressure loss', 'pressure'),
		f.column('headLoss', 'Head loss', 'head'),
		f.column('pressureDrop', 'Pressure drop (static)', 'pressure')
	];
	const results = solved.equipmentResults ?? {};
	// The head tolerance as a pressure, at the solved fluid's density and standard gravity.
	const pressureNoise = solved.fluid.density * STANDARD_GRAVITY * HEAD_NOISE;
	const rows = orderedIds(project, Object.keys(results)).map((id) => {
		const item = results[id] as EquipmentResult;
		return componentRow(project, solved.flags, id, {
			flow: f.num(item.flow, 'flow'),
			flowRatio: f.num(item.flowRatio, 'fraction'),
			pressureLoss: f.diff(item.pressureLoss, 'pressure', pressureNoise),
			headLoss: f.diff(item.headLoss, 'head', HEAD_NOISE),
			pressureDrop: f.diff(item.pressureDrop, 'pressure', pressureNoise)
		});
	});
	return { columns, rows };
}

/**
 * Where an orifice plate's loss coefficient C came from, in words (proposal orifice-plate.md §5.4):
 * ISO 5167-2's, held at ISO's lowest Reynolds number when the flow's is below it (flagged), or the
 * entered C, moved to D and D/2 tappings from corner or flange taps (tapCoefficientRatio given).
 */
export function orificeCoefficientSource(result: OrificeResult): string {
	if (result.coefficientSource === 'entered') {
		return result.tapCoefficientRatio !== null ? 'Entered, moved to D and D/2' : 'Entered';
	}
	const held =
		result.coefficientReynoldsNumber !== null &&
		result.coefficientReynoldsNumber > result.reynoldsNumber;
	return held ? 'ISO 5167-2 (held)' : 'ISO 5167-2';
}

/**
 * Orifice plates (proposal orifice-plate.md §6 W4): flow, ISO 5167-2's permanent pressure loss
 * (ρg × head loss), a meter's differential pressure at its taps ("—" without taps), β, the C that
 * sets the loss (at D and D/2 tappings) and where it came from, the inlet pipe's Reynolds number,
 * the static pressure at the vena contracta (gauge; "—" at zero flow and where the pressure level
 * is undetermined), the static pressure drop, inlet minus outlet, as for valves, and the head
 * loss. Differences the solver resolves only to its head tolerance read "≈ 0".
 */
export function orificeTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		f.column('flow', 'Flow (+ inlet → outlet)', 'flow'),
		f.column('pressureLoss', 'Permanent loss', 'pressure'),
		f.column('differentialPressure', 'Differential pressure (taps)', 'pressure'),
		f.column('beta', 'β'),
		f.column('dischargeCoefficient', 'C'),
		text('coefficientSource', 'C from'),
		f.column('reynoldsNumber', 'Re (inlet pipe)'),
		f.column('venaContractaPressure', 'Vena contracta pressure', 'pressure', { gauge: true }),
		f.column('pressureDrop', 'Pressure drop (static)', 'pressure'),
		f.column('headLoss', 'Head loss', 'head')
	];
	// An older response may have no map at all.
	const results = solved.orificeResults ?? {};
	// The head tolerance as a pressure, at the solved fluid's density and standard gravity.
	const pressureNoise = solved.fluid.density * STANDARD_GRAVITY * HEAD_NOISE;
	const rows = orderedIds(project, Object.keys(results)).map((id) => {
		const plate = results[id] as OrificeResult;
		return componentRow(project, solved.flags, id, {
			flow: f.num(plate.flow, 'flow'),
			pressureLoss: f.diff(plate.pressureLoss, 'pressure', pressureNoise),
			differentialPressure: f.num(plate.differentialPressure, 'pressure'),
			beta: f.plain(plate.beta),
			dischargeCoefficient: f.plain(plate.dischargeCoefficient),
			coefficientSource: orificeCoefficientSource(plate),
			reynoldsNumber: f.plain(plate.reynoldsNumber),
			venaContractaPressure: f.num(plate.venaContractaPressure, 'pressure'),
			pressureDrop: f.diff(plate.pressureDrop, 'pressure', pressureNoise),
			headLoss: f.diff(plate.headLoss, 'head', HEAD_NOISE)
		});
	});
	return { columns, rows };
}

/** Labelled values for a per-port map ("Run inlet" → "12.3"), in the order of the component's ports. */
function perPort(
	project: Project,
	componentId: string,
	values: Readonly<Record<string, number>>,
	format: (v: number, port: string) => Value
): CellPart[] {
	const component = componentById(project, componentId);
	const order = component ? component.ports.map((p) => p.id) : [];
	const keys = [
		...order.filter((k) => k in values),
		...Object.keys(values).filter((k) => !order.includes(k))
	];
	return keys.map((k) => ({ label: portLabel(k), value: format(values[k] as number, k) }));
}

/** "diverging from run_inlet" → "Diverging from run inlet" (port ids as port labels). */
export function branchPatternLabel(pattern: string, component?: Component): string {
	const ports = new Set(component?.ports.map((p) => p.id) ?? []);
	const text = pattern
		.split(' ')
		.map((word) => (ports.has(word) || word.includes('_') ? portLabel(word).toLowerCase() : word))
		.join(' ');
	return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * The velocity a branch's K values are referred to (path loss = K·v²/2g):
 * - 'combined': the combined-flow velocity (BranchResult.referenceVelocity), on which the API
 *   reports every K: Crane TP-410's (combined port on the run) and the Darby 3-K fallback's it
 *   flags TEE_PATTERN_FALLBACK (combined flow through a tee's branch) alike. A leg with no flow
 *   has the K its head implies on the same velocity.
 * - 'none': an ideal junction (no loss) or no flow.
 */
export type BranchVelocityBasis = 'combined' | 'none';

export function branchVelocityBasis(branch: BranchResult): BranchVelocityBasis {
	if (branch.lossModel === 'ideal' || branch.combinedPortId === null) return 'none';
	return 'combined';
}

/** Whether the solve flagged this branch's Darby 3-K fallback (TEE_PATTERN_FALLBACK). */
export function branchFallback(id: string, flags: readonly Flag[]): boolean {
	return flags.some((f) => f.code === 'TEE_PATTERN_FALLBACK' && f.componentId === id);
}

/**
 * Branches (tees and wyes): solved pattern, port flows, K per path with the velocity it is
 * referred to, path losses, correlation.
 */
export function branchTable(project: Project, solved: SolvedState, prefs: UnitPreferences): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		text('pattern', 'Flow pattern'),
		{ key: 'portFlows', label: 'Port flows (+ in)', unit: f.unit('flow'), numeric: true },
		{ key: 'kFactors', label: 'K per path', numeric: true },
		{ key: 'kVelocity', label: 'Velocity K is on', unit: f.unit('velocity'), numeric: true },
		{ key: 'pathHeadLosses', label: 'Path loss', unit: f.unit('head'), numeric: true },
		text('correlation', 'Correlation', true)
	];
	const results = solved.branchResults;
	const rows = orderedIds(project, Object.keys(results)).map((id) => {
		const branch = results[id] as BranchResult;
		const correlation = [siText(branch.correlation, prefs)];
		if (!branch.inCorrelationRange) correlation.push('Outside the correlation’s range.');
		const basis = branchVelocityBasis(branch);
		const kVelocity: Cell =
			basis === 'combined'
				? [{ label: 'Combined flow', value: f.num(Math.abs(branch.referenceVelocity), 'velocity') }]
				: '—';
		return componentRow(project, solved.flags, id, {
			pattern: branchPatternLabel(branch.pattern, componentById(project, id)),
			portFlows: perPort(project, id, branch.portFlows, (v) => f.num(v, 'flow')),
			kFactors: perPort(project, id, branch.kFactors, (v) => {
				const k = f.plain(v);
				return v !== 0 && Math.abs(v) < K_NOISE
					? { text: '≈ 0', title: `${k}: round-off, below the solver's resolution` }
					: k;
			}),
			kVelocity,
			pathHeadLosses: perPort(project, id, branch.pathHeadLosses, (v) =>
				f.diff(v, 'head', HEAD_NOISE)
			),
			correlation
		});
	});
	return { columns, rows };
}

/** The velocity bases used in a solve's branches (to explain the K values under the table). */
export function branchBases(solved: SolvedState): Set<BranchVelocityBasis> {
	return new Set(Object.values(solved.branchResults).map((b) => branchVelocityBasis(b)));
}

/** Whether any branch of the solve is on the flagged Darby 3-K fallback. */
export function anyBranchFallback(solved: SolvedState): boolean {
	return Object.keys(solved.branchResults).some((id) => branchFallback(id, solved.flags));
}

const BOUNDARY_TYPES: Readonly<Record<BoundaryResult['type'], string>> = {
	reservoir: 'Reservoir',
	reference_node: 'Reference node',
	plug: 'Plug',
	assigned_flow: 'Assigned flow'
};

/**
 * The API reports assigned-flow nodes with the boundaries (a BoundaryResult of type
 * 'assigned_flow'), but they fix a flow, not a pressure: they have a table of their own.
 */
function isAssignedFlowResult(result: BoundaryResult | undefined): boolean {
	return result?.type === 'assigned_flow';
}

/**
 * Boundaries (reservoirs, reference nodes and plugs): the head each holds and the flow it supplies
 * (positive into the network). Assigned-flow nodes are in assignedFlowTable.
 */
export function boundaryTable(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences
): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		text('type', 'Type'),
		f.column('egl', 'EGL', 'head'),
		f.column('outflow', 'Outflow (+ into network)', 'flow'),
		{ key: 'portOutflows', label: 'Per port', unit: f.unit('flow'), numeric: true }
	];
	const results = solved.boundaryResults;
	const ids = Object.keys(results).filter((id) => !isAssignedFlowResult(results[id]));
	// Round-off by the solve's own continuity test: relative to the largest boundary flow.
	const scale = Math.max(
		0,
		...Object.values(results).map((r) => Math.abs((r as BoundaryResult).outflow ?? 0))
	);
	const flowNoise = CONTINUITY_RTOL * scale + CONTINUITY_ATOL;
	const rows = orderedIds(project, ids).map((id) => {
		const boundary = results[id] as BoundaryResult;
		return componentRow(project, solved.flags, id, {
			type: BOUNDARY_TYPES[boundary.type] ?? humanize(boundary.type),
			egl: f.num(boundary.egl, 'head'),
			outflow: f.diff(boundary.outflow, 'flow', flowNoise),
			portOutflows: perPort(project, id, boundary.portOutflows, (v) => f.diff(v, 'flow', flowNoise))
		});
	});
	return { columns, rows };
}

/**
 * Assigned-flow nodes (SDD §4.11, PRD §3.2.1): the flow as entered (its direction and magnitude),
 * and the static pressure and HGL at the node, with the node's flags (e.g. BELOW_VAPOR_PRESSURE).
 * The flow is the input of this solve, read from `inputs`, the project exactly as it was solved
 * (ProjectStore.solvedProject), so it matches the row's results after later edits; every other
 * value is from the solved state. A node without a solved pressure (closed off, or on an
 * undetermined level) has no row, as in the other tables.
 */
export function assignedFlowTable(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences,
	inputs: Project | null
): Table {
	const f = new Formatter(prefs);
	const columns: Column[] = [
		text('direction', 'Direction'),
		f.column('flow', 'Assigned flow', 'flow'),
		f.column('elevation', 'Elevation', 'length'),
		f.column('pressure', 'Pressure', 'pressure', { gauge: true }),
		f.column('absolutePressure', 'Absolute pressure', 'pressure', { absolute: true }),
		f.column('hgl', 'HGL', 'head')
	];
	const results = solved.boundaryResults;
	const ids = Object.keys(results).filter((id) => isAssignedFlowResult(results[id]));
	const rows = orderedIds(project, ids).map((id) => {
		const boundary = results[id] as BoundaryResult;
		const portId = Object.keys(boundary.portOutflows)[0];
		const node = portId === undefined ? undefined : solved.nodeResults[`${id}:${portId}`];
		const input = inputs ? componentById(inputs, id) : undefined;
		const flow = input?.type === 'assigned_flow' ? input.flow : null;
		const direction = flow === null ? null : flowDirection(flow);
		return componentRow(project, solved.flags, id, {
			direction: flow === null ? '—' : direction ? DIRECTION_NAMES[direction] : 'None (as a plug)',
			flow: flow === null ? '—' : f.num(Math.abs(flow), 'flow'),
			elevation: f.num(node?.elevation, 'length'),
			pressure: f.num(node?.pressure, 'pressure'),
			absolutePressure: f.num(node?.absolutePressure, 'pressure'),
			hgl: f.num(node?.hgl, 'head')
		});
	});
	return { columns, rows };
}

/**
 * The table with the rows of elements a scenario changed marked in their detail line ("changed in
 * this scenario"), for the results of that scenario (proposal scenario-manager.md §6.11).
 */
export function markChanged(table: Table, changed: ReadonlySet<string>): Table {
	if (!changed.size) return table;
	return {
		...table,
		rows: table.rows.map((row) =>
			changed.has(row.element.id)
				? { ...row, detail: `${row.detail} · changed in this scenario` }
				: row
		)
	};
}

/** The views of the results pane, in tab order. */
export type ResultsView =
	| 'summary'
	| 'checks'
	| 'nodes'
	| 'links'
	| 'pumps'
	| 'valves'
	| 'reliefValves'
	| 'equipment'
	| 'orifices'
	| 'branches'
	| 'boundaries'
	| 'assignedFlows'
	| 'methods';

export const VIEW_LABELS: Readonly<Record<ResultsView, string>> = {
	summary: 'Summary',
	checks: 'Checks',
	nodes: 'Nodes',
	links: 'Links',
	pumps: 'Pumps',
	valves: 'Valves',
	reliefValves: 'Relief valves',
	equipment: 'Equipment',
	orifices: 'Orifices',
	branches: 'Branches',
	boundaries: 'Boundaries',
	assignedFlows: 'Assigned flows',
	methods: 'Methods'
};

/** Views that have something to show: element tables without results are left out. */
export function availableViews(solved: SolvedState): ResultsView[] {
	const has = (map: Readonly<Record<string, unknown>>) => Object.keys(map).length > 0;
	const boundaries = Object.values(solved.boundaryResults);
	const views: ResultsView[] = ['summary'];
	// The opt-in design checks (D19), when the project has some (an older response has none).
	if (solved.designChecks?.length) views.push('checks');
	if (has(solved.nodeResults)) views.push('nodes');
	if (has(solved.linkResults)) views.push('links');
	if (has(solved.pumpResults)) views.push('pumps');
	if (has(solved.valveResults)) views.push('valves');
	// Relief valves after the valves (proposal pressure-relief-valve.md W4), when the solve has
	// some (an older response may have no map at all), with or without a result.
	if (hasReliefValves(solved)) views.push('reliefValves');
	// Equipment only when the solve has some (an older response may have no map at all).
	if (has(solved.equipmentResults ?? {})) views.push('equipment');
	// Orifice plates only when the solve has some (an older response may have no map at all).
	if (has(solved.orificeResults ?? {})) views.push('orifices');
	if (has(solved.branchResults)) views.push('branches');
	if (boundaries.some((b) => !isAssignedFlowResult(b))) views.push('boundaries');
	if (boundaries.some((b) => isAssignedFlowResult(b))) views.push('assignedFlows');
	views.push('methods');
	return views;
}

/**
 * Rows (from any table) for one element, for the trace view's result values. `inputs` is the
 * project as solved (see assignedFlowTable). Each group's table has the table's columns and only
 * this element's rows (`rows`): the others are not built (rowsOf).
 */
export function rowsForElement(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences,
	element: ElementRef,
	inputs: Project | null = null
): { title: string; table: Table; rows: Row[] }[] {
	const scope = rowsOf;
	rowsOf = element;
	try {
		return elementTables(project, solved, prefs, element, inputs);
	} finally {
		rowsOf = scope;
	}
}

function elementTables(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences,
	element: ElementRef,
	inputs: Project | null
): { title: string; table: Table; rows: Row[] }[] {
	const tables: { title: string; table: Table }[] =
		element.kind === 'connection'
			? [{ title: 'Pipe connection', table: linkTable(project, solved, prefs) }]
			: [
					{ title: 'Pump', table: pumpTable(project, solved, prefs) },
					{ title: 'Valve', table: valveTable(project, solved, prefs) },
					{ title: 'Relief valve', table: reliefTable(project, solved, prefs, inputs) },
					{ title: 'Equipment', table: equipmentTable(project, solved, prefs) },
					{ title: 'Orifice plate', table: orificeTable(project, solved, prefs) },
					{ title: 'Branch', table: branchTable(project, solved, prefs) },
					{ title: 'Boundary', table: boundaryTable(project, solved, prefs) },
					{
						title: 'Assigned flow',
						table: assignedFlowTable(project, solved, prefs, inputs)
					},
					{ title: 'Ports', table: nodeTable(project, solved, prefs) }
				];
	return tables
		.map(({ title, table }) => ({
			title,
			table,
			rows: table.rows.filter((r) => sameElement(r.element, element))
		}))
		.filter((t) => t.rows.length > 0);
}

/** One value of an element's summary: a results-table cell with that column's label and unit. */
export interface SummaryItem {
	key: string;
	label: string;
	unit?: string;
	cell: Cell;
}

/** An element's key results from the last solve, shown beside its inputs in Build. */
export interface ElementSummary {
	items: SummaryItem[];
	/** Flags about the element, each about what it names as the element is now. */
	flags: Flag[];
	/**
	 * Flags about the element that name a pipe or fitting it cannot place on the element as it is
	 * now (after a structural edit since the solve): its trace lists them as solved.
	 */
	unlisted: number;
	/** What reads otherwise after a structural edit since the solve, and what is left out and why. */
	notes: string[];
}

/**
 * The columns an element's summary shows, by the results table its row is in (the first that has
 * it, in rowsForElement's order): what a designer checks first for that kind of element.
 */
const SUMMARY_COLUMNS: Readonly<Record<string, readonly string[]>> = {
	'Pipe connection': ['flow', 'velocity', 'headLoss'],
	// A pump's NPSH reading is its margin ratio, as Results per pump's default (the owner's Q3,
	// 2026-11-12: "Ratio everywhere"; docs/proposals/pumps-nits.md item 4).
	Pump: ['status', 'flow', 'head', 'npshMarginRatio'],
	Valve: ['state', 'flow', 'pressureDrop'],
	// Δp ÷ set says how close a closed valve is to opening, or how far an open one relieves past it
	// (a locked-closed valve stays closed above 100 %: its state says so).
	'Relief valve': ['state', 'flow', 'inletPressure', 'setRatio'],
	// A Cv- or Kv-rated item has no flow ratio ("—"): left out, so it shows flow and pressure loss.
	Equipment: ['flow', 'flowRatio', 'pressureLoss'],
	// A plate without taps has no reading ("—"): left out, so it shows flow and permanent loss.
	'Orifice plate': ['flow', 'pressureLoss', 'differentialPressure'],
	Branch: ['portFlows'],
	Boundary: ['outflow'],
	'Assigned flow': ['pressure'],
	Ports: ['pressure']
};

/**
 * An element's key results, from the same rows and formatting as the results tables, so the
 * values match them exactly; values the solve has none of ("—") are left out. Null when the
 * element has no results in this solve (added after it, or no longer in the project).
 */
export function elementSummary(
	project: Project,
	solved: SolvedState,
	prefs: UnitPreferences,
	element: ElementRef,
	inputs: Project | null = null,
	structure: Project = project
): ElementSummary | null {
	if (element.kind === 'connection') {
		const reading = linkReading(structure, outOfDateProject(solved), solved, element.id);
		if (reading && !readsAsSolved(reading)) {
			return connectionSummary(solved, prefs, element.id, reading);
		}
	}
	const found = rowsForElement(project, solved, prefs, element, inputs)[0];
	const row = found?.rows[0];
	if (!found || !row) return null;
	const items = (SUMMARY_COLUMNS[found.title] ?? []).flatMap((key): SummaryItem[] => {
		const column = found.table.columns.find((c) => c.key === key);
		const cell = row.cells[key];
		if (!column || cell === undefined || cellLines(cell).every((line) => line.endsWith('—')))
			return [];
		return [{ key, label: column.label, ...(column.unit ? { unit: column.unit } : {}), cell }];
	});
	return { items, flags: row.flags, unlisted: 0, notes: [] };
}

/** Flag codes whose text flag-text.ts numbers from details.segmentIndex (a pipe's own flags). */
const PIPE_FLAGS: ReadonlySet<Flag['code']> = new Set([
	'TRANSITIONAL_FLOW',
	'CORRELATION_OUT_OF_RANGE'
]);

/** "pipe 2", "pipes 2 and 3", "pipes 1, 2 and 4" (numbered from 1). */
function pipesText(indexes: readonly number[]): string {
	const numbers = indexes.map((i) => String(i + 1));
	if (numbers.length === 1) return `pipe ${numbers[0]}`;
	return `pipes ${numbers.slice(0, -1).join(', ')} and ${numbers[numbers.length - 1]}`;
}

/**
 * A connection's key results read on it as it is now (linkReading), after a structural edit since
 * the solve: its flow and head loss in its current direction (the solved value with the other sign
 * after a reversal), each pipe's velocity as that pipe's (numbered as it is now), and its flags with
 * their pipes numbered as now; what cannot be placed is left out, and the notes say why.
 */
function connectionSummary(
	solved: SolvedState,
	prefs: UnitPreferences,
	id: string,
	reading: LinkReading
): ElementSummary {
	const f = new Formatter(prefs);
	const link = solved.linkResults[id] as LinkResult;
	const columns = linkColumns(f);
	const item = (key: string, cell: Cell): SummaryItem[] => {
		const column = columns.find((c) => c.key === key);
		if (!column || cellLines(cell).every((line) => line.endsWith('—'))) return [];
		return [{ key, label: column.label, ...(column.unit ? { unit: column.unit } : {}), cell }];
	};
	const velocities = reading.pipes.map((pipe) => {
		const segment = pipe
			? solved.linkResults[pipe.connectionId]?.segments.find((s) => s.index === pipe.index)
			: undefined;
		return pipe && segment ? f.num(pipe.sign * segment.velocity, 'velocity') : null;
	});
	const parts = velocities.flatMap((value, i) =>
		value === null ? [] : [{ label: pipeLabel(i), value }]
	);
	const items = [
		...(reading.flow === null ? [] : item('flow', f.num(reading.flow * link.flow, 'flow'))),
		...(velocities.length === 1 && velocities[0] ? item('velocity', velocities[0]) : []),
		...(velocities.length > 1 && parts.length ? item('velocity', parts) : []),
		...(reading.ends === null
			? []
			: item('headLoss', f.diff(reading.ends * link.headLoss, 'head', HEAD_NOISE)))
	];
	const notes: string[] = [];
	if (reading.ends === -1 || (reading.ends === null && reading.flow === -1)) {
		notes.push('Reversed since the last solve: the values are given in its new direction.');
	}
	if (reading.changed === 'pipes') {
		notes.push(
			'Its pipes changed since the last solve: solve again to see its flow and head loss.'
		);
	} else if (reading.ends === null) {
		notes.push(
			`Its ends changed since the last solve: solve again to see its ${reading.flow === null ? 'flow and head loss' : 'head loss'}.`
		);
	}
	const missing = velocities.flatMap((v, i) => (v === null ? [i] : []));
	if (missing.length) {
		const which = velocities.length === 1 ? 'its pipe' : pipesText(missing);
		notes.push(
			`No velocity from the last solve for ${which}: solve again to see ${missing.length > 1 ? 'them' : 'it'}.`
		);
	}
	const own = flagsForElement(solved.flags, { kind: 'connection', id });
	const flags = own.flatMap((flag): Flag[] => {
		const segment = detailIndex(flag, 'segmentIndex');
		if (segment !== null) {
			if (!PIPE_FLAGS.has(flag.code)) return [];
			const now = reading.pipes.findIndex((p) => p?.connectionId === id && p.index === segment);
			if (now < 0) return [];
			return [
				now === segment ? flag : { ...flag, details: { ...flag.details, segmentIndex: now } }
			];
		}
		if (detailIndex(flag, 'fittingIndex') !== null) return reading.fittings ? [flag] : [];
		return [flag];
	});
	return { items, flags, unlisted: own.length - flags.length, notes };
}

/**
 * The port with the lowest static pressure (closest to vapor pressure: one atmospheric pressure
 * holds for every port), if any: by construction the first row of the Nodes table sorted by
 * pressure, lowest first, the table the Summary's link opens, so the two name one port
 * (proposals/open-defects.md S1, the pattern of pumps-nits.md §11, leftover L2). That sort ranks
 * the values shown, then a tie's pressure as the API returned it, then the table's order (the
 * project's), so it is the same in every unit: `project` orders the ports, as the table does.
 * Only that column is made, from the table's own parts (nodeKeys, pressureCell, pressureTies)
 * and sort (firstSortedRow): the whole table cost a network of 999 components about 7 ms, and
 * Compare pays it once per case column (review S1-R2).
 */
export function lowestPressureNode(solved: SolvedState, project: Project): NodeResult | null {
	return firstNode(solved, project, 'ascending');
}

/**
 * The connection with the highest speed, the largest |v| of its pipes (linkSpeed), if any: by
 * construction the first row of the Links table sorted by velocity, highest first, the table the
 * Summary's link opens (proposals/open-defects.md S1). Ties keep the table's order (`project`'s).
 * Only the sort keys are made, from the table's own parts (linkIds, linkSortKeys): no cell is
 * formatted (review S1-R2).
 */
export function fastestLink(
	solved: SolvedState,
	project: Project
): { id: string; velocity: number } | null {
	const results = solved.linkResults;
	const rows = linkIds(project, results).map((key) => ({
		key,
		cells: {},
		sortKeys: linkSortKeys(results[key] as LinkResult)
	}));
	const first = firstSortedRow(rows, { key: 'velocity', direction: 'descending' });
	const link = first ? results[first.key] : undefined;
	return first && link ? { id: first.key, velocity: linkSpeed(link) } : null;
}

/** The first port of the Nodes table sorted by pressure (lowestPressureNode). */
function firstNode(
	solved: SolvedState,
	project: Project,
	direction: SortDirection
): NodeResult | null {
	const f = new Formatter(SI_UNITS);
	const results = solved.nodeResults;
	const rows = nodeKeys(project, results).map((key) => {
		const node = results[key] as NodeResult;
		return { key, cells: { pressure: pressureCell(f, node) }, sortTies: pressureTies(node) };
	});
	const first = firstSortedRow(rows, { key: 'pressure', direction });
	return first ? (results[first.key] ?? null) : null;
}

/** Compare dotted version numbers ("1.10.0" > "1.9.2"); non-numeric parts compare as text. */
export function compareVersions(a: string, b: string): number {
	const pa = a.split('.');
	const pb = b.split('.');
	for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
		const x = pa[i] ?? '0';
		const y = pb[i] ?? '0';
		const nx = Number(x);
		const ny = Number(y);
		const diff = Number.isFinite(nx) && Number.isFinite(ny) ? nx - ny : x < y ? -1 : x > y ? 1 : 0;
		if (diff !== 0) return Math.sign(diff);
	}
	return 0;
}

/**
 * Method versions that changed between the version a project was solved with before and the
 * version of these results: newer than the older one, up to and including the newer one, oldest
 * first.
 */
export function versionsBetween<T extends { version: string }>(
	versions: readonly T[],
	a: string,
	b: string
): T[] {
	const [low, high] = compareVersions(a, b) <= 0 ? [a, b] : [b, a];
	return versions
		.filter((v) => compareVersions(v.version, low) > 0 && compareVersions(v.version, high) <= 0)
		.sort((x, y) => compareVersions(x.version, y.version));
}

/** The first column's sort key (the element's name). */
export const NAME_SORT_KEY = '';

export type SortDirection = 'ascending' | 'descending';

export interface TableSort {
	/** A column key, or NAME_SORT_KEY for the first column. */
	key: string;
	direction: SortDirection;
}

/** A displayed number back to a number: "18.98", "-0.5", "2.555×10⁻⁶"; null for anything else. */
export function displayedNumber(text: string): number | null {
	const plain = /^-?\d+(\.\d+)?$/.exec(text);
	if (plain) return Number(text);
	const scientific = /^(-?\d+(?:\.\d+)?)×10([⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)$/.exec(text);
	if (!scientific) return null;
	const digits = Object.fromEntries(Object.entries(SUPERSCRIPT).map(([d, s]) => [s, d]));
	const power = [...(scientific[2] ?? '')].map((c) => digits[c] ?? '').join('');
	return Number(`${scientific[1]}e${power}`);
}

/**
 * A displayed number with a note in parentheses after it ("73.68 (79.72 at maximum speed)", a
 * speed-controlled pump's shutoff head in the group table) back to its number; null otherwise.
 */
function notedNumber(text: string): number | null {
	const noted = /^(\S+) \(.*\)$/.exec(text);
	return noted ? displayedNumber(noted[1] ?? '') : null;
}

/**
 * What a cell sorts by: the number it shows ("≈ 0", round-off below the solver's resolution, is
 * 0; a number with a note in parentheses after it, that number: pumps-results-layout.md §9 S6a,
 * S6 review TBL-3), else its text; a cell of several values (one per pipe or port) by its largest
 * number; null for no value ("—"), which sorts last either way.
 */
export function sortValue(cell: Cell | undefined): number | string | null {
	if (cell === undefined) return null;
	// Several values: a labelled part's value ("Pipe 1: 2.312" sorts by 2.312), or each line.
	const texts = Array.isArray(cell)
		? cell.map((part) => (typeof part === 'string' ? part : valueText(part.value)))
		: [];
	const values = (Array.isArray(cell) ? texts : [valueText(cell)]).map((text) =>
		text === '≈ 0' ? 0 : (displayedNumber(text) ?? notedNumber(text))
	);
	const numbers = values.filter((v): v is number => v !== null);
	if (numbers.length) return Math.max(...numbers);
	const text = Array.isArray(cell) ? (texts[0] ?? '') : valueText(cell);
	return text === '—' || text === '' ? null : text;
}

/** What sortRows reads of a row: a whole table's Row, or only the column sorted (firstNode). */
export type SortableRow = Pick<Row, 'cells' | 'sortKeys' | 'sortTies'> & { name?: string };

/** What a row sorts by in a column: its sort key there (Row.sortKeys), else its cell's sortValue. */
function rowSortValue(row: SortableRow, key: string): number | string | null {
	if (key === NAME_SORT_KEY) return row.name ?? null;
	return row.sortKeys?.[key] ?? sortValue(row.cells[key]);
}

/** A row as sortRows ranks it: its place in the table, its value in the column and its tie. */
interface SortEntry<R> {
	row: R;
	index: number;
	value: number | string | null;
	tie: number;
}

function sortEntries<R extends SortableRow>(rows: readonly R[], key: string): SortEntry<R>[] {
	return rows.map((row, index) => ({
		row,
		index,
		value: rowSortValue(row, key),
		tie: row.sortTies?.[key] ?? 0
	}));
}

/**
 * sortRows' order, `sign` 1 ascending, −1 descending, the table's order breaking every tie: total
 * on a column of numbers and no values; a column that mixes numbers and text ranks the text in
 * natural order, which is not transitive against the numbers.
 */
function compareEntries<R>(a: SortEntry<R>, b: SortEntry<R>, sign: number): number {
	if (a.value === null || b.value === null) {
		return a.value === b.value ? a.index - b.index : a.value === null ? 1 : -1;
	}
	// Equal first, so two infinite keys tie rather than give NaN.
	const order =
		a.value === b.value
			? a.tie - b.tie
			: typeof a.value === 'number' && typeof b.value === 'number'
				? a.value - b.value
				: String(a.value).localeCompare(String(b.value), undefined, { numeric: true });
	return order === 0 ? a.index - b.index : sign * order;
}

/**
 * Rows in a table's sort order: by the values shown in that column (numbers as numbers, text in
 * natural order), or a row's sort key there (a pump with no NPSH margin ratio: −∞ where it
 * cavitates, +∞ where its NPSHr is 0; a connection's speed), rows without a value last. Equal
 * values rank by their rows' ties there (Row.sortTies, the margin of such a pump, a port's
 * pressure; none counts as 0), in the sort's direction, then in the table's own order. Null keeps
 * the order.
 */
export function sortRows<R extends SortableRow>(rows: readonly R[], sort: TableSort | null): R[] {
	if (!sort) return [...rows];
	const sign = sort.direction === 'ascending' ? 1 : -1;
	return sortEntries(rows, sort.key)
		.sort((a, b) => compareEntries(a, b, sign))
		.map((entry) => entry.row);
}

/**
 * The first row of sortRows(rows, sort), in one pass: on a column of numbers its order is total
 * (the table's order breaks every tie), so the least entry is the one the sort puts first (the
 * Summary's extremes; review S1-R2).
 */
function firstSortedRow<R extends SortableRow>(rows: readonly R[], sort: TableSort): R | undefined {
	const sign = sort.direction === 'ascending' ? 1 : -1;
	let first: SortEntry<R> | undefined;
	for (const entry of sortEntries(rows, sort.key)) {
		if (!first || compareEntries(entry, first, sign) < 0) first = entry;
	}
	return first?.row;
}

/** Whether a column can be sorted: some row shows a value in it, or has a sort key there. */
export function sortableColumn(rows: readonly Row[], key: string): boolean {
	return key === NAME_SORT_KEY || rows.some((row) => rowSortValue(row, key) !== null);
}

/**
 * The port with the highest static pressure, if any: by construction the first row of the Nodes
 * table sorted by pressure, highest first (lowestPressureNode; proposals/open-defects.md S1).
 */
export function highestPressureNode(solved: SolvedState, project: Project): NodeResult | null {
	return firstNode(solved, project, 'descending');
}

/**
 * The pump with the smallest NPSH margin ratio, NPSHa ÷ NPSHr (the Summary's extreme; the owner's
 * Q3, 2026-11-12: "Ratio everywhere"; docs/proposals/pumps-nits.md item 4): by construction the
 * first row of Results per pump sorted by it, smallest first, the table its link opens, so the two
 * name one pump (§11, leftover L2). That sort compares the values shown (4 significant figures, as
 * every column's), then a tie's margin, then the table's order: a pump that cavitates with no ratio
 * ranks below every ratio, its NPSHa ÷ NPSHr tending to −∞, the most negative margin first (review
 * E-0-1, E-1-1: a null ratio is no sign of a safe margin); one with NPSHr 0 and no cavitation above
 * every ratio (leftover L1). Such a pump is returned with a null ratio, its words npshRatioNote's.
 * Null when no pump is ranked. The units do not matter: a ratio is shown alike in every system.
 */
export function smallestNpshMarginRatio(
	solved: SolvedState,
	project: Project
): { id: string; ratio: number | null } | null {
	const [first] = sortRows(pumpTable(project, solved, SI_UNITS).rows, {
		key: 'npshMarginRatio',
		direction: 'ascending'
	});
	if (!first || !sortableColumn([first], 'npshMarginRatio')) return null;
	return { id: first.key, ratio: solved.pumpResults[first.key]?.npshMarginRatio ?? null };
}
