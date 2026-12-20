/**
 * Data for the pump chart (design §5): the pump curve at the operating speed, the system curve
 * and the operating point, in display units, split into the part of the pump curve inside its
 * data (solid) and the extrapolated part outside it (dashed).
 *
 * Every point comes from the API: the pump curve and operating point from the PumpResult, the
 * system curve from POST /api/v1/system-curve for the same solve (D10: fetched on demand). A
 * system-curve point the API could not solve has no head; it is a gap in the line and a row
 * that says why in the table, never a value made up here: from the point's reason, told with
 * element names and in display units when the names are given (utils/system-curve-text.ts), with
 * the API's sentence kept as the row's detail. The flow range of the curve's data at speed s is
 * s × [Q_min, Q_max] of the head-curve points the user entered (the affinity law the solver
 * applies; API PumpResult.curve spans exactly that range). When the curve definition is not
 * available, the span of the sampled curve is used instead.
 *
 * Outside that range the solver extrapolates the head along the curve's end slope, which is a
 * straight line in Q at a fixed speed (H = s²·H₀(Q/s) with H₀ linear), so the dashed segment from
 * the curve's end to an operating point outside the range is exactly that extrapolation; it joins
 * two values the API reported and adds none.
 *
 * The panels below the head (proposal pump-chart.md §4.2) are the API's too: the efficiency,
 * shaft-power and NPSHr curves sampled at the running speed over their own data
 * (PumpResult.efficiencyCurve, powerCurve, npshrCurve), NPSHa at each system-curve point
 * (SystemCurvePoint.npshAvailable) and the duty's values. Only the readout between samples and
 * the flow where NPSHa falls below NPSHr are read from the drawn lines, and they say so.
 *
 * With design checks on (CLAUDE.md D19), the chart draws their limits, never their verdicts (the
 * Checks view has those): the preferred operating region, the curve's allowable region and
 * minimum flow (manufacturer data at rated speed, drawn at s × flow, the affinity law the checks
 * apply), the NPSHa the NPSH margin check requires, max(NPSHr + margin, ratio × NPSHr) along the
 * NPSHr curve, and the motor's rated power. All from the project as solved.
 */
import type {
	CurvePoint,
	DesignChecks,
	Project,
	PumpCurve,
	PumpResult,
	SystemCurveResponse,
	UnitPreferences
} from '../api/types';
import type { SystemCurveState } from '../state/project.svelte';
import { LINE_SWATCHES, type LineSwatch } from './chart-marks';
import { componentById } from './graph';
import { AT_SHUTOFF_DETAIL, runsAtShutoff } from './results';
import {
	pointRay,
	systemCurvePoints,
	systemLine,
	verticalCell,
	verticalWords,
	type MergedSystemPoint,
	type PastLimit,
	type RayBound,
	type SystemLinePoint,
	type SystemRay
} from './system-curve-line';
import { systemPointNote, type SystemCurveTextContext } from './system-curve-text';
import { displayUnit, formatNumber, fromSI, unitLabel, type UnitId } from './units';

/** A system-curve row: flow and head formatted, and why a point without a head has none. */
export interface SystemRow {
	flow: string;
	head: string;
	/** NPSHa at the pump's suction at this flow ('—' without one). */
	npsha: string;
	/** Why the point has no head ('' when it has one). */
	note: string;
	/** The API's sentence, when `note` is told in the browser. */
	detail?: string;
	/** A limit point (C3): solved after the evenly spaced flows, where a flow limit lies. */
	atLimit?: true;
}

/**
 * A limit point of the system curve (open-defects-2.md §3 C3), display unit, and which limit it
 * is, as the grid's points past it say ('most': the beyond_limit points' limitFlow, the flow
 * limit, above which no steady state carries the flow; 'least': the below_floor points', the
 * floor, below which none does; 'both': both say it, a floor equal to the limit, where any head
 * can hold (docs/proposals/solver-limits.md §6.2); null: neither says). Each is a bound from one
 * cut, not always reached (the review of open defects round two, AC-1).
 */
export interface SystemLimit {
	x: number;
	kind: 'most' | 'least' | 'both' | null;
}

/** The projects a system-curve point's reason is told with (names; kinds as solved). */
export type SystemCurveNames = Omit<SystemCurveTextContext, 'units'>;

export interface ChartPoint {
	/** Flow, display unit. */
	x: number;
	/** Head, display unit. */
	y: number;
}

/** The chart's panels, top to bottom, sharing the flow axis (proposal pump-chart.md §4.1). */
export const PANELS = ['head', 'efficiency', 'power', 'npsh'] as const;
export type PanelKey = (typeof PANELS)[number];

/** A point of a line: a null value is a gap. */
export interface ChartDatum {
	x: number;
	y: number | null;
}

/**
 * The floor (m³/s) of a flow drawn at zero (open-defects-2.md X): the duty check's (pump-group-
 * chart.ts DUTY_CHECK_FLOOR, D21), where a station dead-headed gives solver noise about zero. A
 * chart's flow axis starts at zero (pump-chart-config.ts flowAxisFloor): a datum within the floor
 * below it is drawn at the edge; one further below is not drawn, and the notes name it.
 */
export const ZERO_FLOW_FLOOR = 1e-6;

/**
 * A line or a mark of a chart below zero flow, past the floor (open-defects-2.md X): its name as
 * the notes say it, and its points there (display units).
 */
export interface BelowZero {
	/** "the group system curve", "the Group point", "case 2, Winter, its ring". */
	name: string;
	points: ChartPoint[];
	/** A mark drawn alone, named with its values; else a line, named by its points. */
	mark: boolean;
	/** Its values' unit, where not the head's (a panel's: "%", "kW"). */
	unit?: string;
}

/** The points of `points` drawn below zero flow past `floor` (display units; a gap is not drawn). */
export function belowFloor(
	points: readonly { x: number; y: number | null }[],
	floor: number
): ChartPoint[] {
	return points.filter((p): p is ChartPoint => p.y !== null && p.x < -floor);
}

/**
 * "Below zero flow, not drawn: the group system curve's point at -1 L/s and 7.316 m; the Group
 * point at -0.5 L/s and 31.48 m; the data tables list them." (open-defects-2.md X; ui-guide,
 * nothing is dropped silently): each line or mark below zero flow past the floor, with its values;
 * null when nothing lies there.
 */
export function belowZeroNote(
	items: readonly BelowZero[],
	flowUnit: string,
	headUnit: string
): string | null {
	const fmt = (v: number) => formatNumber(v, 4);
	const parts = items
		.filter((item) => item.points.length)
		.map((item) => {
			const p = item.points[0]!;
			const at = `${fmt(p.x)} ${flowUnit} and ${fmt(p.y)} ${item.unit ?? headUnit}`;
			if (item.mark) return `${item.name} at ${at}`;
			if (item.points.length === 1) return `${item.name}'s point at ${at}`;
			const xs = item.points.map((q) => q.x);
			return `${item.name}'s ${item.points.length} points from ${fmt(Math.min(...xs))} to ${fmt(Math.max(...xs))} ${flowUnit}`;
		});
	return parts.length
		? `Below zero flow, not drawn: ${parts.join('; ')}; the data tables list them.`
		: null;
}

/** The efficiency panel: η at the running speed over its data (%), and at the duty. */
export interface EfficiencyPanel {
	curve: ChartPoint[];
	duty: ChartPoint | null;
	/** The duty's flow is outside the efficiency data: the solver held η at its end value. */
	held: boolean;
}

/** The shaft-power panel: ρgQH/η over the flows both curves' data reach, and at the duty. */
export interface PowerPanel {
	curve: ChartPoint[];
	duty: ChartPoint | null;
	/** The largest shaft power of the samples: "largest over the curve data". */
	largest: ChartPoint;
}

/** The NPSH panel: NPSHr over its data, NPSHa along the system curve, both at the duty. */
export interface NpshPanel {
	required: ChartPoint[] | null;
	/** NPSHa at each system-curve point (null: no head, or no NPSHa there); null: no curve. */
	available: ChartDatum[] | null;
	requiredAt: ChartPoint | null;
	availableAt: ChartPoint | null;
	/** The first flow where NPSHa(Q) falls below NPSHr(Q), read from the drawn lines. */
	crossing: number | null;
}

/** A speed-controlled pump's curve at a limit speed (display units). */
export interface SpeedLine {
	/** Percent of rated speed. */
	speed: number;
	curve: ChartPoint[];
}

/** An iso-efficiency line over the speed range (display units). */
export interface IsoLine {
	/** Percent. */
	efficiency: number;
	/** The line through the best efficiency point. */
	best: boolean;
	points: ChartPoint[];
}

/** Facts of the pump's curves (proposal pump-chart.md §6, slice 2), from the API. */
export interface CurveFacts {
	/** The best efficiency point at the running speed: on the head and efficiency panels. */
	bep: { head: ChartPoint; efficiency: ChartPoint; headExtrapolated: boolean } | null;
	/** Whether the pump has an efficiency curve (to say why there is no BEP). */
	hasEfficiency: boolean;
	shutoff: { point: ChartPoint; extrapolated: boolean };
	/** Where the head rises with flow: the flow ranges and the stretches of the pump line. */
	rising: { ranges: [number, number][]; lines: ChartPoint[][] };
	/** A speed-controlled pump's limit curves and iso-efficiency lines. */
	speedRange: { min: SpeedLine; max: SpeedLine; iso: IsoLine[] } | null;
}

/** A pump's design checks as solved (D19): the project's checks and the pump's curve. */
export interface PumpChecksInput {
	checks: DesignChecks;
	/** The pump's curve as solved (its manufacturer data); null: not found. */
	curve: PumpCurve | null;
	/** "API 610 preset", "your values" …: where each check's limits came from. */
	sources: { npshMargin: string | null; operatingRegion: string | null };
}

/** The design checks' limits drawn on the chart (display units; flows at the running speed). */
export interface CheckOverlays {
	/** The preferred operating region: fractions of the BEP flow and the flows (null: open end). */
	preferred: {
		low: number | null;
		high: number | null;
		from: number | null;
		to: number | null;
		source: string;
	} | null;
	/** The curve's allowable operating region at this speed, and as entered (rated speed). */
	allowable: { from: number; to: number; ratedFrom: number; ratedTo: number } | null;
	/** The larger of the curve's minimum flows at this speed, and as entered (rated speed). */
	minimumFlow: { flow: number; rated: number; name: string } | null;
	/** The NPSHa the NPSH margin check requires along the NPSHr curve (margin in display units). */
	npshRequired: {
		line: ChartPoint[];
		margin: number | null;
		ratio: number | null;
		source: string;
	} | null;
	/** The motor's rated power (display unit). */
	motorRating: number | null;
}

export interface PumpChartData {
	flowUnit: string;
	headUnit: string;
	/** Power display unit (kW, or hp with US units). */
	powerUnit: string;
	/** The panels this pump has data for, in order (the head panel always). */
	panels: PanelKey[];
	efficiency: EfficiencyPanel | null;
	power: PowerPanel | null;
	npsh: NpshPanel | null;
	/** Flow range of the curve's data at the operating speed, display unit (null: unknown). */
	range: [number, number] | null;
	/** The pump curve inside its data: solid. */
	curve: ChartPoint[];
	/** Extrapolated parts of the pump curve (each a polyline): dashed. */
	extrapolated: ChartPoint[][];
	/**
	 * The system curve, when given: a null head is a point the API could not solve (a gap), a
	 * vertical part's point its `openHead` with its `bound` (system-curve-line.ts; C1), one where
	 * any head holds a gap marked 'both' (solver-limits.md §6.2).
	 */
	system: SystemLinePoint[] | null;
	/**
	 * Its vertical parts (open-defects-2.md C1): where a control valve sits at its switch, every
	 * head on its bound's side of its `openHead` holds, drawn from there to the head axis's edge;
	 * where any head holds, drawn from the axis's foot to its top (solver-limits.md §6.2).
	 */
	systemRays: SystemRay[];
	/** Its points without a head past a flow limit, where no steady state carries the flow. */
	systemPast: PastLimit[];
	/** The system curve's limit points (C3), in flow order: in the line, the rows and the notes. */
	systemLimits: SystemLimit[];
	/** System-curve points without a head (each row says why). */
	systemMissing: number;
	/** The flows the system curve's points span, display unit (SystemCurveResponse.flowRange). */
	systemSpan: [number, number] | null;
	/** The operating point, when the pump is running. */
	operating: ChartPoint | null;
	/**
	 * A pump held at zero flow ('no_flow'): the point (0, head across it) the API reports. Not on
	 * the pump curve unless the pump is dead-headed at its shutoff head.
	 */
	held: ChartPoint | null;
	inCurveRange: boolean;
	/** Data table rows (formatted): pump curve points, with an extrapolated mark. */
	curveRows: { flow: string; head: string; extrapolated: boolean }[];
	/** Data table rows of the system curve: '—' and the reason for a point with no head. */
	systemRows: SystemRow[];
	facts: CurveFacts;
	/** The design checks' limits (D19); null without checks that draw on this pump's chart. */
	checks: CheckOverlays | null;
	/**
	 * The floor of a flow drawn at zero, display unit (ZERO_FLOW_FLOOR): the flow axis starts at
	 * zero (open-defects-2.md X), a mark further below it is not drawn.
	 */
	flowFloor: number;
	/** What lies below zero flow past `flowFloor`, which the notes name (belowZeroNote; X). */
	belowZero: BelowZero[];
}

/** Flow range (m³/s) of a pump's head-curve points at rated speed, from the project. */
export function ratedCurveRange(project: Project, pumpId: string): [number, number] | null {
	const pump = componentById(project, pumpId);
	if (!pump || pump.type !== 'pump') return null;
	const curve = project.pumpLibrary.find((c) => c.id === pump.curveId);
	const flows = curve?.points.map((p) => p.flow) ?? [];
	if (!flows.length) return null;
	return [Math.min(...flows), Math.max(...flows)];
}

const RANGE_TOLERANCE = 1e-9;

/**
 * Chart data for one pump. `ratedRange` is the curve's flow range at rated speed (m³/s), from
 * ratedCurveRange(); without it, the sampled curve's own span is taken as the data range.
 * `systemCurve` is the pump's system curve for the same solve, when it has been computed.
 * `names` tells a point's reason with element names and display units; without them, a point
 * without a head keeps the API's sentence. `checks` are the design checks as solved (D19).
 */
export function pumpChartData(
	result: PumpResult,
	prefs: UnitPreferences,
	ratedRange: [number, number] | null = null,
	systemCurve: SystemCurveResponse | null = null,
	names: SystemCurveNames | null = null,
	checks: PumpChecksInput | null = null
): PumpChartData {
	const flowUnit = displayUnit('flow', prefs);
	const headUnit = displayUnit('head', prefs);
	const point = (p: CurvePoint): ChartPoint => ({
		x: fromSI(p.flow, flowUnit),
		y: fromSI(p.head, headUnit)
	});

	const powerUnit = displayUnit('power', prefs);
	const sampled = [...result.curve].sort((a, b) => a.flow - b.flow);
	let rangeSI: [number, number] | null = null;
	if (ratedRange) {
		rangeSI = [ratedRange[0] * result.speed, ratedRange[1] * result.speed];
	} else if (sampled.length) {
		rangeSI = [sampled[0]!.flow, sampled[sampled.length - 1]!.flow];
	}
	const tolerance = rangeSI ? RANGE_TOLERANCE * Math.max(Math.abs(rangeSI[1]), 1e-12) : 0;
	const inside = (q: number) =>
		!rangeSI || (q >= rangeSI[0] - tolerance && q <= rangeSI[1] + tolerance);

	// Solid: the points inside the data. Dashed: runs of points outside it, each joined to the
	// nearest point inside so the line is continuous.
	const curve: ChartPoint[] = [];
	const extrapolated: ChartPoint[][] = [];
	let run: CurvePoint[] = [];
	const closeRun = (next?: CurvePoint) => {
		if (!run.length) return;
		const before = sampled[sampled.indexOf(run[0]!) - 1];
		const line = [...(before ? [before] : []), ...run, ...(next ? [next] : [])];
		extrapolated.push(line.map(point));
		run = [];
	};
	for (const p of sampled) {
		if (inside(p.flow)) {
			closeRun(p);
			curve.push(point(p));
		} else {
			run.push(p);
		}
	}
	closeRun();
	// Data that start above zero flow: the start tangent down to the shutoff head (straight in Q
	// at a fixed speed, H = s²·H₀(Q/s) with H₀ linear), as the solver extrapolates.
	const first = sampled[0];
	if (result.shutoffHead.extrapolated && first && first.flow > 0) {
		extrapolated.unshift([point({ flow: 0, head: result.shutoffHead.head }), point(first)]);
	}

	const running = result.status === 'running';
	const operatingSI: CurvePoint = { flow: result.operatingFlow, head: result.operatingHead };
	const operating = running ? point(operatingSI) : null;
	// An operating point beyond the sampled curve: the end-slope extrapolation reaches it.
	if (running && sampled.length) {
		const first = sampled[0]!;
		const last = sampled[sampled.length - 1]!;
		if (operatingSI.flow > last.flow) extrapolated.push([point(last), point(operatingSI)]);
		else if (operatingSI.flow < first.flow) extrapolated.push([point(operatingSI), point(first)]);
	}

	const held = result.status === 'no_flow' ? point(operatingSI) : null;

	// The grid and its limit points (C3), in flow order: drawn, listed and exported as one curve.
	const systemPoints = systemCurve?.points.length ? systemCurvePoints(systemCurve) : null;
	// Its vertical parts as the line's feet and rays (open-defects-2.md C1).
	const drawnSystem = systemPoints ? systemLine(systemPoints, flowUnit, headUnit) : null;
	const system = drawnSystem?.line ?? null;
	const fmt = (v: number) => formatNumber(v, 4);
	const panels = lowerPanels(result, prefs, systemPoints);
	const facts = curveFacts(result, prefs, [...curve, ...extrapolated.flat()]);
	// Below zero flow past the floor: not drawn, named in the notes (open-defects-2.md X).
	const flowFloor = fromSI(ZERO_FLOW_FLOOR, flowUnit);
	const below = (points: readonly ChartDatum[]) => belowFloor(points, flowFloor);
	const powerLabel = unitLabel('power', powerUnit);
	const belowZero: BelowZero[] = [
		{ name: 'the pump curve', points: below([...curve, ...extrapolated.flat()]), mark: false },
		{ name: 'the system curve', points: below(system ?? []), mark: false },
		{ name: 'the operating point', points: below(operating ? [operating] : []), mark: true },
		{ name: 'the point held at zero flow', points: below(held ? [held] : []), mark: true },
		...(panels.efficiency
			? [
					{
						name: 'the efficiency curve',
						points: below(panels.efficiency.curve),
						mark: false,
						unit: '%'
					}
				]
			: []),
		...(panels.power
			? [
					{
						name: 'the shaft power curve',
						points: below(panels.power.curve),
						mark: false,
						unit: powerLabel
					}
				]
			: []),
		{ name: 'the NPSHr curve', points: below(panels.npsh?.required ?? []), mark: false },
		{ name: 'NPSHa', points: below(panels.npsh?.available ?? []), mark: false }
	].filter((item) => item.points.length);
	return {
		flowFloor,
		belowZero,
		facts,
		checks: checks
			? checkOverlays(result, prefs, checks, panels.npsh?.required ?? null, panels.power !== null)
			: null,
		flowUnit: unitLabel('flow', flowUnit),
		headUnit: unitLabel('head', headUnit),
		powerUnit: unitLabel('power', powerUnit),
		panels: PANELS.filter((key) => key === 'head' || panels[key] !== null),
		...panels,
		range: rangeSI ? [fromSI(rangeSI[0], flowUnit), fromSI(rangeSI[1], flowUnit)] : null,
		curve,
		extrapolated,
		system,
		systemRays: drawnSystem?.rays ?? [],
		systemPast: drawnSystem?.past ?? [],
		systemLimits: systemPoints ? systemLimits(systemPoints, flowUnit) : [],
		operating,
		held,
		inCurveRange: result.inCurveRange,
		curveRows: sampled.map((p) => {
			const c = point(p);
			return { flow: fmt(c.x), head: fmt(c.y), extrapolated: !inside(p.flow) };
		}),
		systemMissing: drawnSystem?.missing ?? 0,
		systemSpan:
			system && systemCurve
				? [fromSI(systemCurve.flowRange.min, flowUnit), fromSI(systemCurve.flowRange.max, flowUnit)]
				: null,
		systemRows: (system ?? []).map((c, i) => {
			const p = systemPoints?.[i];
			const why =
				p && p.head === null
					? names
						? systemPointNote(p, { ...names, units: prefs })
						: { text: p.message }
					: { text: '' };
			const npsha = p?.npshAvailable;
			// A vertical part's point: the range that holds there (C1), "any" where any head holds
			// (solver-limits.md §6.2), whose point has no head.
			const ray = p ? pointRay(p) : null;
			return {
				flow: fmt(c.x),
				head: ray
					? verticalCell(fromSI(ray.from, headUnit), ray.bound)
					: c.y === null
						? '—'
						: fmt(c.y),
				npsha: npsha === null || npsha === undefined ? '—' : fmt(fromSI(npsha, headUnit)),
				note: why.text,
				...(why.detail ? { detail: why.detail } : {}),
				...(p?.atLimit ? { atLimit: true as const } : {})
			};
		})
	};
}

/** The limit points of `points` (merged, in flow order) and which limit each is (SystemLimit). */
function systemLimits(points: readonly MergedSystemPoint[], flowUnit: UnitId): SystemLimit[] {
	return points
		.filter((p) => p.atLimit)
		.map((p) => {
			const past = (reason: string) =>
				points.some((q) => !q.atLimit && q.reason === reason && q.limitFlow === p.flow);
			const most = past('beyond_limit');
			const least = past('below_floor');
			return {
				x: fromSI(p.flow, flowUnit),
				kind: most && least ? 'both' : most ? 'most' : least ? 'least' : null
			};
		});
}

/** The curve facts in display units; `line` is every drawn point of the pump curve. */
function curveFacts(result: PumpResult, prefs: UnitPreferences, line: ChartPoint[]): CurveFacts {
	const flowUnit = displayUnit('flow', prefs);
	const headUnit = displayUnit('head', prefs);
	const x = (flow: number) => fromSI(flow, flowUnit);
	const y = (head: number) => fromSI(head, headUnit);
	const bep = result.bestEfficiencyPoint;
	const sorted = [...line].sort((a, b) => a.x - b.x);
	const ranges = result.risingHeadRanges.map((r): [number, number] => [x(r.flowMin), x(r.flowMax)]);
	const lines = ranges.map(([lo, hi]) => {
		const ends = [lo, hi].flatMap((at) => {
			const value = valueAt(sorted, at);
			return value === null ? [] : [{ x: at, y: value }];
		});
		return [...ends, ...sorted.filter((p) => p.x > lo && p.x < hi)].sort((a, b) => a.x - b.x);
	});
	const min = result.speedCurves.find((c) => c.limit === 'min');
	const max = result.speedCurves.find((c) => c.limit === 'max');
	const speedLine = (c: NonNullable<typeof min>): SpeedLine => ({
		speed: c.speed * 100,
		curve: c.curve.map((p) => ({ x: x(p.flow), y: y(p.head) }))
	});
	return {
		bep: bep
			? {
					head: { x: x(bep.flow), y: y(bep.head) },
					efficiency: { x: x(bep.flow), y: bep.efficiency * 100 },
					headExtrapolated: bep.headExtrapolated
				}
			: null,
		hasEfficiency: !!result.efficiencyCurve?.length,
		shutoff: {
			point: { x: 0, y: y(result.shutoffHead.head) },
			extrapolated: result.shutoffHead.extrapolated
		},
		rising: { ranges, lines },
		speedRange:
			min && max
				? {
						min: speedLine(min),
						max: speedLine(max),
						iso: result.isoEfficiencyLines.map((l) => ({
							efficiency: l.efficiency * 100,
							best: l.best,
							points: l.points.map((p) => ({ x: x(p.flow), y: y(p.head) }))
						}))
					}
				: null
	};
}

/**
 * The design checks' limits in display units (D19): the preferred region from the BEP flow at
 * this speed; the curve's manufacturer data, at rated speed, drawn at s × flow; the NPSHa the
 * NPSH margin check requires along the NPSHr line drawn; the motor's rating. Null when none of
 * them applies to this pump.
 */
export function checkOverlays(
	result: PumpResult,
	prefs: UnitPreferences,
	{ checks, curve, sources }: PumpChecksInput,
	npshr: readonly ChartPoint[] | null,
	hasPower = true
): CheckOverlays | null {
	const flowUnit = displayUnit('flow', prefs);
	const headUnit = displayUnit('head', prefs);
	const x = (flow: number) => fromSI(flow, flowUnit);
	const s = result.speed;
	const region = checks.operatingRegion;
	const bep = result.bestEfficiencyPoint;
	const low = region?.preferredMin ?? null;
	const high = region?.preferredMax ?? null;
	const preferred =
		region && bep && (low !== null || high !== null)
			? {
					low,
					high,
					from: low === null ? null : x(low * bep.flow),
					to: high === null ? null : x(high * bep.flow),
					source: sources.operatingRegion ?? 'your values'
				}
			: null;
	// The manufacturer data are checked with the operating region (proposal design-checks.md §3).
	const data = region ? curve : null;
	const aor = data?.allowableOperatingRegion;
	const minimums = [
		{ value: data?.minimumContinuousStableFlow, name: 'minimum continuous stable flow' },
		{ value: data?.minimumThermalFlow, name: 'minimum thermal flow' }
	].filter((m): m is { value: number; name: string } => m.value !== null && m.value !== undefined);
	const floor = minimums.length ? minimums.reduce((a, b) => (b.value > a.value ? b : a)) : null;
	const npsh = checks.npshMargin;
	const margin = npsh?.minimumMargin ?? null;
	const ratio = npsh?.minimumRatio ?? null;
	const npshRequired =
		npsh && npshr?.length && (margin !== null || ratio !== null)
			? {
					line: npshr.map((p) => ({
						x: p.x,
						y: Math.max(
							margin === null ? -Infinity : p.y + fromSI(margin, headUnit),
							ratio === null ? -Infinity : ratio * p.y
						)
					})),
					margin: margin === null ? null : fromSI(margin, headUnit),
					ratio,
					source: sources.npshMargin ?? 'your values'
				}
			: null;
	const rating = data?.motorRatedPower;
	const overlays: CheckOverlays = {
		preferred,
		allowable: aor
			? {
					from: x(aor.flowMin * s),
					to: x(aor.flowMax * s),
					ratedFrom: x(aor.flowMin),
					ratedTo: x(aor.flowMax)
				}
			: null,
		minimumFlow: floor
			? { flow: x(floor.value * s), rated: x(floor.value), name: floor.name }
			: null,
		npshRequired,
		// On the power panel, which needs a shaft-power curve; without one, nothing to draw on.
		motorRating:
			rating === null || rating === undefined || !hasPower
				? null
				: fromSI(rating, displayUnit('power', prefs))
	};
	return Object.values(overlays).some((v) => v !== null) ? overlays : null;
}

/** The flows a sampled curve spans (its first and last sample), SI. */
function span(points: readonly { flow: number }[]): [number, number] | null {
	return points.length ? [points[0]!.flow, points[points.length - 1]!.flow] : null;
}

/**
 * The panels below the head, from the API's samples, in display units; null where the pump has
 * no data for one. `system` is the system curve's points, sorted by flow.
 */
function lowerPanels(
	result: PumpResult,
	prefs: UnitPreferences,
	system: SystemCurveResponse['points'] | null
): Pick<PumpChartData, 'efficiency' | 'power' | 'npsh'> {
	const flowUnit = displayUnit('flow', prefs);
	const headUnit = displayUnit('head', prefs);
	const powerUnit = displayUnit('power', prefs);
	const x = (flow: number) => fromSI(flow, flowUnit);
	const running = result.status === 'running';
	const dutyX = x(result.operatingFlow);

	const effSamples = result.efficiencyCurve ?? [];
	const effSpan = span(effSamples);
	const efficiency: EfficiencyPanel | null = effSamples.length
		? {
				curve: effSamples.map((p) => ({ x: x(p.flow), y: p.efficiency * 100 })),
				duty:
					running && result.efficiency !== null ? { x: dutyX, y: result.efficiency * 100 } : null,
				held:
					running &&
					!!effSpan &&
					(result.operatingFlow < effSpan[0] * (1 - RANGE_TOLERANCE) ||
						result.operatingFlow > effSpan[1] * (1 + RANGE_TOLERANCE))
			}
		: null;

	const powerSamples = result.powerCurve ?? [];
	const powerPoints = powerSamples.map((p) => ({
		x: x(p.flow),
		y: fromSI(p.shaftPower, powerUnit)
	}));
	const power: PowerPanel | null = powerPoints.length
		? {
				curve: powerPoints,
				duty:
					running && result.shaftPower !== null
						? { x: dutyX, y: fromSI(result.shaftPower, powerUnit) }
						: null,
				largest: powerPoints.reduce((a, b) => (b.y > a.y ? b : a))
			}
		: null;

	const required =
		result.npshrCurve?.map((p) => ({ x: x(p.flow), y: fromSI(p.npshr, headUnit) })) ?? null;
	const available = system
		? system.map((p) => ({
				x: x(p.flow),
				y:
					p.npshAvailable === null || p.npshAvailable === undefined
						? null
						: fromSI(p.npshAvailable, headUnit)
			}))
		: null;
	const requiredAt =
		running && result.npshRequired !== null
			? { x: dutyX, y: fromSI(result.npshRequired, headUnit) }
			: null;
	const availableAt =
		running && result.npshAvailable !== null
			? { x: dutyX, y: fromSI(result.npshAvailable, headUnit) }
			: null;
	// A panel needs a line: NPSHr data, or NPSHa along a computed system curve.
	const hasAvailable = !!available?.some((p) => p.y !== null);
	const npsh: NpshPanel | null =
		required?.length || hasAvailable
			? {
					required: required?.length ? required : null,
					available: available?.some((p) => p.y !== null) ? available : null,
					requiredAt,
					availableAt,
					crossing: required && available ? npshCrossing(required, available) : null
				}
			: null;
	return { efficiency, power, npsh };
}

/**
 * A line's value at x, linear between its neighbouring samples (sorted by x); null outside its
 * samples or next to a gap. This reads the line as drawn.
 */
export function valueAt(line: readonly ChartDatum[], at: number): number | null {
	for (let i = 0; i < line.length; i++) {
		const b = line[i]!;
		if (b.x === at) return b.y;
		if (b.x > at) {
			const a = line[i - 1];
			if (!a || a.y === null || b.y === null) return null;
			return a.y + ((b.y - a.y) * (at - a.x)) / (b.x - a.x);
		}
	}
	return null;
}

/**
 * The first flow, going up, where NPSHa falls below NPSHr: between two neighbouring NPSHa points
 * inside the NPSHr data, where NPSHa − NPSHr (NPSHr read from its drawn line) goes from ≥ 0 to
 * < 0, the flow where the two straight pieces meet. Null where they do not cross.
 */
export function npshCrossing(
	required: readonly ChartPoint[],
	available: readonly ChartDatum[]
): number | null {
	let previous: { x: number; d: number } | null = null;
	for (const p of available) {
		const r = p.y === null ? null : valueAt(required, p.x);
		if (p.y === null || r === null) {
			previous = null;
			continue;
		}
		const d = p.y - r;
		if (previous && previous.d >= 0 && d < 0) {
			return previous.x + ((p.x - previous.x) * previous.d) / (previous.d - d);
		}
		previous = { x: p.x, d };
	}
	return null;
}

/** The panels' names, as their chips and the readout say them. */
export const PANEL_LABELS: Readonly<Record<PanelKey, string>> = {
	head: 'Head',
	efficiency: 'Efficiency',
	power: 'Shaft power',
	npsh: 'NPSH'
};

/** A panel below the head: the ones that fold into a strip (owner, 2026-12-20). */
export type FoldKey = Exclude<PanelKey, 'head'>;

/**
 * Each open panel's own height below the head (rem): on a desktop 5.5, on a phone 5. Fixed, so a
 * panel opened or folded leaves the head and every panel above it as they were (panelFloors'
 * `fixed`), and the canvas grows or shrinks by that panel alone.
 */
export function panelRem(phone: boolean): number {
	return phone ? 5 : 5.5;
}

/** A folded panel's strip inside the plot (rem): its name and a faint preview of its curves. */
export const STRIP_REM = 1.75;

/**
 * The chart's height (rem): the head panel's, plus each open panel's (panelRem) and each folded
 * panel's strip (STRIP_REM). With panels below it, open or folded, the head is given 3 rem more on
 * a desktop and 2.5 on a phone (the x axis's labels and the legend come once, under the lowest
 * panel), so it is as tall whatever is folded.
 */
export function chartHeightRem(
	panels: readonly PanelKey[],
	phone: boolean,
	folded: readonly PanelKey[] = []
): number {
	const open = panels.filter((p) => p !== 'head').length;
	const head = (phone ? 16 : 18) + (open + folded.length ? (phone ? 2.5 : 3) : 0);
	return head + open * panelRem(phone) + folded.length * STRIP_REM;
}

/** localStorage key of the panels the user folded (a per-browser choice, never project data). */
export const HIDDEN_PANELS_KEY = 'opensolve-pipe:pump-chart-hidden-panels';
const FOLD_KEYS: readonly FoldKey[] = ['efficiency', 'power', 'npsh'];

/** What was folded before in this browser ([] where storage is refused or holds nothing). */
export function loadFoldedPanels(): FoldKey[] {
	try {
		const parsed: unknown = JSON.parse(localStorage.getItem(HIDDEN_PANELS_KEY) ?? '[]');
		return Array.isArray(parsed) ? FOLD_KEYS.filter((p) => parsed.includes(p)) : [];
	} catch {
		return [];
	}
}

/** Remember what is folded; a refused write only loses the convenience. */
export function saveFoldedPanels(folded: readonly FoldKey[]): void {
	try {
		if (folded.length) localStorage.setItem(HIDDEN_PANELS_KEY, JSON.stringify(folded));
		else localStorage.removeItem(HIDDEN_PANELS_KEY);
	} catch {
		// Private modes and blocked site data refuse storage.
	}
}

/**
 * localStorage keys of whether each chart's data table is shown, the pump chart's and the group
 * chart's: a per-browser choice, never project data or in the link (proposal
 * pumps-results-layout.md §9 S7, §8: GOALS §4.5, D3).
 */
export const TABLE_SHOWN_KEYS = {
	pump: 'opensolve-pipe:pump-chart-data-table',
	group: 'opensolve-pipe:pump-group-chart-data-table'
} as const;
/** The charts whose data table is remembered. */
export type TableChart = keyof typeof TABLE_SHOWN_KEYS;

/** The chart's data table was shown when last left in this browser (false where storage is refused). */
export function loadTableShown(chart: TableChart): boolean {
	try {
		return localStorage.getItem(TABLE_SHOWN_KEYS[chart]) === 'shown';
	} catch {
		return false;
	}
}

/** Remember whether the chart's data table is shown; a refused write only loses the convenience. */
export function saveTableShown(chart: TableChart, shown: boolean): void {
	try {
		if (shown) localStorage.setItem(TABLE_SHOWN_KEYS[chart], 'shown');
		else localStorage.removeItem(TABLE_SHOWN_KEYS[chart]);
	} catch {
		// Private modes and blocked site data refuse storage.
	}
}

/** One value of the readout under the chart. */
export interface ReadoutItem {
	key: 'pump' | 'system' | 'efficiency' | 'power' | 'npshr' | 'npsha';
	label: string;
	value: number;
	unit: string;
	/**
	 * At a system curve's vertical part (C1): every head on this side of `value` holds there, so the
	 * readout says the range, never a bare head; with 'both' any head holds there, and the readout
	 * says "any", never `value` (the API's openHead, one of them: solver-limits.md §6.2).
	 */
	bound?: RayBound;
}

/** The pump curve as one line, extrapolated parts included, sorted by flow. */
export function pumpLine(d: PumpChartData): ChartPoint[] {
	const points = [...d.curve, ...d.extrapolated.flat()].sort((a, b) => a.x - b.x);
	return points.filter((p, i) => i === 0 || p.x !== points[i - 1]!.x);
}

/**
 * Every line of the panels shown, read at one flow (display units) as drawn: linear between the
 * API's samples, nothing outside a line's samples or across a gap.
 */
export function chartReadout(
	d: PumpChartData,
	shown: readonly PanelKey[],
	flow: number
): ReadoutItem[] {
	const items: ReadoutItem[] = [];
	const add = (
		key: ReadoutItem['key'],
		label: string,
		line: readonly ChartDatum[] | null,
		unit: string
	) => {
		const value = line ? valueAt(line, flow) : null;
		if (value !== null) items.push({ key, label, value, unit });
	};
	add('pump', 'Pump head', pumpLine(d), d.headUnit);
	add('system', 'System head', d.system, d.headUnit);
	// At a vertical part's flow the system head is its foot's range, the bound of the heads that
	// hold (open-defects-2.md C1), or any head where any holds (solver-limits.md §6.2). Its flow
	// within the chart's flow floor (ZERO_FLOW_FLOOR), not equal: a pump held by an FCV runs at the
	// setpoint only to round-off, a hair on either side of the foot, where the line read alone gives
	// a bare head or nothing (the review of open defects round two, WC-1).
	const foot = d.systemRays.find((r) => Math.abs(r.x - flow) <= d.flowFloor);
	if (foot) {
		const item: ReadoutItem = {
			key: 'system',
			label: 'System head',
			value: foot.from,
			unit: d.headUnit,
			bound: foot.bound
		};
		const i = items.findIndex((r) => r.key === 'system');
		if (i >= 0) items[i] = item;
		else items.push(item);
	}
	if (shown.includes('efficiency'))
		add('efficiency', 'Efficiency', d.efficiency?.curve ?? null, '%');
	if (shown.includes('power')) add('power', 'Shaft power', d.power?.curve ?? null, d.powerUnit);
	if (shown.includes('npsh')) {
		add('npshr', 'NPSHr', d.npsh?.required ?? null, d.headUnit);
		add('npsha', 'NPSHa', d.npsh?.available ?? null, d.headUnit);
	}
	return items;
}

/** One field of the readout's rows: always there, its value null where no line is drawn at the flow. */
export interface ReadoutField {
	key: ReadoutItem['key'] | 'npshMargin' | 'npshRatio';
	label: string;
	/** Its words within its row, where the row names the panel: "Pump", "System", "NPSHr". */
	short: string;
	value: number | null;
	unit: string;
	bound?: RayBound;
	/**
	 * The swatch of the line the field reads (chart-marks.ts LINE_SWATCHES); none for the margin
	 * and its ratio.
	 */
	swatch?: Readonly<LineSwatch>;
}

/** One row of the readout: a panel's fields, with the panel it shows or hides. */
export interface ReadoutRow {
	panel: PanelKey;
	fields: ReadoutField[];
}

/**
 * The readout's rows (owner, 2026-12-20: the fields always there, the value only where there is
 * one, so the area never changes size as the flow read moves): the head panel's pump and system
 * heads, then a row for each other panel this pump has data for (data.panels), shown or hidden, so
 * a hidden panel's values are still read and pressing its row's toggle moves no field. A field
 * whose line is not drawn at the flow (outside its samples, across a gap, a system curve not yet
 * computed, no NPSHa) keeps its place with a null value. Read as chartReadout reads, vertical parts
 * included (C1).
 */
export function readoutRows(d: PumpChartData, flow: number | null): ReadoutRow[] {
	const read = flow === null ? [] : chartReadout(d, d.panels, flow);
	const field = (
		key: ReadoutItem['key'],
		label: string,
		unit: string,
		short = label
	): ReadoutField => {
		const item = read.find((r) => r.key === key);
		const swatch = LINE_SWATCHES[key];
		return item
			? {
					key,
					label,
					short,
					value: item.value,
					unit,
					swatch,
					...(item.bound ? { bound: item.bound } : {})
				}
			: { key, label, short, value: null, unit, swatch };
	};
	const rows: ReadoutRow[] = [
		{
			panel: 'head',
			fields: [
				field('pump', 'Pump head', d.headUnit, 'Pump'),
				field('system', 'System head', d.headUnit, 'System')
			]
		}
	];
	if (d.panels.includes('efficiency'))
		rows.push({ panel: 'efficiency', fields: [field('efficiency', 'Efficiency', '%')] });
	if (d.panels.includes('power'))
		rows.push({ panel: 'power', fields: [field('power', 'Shaft power', d.powerUnit)] });
	if (d.panels.includes('npsh')) {
		const required = field('npshr', 'NPSHr', d.headUnit);
		const available = field('npsha', 'NPSHa', d.headUnit);
		// The NPSH margin at the flow read (the design review's item 4): NPSHa − NPSHr, and its ratio
		// NPSHa ÷ NPSHr where NPSHr is above zero, as the pumps table gives them at the duty; there
		// only where both lines are drawn at that flow. Two fields, not one ("Margin 9.701 m, ratio
		// 4.192" was wider than a 320 px phone's pane), so on a narrow pane they stack.
		const r = required.value;
		const a = available.value;
		const both = r !== null && a !== null;
		const margin: ReadoutField = {
			key: 'npshMargin',
			label: 'NPSH margin',
			short: 'Margin',
			value: both ? a - r : null,
			unit: d.headUnit
		};
		const ratio: ReadoutField = {
			key: 'npshRatio',
			label: 'NPSH margin ratio',
			short: 'Ratio',
			value: both && r > 0 ? a / r : null,
			unit: ''
		};
		rows.push({ panel: 'npsh', fields: [required, available, margin, ratio] });
	}
	return rows;
}

/**
 * The flow read as a percentage of the best efficiency point's flow at this speed (the design
 * review's item 3), or null where the pump has no BEP or the flow is not known.
 */
export function bepPercent(d: PumpChartData, flow: number | null): number | null {
	const at = d.facts.bep?.efficiency.x;
	return flow === null || !at || at <= 0 ? null : (flow / at) * 100;
}

// ---------------------------------------------------------------------------------------------
// Other cases on the chart (scenario manager, proposal scenario-manager.md §6.13)
// ---------------------------------------------------------------------------------------------

/**
 * A case's number on the Pumps tab (owner, 2026-11-12, nit 5; Q2 "By list place";
 * docs/proposals/pumps-nits.md item 5, slice 5b): "Base" for the base case, else its scenario's
 * place in the Scenarios list, 1 to n. It tells other cases apart on both charts (a slate ring
 * tagged with it), in every list, table, heading and image, in place of the five hollow markers.
 */
export type CaseNumber = 'Base' | number;

/**
 * Every case's number (pumps-nits.md item 5, rule 4), keyed by case key ('' is the base): the
 * base case "Base", then each scenario 1 to n by its place in the Scenarios list. It reads the list
 * alone, never an id, a name, a value or page state, so a tick, an untick, a solve, a member
 * change, the case shown and the pump shown move no number; a deleted scenario renumbers the ones
 * after it. Numbers never run out: nothing falls back and nothing is remembered.
 */
export function caseTags(
	project: Pick<Project, 'scenarios'>
): Readonly<Record<string, CaseNumber>> {
	const tags: Record<string, CaseNumber> = { '': 'Base' };
	(project.scenarios ?? []).forEach((s, i) => {
		tags[s.id] = i + 1;
	});
	return tags;
}

/**
 * A case's number from caseTags: the base case's is "Base" whatever is given; a scenario's must be
 * there (the cases and the numbers come from one project, so a missing one is a bug, not a case to
 * number by its place).
 */
export function caseTagOf(tags: Readonly<Record<string, CaseNumber>>, key: string): CaseNumber {
	if (key === '') return 'Base';
	const tag = tags[key];
	if (tag === undefined) throw new Error(`No case number for case ${key}.`);
	return tag;
}

/** Case numbers in order: "Base" first, then ascending (a merged ring's, a curve label's). */
export function compareCaseTags(a: CaseNumber, b: CaseNumber): number {
	if (a === b) return 0;
	if (a === 'Base') return -1;
	if (b === 'Base') return 1;
	return a - b;
}

/** `items` in their cases' number order (the lists, the ring list and the tables: rule 4). */
export function inCaseOrder<T extends { key: string }>(
	items: readonly T[],
	tags: Readonly<Record<string, CaseNumber>>
): T[] {
	return [...items].sort((a, b) => compareCaseTags(caseTagOf(tags, a.key), caseTagOf(tags, b.key)));
}

/** The box's text: "3", "1, 4, 5, 6", "Base, 3", in order. */
export function caseTagText(tags: readonly CaseNumber[]): string {
	return [...tags].sort(compareCaseTags).join(', ');
}

/**
 * The words a screen reader hears for a box of case numbers (the box itself is hidden from it):
 * "Case 3:", "Cases 1 and 5:", "Cases 4, 5 and 6:", in number order. The base case's box has none:
 * "Base case" beside it says it.
 */
export function caseTagWords(numbers: readonly number[]): string {
	const sorted = [...numbers].sort((a, b) => a - b).map(String);
	if (sorted.length <= 1) return `Case ${sorted.join('')}:`;
	return `Cases ${sorted.slice(0, -1).join(', ')} and ${sorted[sorted.length - 1]}:`;
}

/**
 * A case named in words with its number: "case 2: Winter (out of date)" ("Case 2: …" with
 * `capital`); the base case its name alone ("Base case"), since "Base" adds nothing to it.
 */
export function caseNamed(tag: CaseNumber, label: string, capital = false): string {
	return tag === 'Base' ? label : `${capital ? 'Case' : 'case'} ${tag}: ${label}`;
}

/** At most this many cases on the chart at once (the case shown and five others). */
export const MAX_CHART_CASES = 6;

/**
 * The cases unticked once the user unticks `key` in a list of cases shown at most so many at a
 * time (the pump chart's "Cases on the chart", the Pumps together card's "Cases on this chart"):
 * the cases unticked before, `key`, and every case of `listed` not in `shown` now, which already
 * reads as unticked. So its place stays free: no case comes onto the chart by itself, `key` can be
 * ticked again, and any other case can be ticked into its place. Ticking a case removes it alone.
 */
export function untickedAfter(
	unticked: readonly string[],
	key: string,
	listed: readonly string[],
	shown: readonly string[]
): string[] {
	const next = [...unticked];
	for (const k of [key, ...listed.filter((k) => !shown.includes(k))]) {
		if (!next.includes(k)) next.push(k);
	}
	return next;
}

/** The two lists of other cases: "Cases on the chart" (pump) and "Cases on this chart" (group). */
export type CaseChart = 'pump' | 'group';

/**
 * One choice of cases for both charts (pumps-results-layout.md §9 S8, the owner's answer 2), page
 * state: the cases the user unticked under either list, one set, unticked under both; and each
 * chart's own, the cases past its cap when a case it drew was unticked (untickedAfter's), never
 * shared, since the two lists have their own caps and orders.
 */
export interface CaseChoice {
	/** The cases the user unticked, under either list (keys: '' is the base). */
	unticked: readonly string[];
	/** The pump chart's own: past its cap of five other cases at an untick. */
	pump: readonly string[];
	/** The Pumps together card's own: past its cap of six other cases at an untick. */
	group: readonly string[];
}

/** A chart's list as a tick or an untick reads it, at that moment. */
export interface CaseList {
	/** The cases it can draw, in its order. */
	listed: readonly string[];
	/** Those it draws. */
	shown: readonly string[];
	/** At most this many drawn. */
	cap: number;
}

/**
 * The choice once the user unticks `key` under either list (§9 S8): unticked under both, and on
 * each chart that drew it the cases then past that chart's cap stay unticked there only
 * (untickedAfter), so its place stays free and every other case drawn stays (no case comes onto
 * either chart by itself). A case the user unticked is never one of a chart's own: ticked again
 * under either list, it comes back wherever there is room.
 */
export function untickCase(
	choice: CaseChoice,
	key: string,
	lists: Partial<Record<CaseChart, CaseList>>
): CaseChoice {
	const unticked = choice.unticked.includes(key) ? choice.unticked : [...choice.unticked, key];
	const own = (chart: CaseChart) => {
		const list = lists[chart];
		const kept = choice[chart];
		if (!list?.shown.includes(key)) return kept;
		const past = untickedAfter([], key, list.listed, list.shown).filter(
			(k) => !unticked.includes(k) && !kept.includes(k)
		);
		return past.length ? [...kept, ...past] : kept;
	};
	return { unticked, pump: own('pump'), group: own('group') };
}

/**
 * The choice once the user ticks `key` under the list of `chart` (§9 S8): ticked under both. On
 * that chart it takes the place left free; on the other it comes back only into a free place: a
 * chart already drawing its cap keeps every case it draws, and the case stays unticked there
 * only, as past its cap.
 */
export function tickCase(
	choice: CaseChoice,
	key: string,
	chart: CaseChart,
	lists: Partial<Record<CaseChart, CaseList>>
): CaseChoice {
	const wasUnticked = choice.unticked.includes(key);
	const own = (c: CaseChart) => {
		const kept = choice[c];
		if (c === chart) return kept.includes(key) ? kept.filter((k) => k !== key) : kept;
		const list = lists[c];
		const full =
			!!list &&
			wasUnticked &&
			!kept.includes(key) &&
			list.listed.includes(key) &&
			!list.shown.includes(key) &&
			list.shown.length >= list.cap;
		return full ? [...kept, key] : kept;
	};
	return {
		unticked: wasUnticked ? choice.unticked.filter((k) => k !== key) : choice.unticked,
		pump: own('pump'),
		group: own('group')
	};
}

/**
 * The pump chart's cases (§9 S8 Slots): `listed`, the cases with a box, in order; `shown`, those
 * drawn, at most five, the first listed the choice leaves ticked; `off`, the cases in which this
 * pump is off while the other cases' system curves are not asked for (`curves`). Such a case would
 * draw nothing, so it takes no slot and has no box; the line under the list names it
 * (offCasesNote). While the curves are asked for it is listed, since its system curve is drawn,
 * and can then put a case drawn before past the cap.
 */
export function pumpChartCases<T extends { key: string; result: Pick<PumpResult, 'status'> }>(
	others: readonly T[],
	unticked: readonly string[],
	curves: boolean
): { listed: T[]; shown: T[]; off: T[] } {
	const takesNoSlot = (o: T) => !curves && o.result.status === 'off';
	const listed = others.filter((o) => !takesNoSlot(o));
	return {
		listed,
		shown: listed.filter((o) => !unticked.includes(o.key)).slice(0, MAX_CHART_CASES - 1),
		off: others.filter(takesNoSlot)
	};
}

export interface OtherCaseInput {
	/** The case's id ('' for the base case). */
	key: string;
	name: string;
	/** This pump's result in that case's last solve. */
	result: PumpResult;
	/** The case's results are out of date. */
	stale: boolean;
	/** That case's system curve on this chart's flow grid, when computed. */
	system: SystemCurveResponse | null;
}

export interface OtherCaseData {
	key: string;
	/** "Winter", or "Winter (out of date)". */
	label: string;
	/** Its case's number (caseTags): its ring's tag on the chart, in the lists and the notes. */
	tag: CaseNumber;
	/** Its operating point (a running pump). */
	operating: ChartPoint | null;
	/** Its pump held at zero flow: (0, head across it). */
	held: ChartPoint | null;
	/**
	 * Its pump curve, when the pump runs at another speed than in the case shown; given once per
	 * speed (the first case at that speed), with `curveLabel` naming every case at it.
	 */
	curve: ChartPoint[] | null;
	/**
	 * "Pump curve at 100 % speed (Base case; case 1: Higher tank)": each case at that speed with its
	 * number (caseNamed), the base case by its name (nit 5, rule 4; review CASE-NUMBERS-A2, B3).
	 */
	curveLabel: string;
	/** Its system curve, when computed (a null head is a gap; a vertical part's foot, its bound). */
	system: SystemLinePoint[] | null;
	/** Its system curve's vertical parts (C1), drawn dotted as the curve. */
	systemRays: SystemRay[];
	/** What of its curves and its ring lies below zero flow past the floor (X). */
	belowZero: BelowZero[];
	/**
	 * Table row: flow, head, speed and state, formatted; the speed a bare number, under "Speed (%)"
	 * (proposal pumps-results-layout.md §5.3, the data region; "—" for an off pump).
	 */
	row: { flow: string; head: string; speed: string; state: string };
	systemRows: SystemRow[];
}

const STATE_WORDS: Readonly<Record<string, string>> = {
	running: 'Running',
	off: 'Off',
	no_flow: 'Held at zero flow'
};

/**
 * A case's state in "Operating points by case", the case shown's and the others' (STATE_WORDS): a
 * running pump at exactly zero flow is qualified as its State column is, "Running (no flow: at its
 * shutoff head)" (AT_SHUTOFF_DETAIL, results.ts).
 */
export function caseStateWords(result: Pick<PumpResult, 'status' | 'operatingFlow'>): string {
	const word = STATE_WORDS[result.status] ?? result.status;
	return runsAtShutoff(result.status, result.operatingFlow) ? `${word} ${AT_SHUTOFF_DETAIL}` : word;
}

/**
 * Chart data of the other cases with a result for this pump, each with its case's number (`tags`,
 * caseTags: fixed by case, never by its place among those given), from their own PumpResult and
 * system curve. `speed` is the pump's speed in the case shown: a case whose pump runs at another
 * speed also gets its pump curve. `names` as for pumpChartData (names and kinds are the same in
 * every case: scenarios change values, never topology).
 */
export function otherCasesData(
	others: readonly OtherCaseInput[],
	prefs: UnitPreferences,
	ratedRange: [number, number] | null,
	speed: number,
	names: SystemCurveNames | null,
	tags: Readonly<Record<string, CaseNumber>>
): OtherCaseData[] {
	const fmt = (v: number) => formatNumber(v, 4);
	const same = (a: number, b: number) => Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(b));
	const running = (o: OtherCaseInput) => o.result.status === 'running';
	return others.map((other) => {
		const data = pumpChartData(other.result, prefs, ratedRange, other.system, names);
		const atSpeed = others.filter((o) => running(o) && same(o.result.speed, other.result.speed));
		const first = atSpeed[0] === other;
		const drawn = running(other) && !same(other.result.speed, speed) && first;
		const curve = drawn
			? [...data.curve, ...data.extrapolated.flat()].sort((a, b) => a.x - b.x)
			: null;
		const tag = caseTagOf(tags, other.key);
		const name = tag === 'Base' ? other.name : `case ${tag}, ${other.name}`;
		const ring = data.operating ?? data.held;
		// Its pump curve where drawn, its system curve and its ring, below zero flow (X).
		const belowZero: BelowZero[] = [
			{
				name: `the pump curve of ${name}`,
				points: belowFloor(curve ?? [], data.flowFloor),
				mark: false
			},
			{
				name: `the system curve of ${name}`,
				points: belowFloor(data.system ?? [], data.flowFloor),
				mark: false
			},
			{
				name: `${name}, its ring`,
				points: belowFloor(ring ? [ring] : [], data.flowFloor),
				mark: true
			}
		].filter((item) => item.points.length);
		return {
			key: other.key,
			label: other.stale ? `${other.name} (out of date)` : other.name,
			tag: caseTagOf(tags, other.key),
			operating: data.operating,
			held: data.held,
			curve,
			// Each case at that speed by its number, as its ring and its system curve name it (rule 4).
			curveLabel: `Pump curve at ${formatNumber(other.result.speed * 100, 4)} % speed (${atSpeed
				.map((o) => caseNamed(caseTagOf(tags, o.key), o.stale ? `${o.name}, out of date` : o.name))
				.join('; ')})`,
			system: data.system,
			systemRays: data.systemRays,
			belowZero,
			row: {
				flow: data.operating ? fmt(data.operating.x) : data.held ? '0' : '—',
				head: data.operating ? fmt(data.operating.y) : data.held ? fmt(data.held.y) : '—',
				speed: other.result.status === 'off' ? '—' : formatNumber(other.result.speed * 100, 4),
				state: caseStateWords(other.result)
			},
			systemRows: data.systemRows
		};
	});
}

// ---------------------------------------------------------------------------------------------
// The figure's notes: one source for the screen and the image (proposal export.md §3.4). The
// chart's configuration is in pump-chart-config.ts, in the chart's chunk.
// ---------------------------------------------------------------------------------------------

/**
 * "Off in this case (no operating point): case 1: Pump PA off; case 4: Both pumps off.", the line
 * under the pump chart's case list and in the image's footer while the other cases' system curves
 * are off, naming the cases that then take no slot (pumpChartCases' `off`;
 * pumps-results-layout.md §6.2 S8), each with its number (nit 5, slice 5b; the base case by its
 * name). Null when none.
 */
export function offCasesNote(
	entries: readonly { tag: CaseNumber; label: string }[]
): string | null {
	return entries.length
		? `Off in this case (no operating point): ${entries.map((e) => caseNamed(e.tag, e.label)).join('; ')}.`
		: null;
}

/**
 * Which limit a limit point is (SystemLimit), by what holds past it, as the API's limitFlow
 * describes it: a bound from one cut, not always reached, so never "the most" or "the least" the
 * pump passes (the review of open defects round two, AC-1).
 */
const LIMIT_WORDS = {
	most: 'the flow limit, above which no steady state carries the flow',
	least: 'the flow floor, below which no steady state carries the flow',
	both: 'the flow limit and the flow floor, above and below which no steady state carries the flow'
} as const;

/** Why a system-curve point has no head, as the API's messages say (TSD §5.6). */
const NO_HEAD_REASONS =
	'(no steady state carries the flow, its head is undetermined, its solve did not converge, ' +
	'or it was not computed)';

/** The state of the system curve the chart tells, with the control the screen offers beside it. */
export type CurveNoteKind = 'loading' | 'error' | 'cancelled' | 'missing';

/** The sentences the figure shows under the chart (export.md §3.4): the screen's and the image's. */
export interface ChartNotes {
	/** The pump off, or held at zero flow (its flag says what holds it: proposals/solver-limits.md
	 * §3 D7). */
	pump: string | null;
	/**
	 * The system curve's state: being computed, failed, not computed (cancelled, or never asked
	 * for), or with points without a head.
	 */
	curve: { kind: CurveNoteKind; text: string } | null;
	/** How the system curve shown was computed (D10). */
	method: string | null;
	/** The dashed extrapolation, with the curve's data range. */
	extrapolated: string | null;
	/** What the panels below the head show and where they stop (proposal pump-chart.md §4.2). */
	panels: string[];
	/** The curve facts: best efficiency, shutoff, rising head, speed range (§6, slice 2). */
	facts: string[];
	/** The design checks' limits drawn (D19), when shown. */
	checks: string[];
	/** What lies below zero flow and is not drawn, with its values (open-defects-2.md X). */
	belowZero: string | null;
}

export interface ChartNotesInput {
	data: PumpChartData;
	result: PumpResult;
	/** The pump's system curve for the solve (undefined: not requested). */
	system: SystemCurveState | undefined;
	/** Another pump of the solve is speed-controlled and on: it regulates in the system curve. */
	othersControlled?: boolean;
	/**
	 * Where the reasons of the points without a head are, as the subject of "say why": the
	 * screen's data table (the default), or for the image, which has none, where they are.
	 */
	reasonsIn?: string;
	/** The panels shown (default: the head only). */
	shown?: readonly PanelKey[];
	/** A speed-controlled pump's speed range is shown. */
	speedShown?: boolean;
	/** The design checks' limits are shown. */
	checksShown?: boolean;
	/** The other cases drawn (default none): what of theirs lies below zero flow (X). */
	others?: readonly Pick<OtherCaseData, 'belowZero'>[];
}

/** The figure's notes, from one function the screen and the image both use. */
export function chartNotes({
	data,
	result,
	system,
	othersControlled = false,
	reasonsIn = 'the data table says',
	shown = ['head'],
	speedShown = false,
	checksShown = false,
	others = []
}: ChartNotesInput): ChartNotes {
	const fmt = (v: number) => formatNumber(v, 4);
	const controlled = !!result.control;
	// Held at zero flow by its check, or by a side closed off: its flag says which, so the note
	// names no cause (proposals/solver-limits.md §3 D7).
	const pump =
		result.status === 'off'
			? `This pump is off: it carries no flow. Its curve is shown at its ${
					controlled ? 'maximum' : 'set'
				} speed, for reference${controlled ? '; its flow control is not applied' : ''}.`
			: data.held
				? 'This pump is held at zero flow (see its flag). The diamond marks zero flow ' +
					'at the head across the pump.'
				: null;
	const why = `${reasonsIn} why for each ${NO_HEAD_REASONS}`;
	const n = data.system?.length ?? 0;
	// The vertical parts drawn, and where no steady state carries the flow (C1).
	const vertical = verticalWords(
		{ rays: data.systemRays, missing: data.systemMissing, past: data.systemPast },
		{ value: 'head', edge: 'the head axis', flowUnit: data.flowUnit, headUnit: data.headUnit }
	);
	const curve: ChartNotes['curve'] =
		system?.status === 'loading'
			? { kind: 'loading', text: 'Computing the system curve for this solve…' }
			: system?.status === 'error'
				? { kind: 'error', text: `The system curve could not be computed: ${system.message}` }
				: system === undefined || system.status === 'cancelled'
					? {
							kind: 'cancelled',
							text: !system
								? 'The system curve has not been computed for this solve.'
								: system.by === 'user'
									? 'The system curve was not computed: you cancelled it.'
									: system.by === 'goalSeek'
										? 'The system curve was not computed: a goal seek was started.'
										: 'The system curve was not computed: a new solve was started.'
						}
					: data.system && data.systemMissing === n && !data.systemRays.length
						? {
								kind: 'missing',
								text: `No point of the system curve has a head, so it is not drawn; ${why}.`
							}
						: data.systemMissing
							? {
									kind: 'missing',
									text: vertical
										? `${data.systemMissing} of ${n} system-curve points have no head: ${vertical}; ${why}.`
										: `${data.systemMissing} of ${n} system-curve points have no head: the line has gaps there, and ${why}.`
								}
							: null;
	// The limit points (C3), solved after the evenly spaced flows, each from the initial state.
	const limits = data.systemLimits.map(
		(l) => `${fmt(l.x)} ${data.flowUnit}, ${l.kind ? LIMIT_WORDS[l.kind] : 'a flow limit'}`
	);
	const flows =
		data.system && data.systemSpan
			? `${n - limits.length} evenly spaced flows from ${fmt(data.systemSpan[0])} to ` +
				`${fmt(data.systemSpan[1])} ${data.flowUnit}` +
				(limits.length
					? `, then by ${limits.join(', and by ')}, ${limits.length === 1 ? 'solved' : 'each solved'} alone from the network's initial state`
					: '')
			: null;
	const method = flows
		? `System curve: the network of this solve, solved again with the pump replaced by each of ${flows} (${
				controlled ? 'its flow control replaced by that fixed flow; ' : ''
			}other pumps running${
				othersControlled ? ', speed-controlled ones regulating to their setpoints' : ''
			}, valves following their rules); the system head at each flow is the EGL at the discharge minus the EGL at the suction.`
		: null;
	const extrapolated = data.extrapolated.length
		? `Dashed: the pump curve extrapolated beyond its data${
				data.range
					? ` (${fmt(data.range[0])} to ${fmt(data.range[1])} ${data.flowUnit} at this speed)`
					: ''
			}, along the curve's end slope, as the solver does.`
		: null;
	return {
		pump,
		curve,
		method,
		extrapolated,
		panels: panelNotes(data, result, shown),
		facts: factNotes(data, speedShown),
		checks: checksShown ? checkNotes(data, shown) : [],
		belowZero: belowZeroNote(
			[...data.belowZero, ...others.flatMap((o) => o.belowZero)],
			data.flowUnit,
			data.headUnit
		)
	};
}

/** Whether any design-check limit is drawn with `shown` panels (the chip on). */
export function checksDrawn(d: PumpChartData, shown: readonly PanelKey[]): boolean {
	const c = d.checks;
	return (
		!!c &&
		(!!c.preferred ||
			!!c.allowable ||
			!!c.minimumFlow ||
			(!!c.npshRequired && shown.includes('npsh') && !!d.npsh) ||
			(c.motorRating !== null && shown.includes('power') && !!d.power))
	);
}

/**
 * The design checks' limits as sentences (screen and image): what each mark is, its values and
 * where they came from. Design practice, not physics (GOALS §4.6); the verdicts are the Checks
 * view's.
 */
function checkNotes(d: PumpChartData, shown: readonly PanelKey[]): string[] {
	const c = d.checks;
	if (!c) return [];
	const fmt = (v: number) => formatNumber(v, 4);
	const pct = (v: number) => `${formatNumber(v * 100, 4)} %`;
	const flow = (v: number) => `${fmt(v)} ${d.flowUnit}`;
	const notes: string[] = [];
	const p = c.preferred;
	if (p) {
		const fractions =
			p.low !== null && p.high !== null
				? `${pct(p.low)} to ${pct(p.high)}`
				: p.low !== null
					? `at least ${pct(p.low)}`
					: `at most ${pct(p.high!)}`;
		const flows =
			p.from !== null && p.to !== null
				? `${fmt(p.from)} to ${flow(p.to)}`
				: p.from !== null
					? `from ${flow(p.from)}`
					: `up to ${flow(p.to!)}`;
		notes.push(
			`Shaded blue (POR): the preferred operating region, ${fractions} of the best efficiency flow at this speed (${flows}; ${p.source}).`
		);
	}
	if (c.allowable)
		notes.push(
			`Shaded grey (AOR): the allowable operating region from the pump's manufacturer data, ${fmt(c.allowable.from)} to ${flow(c.allowable.to)} at this speed (${fmt(c.allowable.ratedFrom)} to ${flow(c.allowable.ratedTo)} at rated speed, × speed by the affinity laws).`
		);
	if (c.minimumFlow)
		notes.push(
			`Dash-dot line: the ${c.minimumFlow.name}, ${flow(c.minimumFlow.flow)} at this speed (${flow(c.minimumFlow.rated)} at rated speed), the larger of the curve's minimum flows.`
		);
	const n = c.npshRequired;
	if (n && shown.includes('npsh')) {
		const terms = [
			...(n.margin !== null ? [`NPSHr + ${fmt(n.margin)} ${d.headUnit}`] : []),
			...(n.ratio !== null ? [`${fmt(n.ratio)} × NPSHr`] : [])
		];
		notes.push(
			`Dotted on the NPSH panel: the NPSHa the NPSH margin check requires, ${
				terms.length > 1 ? `the greater of ${terms.join(' and ')}` : terms[0]
			} (${n.source}).`
		);
	}
	if (c.motorRating !== null && shown.includes('power') && d.power)
		notes.push(
			`Dashed on the power panel: the motor's rated power, ${fmt(c.motorRating)} ${d.powerUnit} (manufacturer data; no service-factor margin).`
		);
	if (notes.length)
		notes.push(
			'These are the limits of the design checks you turned on, design practice, not physics: Results → Checks says whether the duty meets them.'
		);
	return notes;
}

/**
 * The curve facts as sentences (screen and image), each mark named in words, never by a character
 * (owner, 2026-11-12, nit 5; docs/proposals/pumps-nits.md item 5): the best efficiency point by
 * "BEP", its cross's label on the chart (pump-chart-config.ts factDatasets), and the shutoff head
 * by its dash at zero flow, which has no label.
 */
function factNotes(d: PumpChartData, speedShown: boolean): string[] {
	const fmt = (v: number) => formatNumber(v, 4);
	const { bep, shutoff, rising, speedRange } = d.facts;
	const notes: string[] = [];
	if (bep)
		notes.push(
			`Best efficiency point (BEP): ${fmt(bep.efficiency.y)} % at ${fmt(bep.head.x)} ${d.flowUnit} and ${fmt(bep.head.y)} ${d.headUnit}${
				bep.headExtrapolated ? ' (head extrapolated)' : ''
			}, the efficiency curve's highest point inside its data, at this speed.`
		);
	else if (d.facts.hasEfficiency)
		notes.push(
			"No best efficiency point is marked: the efficiency data's highest point is at an end of the data, so the data do not show a maximum."
		);
	notes.push(
		`Shutoff head (the dash at zero flow): ${fmt(shutoff.point.y)} ${d.headUnit}${
			shutoff.extrapolated
				? ", extrapolated along the curve's start slope (the data start above zero flow)"
				: ''
		}.`
	);
	for (const [lo, hi] of rising.ranges) notes.push(risingNote(d, lo, hi));
	if (speedShown && speedRange) {
		const levels = speedRange.iso.filter((l) => !l.best).map((l) => l.efficiency);
		const unique = [...new Set(levels.map((l) => fmt(l)))];
		const iso = speedRange.iso.length
			? `; dotted, the lines of constant efficiency through the best efficiency point${
					unique.length ? ` and at ${unique.join(', ')} %` : ''
				}, H ∝ Q² by the affinity laws with η₀(Q/s) unchanged (no reduced-speed efficiency correction)`
			: '';
		notes.push(
			`Speed range of the flow control: the pump curve at its minimum (${fmt(speedRange.min.speed)} %) and maximum (${fmt(speedRange.max.speed)} %) speeds${iso}.`
		);
	}
	return notes;
}

/** The notes of the panels below the head, in panel order. */
function panelNotes(d: PumpChartData, result: PumpResult, shown: readonly PanelKey[]): string[] {
	const fmt = (v: number) => formatNumber(v, 4);
	const notes: string[] = [];
	const speed = formatNumber(result.speed * 100, 4);
	if (shown.includes('efficiency') && d.efficiency) {
		if (result.speed !== 1)
			notes.push(
				`Efficiency at ${speed} % speed: η₀(Q/s), the affinity laws without an efficiency correction.`
			);
		if (d.efficiency.held)
			notes.push(
				"Efficiency: the duty's flow is outside the efficiency curve's data, so the solver holds η at the curve's end value (hollow marker)."
			);
	}
	if (shown.includes('power') && d.power) {
		const { x, y } = d.power.largest;
		notes.push(
			`Shaft power ρgQH/η over the flows that both the head and efficiency data reach; the largest there is ${fmt(y)} ${d.powerUnit} at ${fmt(x)} ${d.flowUnit} (beyond the data it is not known).`
		);
	}
	if (shown.includes('npsh') && d.npsh) {
		if (d.npsh.crossing !== null) notes.push(npshCrossingNote(d, d.npsh.crossing));
		else if (!d.system && d.npsh.required)
			notes.push('NPSHa along the system curve is drawn once the system curve is computed.');
	}
	return notes;
}

/** A stretch where the head rises with flow, as a fact (pump-chart.md §10: not a flag). */
function risingNote(d: PumpChartData, lo: number, hi: number): string {
	const fmt = (v: number) => formatNumber(v, 4);
	return `The head rises with flow from ${fmt(lo)} to ${fmt(hi)} ${d.flowUnit} (amber): a system curve can cross the pump curve more than once there.`;
}

/** Where NPSHa falls below NPSHr along the drawn lines (pump-chart.md §4.2). */
function npshCrossingNote(d: PumpChartData, crossing: number): string {
	return `NPSHa falls below NPSHr at about ${formatNumber(crossing, 4)} ${d.flowUnit} (read from the drawn lines): the pump would cavitate beyond that flow.`;
}

/** The notes about the values, grouped in the order the screen shows them (valueNotes). */
export interface ValueNotes {
	/** Each rising-head range, then the NPSHa crossing: what qualifies a reading, first. */
	first: string[];
	/** The best efficiency point or why none is marked, the shutoff head, the speed range. */
	facts: string[];
	/** The panels' other notes (efficiency at speed or held, shaft power, NPSHa to come). */
	panels: string[];
	extrapolated: string | null;
	/** How the system curve shown was computed (D10), with its link to the pump's trace. */
	method: string | null;
	/** The design checks' limits drawn and their closing sentence (D19), when shown. */
	checks: string[];
}

/**
 * The notes about the values in the order the screen shows them (proposal
 * pumps-results-layout.md §5.3, item 2, Notes about the values), from the figure's notes: the
 * facts that qualify a reading first (each rising-head range, then where NPSHa falls below
 * NPSHr), then the curve facts (the best efficiency point or none, the shutoff head, the speed
 * range), the panels' other notes, the dashed extrapolation, the method sentence, and the design
 * checks' limits. Every sentence is chartNotes' own, each once, its words unchanged; the image's
 * footer keeps chartNotes' order (chart-image.ts imageNoteLines). The pump's state and the system
 * curve's state and coverage are the strip's (§5.3, The strip), not here.
 */
export function valueNotes(notes: ChartNotes, d: PumpChartData): ValueNotes {
	const lead = new Set([
		...d.facts.rising.ranges.map(([lo, hi]) => risingNote(d, lo, hi)),
		...(d.npsh && d.npsh.crossing !== null ? [npshCrossingNote(d, d.npsh.crossing)] : [])
	]);
	const isLead = (note: string) => lead.has(note);
	return {
		first: [...notes.facts.filter(isLead), ...notes.panels.filter(isLead)],
		facts: notes.facts.filter((note) => !isLead(note)),
		panels: notes.panels.filter((note) => !isLead(note)),
		extrapolated: notes.extrapolated,
		method: notes.method,
		checks: notes.checks
	};
}
