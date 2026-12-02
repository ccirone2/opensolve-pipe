/**
 * The Pumps together card's data, chart configuration, notes and tables (proposal pump-groups.md
 * §6.3–6.5), on real API responses: the shared fixture __fixtures__/pump-groups-input.json
 * (apps/api/tests/fixtures/pump_groups_input.py). Numbers in the expected words are the
 * fixture's, formatted as the card formats them.
 */
import { describe, expect, it } from 'vitest';
import type {
	Flag,
	Project,
	PumpGroupCurveResponse,
	PumpResult,
	SolvedState,
	UnitPreferences
} from '$lib/api/types';
import type { GroupCurveState } from '$lib/state/project.svelte';
import fixture from './__fixtures__/pump-groups-input.json';
import { ratedCurveRange } from './pump-chart';
import {
	GROUP_BEYOND_LABEL,
	GROUP_CURVE_LABEL,
	pumpGroupConfig,
	type PumpChartConfig
} from './pump-chart-config';
import {
	GROUP_AQUA,
	GROUP_BLUE,
	GROUP_INK,
	GROUP_SLOTS,
	dutyCheckWords,
	dutyFlow,
	groupCaption,
	groupChartData,
	groupImageTitle,
	groupLegend,
	groupMethodsHeading,
	groupMethodsLines,
	groupNoteLines,
	groupNotes,
	groupReadout,
	groupSampleRows,
	MEMBER_STATUS_WORDS,
	memberStatusWords,
	groupSummary,
	groupTable,
	stopRise,
	systemDutyCheckState,
	type GroupMemberInput
} from './pump-group-chart';
import { pumpStatusParts } from './results';
import { displayUnit, formatNumber, fromSI, SI_UNITS } from './units';

interface FixtureCase {
	name: string;
	project: Project;
	memberIds: string[];
	solve: { solvedState: SolvedState };
	groupCurve: { status: number; body: unknown };
}
const cases = fixture.cases as unknown as FixtureCase[];
const named = (name: string) => cases.find((c) => c.name === name)!;

/** The members of a fixture case, in slots 0, 1, … (or the slots given). */
function membersOf(c: FixtureCase, slots: (string | null)[] = c.memberIds): GroupMemberInput[] {
	const s = c.solve.solvedState;
	return slots.flatMap((id, slot) => {
		if (id === null) return [];
		const pump = c.project.components.find((x) => x.id === id)!;
		return [
			{
				id,
				name: pump.name,
				result: s.pumpResults[id] as PumpResult,
				ratedRange: ratedCurveRange(c.project, id),
				curveId: pump.type === 'pump' ? pump.curveId : null,
				slot,
				flags: (s.flags as Flag[]).filter((f) => f.componentId === id)
			}
		];
	});
}
const responseOf = (c: FixtureCase) => c.groupCurve.body as PumpGroupCurveResponse;
const ready = (c: FixtureCase): GroupCurveState => ({ status: 'ready', response: responseOf(c) });
const prefsOf = (c: FixtureCase): UnitPreferences => c.project.settings.units;
const f4 = (v: number) => formatNumber(v, 4);
const m = (v: number) => `${f4(v)} m`;
const ft = (v: number) => `${f4(fromSI(v, 'ft'))} ft`;

function notesOf(c: FixtureCase, state: GroupCurveState | undefined = ready(c)) {
	const members = membersOf(c);
	const response = state?.status === 'ready' ? state.response : null;
	const data = groupChartData(members, prefsOf(c), response);
	return groupNotes({ data, members, state, project: c.project, prefs: prefsOf(c) });
}

const config = (data: ReturnType<typeof groupChartData>): PumpChartConfig =>
	pumpGroupConfig(data, { legendLabels: () => [], format: f4 });
type Dataset = PumpChartConfig['data']['datasets'][number] & {
	caseLabel?: string;
	legend?: boolean;
	memberIds?: string[];
};
const datasets = (cfg: PumpChartConfig) => cfg.data.datasets as Dataset[];

describe('the chart data', () => {
	// Nit 5 (owner, 2026-11-12; Q1 "Shapes go too"; docs/proposals/pumps-nits.md item 5, rule 2;
	// slice 5c): a slot is its colour and dashes, each slot a pattern of its own (slot 2 a long
	// dash, was solid as slot 1), and a point takes its line's look, no marker; was "its slot's
	// colour, marker and dashes" with the points' markers ['triangle', 'rect'].
	it("draws each member's curve in its slot's colour and dashes, its point in its line's", () => {
		const c = named('parallel-ideal');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		expect(data.flowUnit).toBe('L/s');
		expect(data.lines.map((l) => [l.label, l.style.color, l.style.dash])).toEqual([
			['Pump PA, 100 % speed (own flow)', GROUP_BLUE, []],
			['Pump PB, 85 % speed (own flow)', GROUP_AQUA, [8, 3]]
		]);
		const pa = c.solve.solvedState.pumpResults.PA!;
		expect(data.points[0]).toMatchObject({
			id: 'PA',
			held: false,
			point: { x: expect.closeTo(pa.operatingFlow * 1000, 12), y: pa.operatingHead }
		});
		expect(data.points.map((p) => [p.id, p.style])).toEqual([
			['PA', GROUP_SLOTS[0]],
			['PB', GROUP_SLOTS[1]]
		]);
		// The pump curve as the pump chart draws it: the API's samples, unchanged.
		expect(data.lines[0]!.curve).toEqual(
			pa.curve.map((p) => ({ x: expect.closeTo(p.flow * 1000, 12), y: p.head }))
		);
	});

	// Nit 5 (slice 5c, rule 2): the slots' markers (▲ ■ ★ × + ▢) went, so six distinct looks are
	// six distinct line patterns; slot 2 is a long dash, its beyond dotted (was solid, [6, 4]).
	it('keeps a colour with its pump while it stays ticked; later members reuse hues with dashes', () => {
		const c = named('ladder');
		// P1 unticked (slot 0 free): P2 keeps aqua, P3 keeps the third slot's blue dash-dot.
		const data = groupChartData(membersOf(c, [null, 'P2', 'P3']), prefsOf(c), null);
		expect(data.lines.map((l) => [l.ids, l.style.color, l.style.dash, l.style.beyondDash])).toEqual(
			[
				[['P2'], GROUP_AQUA, [8, 3], [2, 3]],
				[['P3'], GROUP_BLUE, [12, 3, 3, 3], [2, 3]]
			]
		);
		expect(data.points.map((p) => [p.id, p.style])).toEqual([
			['P2', GROUP_SLOTS[1]],
			['P3', GROUP_SLOTS[2]]
		]);
		// Six distinct looks: the line patterns alone never repeat, colour or not.
		const looks = GROUP_SLOTS.map((s) => `${s.color}${s.dash.join()}`);
		expect(new Set(looks).size).toBe(6);
		expect(new Set(GROUP_SLOTS.map((s) => JSON.stringify(s.dash))).size).toBe(6);
		// A line beyond its data never reads as a line of its colour inside its data.
		for (const slot of GROUP_SLOTS) {
			const inside = GROUP_SLOTS.filter((s) => s.color === slot.color).map((s) => s.dash);
			expect(inside, JSON.stringify(slot)).not.toContainEqual(slot.beyondDash);
		}
	});

	// Review DOTS-LABELS-A2: two members' runs beyond their data were drawn alike, slots 4 and 6
	// both aqua dotted [1, 5] at 2 px (on da7aa98 the six were distinct, blue and aqua in turn
	// over [6, 4], [2, 3], [1, 5]): where the two runs met, nothing told them apart.
	it('gives each slot’s line beyond its data a look of its own: colour and dashes', () => {
		const beyond = GROUP_SLOTS.map((s) => `${s.color} ${JSON.stringify(s.beyondDash)}`);
		expect(new Set(beyond).size).toBe(6);
	});

	// Review DOTS-LABELS-B5 (rule 2: slots differ by more than hue; WCAG 1.4.1): what a swatch shows
	// is the first stretch of its slot's pattern, so patterns that differ only further along look
	// alike there. Slot 3 [12, 3, 3, 3] and slot 4 [12, 3, 3, 3, 3, 3] first differed at 24 px: the
	// page's 24 px swatches were the same, blue against aqua (1.30:1) the only difference. Each
	// pattern drawn as a swatch is drawn (a butt-capped line from its start, its dashes from 0),
	// sampled at each column's centre: the page's legend line, 24 px (PumpGroupFigure.svelte), by
	// the pixel; the image's, Chart.js 4.5.1's 'line' point style in its legend (usePointStyle), a
	// line through the box's centre of the radius it gives a point, boxHeight · √2 / 2 either side,
	// so boxHeight · √2 long (boxHeight 12 here: 16.97 px), by the half pixel (the image's 2×).
	// Every two slots' swatches differ in 3 px of their length or more, the gap of slot 2's dash.
	it('draws every two slots’ swatches apart by their pattern, on the page (24 px) and in the image', () => {
		const ink = (dash: readonly number[], length: number, step: number) => {
			const period = dash.reduce((a, b) => a + b, 0);
			return Array.from({ length: Math.round(length / step) }, (_, k) => {
				if (!period) return true;
				let t = ((k + 0.5) * step) % period;
				for (const [i, d] of dash.entries()) {
					if (t < d) return i % 2 === 0;
					t -= d;
				}
				return true;
			});
		};
		const config = pumpGroupConfig(groupChartData(membersOf(named('ladder')), SI_UNITS, null), {
			legendLabels: () => [],
			format: (v: number) => formatNumber(v, 4),
			forImage: true
		});
		const boxHeight = config.options!.plugins!.legend!.labels!.boxHeight!;
		expect(boxHeight).toBe(12);
		for (const [where, length, step] of [
			['the page', 24, 1],
			['the image', boxHeight * Math.SQRT2, 0.5]
		] as const) {
			const masks = GROUP_SLOTS.map((s) => ink(s.dash, length, step));
			for (let a = 0; a < masks.length; a++)
				for (let b = a + 1; b < masks.length; b++) {
					const apart = masks[a]!.filter((on, k) => on !== masks[b]![k]).length * step;
					expect(apart, `${where}: slots ${a + 1} and ${b + 1}`).toBeGreaterThanOrEqual(3);
				}
		}
	});

	it("draws members sharing a line in that line's colour, a held one too (nit 5, rule 2)", () => {
		// Made-up from the fixture's ladder: P2 and P3 given P1's curve at P1's speed share P1's
		// line (slot 1, blue); their points take its look, not their own slots' (aqua, blue dash-dot).
		const c = named('ladder');
		const [p1, p2, p3] = membersOf(c, ['P1', 'P2', 'P3']);
		const share = (m: GroupMemberInput, values: Partial<PumpResult> = {}): GroupMemberInput => ({
			...m,
			curveId: p1!.curveId,
			result: { ...m.result, speed: p1!.result.speed, ...values }
		});
		const data = groupChartData(
			[p1!, share(p2!), share(p3!, { status: 'no_flow', operatingFlow: 0 })],
			prefsOf(c),
			null
		);
		expect(data.lines.map((l) => [l.ids, l.style])).toEqual([[['P1', 'P2', 'P3'], GROUP_SLOTS[0]]]);
		expect(data.points.map((p) => [p.id, p.held, p.style])).toEqual([
			['P1', false, GROUP_SLOTS[0]],
			['P2', false, GROUP_SLOTS[0]],
			['P3', true, GROUP_SLOTS[0]]
		]);
	});

	it('draws one line for members with one curve at one speed, naming them all', () => {
		const c = named('parallel-ideal');
		const [pa] = membersOf(c);
		const twin = { ...pa!, id: 'PX', name: 'Pump PX', slot: 1 };
		const data = groupChartData([pa!, twin], prefsOf(c), null);
		expect(data.lines.map((l) => [l.ids, l.label])).toEqual([
			[['PA', 'PX'], "Pump PA and Pump PX, 100 % speed (each one's flow)"]
		]);
		expect(data.points).toHaveLength(2);
	});

	it("marks a pump held at zero flow, draws an off pump's curve for reference and no point", () => {
		const held = named('dead-headed');
		const data = groupChartData(membersOf(held), prefsOf(held), responseOf(held));
		expect(data.points.find((p) => p.id === 'PB')).toMatchObject({
			held: true,
			point: { x: 0, y: held.solve.solvedState.pumpResults.PB!.operatingHead }
		});
		const off = named('off');
		const offData = groupChartData(membersOf(off), prefsOf(off), responseOf(off));
		expect(offData.points.map((p) => p.id)).toEqual(['PA']);
		expect(offData.lines[1]!.label).toBe('Pump PB (off), 85 % speed (own flow)');
	});

	it("draws the group curve against the station's flow: dashed where a member is beyond its data, gaps where a point has no flow", () => {
		const c = named('parallel-ideal');
		const response = responseOf(c);
		const data = groupChartData(membersOf(c), prefsOf(c), response);
		const points = [...response.points].sort((a, b) => a.head - b.head);
		const all = [...data.curve!.solid, ...data.curve!.beyond].flat();
		for (const p of points) {
			expect(all).toContainEqual({ x: expect.closeTo(p.flow! * 1000, 9), y: p.head });
		}
		// The lowest rises have members beyond their data: dashed.
		expect(points[0]!.members.some((x) => x.beyondData)).toBe(true);
		expect(data.curve!.beyond[0]![0]).toEqual({
			x: expect.closeTo(points[0]!.flow! * 1000, 9),
			y: points[0]!.head
		});
		expect(data.missing).toBe(0);
		expect(data.total).toBe(points.length);
		// A point without a flow: a gap in every run.
		const gap = structuredClone(response);
		const at = gap.points.findIndex((p) => p.isDuty);
		Object.assign(gap.points[at]!, { flow: null, converged: false, reason: 'not_converged' });
		const gapped = groupChartData(membersOf(c), prefsOf(c), gap);
		expect(gapped.missing).toBe(1);
		const drawn = [...gapped.curve!.solid, ...gapped.curve!.beyond].flat();
		expect(drawn.some((p) => p.y === gap.points[at]!.head)).toBe(false);
	});

	it("puts the station's duty at (Q_st, ΔH_st) in display units, on the curve when the check agrees", () => {
		const c = named('series');
		const response = responseOf(c);
		const data = groupChartData(membersOf(c), prefsOf(c), response);
		expect(data.station).toEqual({
			point: {
				x: expect.closeTo(fromSI(response.duty!.flow, 'gpm'), 9),
				y: expect.closeTo(fromSI(response.duty!.head, 'ft'), 9)
			},
			onCurve: true,
			// No group system curve given: neither on it nor the curves' crossing (slice 4b).
			onSystem: false,
			crossing: false,
			flow: expect.closeTo(fromSI(response.duty!.flow, 'gpm'), 9),
			label: 'Group duty, on the curve',
			tag: 'Group'
		});
		const disagree = structuredClone(response);
		disagree.dutyCheck!.agrees = false;
		expect(groupChartData(membersOf(c), prefsOf(c), disagree).station!.onCurve).toBe(false);
		// A dead-headed station's flow is solver noise about zero: drawn where it is, told as 0.
		const noise = structuredClone(response);
		noise.duty!.flow = -2.0727e-32;
		const station = groupChartData(membersOf(c), prefsOf(c), noise).station!;
		expect(station.point.x).toBe(fromSI(-2.0727e-32, 'gpm'));
		expect(station.flow).toBe(0);
		expect(dutyFlow(-9.99e-7)).toBe(0);
		expect(dutyFlow(1e-6)).toBe(1e-6);
	});
});

describe('the chart configuration', () => {
	it('draws the members, the group curve in ink and the Group point, and nothing else', () => {
		const c = named('dead-headed');
		const cfg = config(groupChartData(membersOf(c), prefsOf(c), responseOf(c)));
		const sets = datasets(cfg);
		expect(sets.map((d) => d.label)).toEqual([
			'Pump PA, 100 % speed (own flow)',
			'Pump PA, 100 % speed (own flow), beyond its data',
			'Pump PB, 70 % speed (own flow)',
			GROUP_CURVE_LABEL,
			GROUP_BEYOND_LABEL,
			'Pump PA',
			'Pump PB, held at zero flow',
			'Group duty, on the curve'
		]);
		const byLabel = (label: string) => sets.find((d) => d.label === label)!;
		expect(byLabel(GROUP_CURVE_LABEL)).toMatchObject({
			borderColor: GROUP_INK,
			borderWidth: 2,
			spanGaps: false
		});
		expect(byLabel(GROUP_CURVE_LABEL)).not.toHaveProperty('borderDash');
		expect(byLabel(GROUP_BEYOND_LABEL)).toMatchObject({
			borderColor: GROUP_INK,
			borderDash: [6, 4]
		});
		// The markers: each member's (a dot, a held pump the diamond) and the station's. Nit 5,
		// slice 5c (Q1 "Shapes go too"): Pump PA's point moved from its slot's 'triangle' to a dot.
		const markers = sets.filter((d) => (d as { showLine?: boolean }).showLine === false);
		expect(
			markers.map((d) => [d.label, (d as { pointStyle?: string }).pointStyle, d.caseLabel])
		).toEqual([
			['Pump PA', 'circle', 'Pump PA'],
			['Pump PB, held at zero flow', 'rectRot', 'Pump PB'],
			['Group duty, on the curve', 'circle', 'Group']
		]);
		expect(byLabel('Group duty, on the curve')).toMatchObject({ backgroundColor: GROUP_INK });
		// One legend entry per line: a member's dashed part is told by the notes.
		const filter = cfg.options!.plugins!.legend!.labels!.filter!;
		const shown = sets.filter((_, i) => filter({ datasetIndex: i } as never, cfg.data as never));
		expect(shown.map((d) => d.label)).not.toContain(
			'Pump PA, 100 % speed (own flow), beyond its data'
		);
		expect(shown.map((d) => d.label)).toContain(GROUP_BEYOND_LABEL);
		expect(cfg.options!.scales!.x!.title).toMatchObject({ text: 'Flow (L/s)' });
		expect(cfg.options!.scales!.y!.title).toMatchObject({ text: 'Head or rise (m)' });
		expect(Object.keys(cfg.options!.scales!)).toEqual(['x', 'y']);
	});

	it('labels the Group point as on the curve only when the duty check agrees', () => {
		const c = named('parallel-crane');
		const disagree = structuredClone(responseOf(c));
		disagree.dutyCheck!.agrees = false;
		const sets = datasets(config(groupChartData(membersOf(c), prefsOf(c), disagree)));
		expect(sets.at(-1)).toMatchObject({ label: "Group duty (the solve's)", caseLabel: 'Group' });
	});

	it('draws the members alone, without a station point, when the pumps are not a station', () => {
		const c = named('refused');
		const sets = datasets(config(groupChartData(membersOf(c), prefsOf(c), null)));
		expect(sets.map((d) => d.label)).toEqual([
			'Pump PA, 100 % speed (own flow)',
			'Pump PB, 85 % speed (own flow)',
			'Pump PA',
			'Pump PB'
		]);
	});

	it('leaves the legend to the page on screen, and draws its own in the image', () => {
		const c = named('dead-headed');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		const screenConfig = pumpGroupConfig(data, {
			legendLabels: () => [],
			format: f4,
			htmlLegend: true
		});
		expect(screenConfig.options!.plugins!.legend!.display).toBe(false);
		expect(config(data).options!.plugins!.legend!.display).toBe(true);
		// The page's legend names what the chart's would, each mark drawn from the canvas's spec
		// (chart-marks.ts), never a character. Nit 5 (owner, 2026-11-12; Q1 "Shapes go too";
		// docs/proposals/pumps-nits.md item 5, rules 1, 2, 3, 5 and 8; slice 5c): a running pump's
		// point has no entry (the chart names it beside its dot; its line's entry names it), the held
		// pump keeps its diamond named in words, the Group its ink dot; slot 2's line is a long dash.
		// Was ['Pump PA', 'marker', '▲'], ◇ for the held pump and ● for the Group, slot 2 solid.
		const legend = groupLegend(data);
		expect(legend.map((i) => [i.label, i.kind, i.mark ?? i.dash])).toEqual([
			['Pump PA, 100 % speed (own flow)', 'line', []],
			['Pump PB, 70 % speed (own flow)', 'line', [8, 3]],
			["Group curve (station's flow)", 'line', []],
			['Group curve, a pump beyond its data (dashed)', 'line', [6, 4]],
			['Pump PB, held at zero flow', 'marker', 'held'],
			['Group duty, on the curve', 'marker', 'group']
		]);
		// The held pump's diamond in its line's colour, the Group's dot in ink.
		expect(legend.filter((i) => i.kind === 'marker').map((i) => [i.key, i.color])).toEqual([
			['point-PB', GROUP_AQUA],
			['station', GROUP_INK]
		]);
		for (const item of legend) expect(item, item.label).not.toHaveProperty('symbol');
	});

	it('draws the image at a fixed size, without events or tooltips', () => {
		const c = named('series');
		const cfg = pumpGroupConfig(groupChartData(membersOf(c), prefsOf(c), responseOf(c)), {
			legendLabels: () => [],
			format: f4,
			forImage: true
		});
		expect(cfg.options).toMatchObject({ responsive: false, devicePixelRatio: 2, events: [] });
		expect(cfg.options!.plugins!.tooltip).toEqual({ enabled: false });
	});
});

// Leftover L13 (pumps-nits.md §8.14 bullet 1; §11.5): a point the group chart leaves unlabelled
// was named only in the notes ("Not labelled on the chart: Pump PA, its point at …"), the
// condenser's six pumps and the one-off's Pump PA at 320×640. The owner's later answer was "a
// numbered key under the chart"; nit 5 rules out numbers and characters for pumps, so the key is by
// name: each such point an entry in the legend, its own mark, its name and its values, a running
// pump's right after its line's entry (its dot beside its line's colour and pattern).
describe('the legend’s key by name for the points left out (leftover L13)', () => {
	const at = (data: ReturnType<typeof groupChartData>, p: { x: number; y: number }) => ({
		flow: `${f4(p.x)} ${data.flowUnit}`,
		head: `${f4(p.y)} ${data.headUnit}`
	});

	it('keys each point its notes would name: a pump by its id, the Group as the station, a ring not at all', () => {
		const c = named('one-off');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		const sets = datasets(config(data)) as (Dataset & { notLabelled?: unknown[] })[];
		const pa = data.points.find((p) => p.id === 'PA')!;
		expect(sets.find((d) => d.label === 'Pump PA')!.notLabelled).toEqual([
			{ name: 'Pump PA', mark: 'point', ...at(data, pa.point), key: 'point-PA' }
		]);
		expect(sets.find((d) => d.label === data.station!.label)!.notLabelled).toEqual([
			{ name: 'Group', mark: 'point', ...at(data, data.station!.point), key: 'station' }
		]);
	});

	it('puts a running pump left out right after its line’s entry: its dot in the line’s colour, its name and values', () => {
		const c = named('one-off');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		const pa = data.points.find((p) => p.id === 'PA')!;
		const keyed = [
			{ name: 'Pump PA', mark: 'point' as const, ...at(data, pa.point), key: 'point-PA' }
		];
		const legend = groupLegend(data, keyed);
		const line = legend.findIndex((i) => i.kind === 'line' && i.label.startsWith('Pump PA, '));
		expect(line).toBeGreaterThanOrEqual(0);
		expect(legend[line + 1]).toEqual({
			key: 'point-PA',
			label: 'Pump PA, its point at 37.37 L/s and 29.55 m',
			kind: 'marker',
			color: GROUP_BLUE,
			mark: 'member'
		});
		// Nothing else changes; with no point left out, no entry for a running pump's point.
		expect(legend.filter((_, k) => k !== line + 1)).toEqual(groupLegend(data));
		expect(groupLegend(data).some((i) => i.mark === 'member')).toBe(false);
	});

	it('merges the pumps of one line with equal values into one entry, “their points at …”, in the pumps’ order', () => {
		const c = named('lineups');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		expect(data.lines).toHaveLength(1);
		const keyed = (values: (id: string) => { flow: string; head: string }) =>
			['P1', 'P2', 'P3', 'P4'].map((id) => ({
				name: `Pump ${id}`,
				mark: 'point' as const,
				...values(id),
				key: `point-${id}`
			}));
		const same = groupLegend(
			data,
			keyed(() => ({ flow: '21.5 L/s', head: '30 m' }))
		);
		expect(same.filter((i) => i.mark === 'member').map((i) => [i.label, i.color])).toEqual([
			['Pump P1, Pump P2, Pump P3 and Pump P4, their points at 21.5 L/s and 30 m', GROUP_BLUE]
		]);
		expect(same[1]!.mark).toBe('member');
		const apart = groupLegend(
			data,
			keyed((id) => ({ flow: id === 'P4' ? '20.1 L/s' : '21.5 L/s', head: '30 m' }))
		);
		expect(apart.slice(1, 3).map((i) => i.label)).toEqual([
			'Pump P1, Pump P2 and Pump P3, their points at 21.5 L/s and 30 m',
			'Pump P4, its point at 20.1 L/s and 30 m'
		]);
	});

	it('gives a held pump’s entry and the Group’s their values where their labels are left out', () => {
		const c = named('dead-headed');
		const data = groupChartData(membersOf(c), prefsOf(c), responseOf(c));
		const pb = data.points.find((p) => p.id === 'PB')!;
		const legend = groupLegend(data, [
			{ name: 'Pump PB, held at zero flow', mark: 'point', ...at(data, pb.point), key: 'point-PB' },
			{ name: 'Group', mark: 'point', ...at(data, data.station!.point), key: 'station' }
		]);
		const values = (p: { x: number; y: number }) =>
			`its point at ${at(data, p).flow} and ${at(data, p).head}`;
		expect(legend.filter((i) => i.kind === 'marker').map((i) => [i.label, i.mark])).toEqual([
			[`Pump PB, held at zero flow, ${values(pb.point)}`, 'held'],
			[`Group duty, on the curve, ${values(data.station!.point)}`, 'group']
		]);
	});
});

describe('the notes (screen and image)', () => {
	it('parallel: the rise between the outer ports and each pump’s loss on its way', () => {
		const c = named('parallel-crane');
		const duty = responseOf(c).duty!;
		const [pa, pb] = duty.members;
		const notes = notesOf(c);
		expect(notes.frame).toBe(
			`Pump curves and points are at each pump's flanges. The group curve is the rise from Tee T1 (run inlet) to Tee T2 (run outlet), solved with every pump on its own law: it lies below the pumps' curves added together by each pump's own losses on its way. At the duty Pump PA loses ${m(pa!.routeHeadLoss!)} and Pump PB ${m(pb!.routeHeadLoss!)}.`
		);
		expect(notes.duty).toEqual([
			"At the duty's rise the group curve gives the solve's flows, the station's and every pump's (within 0.5 % or 0.001 L/s): it passes through the Group point."
		]);
		expect(notes.axes).toBe(
			"Each pump's curve and point are drawn against the flow through that pump; the group curve and the Group point against the station's flow, the net flow into the station at its inlet."
		);
		expect(notes.systemCurves).toBe(
			"Each pump's own system curve is on its pump chart above; it crosses that pump's curve, not the group curve."
		);
	});

	it('series: the loss of the piping between the pumps, in display units', () => {
		const c = named('series');
		expect(notesOf(c).frame).toBe(
			`Pump curves and points are at each pump's flanges. The group curve is the rise from Pump PA (suction) to Pump PB (discharge), solved with every pump on its own law: it lies below the pumps' curves added together by the losses of the piping between them; the piping between the pumps loses ${ft(responseOf(c).duty!.interstageHeadLoss!)} at the duty.`
		);
	});

	it('a member that stops: from the first rise sampled where it has no flow, with its shutoff head', () => {
		const c = named('dead-headed');
		const response = responseOf(c);
		const rise = stopRise(response.points, 'PB');
		expect(typeof rise).toBe('number');
		// In parallel the rule compares the pump's own head (the rise plus its losses on the way)
		// with its shutoff head, so the rise itself can be below it: the words never say the rise
		// is above it. (A sample's rise: the pump's own head between the samples is not known.)
		const shutoff = c.solve.solvedState.pumpResults.PB!.shutoffHead.head;
		expect(notesOf(c).members).toEqual([
			`Pump PB delivers nothing from a rise of ${m(rise as number)}, the first rise sampled where it has no flow: its own head there, the rise plus its losses on the way, would be above its shutoff head, ${m(shutoff)}, so the solver closes it.`
		]);
		// The rise is a sample's: running below it, at no flow from it up.
		const below = [...response.points]
			.filter((p) => p.head < (rise as number))
			.sort((a, b) => b.head - a.head)[0]!;
		expect(below.members.find((x) => x.pumpId === 'PB')!.status).toBe('running');
		expect(stopRise(response.points, 'PA')).toBe(null);
	});

	it('a member that stops in series: the rule on its own head, without the parallel losses', () => {
		const c = named('series');
		// Made-up: PB carries no flow at the highest rise sampled (the series fixture runs at all).
		const response = structuredClone(responseOf(c));
		const top = [...response.points].sort((a, b) => b.head - a.head)[0]!;
		const pb = top.members.find((x) => x.pumpId === 'PB')!;
		Object.assign(pb, { status: 'no_flow', flow: 0 });
		expect(stopRise(response.points, 'PB')).toBe(top.head);
		expect(notesOf(c, { status: 'ready', response }).members).toEqual([
			`Pump PB delivers nothing from a rise of ${ft(top.head)}, the first rise sampled where it has no flow: the solver closes a pump whose own head would be above its shutoff head, ${ft(c.solve.solvedState.pumpResults.PB!.shutoffHead.head)}.`
		]);
	});

	it('an off member, and a speed-controlled one', () => {
		expect(notesOf(named('off')).members).toEqual([
			'Pump PB is off and adds nothing. A stopped pump is closed both ways in this app; in series it blocks the line (a stopped pump passing flow is not modelled).'
		]);
		const c = named('controlled');
		const speed = c.solve.solvedState.pumpResults.PB!.speed;
		expect(notesOf(c).members).toEqual([
			`Pump PB is speed-controlled: its curve is drawn at its solved speed, ${f4(speed * 100)} %; the group curve follows its control.`
		]);
	});

	it('a duty check that disagrees: its values in display units, and that several steady states can exist', () => {
		const c = named('parallel-ideal');
		const response = structuredClone(responseOf(c));
		const duty = response.duty!;
		// Made-up values: the curve at the duty's rise with PB stopped (another steady state).
		response.dutyCheck = {
			agrees: false,
			flow: duty.members[0]!.flow,
			members: [
				{ pumpId: 'PA', flow: duty.members[0]!.flow * (1 + 1e-4) },
				{ pumpId: 'PB', flow: 0 }
			],
			message: 'made-up server words'
		};
		const l = (q: number) => `${f4(q * 1000)} L/s`;
		expect(notesOf(c, { status: 'ready', response }).duty).toEqual([
			`The group curve does not pass through the Group point: at the duty's rise it gives ${l(duty.members[0]!.flow)} (the solve: ${l(duty.flow)}), and Pump PB 0 L/s (the solve: ${l(duty.members[1]!.flow)}).`,
			'Several steady states can exist; the point is the one the solve found.'
		]);
	});

	it('a duty check passed on its floor: the tolerance as the API states it, noise told as 0', () => {
		// The tolerance in display units: 0.5 % or 10⁻⁶ m³/s, whichever is looser.
		const series = named('series');
		expect(notesOf(series).duty).toEqual([
			`At the duty's rise the group curve gives the solve's flows, the station's and every pump's (within 0.5 % or ${f4(fromSI(1e-6, 'gpm'))} gpm): it passes through the Group point.`
		]);
		// Made-up, as the API answers a dead-headed station (its inlet closed): the flows are
		// solver noise about zero, and the check agrees on its floor.
		const c = named('parallel-ideal');
		const response = structuredClone(responseOf(c));
		response.duty!.flow = -2.0727e-32;
		response.dutyCheck = {
			agrees: true,
			flow: 3.3509e-15,
			members: response.duty!.members.map((x) => ({ pumpId: x.pumpId, flow: x.flow })),
			message: 'made-up server words'
		};
		const name = (id: string) => `Pump ${id}`;
		expect(dutyCheckWords(response, name, prefsOf(c))).toBe(
			"at the duty's rise it gives 0 L/s (the solve: 0 L/s); flows below 0.001 L/s, the check's floor, are shown as 0"
		);
		// Above the floor, the values as they are, and no word on the floor.
		expect(dutyCheckWords(responseOf(c), name, prefsOf(c))).not.toMatch(/floor/);
		const members = membersOf(c);
		const data = groupChartData(members, prefsOf(c), response);
		expect(groupSummary(data, members, response, c.project)).toMatch(
			/; station duty 0 L\/s at a rise of /
		);
	});

	it("a duty check with no flow at the duty's rise: not known, never another steady state", () => {
		const c = named('parallel-ideal');
		const withReason = (reason: 'not_converged' | 'not_computed' | null) => {
			// Made-up: the station alone at the duty's rise has no solved flow, as the API reports
			// it (every member's flow null, the duty point without a flow).
			const response = structuredClone(responseOf(c));
			response.dutyCheck = {
				agrees: false,
				flow: null,
				members: response.duty!.members.map((x) => ({ pumpId: x.pumpId, flow: null })),
				message: 'made-up server words'
			};
			const point = response.points.find((p) => p.isDuty)!;
			Object.assign(point, { flow: null, converged: false, reason, members: [] });
			return notesOf(c, { status: 'ready', response }).duty;
		};
		expect(withReason('not_converged')).toEqual([
			"The group curve's point at the duty's rise did not converge, so whether the curve passes through the Group point is not known."
		]);
		expect(withReason('not_computed')).toEqual([
			"The group curve's point at the duty's rise was not computed (the time budget ran out), so whether the curve passes through the Group point is not known."
		]);
		expect(withReason(null)).toEqual([
			"The group curve has no solved flow at the duty's rise, so whether it passes through the Group point is not known."
		]);
	});

	it('a converged case with no duty: the reason the API gives, and nothing about a duty', () => {
		const c = named('no-duty');
		const response = responseOf(c);
		expect(response.converged).toBe(true);
		expect(response.duty).toBe(null);
		expect(response.points).toEqual([]);
		const notes = notesOf(c);
		// The API's reason (which port, why), as one sentence.
		expect(response.message).not.toBe('');
		expect(notes.curve).toEqual({
			kind: 'no_duty',
			text: `No group curve for this case: ${response.message.replace(/\.$/, '')}.`
		});
		expect(notes.frame).toBe(null);
		expect(notes.duty).toEqual([]);
		expect(groupNoteLines(notes)[0]).toBe(notes.curve!.text);
		// Without the server's words, still a sentence.
		const bare = { ...response, message: '' };
		expect(notesOf(c, { status: 'ready', response: bare }).curve!.text).toBe(
			'No group curve for this case: the station has no duty in this case.'
		);
	});

	it("says the group curve's state: computing, failed, cancelled, refused, too few pumps", () => {
		const c = named('parallel-ideal');
		const curve = (state: GroupCurveState | undefined) => notesOf(c, state).curve;
		expect(curve({ status: 'loading' })).toEqual({
			kind: 'loading',
			text: 'Computing the group curve for this solve…'
		});
		expect(curve({ status: 'error', message: 'The server is busy.' })).toEqual({
			kind: 'error',
			text: 'The group curve could not be computed: The server is busy.'
		});
		expect(curve({ status: 'cancelled', by: 'user' })!.text).toBe(
			'The group curve was not computed: you cancelled it.'
		);
		expect(curve({ status: 'cancelled', by: 'solve' })!.text).toBe(
			'The group curve was not computed: a new solve was started.'
		);
		expect(curve({ status: 'cancelled', by: 'goalSeek' })!.text).toBe(
			'The group curve was not computed: a goal seek was started.'
		);
		const members = membersOf(c);
		const none = groupChartData(members, prefsOf(c), null);
		expect(
			groupNotes({ data: none, members, state: undefined, project: c.project, prefs: SI_UNITS })
				.curve
		).toEqual({
			kind: 'cancelled',
			text: 'The group curve has not been computed for this solve.'
		});
		expect(curve({ status: 'refused', message: 'x', issues: [] })).toEqual({
			kind: 'refused',
			text: 'These pumps do not form a station, so they have no group curve; their own curves and points are drawn.'
		});
		expect(curve(ready(c))).toBe(null);
		const one = membersOf(c).slice(0, 1);
		const data = groupChartData(one, prefsOf(c), null);
		expect(
			groupNotes({ data, members: one, state: undefined, project: c.project, prefs: SI_UNITS })
				.curve
		).toEqual({ kind: 'few', text: 'Tick two pumps or more to compute their group curve.' });
	});

	it('gives the image the notes in the screen’s order, the refusal reasons after the state', () => {
		const c = named('refused');
		const notes = notesOf(c, { status: 'refused', message: 'x', issues: [] });
		expect(groupNoteLines(notes, ['Tank R4 is why.'])).toEqual([
			'These pumps do not form a station, so they have no group curve; their own curves and points are drawn.',
			'Tank R4 is why.',
			"Each pump's curve and point are drawn against the flow through that pump.",
			notes.systemCurves
		]);
	});

	// Nit 5, rule 7 (slice 5c): a point whose label the chart's drawing left out is named in the
	// notes with its values, never only counted, on the screen and in the image's footer (its line
	// after the dashed note, before the pumps' own system curves); none left out, no line.
	it('names each point whose label the drawing left out, with its values, after the dashed note', () => {
		const c = named('dead-headed');
		const members = membersOf(c);
		const data = groupChartData(members, prefsOf(c), responseOf(c));
		const input = { data, members, state: ready(c), project: c.project, prefs: prefsOf(c) };
		expect(groupNotes(input).notLabelled).toBeNull();
		const notes = groupNotes({
			...input,
			notLabelled: [
				{ name: 'Pump PA', mark: 'point', flow: '37.37 L/s', head: '29.55 m' },
				{ name: 'case 2, Pump PB off', mark: 'ring', flow: '40.75 L/s', head: '23.68 m' }
			]
		});
		expect(notes.notLabelled).toBe(
			'Not labelled on the chart: Pump PA, its point at 37.37 L/s and 29.55 m; case 2, Pump PB off, its ring at 40.75 L/s and 23.68 m.'
		);
		const lines = groupNoteLines(notes);
		expect(lines).toEqual([
			...groupNoteLines(groupNotes(input)).slice(0, -1),
			notes.notLabelled,
			notes.systemCurves
		]);
		expect(lines.indexOf(notes.notLabelled!)).toBe(lines.indexOf(notes.dashed!) + 1);
	});
});

describe('the caption, title and accessible name', () => {
	it('names the pumps and the arrangement the API found', () => {
		expect(groupCaption(['PA', 'PB'], 'parallel')).toBe('PA and PB in parallel');
		expect(groupCaption(['P1', 'P2', 'P3'], null)).toBe('P1, P2 and P3');
		expect(groupImageTitle(['PA', 'PB'], 'parallel')).toBe('Pumps together: PA, PB (parallel)');
		expect(groupImageTitle(['PA', 'PB'], null)).toBe('Pumps together: PA, PB');
	});

	it("gives every member's point and share, the station's duty, and the group curve shown", () => {
		const c = named('parallel-ideal');
		const response = responseOf(c);
		const members = membersOf(c);
		const data = groupChartData(members, prefsOf(c), response);
		const [pa, pb] = response.duty!.members;
		const r = c.solve.solvedState.pumpResults;
		expect(groupSummary(data, members, response, c.project)).toBe(
			`Pump curves and points of Pump PA at ${f4(r.PA!.operatingFlow * 1000)} L/s and ${f4(r.PA!.operatingHead)} m, share ${f4(pa!.share! * 100)} %; Pump PB at ${f4(r.PB!.operatingFlow * 1000)} L/s and ${f4(r.PB!.operatingHead)} m, share ${f4(pb!.share! * 100)} %; station duty ${f4(response.duty!.flow * 1000)} L/s at a rise of ${f4(response.duty!.head)} m from Tee T1 (run inlet) to Tee T2 (run outlet), on the group curve; group curve shown.`
		);
		expect(
			groupSummary(groupChartData(members, prefsOf(c), null), members, null, c.project)
		).toMatch(/; no group curve shown\.$/);
	});
});

describe('the group table', () => {
	it('parallel: per member from the solve, share and loss on its way from the duty, the footer', () => {
		const c = named('parallel-ideal');
		const response = responseOf(c);
		const table = groupTable(
			membersOf(c),
			c.solve.solvedState.nodeResults,
			response,
			prefsOf(c),
			c.project
		);
		expect(table.columns.map((col) => [col.label, col.unit ?? ''])).toEqual([
			['State', ''],
			['Speed', '%'],
			['Flow', 'L/s'],
			['Share', '%'],
			['Head', 'm'],
			['Lost on its way', 'm'],
			['η', '%'],
			['Shaft power', 'kW'],
			['NPSH margin', 'm'],
			// The ratio after it, shown; the margin hidden by default (pumps-nits.md item 4, E-1-4).
			['NPSH margin ratio', ''],
			['Shutoff head', 'm'],
			['Inside curve data', '']
		]);
		const [pa] = response.duty!.members;
		expect(table.rows[0]!.cells).toMatchObject({
			state: 'Running',
			speed: '100',
			flow: f4(c.solve.solvedState.pumpResults.PA!.operatingFlow * 1000),
			share: f4(pa!.share! * 100),
			routeLoss: f4(pa!.routeHeadLoss!),
			shutoff: '45',
			inCurve: 'Yes'
		});
		expect(table.footer).toEqual([
			{
				label: 'Station flow, into the station at Tee T1 (run inlet)',
				value: `${f4(response.duty!.flow * 1000)} L/s`
			},
			{
				label: 'Rise from Tee T1 (run inlet) to Tee T2 (run outlet)',
				value: `${f4(response.duty!.head)} m`
			}
		]);
	});

	it('gives each row its status’s parts, the pill’s word, tint and qualifier, its State cell still the label’s words (docs/proposals/pumps-nits.md §11, leftover L22)', () => {
		const c = named('dead-headed');
		const members = membersOf(c);
		const table = groupTable(
			members,
			c.solve.solvedState.nodeResults,
			responseOf(c),
			prefsOf(c),
			c.project
		);
		expect(table.rows.map((r) => r.status)).toEqual(
			members.map((m) => pumpStatusParts(m.result, m.flags))
		);
		expect(table.rows.map((r) => r.status)).toEqual([
			{ state: 'running', word: 'Running', detail: '' },
			{ state: 'no_flow', word: 'No flow', detail: '(system head above shutoff)' }
		]);
		expect(table.rows.map((r) => r.cells.state)).toEqual([
			'Running',
			'No flow (system head above shutoff)'
		]);
	});

	it('its NPSH reading the margin ratio, the margin hidden by default; a pump that cavitates with no ratio says so with its margin and sorts below every ratio (the owner’s nit 4 and Q3; docs/proposals/pumps-nits.md item 4; review E-1-4)', () => {
		const c = named('one-off');
		const sig4 = (v: number) => String(Number(v.toPrecision(4)));
		const results = c.solve.solvedState.pumpResults;
		const table = groupTable(
			membersOf(c),
			c.solve.solvedState.nodeResults,
			responseOf(c),
			prefsOf(c),
			c.project
		);
		const keys = table.columns.map((col) => col.key);
		expect(keys.indexOf('npshMarginRatio')).toBe(keys.indexOf('npshMargin') + 1);
		// Its heading on two lines (pumps-nits.md §11, leftover L4; moved: `heading` added).
		expect(table.columns.find((col) => col.key === 'npshMarginRatio')).toEqual({
			key: 'npshMarginRatio',
			label: 'NPSH margin ratio',
			numeric: true,
			heading: ['NPSH margin', 'ratio']
		});
		expect(table.columns.filter((col) => col.hiddenByDefault).map((col) => col.key)).toEqual([
			'npshMargin'
		]);
		// The API's NPSHa ÷ NPSHr to 4 significant figures.
		expect(table.rows.map((r) => r.cells.npshMarginRatio)).toEqual([
			sig4(results.PA!.npshMarginRatio!),
			sig4(results.PB!.npshMarginRatio!)
		]);
		expect(table.rows.every((r) => r.sortKeys === undefined)).toBe(true);
		// Synthetic: Pump PA's NPSHr 0 at its flow and its NPSHa −2.521 m (corpus unit_rich1090 PU2).
		const members = membersOf(c).map((m) =>
			m.id === 'PA'
				? {
						...m,
						result: {
							...m.result,
							npshAvailable: -2.521,
							npshRequired: 0,
							npshMargin: -2.521,
							npshMarginRatio: null
						}
					}
				: m
		);
		const cue = groupTable(members, c.solve.solvedState.nodeResults, null, prefsOf(c), c.project);
		expect(cue.rows[0]!.cells.npshMarginRatio).toEqual([
			'—',
			'Cavitates (NPSHr 0): NPSH margin -2.521 m'
		]);
		expect(cue.rows[0]!.sortKeys).toEqual({ npshMarginRatio: Number.NEGATIVE_INFINITY });
		expect(cue.rows[1]!.sortKeys).toBeUndefined();
	});

	it('series: inlet and discharge pressures (gauge) and the interstage loss; before the curve, no share', () => {
		const c = named('controlled');
		const nodes = c.solve.solvedState.nodeResults;
		const table = groupTable(membersOf(c), nodes, responseOf(c), prefsOf(c), c.project);
		expect(table.columns.map((col) => [col.key, col.unit ?? ''])).toContainEqual(['inlet', 'psig']);
		expect(table.columns.map((col) => col.key)).not.toContain('routeLoss');
		const pb = table.rows[1]!;
		expect(pb.cells.inlet).toBe(f4(fromSI(nodes['PB:suction']!.pressure, 'psi')));
		// A speed-controlled pump's shutoff head at its running and its maximum speed.
		expect(pb.cells.shutoff).toMatch(/^[\d.]+ \([\d.]+ at maximum speed\)$/);
		expect(pb.cells.state).toBe('Running (holding flow setpoint)');
		expect(table.footer.at(-1)).toEqual({
			label: 'Lost in the piping between the pumps',
			value: ft(responseOf(c).duty!.interstageHeadLoss!)
		});
		const before = groupTable(membersOf(c), nodes, null, prefsOf(c), c.project);
		expect(before.rows.map((r) => r.cells.share)).toEqual(['—', '—']);
		expect(before.footer).toEqual([]);
	});
});

describe('the data table', () => {
	it("lists every sample with each member's flow, head and state, the duty's marked", () => {
		const c = named('controlled');
		const response = responseOf(c);
		const rows = groupSampleRows(response, response.station.memberIds, prefsOf(c));
		expect(rows).toHaveLength(response.points.length);
		expect(rows.filter((r) => r.duty)).toHaveLength(1);
		const first = rows[0]!;
		expect(first.members[1]!.state).toBe('Running, at minimum speed, beyond its data');
		expect(rows.some((r) => r.members[1]!.state === 'Running, holding its setpoint')).toBe(true);
		const gap = structuredClone(response);
		Object.assign(gap.points[0]!, {
			flow: null,
			converged: false,
			reason: 'not_computed',
			members: []
		});
		const unsolved = structuredClone(response);
		Object.assign(unsolved.points[0]!, {
			flow: null,
			converged: false,
			reason: 'not_converged',
			message:
				"not converged: statuses oscillate between states already solved (components: T1, T2); 'PB' changes",
			members: []
		});
		// The outer loop's words once, a sentence each, the id in quotes named.
		expect(
			groupSampleRows(unsolved, unsolved.station.memberIds, prefsOf(c), c.project)[0]!.note
		).toBe(
			'Its solve did not converge. Statuses oscillate between states already solved (components: T1, T2); “Pump PB” changes.'
		);
		expect(groupSampleRows(gap, gap.station.memberIds, prefsOf(c))[0]).toMatchObject({
			flow: '—',
			note: 'Not computed: the time budget ran out before this point.',
			members: [
				{ flow: '—', head: '—', state: '—' },
				{ flow: '—', head: '—', state: '—' }
			]
		});
	});
});

describe('a member running at exactly zero flow at a point of its group curve (review item 3, C and G)', () => {
	/**
	 * lineups-closed-leg's group curve as the API reports it from METHOD_VERSION 1.6.5 (G: a
	 * member's flow by the solve's own rules, so PB, on behind the closed valve VB, is exactly 0
	 * and within its data at every rise; recorded in the regenerated fixture, asserted here).
	 */
	function closedLeg(): PumpGroupCurveResponse {
		const response = structuredClone(responseOf(named('lineups-closed-leg')));
		for (const p of response.points) {
			const pb = p.members.find((member) => member.pumpId === 'PB')!;
			expect([pb.flow, pb.beyondData]).toEqual([0, false]);
		}
		return response;
	}

	it('words a member by its status and flow: running at exactly zero flow says so, nothing else changes', () => {
		expect(memberStatusWords({ status: 'running', flow: 0 })).toBe(
			'Running (no flow: at its shutoff head)'
		);
		expect(memberStatusWords({ status: 'running', flow: -0 })).toBe(
			'Running (no flow: at its shutoff head)'
		);
		expect(memberStatusWords({ status: 'running', flow: 1e-14 })).toBe('Running');
		expect(memberStatusWords({ status: 'no_flow', flow: 0 })).toBe('No flow');
		expect(memberStatusWords({ status: 'off', flow: 0 })).toBe('Off');
		expect(memberStatusWords({ status: 'surging', flow: 0 }, (x) => `[${x}]`)).toBe('[surging]');
		for (const [status, word] of Object.entries(MEMBER_STATUS_WORDS)) {
			expect(memberStatusWords({ status, flow: 0.01 })).toBe(word);
		}
	});

	it("the data table says it at every rise, the other member's words as before", () => {
		const c = named('lineups-closed-leg');
		const response = closedLeg();
		const rows = groupSampleRows(response, response.station.memberIds, prefsOf(c));
		expect(response.station.memberIds).toEqual(['PA', 'PB']);
		expect(rows).toHaveLength(response.points.length);
		for (const row of rows) {
			expect(row.members[1]).toEqual({
				flow: '0',
				head: expect.any(String),
				state: 'Running (no flow: at its shutoff head)'
			});
		}
		// PA reads exactly 0 only at the station's shutoff rise, 45 m, beside the station's 0
		// (1.6.5, CLAUDE.md D21: there the station's links within the continuity tolerance summed
		// over its nodes read 0; the review of loose ends C, F1), and says so there; elsewhere its
		// words are as before.
		expect(response.points.filter((p) => p.flow === 0).map((p) => p.head)).toEqual([45]);
		rows.forEach((row, i) => {
			expect(row.members[0]!.state).toMatch(
				response.points[i]!.head === 45
					? /^Running \(no flow: at its shutoff head\)$/
					: /^Running(, beyond its data)?$/
			);
		});
	});

	it('the readout names its state after its flow, as it does for a member that is not running', () => {
		const c = named('lineups-closed-leg');
		const response = closedLeg();
		const name = (id: string) => c.project.components.find((x) => x.id === id)!.name;
		const readout = groupReadout(response, name, prefsOf(c));
		expect(readout).toHaveLength(response.points.length);
		for (const sample of readout) {
			expect(sample.text).toContain('Pump PB 0 L/s (running, no flow: at its shutoff head), group');
			expect(sample.parts.pairs[1]).toEqual({
				name: 'Pump PB',
				value: '0 L/s (running, no flow: at its shutoff head)'
			});
		}
		// A member held at zero flow keeps its words: dead-headed's PB, where it is held.
		const held = named('dead-headed');
		const words = groupReadout(responseOf(held), (id) => id, prefsOf(held)).map((r) => r.text);
		expect(words.some((t) => t.includes('PB 0 L/s (no flow)'))).toBe(true);
		expect(words.some((t) => t.includes('PB 0 L/s (running'))).toBe(false);
		// Its PA runs at exactly zero flow at its shutoff head, 45 m, the curve's last rise (the API
		// reads it as the solve reports it, 1.6.5), and says so there alone.
		expect(words.filter((t) => t.includes('running, no flow'))).toEqual([
			'At a rise of 45 m: PA 0 L/s (running, no flow: at its shutoff head), PB 0 L/s (no flow), group 0 L/s'
		]);
	});
});

describe('the methods heading and lines (the card and the export, slice 4c)', () => {
	it('heads the methods with the title and version, then items and references as methodsText', () => {
		const r = named('parallel-ideal').groupCurve.body as PumpGroupCurveResponse;
		expect(groupMethodsHeading(r)).toBe(
			`${r.methods.title} (calculation methods ${r.methodVersion})`
		);
		expect(groupMethodsHeading(r)).toBe('Pump group (calculation methods 1.6.5)');
		expect(r.methods.references.length).toBeGreaterThan(0);
		expect(groupMethodsLines(r)).toEqual([
			'Pump group (calculation methods 1.6.5)',
			...r.methods.items.map((item) => `- ${item}`),
			'References:',
			...r.methods.references.map((ref) => `- ${ref}`)
		]);
		const bare = { ...r, methods: { ...r.methods, references: [] } };
		expect(groupMethodsLines(bare)).toEqual([
			'Pump group (calculation methods 1.6.5)',
			...r.methods.items.map((item) => `- ${item}`)
		]);
	});

	it('words a member’s status as the data table does', () => {
		expect(MEMBER_STATUS_WORDS).toEqual({ running: 'Running', off: 'Off', no_flow: 'No flow' });
	});
});

// docs/proposals/loose-ends.md OW-1 option B (loose ends B1, METHOD_VERSION 1.6.4): a station
// with a bypass inside keeps its inlet on the pumps' suction side, so where the case's flow runs
// back through the bypass its duty lies at negative flow, below the flow axis: listed in the
// notes, not drawn. The fixture's real API responses (`bypass-backflow`: bypass_parallel, the
// delivery tank R2 at 60 m, above what the pumps can lift).
describe('a bypass station whose flow runs back at the duty (loose ends B1)', () => {
	const c = named('bypass-backflow');
	const group = responseOf(c);
	const system = (c as unknown as { systemCurve: { body: unknown } }).systemCurve
		.body as PumpGroupCurveResponse;
	const members = membersOf(c);
	const prefs = prefsOf(c);
	const data = groupChartData(members, prefs, group, system);
	const notes = groupNotes({
		data,
		members,
		state: ready(c),
		system: { status: 'ready', response: system },
		project: c.project,
		prefs
	});

	it('frames the group curve from the pumps’ suction side to their delivery side', () => {
		expect([group.station.inlet, group.station.outlet]).toEqual([
			{ componentId: 'TS1', portId: 'run_inlet' },
			{ componentId: 'TD2', portId: 'run_outlet' }
		]);
		// The pumps closed above their shutoff head: the flow runs back from D to S.
		expect(group.duty!.flow).toBeLessThan(0);
		expect(group.duty!.head).toBeGreaterThan(0);
		for (const member of group.duty!.members) expect(member.status).toBe('no_flow');
		expect(notes.frame).toMatch(
			/^Pump curves and points are at each pump's flanges\. The group curve is the rise from TS1 \(run inlet\) to TD2 \(run outlet\), /
		);
	});

	it('names the Group point below zero flow with its values, and draws it nowhere', () => {
		const flowUnit = displayUnit('flow', prefs);
		const groupPoint = `the Group point at ${f4(fromSI(group.duty!.flow, flowUnit))} ${data.flowUnit} and ${m(group.duty!.head)}`;
		expect(data.belowZero.map((b) => b.name)).toContain('the Group point');
		expect(notes.belowZero).toMatch(/^Below zero flow, not drawn: /);
		expect(notes.belowZero).toContain(groupPoint);
		expect(notes.belowZero!.endsWith('; the data tables list them.')).toBe(true);
		expect(groupNoteLines(notes)).toContain(notes.belowZero);
		const sets = datasets(config(data));
		expect(sets.map((d) => d.label)).not.toContain(data.station!.label);
		// Every mark drawn lies at or above the floor; the flow axis starts at zero.
		for (const set of sets.filter((d) => d.showLine === false)) {
			expect(
				(set.data as { x: number }[]).every((p) => p.x >= -data.flowFloor),
				String(set.label)
			).toBe(true);
		}
		const x = config(data).options!.scales!.x as { beginAtZero?: boolean };
		expect(x.beginAtZero).toBe(true);
	});

	it('draws the pumps’ curves and the group curve’s points at positive flow, the pumps’ way round', () => {
		for (const line of data.lines) {
			for (const p of line.curve) expect(p.x).toBeGreaterThanOrEqual(-data.flowFloor);
		}
		// Below the shutoff head the pumps deliver from S to D: the group curve's flow at a zero
		// rise is positive, as at a case whose flow runs forward.
		const atZero = group.points.find((p) => p.head === 0)!;
		expect(atZero.flow).toBeGreaterThan(0);
		const drawn = data.curve!.solid.flat().concat(data.curve!.beyond.flat());
		expect(drawn.some((p) => p.x > 0)).toBe(true);
	});

	it('starts the group system curve at the duty’s negative flow, through the duty', () => {
		expect(system.flowRange!.min).toBe(system.duty!.flow);
		expect(system.flowRange!.min).toBeLessThan(0);
		expect(system.systemDutyCheck!.agrees).toBe(true);
		expect(systemDutyCheckState(system)).toBe('the group system curve passes through it');
		expect(data.station!.onSystem).toBe(true);
		expect(data.station!.onCurve).toBe(true);
	});
});
