/**
 * The group system curve on the Pumps together card (CLAUDE.md D21, slice 4b, proposal
 * pump-groups.md §3.4 and §7), on real API responses: the shared fixture's `systemCurve`
 * answers (__fixtures__/pump-groups-input.json, apps/api/tests/fixtures/pump_groups_input.py).
 * The orange line and its gaps, the Group point's label by both duty checks, "Read along the
 * curves" read exactly from the response, the notes' words and the data table's rows. Numbers in
 * the expected words are the fixture's, formatted as the card formats them.
 */
import { describe, expect, it } from 'vitest';
import type {
	Flag,
	Project,
	PumpGroupCurveResponse,
	PumpResult,
	SolvedState,
	TopologyIssue,
	UnitPreferences
} from '$lib/api/types';
import type { GroupCurveState, GroupSystemCurveState } from '$lib/state/project.svelte';
import fixture from './__fixtures__/pump-groups-input.json';
import { ratedCurveRange } from './pump-chart';
import {
	CHART_COLORS,
	GROUP_SYSTEM_CURVE_LABEL,
	GROUP_SYSTEM_TAG,
	pumpGroupConfig,
	type PumpChartConfig
} from './pump-chart-config';
import {
	GROUP_SYSTEM,
	GROUP_SYSTEM_LABEL,
	groupChartData,
	groupLegend,
	groupNoteLines,
	groupNotes,
	groupReadout,
	groupSummary,
	groupSystemRows,
	riseOnVertical,
	systemDutyCheckState,
	type GroupMemberInput
} from './pump-group-chart';
import { pointRay } from './system-curve-line';
import { systemPointNote } from './system-curve-text';
import { formatNumber, fromSI, IMPERIAL_UNITS } from './units';
import {
	baseBeforeC2,
	condenserCase,
	condenserCaseProject,
	anyRiseSystem,
	condenserMembers,
	condenserProject,
	FAR_OPEN_HEAD,
	type CondenserCase
} from './condenser-charts.testing';
import { condenserWaterExample } from './examples';

interface FixtureCase {
	name: string;
	project: Project;
	memberIds: string[];
	solve: { solvedState: SolvedState };
	groupCurve: { status: number; body: unknown };
	systemCurve: { status: number; body: unknown } | null;
}
const cases = fixture.cases as unknown as FixtureCase[];
const named = (name: string) => cases.find((c) => c.name === name)!;

function membersOf(c: FixtureCase): GroupMemberInput[] {
	const s = c.solve.solvedState;
	return c.memberIds.map((id, slot) => {
		const pump = c.project.components.find((x) => x.id === id)!;
		return {
			id,
			name: pump.name,
			result: s.pumpResults[id] as PumpResult,
			ratedRange: ratedCurveRange(c.project, id),
			curveId: pump.type === 'pump' ? pump.curveId : null,
			slot,
			flags: (s.flags as Flag[]).filter((f) => f.componentId === id)
		};
	});
}
const groupOf = (c: FixtureCase) =>
	c.groupCurve.status === 200 ? (c.groupCurve.body as PumpGroupCurveResponse) : null;
const systemOf = (c: FixtureCase) => c.systemCurve!.body as PumpGroupCurveResponse;
const prefsOf = (c: FixtureCase): UnitPreferences => c.project.settings.units;
const nameOf = (c: FixtureCase) => (id: string) =>
	c.project.components.find((x) => x.id === id)?.name ?? id;
const f4 = (v: number) => formatNumber(v, 4);
const m = (v: number) => `${f4(v)} m`;

/** The group curve's state of a fixture case: its answer, a response or a refusal. */
function groupState(c: FixtureCase): GroupCurveState {
	if (c.groupCurve.status === 200) return { status: 'ready', response: groupOf(c)! };
	const body = c.groupCurve.body as { message: string; issues: TopologyIssue[] };
	return { status: 'refused', message: body.message, issues: body.issues };
}

/**
 * The card's data and notes for a fixture case with both answers (or the states given; a null
 * system: not asked for).
 */
function card(
	c: FixtureCase,
	group: GroupCurveState = groupState(c),
	asked: GroupSystemCurveState | null = { status: 'ready', response: systemOf(c) }
) {
	const system = asked ?? undefined;
	const members = membersOf(c);
	const data = groupChartData(
		members,
		prefsOf(c),
		group.status === 'ready' ? group.response : null,
		system?.status === 'ready' ? system.response : null
	);
	const notes = groupNotes({
		data,
		members,
		state: group,
		system,
		project: c.project,
		prefs: prefsOf(c)
	});
	return { data, notes };
}

const config = (data: ReturnType<typeof groupChartData>, values = {}): PumpChartConfig =>
	pumpGroupConfig(data, { legendLabels: () => [], format: f4, ...values });
type Dataset = PumpChartConfig['data']['datasets'][number] & { caseLabel?: string };
const datasets = (cfg: PumpChartConfig) => cfg.data.datasets as Dataset[];

describe('the group system curve on the chart', () => {
	it('is the response’s points in flow order, in display units, in the system orange', () => {
		const c = named('series');
		const system = systemOf(c);
		const { data } = card(c);
		const sorted = [...system.systemPoints].sort((a, b) => a.flow - b.flow);
		expect(data.system).toEqual(
			sorted.map((p) => ({ x: fromSI(p.flow, 'gpm'), y: fromSI(p.head!, 'ft') }))
		);
		expect(data.systemMissing).toBe(0);
		expect(data.systemTotal).toBe(system.systemPoints.length);
		// The orange is the pump chart's system orange: one meaning in the Pumps view.
		expect(GROUP_SYSTEM).toBe(CHART_COLORS.system);
		expect(GROUP_SYSTEM_LABEL).toBe(GROUP_SYSTEM_CURVE_LABEL);
		const set = datasets(config(data)).find((d) => d.label === GROUP_SYSTEM_CURVE_LABEL)!;
		expect(set).toMatchObject({
			borderColor: CHART_COLORS.system,
			borderWidth: 2,
			spanGaps: false,
			curveTag: GROUP_SYSTEM_TAG
		});
		expect(set.data).toBe(data.system);
		expect(groupLegend(data).find((i) => i.key === 'group-system')).toEqual({
			key: 'group-system',
			label:
				"Group system curve (the rest of the network between the station's inlet and outlet, station's flow)",
			kind: 'line',
			color: GROUP_SYSTEM,
			dash: []
		});
	});

	it('has a gap at each point without a rise, never bridged (an FCV outside: beyond its limit)', () => {
		const c = named('fcv-outside');
		const system = systemOf(c);
		const { data } = card(c);
		const missing = system.systemPoints.filter((p) => p.head === null);
		expect(missing.length).toBeGreaterThan(0);
		expect(new Set(missing.map((p) => p.reason))).toEqual(new Set(['beyond_limit']));
		// Its limit point at FC's 60 L/s has no rise either, drawn as the vertical's foot, no gap
		// (loose-ends.md SC-4; the describe block at the end of this file).
		expect(data.systemMissing).toBe(missing.length + system.limitPoints.length);
		const gaps = data.system!.filter((p) => p.y === null).map((p) => p.x);
		expect(gaps).toEqual(missing.map((p) => fromSI(p.flow, 'L/s')).sort((a, b) => a - b));
		// Every point above the FCV's 60 L/s, and none below.
		expect(gaps.every((x) => x > 60)).toBe(true);
		expect(data.system!.filter((p) => p.y !== null).every((p) => p.x <= 60)).toBe(true);
		const set = datasets(config(data)).find((d) => d.label === GROUP_SYSTEM_CURVE_LABEL)!;
		expect(set.spanGaps).toBe(false);
		expect((set.data as { y: number | null }[]).filter((p) => p.y === null)).toHaveLength(
			missing.length
		);
	});

	it('is not drawn when no point has a rise, and is absent without its response', () => {
		const c = named('parallel-ideal');
		const none = structuredClone(systemOf(c));
		for (const p of none.systemPoints) Object.assign(p, { head: null, reason: 'not_computed' });
		const { data } = card(c, groupState(c), { status: 'ready', response: none });
		expect(datasets(config(data)).map((d) => d.label)).not.toContain(GROUP_SYSTEM_CURVE_LABEL);
		expect(groupLegend(data).map((i) => i.key)).not.toContain('group-system');
		const without = card(c, groupState(c), null).data;
		expect(without.system).toBeNull();
		expect(without.systemTotal).toBe(0);
	});
});

describe("the Group point: the curves' crossing only when both duty checks agree", () => {
	it('both agree: labelled as the crossing, on the chart and in the legend', () => {
		const c = named('parallel-ideal');
		expect(groupOf(c)!.dutyCheck!.agrees).toBe(true);
		expect(systemOf(c).systemDutyCheck!.agrees).toBe(true);
		const { data } = card(c);
		expect(data.station).toMatchObject({
			onCurve: true,
			onSystem: true,
			crossing: true,
			label: 'Group duty, where the group curve and the group system curve cross',
			tag: 'Group (crossing)'
		});
		expect(datasets(config(data)).at(-1)).toMatchObject({
			label: 'Group duty, where the group curve and the group system curve cross',
			caseLabel: 'Group (crossing)'
		});
		expect(groupLegend(data).at(-1)).toMatchObject({
			label: 'Group duty, where the group curve and the group system curve cross'
		});
	});

	it('one check disagrees: on the curve that agrees, not the crossing; neither: the solve’s', () => {
		const c = named('parallel-crane');
		const group = structuredClone(groupOf(c)!);
		const system = structuredClone(systemOf(c));
		system.systemDutyCheck!.agrees = false;
		const labelOf = (g: PumpGroupCurveResponse, s: PumpGroupCurveResponse) =>
			card(c, { status: 'ready', response: g }, { status: 'ready', response: s }).data.station!;
		expect(labelOf(group, system)).toMatchObject({
			crossing: false,
			label: 'Group duty, on the group curve',
			tag: 'Group'
		});
		const agrees = systemOf(c);
		group.dutyCheck!.agrees = false;
		expect(labelOf(group, agrees)).toMatchObject({
			crossing: false,
			label: 'Group duty, on the group system curve',
			tag: 'Group'
		});
		expect(labelOf(group, system)).toMatchObject({
			crossing: false,
			label: "Group duty (the solve's)",
			tag: 'Group'
		});
	});

	it('the group curve refused for a PRV inside: the duty from the system curve, on it', () => {
		const c = named('prv-inside');
		const system = systemOf(c);
		const { data } = card(c);
		expect(data.curve).toBeNull();
		expect(data.station).toMatchObject({
			point: { x: fromSI(system.duty!.flow, 'L/s'), y: system.duty!.head },
			onCurve: false,
			onSystem: true,
			crossing: false,
			label: 'Group duty, on the group system curve'
		});
		expect(datasets(config(data)).map((d) => d.label)).toContain(GROUP_SYSTEM_CURVE_LABEL);
	});

	it('the accessible name says where the Group point is and which curves are shown', () => {
		const c = named('parallel-ideal');
		const { data } = card(c);
		const summary = groupSummary(data, membersOf(c), groupOf(c), c.project, systemOf(c));
		expect(summary).toMatch(
			/from Tee T1 \(run inlet\) to Tee T2 \(run outlet\), on the group curve and the group system curve, where they cross; group curve shown; group system curve shown\.$/
		);
		const prv = named('prv-inside');
		const p = card(prv);
		const prvSummary = groupSummary(p.data, membersOf(prv), null, prv.project, systemOf(prv));
		expect(prvSummary).toMatch(
			/, on the group system curve; no group curve shown; group system curve shown\.$/
		);
		// The shares, as the table shows them: from the group system curve's duty (the same duty).
		for (const m of systemOf(prv).duty!.members) {
			if (m.share === null) continue;
			expect(prvSummary).toContain(`share ${formatNumber(m.share * 100, 4)} %`);
		}
		expect(prvSummary).toMatch(/share \d/);
	});
});

describe('Read along the curves', () => {
	it("gives every member's flow and the station's at each sample, exactly from the response", () => {
		const c = named('parallel-ideal');
		const response = groupOf(c)!;
		const readout = groupReadout(response, nameOf(c), prefsOf(c));
		const sorted = [...response.points].sort((a, b) => a.head - b.head);
		expect(readout).toHaveLength(sorted.length);
		for (const [i, p] of sorted.entries()) {
			const l = (q: number) => `${f4(q * 1000)} L/s`;
			const pa = p.members.find((x) => x.pumpId === 'PA')!;
			const pb = p.members.find((x) => x.pumpId === 'PB')!;
			// A member not running says its state; a running one at exactly zero flow says so too.
			const state = (x: typeof pa) =>
				x.status !== 'running'
					? ` (${x.status === 'off' ? 'off' : 'no flow'})`
					: x.flow === 0
						? ' (running, no flow: at its shutoff head)'
						: '';
			expect(readout[i]!.text).toBe(
				`At a rise of ${f4(p.head)} m: Pump PA ${l(pa.flow)}${state(pa)}, Pump PB ${l(pb.flow)}${state(pb)}, group ${l(p.flow!)}`
			);
			expect(readout[i]!.duty).toBe(p.isDuty);
			// Marked: each member's point (its flow, its own head) and the station's (its flow, the rise).
			expect(readout[i]!.mark).toEqual({
				rise: p.head,
				points: [
					...p.members.map((x) => ({ x: fromSI(x.flow, 'L/s'), y: x.head! })),
					{ x: fromSI(p.flow!, 'L/s'), y: p.head }
				]
			});
		}
		// PB stops on this curve: told as no flow, never as running at zero.
		expect(readout.some((r) => r.text.includes('Pump PB 0 L/s (no flow)'))).toBe(true);
		// PA runs at exactly zero flow at its shutoff head, 45 m, the curve's last rise, and the
		// station passes exactly zero there: the API reads both as the solve reports them (1.6.5).
		expect(readout.filter((r) => r.text.includes('(running, no flow')).map((r) => r.text)).toEqual([
			'At a rise of 45 m: Pump PA 0 L/s (running, no flow: at its shutoff head), Pump PB 0 L/s (no flow), group 0 L/s'
		]);
	});

	it('in the display units (US), and at a rise without a flow it says so', () => {
		const c = named('series');
		const response = structuredClone(groupOf(c)!);
		const duty = response.points.find((p) => p.isDuty)!;
		const readout = groupReadout(response, nameOf(c), prefsOf(c));
		const at = readout.find((r) => r.duty)!;
		const gpm = (q: number) => `${f4(fromSI(q, 'gpm'))} gpm`;
		expect(at.text).toBe(
			`At a rise of ${f4(fromSI(duty.head, 'ft'))} ft: Pump PA ${gpm(duty.members[0]!.flow)}, Pump PB ${gpm(duty.members[1]!.flow)}, group ${gpm(duty.flow!)}`
		);
		Object.assign(duty, { flow: null, members: [], converged: false, reason: 'not_converged' });
		const gap = groupReadout(response, nameOf(c), prefsOf(c)).find((r) => r.duty)!;
		expect(gap.text).toBe(
			`At a rise of ${f4(fromSI(duty.head, 'ft'))} ft: no flow solved here; the data table says why.`
		);
		expect(gap.mark.points).toEqual([]);
	});

	it('gives each sample in parts, which joined are its text (pumps-results-layout.md §5.3 Reading)', () => {
		// The screen lays the readout out as pairs; its text, the slider's value text and the e2e
		// suite's exact reading (pump-groups.e2e.ts) are the join, word for word.
		const join = (r: ReturnType<typeof groupReadout>[number]) =>
			`${r.parts.at}: ${r.parts.none ?? r.parts.pairs.map((p) => `${p.name} ${p.value}`).join(', ')}`;
		for (const name of ['parallel-ideal', 'parallel-crane', 'series', 'dead-headed']) {
			const c = named(name);
			const response = groupOf(c)!;
			const readout = groupReadout(response, nameOf(c), prefsOf(c));
			expect(readout.length).toBeGreaterThan(0);
			for (const r of readout) {
				expect(join(r)).toBe(r.text);
				expect(r.parts.at).toMatch(/^At a rise of [\d.e-]+ (m|ft)$/);
				// One pair per member in the station's order, then the station's, named "group".
				expect(r.parts.none).toBeNull();
				expect(r.parts.pairs.map((p) => p.name)).toEqual([
					...response.station.memberIds.map(nameOf(c)),
					'group'
				]);
			}
		}
		// A rise without a flow: no pair, its words in their place.
		const c = named('series');
		const response = structuredClone(groupOf(c)!);
		Object.assign(
			response.points.find((p) => p.isDuty)!,
			{
				flow: null,
				members: [],
				converged: false,
				reason: 'not_converged'
			}
		);
		const gap = groupReadout(response, nameOf(c), prefsOf(c)).find((r) => r.duty)!;
		expect(gap.parts.pairs).toEqual([]);
		expect(gap.parts.none).toBe('no flow solved here; the data table says why.');
		expect(join(gap)).toBe(gap.text);
	});

	it('marks the chart only on screen, never in the image', () => {
		const c = named('parallel-ideal');
		const { data } = card(c);
		const plugins = (cfg: PumpChartConfig) => (cfg.plugins ?? []).map((p) => p.id);
		// The system curve's vertical parts first, on screen and in the image (open-defects-2.md C1).
		expect(plugins(config(data, { readout: () => null }))).toEqual([
			'systemRays',
			'groupLabels',
			'groupReadout'
		]);
		expect(plugins(config(data))).toEqual(['systemRays', 'groupLabels']);
		expect(plugins(config(data, { readout: () => null, forImage: true }))).toEqual([
			'systemRays',
			'groupLabels'
		]);
	});
});

describe('the notes (screen and image)', () => {
	it("say what the group system curve is, between the station's ports, and that the curves cross", () => {
		const c = named('parallel-ideal');
		const { notes } = card(c);
		expect(notes.system).toBe(
			"The group's system curve is the rise the rest of the network needs between Tee T1 (run inlet) and Tee T2 (run outlet) at each total flow; it does not depend on how the pumps share the flow."
		);
		expect(notes.systemDuty).toEqual([
			"At the duty's flow the group system curve gives the solve's rise (within 0.5 % or 0.01 m): it passes through the Group point, where it crosses the group curve."
		]);
		expect(notes.systemCurve).toBeNull();
		expect(notes.axes).toBe(
			"Each pump's curve and point are drawn against the flow through that pump; the group curve, the group system curve and the Group point against the station's flow, the net flow into the station at its inlet."
		);
		// The image's footer: the same lines, in the figure's order.
		const lines = groupNoteLines(notes);
		expect(lines.indexOf(notes.system!)).toBe(lines.indexOf(notes.frame!) + 1);
		expect(lines.indexOf(notes.systemDuty[0]!)).toBe(lines.indexOf(notes.duty.at(-1)!) + 1);
	});

	it('in series, the ports are the pumps’ own, and the tolerance in display units', () => {
		const c = named('series');
		const { notes } = card(c);
		expect(notes.system).toBe(
			"The group's system curve is the rise the rest of the network needs between Pump PA (suction) and Pump PB (discharge) at each total flow; it does not depend on how the pumps share the flow."
		);
		expect(notes.systemDuty).toEqual([
			`At the duty's flow the group system curve gives the solve's rise (within 0.5 % or ${f4(fromSI(0.01, 'ft'))} ft): it passes through the Group point, where it crosses the group curve.`
		]);
	});

	it("a system duty check that disagrees: its rise against the solve's, and several steady states (D13)", () => {
		const c = named('parallel-ideal');
		const system = structuredClone(systemOf(c));
		// Made-up: the curve at the duty's flow needs 1 m more than the solve's rise.
		Object.assign(system.systemDutyCheck!, {
			agrees: false,
			head: system.duty!.head + 1,
			message: 'made-up server words'
		});
		const { notes } = card(c, groupState(c), { status: 'ready', response: system });
		expect(notes.systemDuty).toEqual([
			`The group system curve does not pass through the Group point: at the duty's flow it needs a rise of ${m(system.duty!.head + 1)} (the solve: ${m(system.duty!.head)}), more than 0.5 % or 0.01 m apart.`,
			'Several steady states can exist; the point is the one the solve found.'
		]);
		expect(systemDutyCheckState(system)).toBe('the group system curve does not pass through it');
	});

	it('a system duty check without a rise: whether it passes is not known, and why', () => {
		const c = named('parallel-ideal');
		const system = structuredClone(systemOf(c));
		const duty = system.systemPoints.find((p) => p.isDuty)!;
		Object.assign(duty, {
			head: null,
			converged: false,
			reason: 'not_computed',
			message: 'not computed: the time budget ran out'
		});
		Object.assign(system.systemDutyCheck!, { agrees: false, head: null });
		const { notes } = card(c, groupState(c), { status: 'ready', response: system });
		expect(notes.systemDuty).toEqual([
			"The group system curve has no rise at the duty's flow, so whether it passes through the Group point is not known: not computed: the time allowed for the calculation ran out before this point was solved."
		]);
		expect(systemDutyCheckState(system)).toBe(
			'not known, the group system curve has no rise at the duty’s flow'
		);
	});

	it("tells the group system curve's state: progress, failure, cancellation, gaps", () => {
		const c = named('parallel-ideal');
		const text = (system: GroupSystemCurveState) =>
			card(c, groupState(c), system).notes.systemCurve;
		expect(text({ status: 'loading' })).toEqual({
			kind: 'loading',
			text: 'Computing the group system curve for this solve…'
		});
		expect(text({ status: 'error', message: 'The server is busy.' })).toEqual({
			kind: 'error',
			text: 'The group system curve could not be computed: The server is busy.'
		});
		expect(text({ status: 'cancelled', by: 'user' })!.text).toBe(
			'The group system curve was not computed: you cancelled it.'
		);
		expect(text({ status: 'cancelled', by: 'solve' })!.text).toBe(
			'The group system curve was not computed: a new solve was started.'
		);
		expect(text({ status: 'cancelled', by: 'goalSeek' })!.text).toBe(
			'The group system curve was not computed: a goal seek was started.'
		);
		// The group curve's notes are unchanged, its frame and duty check kept (slice 4a).
		const plain = card(c, groupState(c), null).notes;
		expect(plain.systemCurve).toBeNull();
		expect(plain.system).toBeNull();
		expect(plain.systemDuty).toEqual([]);
		expect(plain.axes).toBe(
			"Each pump's curve and point are drawn against the flow through that pump; the group curve and the Group point against the station's flow, the net flow into the station at its inlet."
		);
		const fcv = named('fcv-outside');
		const missing = systemOf(fcv).systemPoints.filter((p) => p.head === null).length;
		// With its limit point at FC's 60 L/s (loose-ends.md SC-4): the vertical there, and the points
		// beyond it where no steady state carries the flow, in place of "gaps".
		const [limit] = systemOf(fcv).limitPoints;
		expect(card(fcv).notes.systemCurve).toEqual({
			kind: 'missing',
			text: `${missing + 1} of ${systemOf(fcv).systemPoints.length + 1} group-system-curve points have no rise: at 60 L/s it is undetermined, any rise at or above ${m(limit!.openHead!)} holding, drawn as the curve's vertical part from there to the top of the plot; at the ${missing} flows sampled beyond 60 L/s no steady state carries the flow. The data table says why for each.`
		});
	});

	it('a PRV inside: the group curve is not defined there, its group system curve is', () => {
		const c = named('prv-inside');
		const { notes } = card(c);
		expect(notes.curve).toEqual({
			kind: 'refused',
			text: "These pumps form a station, but its group curve is not defined there; its group system curve is, and the pumps' own curves and points are drawn."
		});
		expect(notes.frame).toBeNull();
		expect(notes.system).toBe(
			"The group's system curve is the rise the rest of the network needs between Tee T1 (run inlet) and Tee T2 (run outlet) at each total flow; it does not depend on how the pumps share the flow."
		);
		expect(notes.systemDuty).toEqual([
			"At the duty's flow the group system curve gives the solve's rise (within 0.5 % or 0.01 m): it passes through the Group point."
		]);
		expect(notes.axes).toBe(
			"Each pump's curve and point are drawn against the flow through that pump; the group system curve and the Group point against the station's flow, the net flow into the station at its inlet."
		);
		// A refusal for anything else keeps slice 4a's words.
		const refused = named('refused');
		const body = refused.groupCurve.body as { message: string; issues: TopologyIssue[] };
		expect(
			card(refused, { status: 'refused', message: body.message, issues: body.issues }, null).notes
				.curve!.text
		).toBe(
			'These pumps do not form a station, so they have no group curve; their own curves and points are drawn.'
		);
	});
});

describe("the data table's group system curve", () => {
	it('lists every point in flow order with its rise, or why it has none in names and display units', () => {
		const c = named('fcv-outside');
		const system = systemOf(c);
		const rows = groupSystemRows(system, prefsOf(c), { project: c.project });
		const sorted = [...system.systemPoints].sort((a, b) => a.flow - b.flow);
		// Its points; its limit point's row, marked, is the describe block's at the end of this
		// file (loose-ends.md SC-4).
		expect(rows.filter((r) => !r.atLimit).map((r) => [r.flow, r.rise, r.duty])).toEqual(
			sorted.map((p) => [f4(fromSI(p.flow, 'L/s')), p.head === null ? '—' : f4(p.head), p.isDuty])
		);
		const gap = rows.find((r) => r.rise === '—')!;
		const point = sorted.find((p) => p.head === null)!;
		expect(gap.note).toBe(
			"No steady state carries this flow: every way from the station's outlet back to its inlet, through the network or a reservoir or reference node, passes Control valve FC, which passes at most 60 L/s that way (an FCV passes neither reverse flow nor more than its flow setpoint)."
		);
		expect(gap.detail).toBe(point.message);
		// The pump chart's words, in the station's: one telling for both (system-curve-text.ts).
		expect(gap.note).toBe(
			systemPointNote(point, { project: c.project, units: prefsOf(c), subject: 'station' }).text
		);
		// Without names: the API's sentence.
		expect(groupSystemRows(system, prefsOf(c)).find((r) => r.rise === '—')!.note).toBe(
			point.message
		);
		expect(rows.filter((r) => r.duty)).toHaveLength(1);
		expect(rows.find((r) => r.duty)!.note).toBe('');
		expect(systemDutyCheckState(system)).toBe('the group system curve passes through it');
	});
});

describe("a system-curve point's reason, in a station's words", () => {
	const c = named('fcv-outside');
	const base = systemOf(c).systemPoints.find((p) => p.head === null)!;
	const told = (point: Partial<typeof base>) =>
		systemPointNote(
			{ ...base, ...point },
			{ project: c.project, units: prefsOf(c), subject: 'station' }
		).text;

	it('says the station, its inlet and outlet, and its rise, where a pump has its own', () => {
		expect(told({ reason: 'no_way_through', componentIds: [], flow: 0 })).toBe(
			"At zero flow the rise across the station is undetermined: a side of the station reaches no reservoir or reference node, nor the station's other side, through elements that can open (every element but those closed by a status you set)."
		);
		expect(told({ reason: 'closed_off', componentIds: ['FC'] })).toBe(
			'The rise across the station is undetermined: Control valve FC closes off a side of the station, and no reservoir or reference node fixes the pressure in the part closed off.'
		);
		expect(
			told({
				reason: 'valve_at_switch',
				componentIds: ['FC'],
				openHead: 30,
				openHeadBound: 'lower',
				// The API's words for a valve at its switch (system_curve.py _switch_message), which
				// the web tells it by (the published reason states them; loose-ends.md §2 SC-3).
				message:
					"the rise across the station is undetermined: at this flow FCV 'FC' passes exactly its setpoint flow, so the valve could also hold it throttled, with any rise across the station at or above 30 m (with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the station"
			})
		).toBe(
			'The rise across the station is undetermined: at this flow Control valve FC passes exactly its flow setpoint, so it could also hold the flow throttled, with any rise across the station at or above 30 m (its rise with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the station.'
		);
		// A pump's own system curve keeps the pump's words.
		expect(
			systemPointNote(
				{ ...base, reason: 'closed_off', componentIds: ['FC'] },
				{ project: c.project, units: prefsOf(c) }
			).text
		).toBe(
			'The head across the pump is undetermined: Control valve FC closes off a side of the pump, and no reservoir or reference node fixes the pressure in the part closed off.'
		);
	});
});

describe("the duty's reason, worded with each element as solved", () => {
	it('names the rule of the element as solved, not as it has been edited since', () => {
		const c = named('fcv-outside');
		// Made-up, from the fixture's answer: the duty's point at the FCV's switch (no rise), in the
		// API's words for one (system_curve.py _switch_message), which the web tells it by.
		const system = structuredClone(systemOf(c));
		const at = system.systemPoints.find((p) => p.isDuty)!;
		const openHead = system.duty!.head - 5;
		Object.assign(at, {
			head: null,
			converged: false,
			reason: 'valve_at_switch',
			componentIds: ['FC'],
			openHead,
			openHeadBound: 'lower',
			message:
				"the rise across the station is undetermined: at this flow FCV 'FC' passes exactly its " +
				'setpoint flow, so the valve could also hold it throttled, with any rise across the ' +
				`station at or above ${Number(openHead.toPrecision(6))} m (with the valve fully open), ` +
				'and no reservoir or reference node fixes the pressure between the valve and the station'
		});
		Object.assign(system.systemDutyCheck!, { agrees: false, head: null });
		const members = membersOf(c);
		const group = groupState(c);
		const state: GroupSystemCurveState = { status: 'ready', response: system };
		const data = groupChartData(
			members,
			prefsOf(c),
			group.status === 'ready' ? group.response : null,
			system
		);
		const notes = (project: Project, solved?: Project) =>
			groupNotes({ data, members, state: group, system: state, project, solved, prefs: prefsOf(c) })
				.systemDuty;
		const asSolved = notes(c.project);
		expect(asSolved[0]).toMatch(/no rise at the duty's flow/);
		// The FCV made a PRV since the solve: the reason still names the FCV's rule.
		const edited = structuredClone(c.project);
		const fc = edited.components.find((x) => x.id === 'FC') as { valveType: string };
		fc.valveType = 'prv';
		expect(notes(edited, c.project)).toEqual(asSolved);
		expect(notes(edited)).not.toEqual(asSolved);
	});
});

// docs/proposals/open-defects-2.md §2 C1 and §3 C2, on the condenser example's recorded answers
// (__fixtures__/condenser-charts.json, apps/api/tests/fixtures/condenser_charts.py): at the FCVs'
// limit the group system curve's duty point is `valve_at_switch`, any rise at or above its
// `openHead` holding there. The chart draws that range as the curve's vertical part, and the words
// relay the API's verdict: since C2 its system duty check agrees there; an API deployed before C2
// does not (baseBeforeC2), and its verdict is relayed as given.
describe('the group system curve’s vertical part at the FCVs’ limit (open-defects-2.md C1)', () => {
	const condenserCard = (name: CondenserCase, system = condenserCase(name).systemCurve!) => {
		const members = condenserMembers(name);
		const project = condenserCaseProject(name);
		const group = condenserCase(name).groupCurve!;
		const prefs = project.settings.units;
		const data = groupChartData(members, prefs, group, system);
		const notes = groupNotes({
			data,
			members,
			state: { status: 'ready', response: group },
			system: { status: 'ready', response: system },
			project,
			prefs
		});
		return { data, notes, members, project, group, system, prefs };
	};
	const dutyPoint = (system: PumpGroupCurveResponse) => system.systemPoints.find((p) => p.isDuty)!;

	it('was recorded from the condenser example as shipped', () => {
		expect(condenserProject()).toEqual(condenserWaterExample());
	});

	it('draws the duty point’s range as a ray from its openHead up, joined to the line at its foot', () => {
		for (const name of ['base', 'basin15'] as const) {
			const { data, system } = condenserCard(name);
			const at = dutyPoint(system);
			expect(at).toMatchObject({ head: null, reason: 'valve_at_switch', openHeadBound: 'lower' });
			const x = fromSI(at.flow, 'L/s');
			expect(data.systemRays, name).toEqual([{ x, from: at.openHead, bound: 'lower' }]);
			expect(
				data.system!.find((p) => p.x === x),
				name
			).toEqual({
				x,
				y: at.openHead,
				bound: 'lower'
			});
			// Every other point without a rise stays a gap, never bridged.
			const gaps = system.systemPoints.filter((p) => p.head === null && !p.isDuty);
			expect(new Set(gaps.map((p) => p.reason))).toEqual(new Set(['beyond_limit']));
			expect(data.system!.filter((p) => p.y === null)).toHaveLength(gaps.length);
			expect(data.systemMissing).toBe(gaps.length + 1);
			const set = datasets(config(data)).find((d) => d.label === GROUP_SYSTEM_CURVE_LABEL)!;
			expect((set as unknown as { rays: unknown }).rays).toEqual(data.systemRays);
			expect(set.spanGaps).toBe(false);
		}
		// The photo's project: the same vertical from 10.23 m.
		expect(condenserCard('basin15').data.systemRays[0]!.from).toBeCloseTo(10.2265, 4);
	});

	it('says what the points without a rise are: the vertical part, and the flows past the limit', () => {
		const { notes, system } = condenserCard('base');
		const at = dutyPoint(system);
		const past = system.systemPoints.filter((p) => p.reason === 'beyond_limit');
		expect(new Set(past.map((p) => p.limitFlow))).toEqual(new Set([at.flow]));
		const q = f4(fromSI(at.flow, 'L/s'));
		expect(notes.systemCurve).toEqual({
			kind: 'missing',
			text: `${past.length + 1} of ${system.systemPoints.length} group-system-curve points have no rise: at ${q} L/s it is undetermined, any rise at or above ${m(at.openHead!)} holding, drawn as the curve's vertical part from there to the top of the plot; at the ${past.length} flows sampled beyond ${q} L/s no steady state carries the flow. The data table says why for each.`
		});
		expect(notes.systemCurve!.text).toBe(
			"25 of 42 group-system-curve points have no rise: at 5678 L/s it is undetermined, any rise at or above 24.63 m holding, drawn as the curve's vertical part from there to the top of the plot; at the 24 flows sampled beyond 5678 L/s no steady state carries the flow. The data table says why for each."
		);
		expect(groupNoteLines(notes)).toContain(notes.systemCurve!.text);
	});

	it('keeps the verdict of an API before C2 at the duty (agrees false): its facts beside it, never a crossing of its own', () => {
		const { data, notes, members, project, group, system } = condenserCard('base', baseBeforeC2());
		expect(system.systemDutyCheck).toMatchObject({ agrees: false, head: null });
		expect(data.station).toMatchObject({
			onCurve: true,
			onSystem: false,
			crossing: false,
			label: 'Group duty, on the group curve',
			tag: 'Group'
		});
		const why = systemPointNote(dutyPoint(system), {
			project,
			units: project.settings.units,
			subject: 'station'
		}).text;
		// One paragraph (the card's run of notes, pumps-results-layout.md §5.7 row 7): the verdict
		// with its reason, then the vertical's facts.
		expect(notes.systemDuty).toEqual([
			`The group system curve has no rise at the duty's flow, so whether it passes through the Group point is not known: ${why.charAt(0).toLowerCase()}${why.slice(1)} The curve is drawn vertical at that flow, from ${m(dutyPoint(system).openHead!)} up, the rises that hold there; the duty's rise is ${m(system.duty!.head)}.`
		]);
		expect(
			notes.systemDuty[0]!.endsWith(
				". The curve is drawn vertical at that flow, from 24.63 m up, the rises that hold there; the duty's rise is 31.48 m."
			)
		).toBe(true);
		// The verdict's full stop before the facts whatever its reason: one the words do not give
		// (no valve named, so the API's message as sent, here with no stop of its own), or none.
		for (const [message, verdict] of [
			['the rise is undetermined at this flow', ': the rise is undetermined at this flow.'],
			['', '.']
		] as const) {
			const bare = structuredClone(system);
			const at = dutyPoint(bare);
			at.componentIds = [];
			at.message = message;
			expect(condenserCard('base', bare).notes.systemDuty).toEqual([
				`The group system curve has no rise at the duty's flow, so whether it passes through the Group point is not known${verdict} The curve is drawn vertical at that flow, from 24.63 m up, the rises that hold there; the duty's rise is 31.48 m.`
			]);
		}
		for (const line of groupNoteLines(notes)) {
			expect(line).not.toMatch(
				/lies on (that|the|its) vertical|on its vertical part|crosses the group curve/
			);
		}
		expect(systemDutyCheckState(system)).toBe(
			'not known, the group system curve has no rise at the duty’s flow'
		);
		const summary = groupSummary(data, members, group, project, system);
		expect(summary).toMatch(
			/, on the group curve; group curve shown; group system curve shown, vertical at 5678 L\/s from 24\.63 m up\.$/
		);
	});

	it('words the vertical part as the API decides it, its check agreeing there (C2, as recorded)', () => {
		// The API's answer (C2): agrees, its head null, the duty's rise on the bound's side.
		const { data, notes, system, members, group, project } = condenserCard('base');
		const at = dutyPoint(system);
		expect(system.systemDutyCheck).toMatchObject({ agrees: true, head: null });
		expect(system.systemDutyCheck!.message).toMatch(
			/the solve's rise 31\.4781 m is one of them, within 0\.5 % or 0\.01 m: the group system curve passes through the duty on its vertical part$/
		);
		expect(system.duty!.head).toBeGreaterThan(at.openHead!);
		expect(data.station).toMatchObject({
			onCurve: true,
			onSystem: true,
			crossing: true,
			label: 'Group duty, where the group curve and the group system curve cross',
			tag: 'Group (crossing)'
		});
		expect(notes.systemDuty).toEqual([
			"At the duty's flow the group system curve is vertical, any rise at or above 24.63 m holding, and the solve's rise, 31.48 m, is one of them (within 0.5 % or 0.01 m): it passes through the Group point, where it crosses the group curve."
		]);
		expect(systemDutyCheckState(system)).toBe(
			'the group system curve passes through it, on its vertical part'
		);
		expect(groupSummary(data, members, group, project, system)).toMatch(
			/, on the group curve and the group system curve, where they cross; group curve shown; group system curve shown, vertical at 5678 L\/s from 24\.63 m up\.$/
		);
		// The photo's project and the Winter case: the same, from their own feet.
		for (const [name, from] of [
			['basin15', '10.23 m'],
			['winter', '20.31 m']
		] as const) {
			const other = condenserCard(name);
			expect(other.system.systemDutyCheck, name).toMatchObject({ agrees: true, head: null });
			expect(other.data.station, name).toMatchObject({ crossing: true, tag: 'Group (crossing)' });
			expect(other.notes.systemDuty[0], name).toContain(`any rise at or above ${from} holding`);
		}
		// A check that agrees with a head keeps its words.
		expect(systemDutyCheckState(systemOf(named('parallel-ideal')))).toBe(
			'the group system curve passes through it'
		);
	});

	// The review of open defects round two, WC-2: since C2 an API whose check does not agree on the
	// vertical part (its head null) has found the duty's rise off it, on the wrong side of the foot
	// by more than 0.5 % or 0.01 m (pump_groups._on_vertical); the card says that, never that the
	// curve has no rise there or that whether it passes is not known. The Base case's recorded
	// curve with the duty's rise moved to 20 m, below its foot (24.63 m), and the check C2 gives it
	// (its message in _on_vertical's words for these values; the card shows it under Details only).
	it('says a duty off the vertical part is off it, as the API decides (C2), never “not known” (WC-2)', () => {
		const wrong = structuredClone(condenserCase('base').systemCurve!);
		const at = dutyPoint(wrong);
		wrong.duty!.head = 20;
		wrong.systemDutyCheck = {
			agrees: false,
			head: null,
			message: `the rest of the network with the station's flow 5.67812 m³/s forced from S to D leaves the rise undetermined at this flow (${at.message}): any rise at or above 24.6265 m holds there, but the solve's rise 20 m is below it by more than 0.5 % or 0.01 m: the duty does not lie on the group system curve's vertical part`
		};
		const { data, notes } = condenserCard('base', wrong);
		expect(notes.systemDuty).toEqual([
			"The group system curve does not pass through the Group point: at the duty's flow it is vertical, any rise at or above 24.63 m holding, and the solve's rise, 20 m, is not one of them (more than 0.5 % or 0.01 m off)."
		]);
		expect(systemDutyCheckState(wrong)).toBe(
			'the group system curve does not pass through it, the duty’s rise off its vertical part'
		);
		for (const line of [...groupNoteLines(notes), systemDutyCheckState(wrong)]) {
			expect(line).not.toMatch(
				/not known|has no rise at the duty|on its vertical part|crosses the group curve/
			);
		}
		expect(data.station).toMatchObject({ onSystem: false, crossing: false });
		// In US units, the tolerance's floor in feet.
		const project = condenserCaseProject('base');
		const members = condenserMembers('base');
		const group = condenserCase('base').groupCurve!;
		const prefs = IMPERIAL_UNITS;
		const us = groupNotes({
			data: groupChartData(members, prefs, group, wrong),
			members,
			state: { status: 'ready', response: group },
			system: { status: 'ready', response: wrong },
			project,
			prefs
		});
		expect(us.systemDuty).toEqual([
			`The group system curve does not pass through the Group point: at the duty's flow it is vertical, any rise at or above ${f4(fromSI(at.openHead!, 'ft'))} ft holding, and the solve's rise, ${f4(fromSI(20, 'ft'))} ft, is not one of them (more than 0.5 % or ${f4(fromSI(0.01, 'ft'))} ft off).`
		]);
		// The duty's rise on the ray's side with agrees false: an API before C2 (baseBeforeC2, the
		// test above), its words kept.
		expect(riseOnVertical(baseBeforeC2().duty!.head, pointRay(dutyPoint(baseBeforeC2()))!)).toBe(
			true
		);
		expect(riseOnVertical(20, pointRay(at)!)).toBe(false);
	});

	// The same verdicts on an 'upper' ray, the side every recorded response leaves untried (the
	// skeptic of the review of open defects round two): any rise at or below the foot holds there
	// (pump_groups._on_vertical: rise ≤ openHead + max(0.005·|rise|, 0.01 m)), so a rise above it by
	// more than that is off the vertical part, C2's verdict; one below it with agrees false is an
	// API's before C2, its words kept. The Base case's recorded curve with its duty point's bound
	// made 'upper' and its reason bare (made up: no response recorded for the web's tests has an
	// upper ray), each check in its API's words for these values (shown under Details only).
	it('says so on an upper ray too: a rise above it off the vertical part, one below it the pre-C2 words (WC-2)', () => {
		const reason = 'the rise is undetermined at this flow';
		const forced =
			"the rest of the network with the station's flow 5.67812 m³/s forced from S to D";
		const upper = (rise: number, message: string) => {
			const s = structuredClone(condenserCase('base').systemCurve!);
			const at = dutyPoint(s);
			at.openHeadBound = 'upper';
			at.componentIds = [];
			at.message = reason;
			s.duty!.head = rise;
			s.systemDutyCheck = { agrees: false, head: null, message };
			return s;
		};
		const above = upper(
			30,
			`${forced} leaves the rise undetermined at this flow (${reason}): any rise at or below 24.6265 m holds there, but the solve's rise 30 m is above it by more than 0.5 % or 0.01 m: the duty does not lie on the group system curve's vertical part`
		);
		expect(pointRay(dutyPoint(above))).toEqual({
			from: dutyPoint(condenserCase('base').systemCurve!).openHead,
			bound: 'upper'
		});
		expect(riseOnVertical(30, pointRay(dutyPoint(above))!)).toBe(false);
		const off = condenserCard('base', above);
		expect(off.notes.systemDuty).toEqual([
			"The group system curve does not pass through the Group point: at the duty's flow it is vertical, any rise at or below 24.63 m holding, and the solve's rise, 30 m, is not one of them (more than 0.5 % or 0.01 m off)."
		]);
		expect(systemDutyCheckState(above)).toBe(
			'the group system curve does not pass through it, the duty’s rise off its vertical part'
		);
		for (const line of [...groupNoteLines(off.notes), systemDutyCheckState(above)]) {
			expect(line).not.toMatch(
				/not known|has no rise at the duty|on its vertical part|crosses the group curve/
			);
		}
		expect(off.data.station).toMatchObject({ onSystem: false, crossing: false });
		// Below the foot, on the ray's side: C2 agrees there, so agrees false is an API's before C2.
		const below = upper(
			20,
			`${forced} has no rise (${reason}), so the group system curve is not shown to pass through the duty`
		);
		expect(riseOnVertical(20, pointRay(dutyPoint(below))!)).toBe(true);
		const kept = condenserCard('base', below);
		expect(kept.notes.systemDuty).toEqual([
			"The group system curve has no rise at the duty's flow, so whether it passes through the Group point is not known: the rise is undetermined at this flow. The curve is drawn vertical at that flow, from 24.63 m down, the rises that hold there; the duty's rise is 20 m."
		]);
		expect(systemDutyCheckState(below)).toBe(
			'not known, the group system curve has no rise at the duty’s flow'
		);
		expect(kept.data.station).toMatchObject({ onSystem: false, crossing: false });
	});

	it('lists the duty point’s rise in the data table as the range that holds', () => {
		const { system, project, prefs } = condenserCard('base');
		const rows = groupSystemRows(system, prefs, { project });
		const duty = rows.find((r) => r.duty)!;
		expect(duty.rise).toBe('≥ 24.63');
		expect(duty.note).toBe(
			systemPointNote(dutyPoint(system), { project, units: prefs, subject: 'station' }).text
		);
		expect(rows.filter((r) => r.rise.startsWith('≥'))).toHaveLength(1);
		expect(rows.filter((r) => r.rise === '—')).toHaveLength(24);
	});

	it('says the range at the ray’s foot in the tooltip, never a bare rise', () => {
		const { data, system } = condenserCard('base');
		const cfg = config(data);
		const index = datasets(cfg).findIndex((d) => d.label === GROUP_SYSTEM_CURVE_LABEL);
		const set = datasets(cfg)[index]!;
		const label = (
			cfg.options!.plugins!.tooltip as { callbacks: { label: (i: unknown) => string } }
		).callbacks.label;
		// The datum at the duty's flow, where the curve is vertical: a bare "24.63 m" there would
		// state a rise the API calls undetermined.
		const x = fromSI(dutyPoint(system).flow, 'L/s');
		const foot = (set.data as { x: number; y: number | null }[]).find((p) => p.x === x)!;
		expect(label({ raw: foot, dataset: set, datasetIndex: index })).toBe(
			`${GROUP_SYSTEM_CURVE_LABEL}: 5678 L/s, rise at or above 24.63 m, undetermined`
		);
		const sample = (set.data as { x: number; y: number | null }[])[1]!;
		expect(label({ raw: sample, dataset: set, datasetIndex: index })).toBe(
			`${GROUP_SYSTEM_CURVE_LABEL}: ${f4(sample.x)} L/s, ${f4(sample.y!)} m`
		);
	});

	// docs/proposals/solver-limits.md §6.2 B1-2, B1-4 and the designers' call 2 (§1): at a floor
	// equal to the flow limit the API can state that any rise holds at the duty's flow
	// (openHeadBound 'both'), and its system duty check agrees on any rise (D21). The base case's
	// curve made up so (anyRiseSystem: no recorded case has such a point), its openHead the corpus's
	// fuzzaf_20590's 14,272.2 m: the chart draws the vertical across the whole plot, through the
	// Group point, and every word says any rise holds there, never a rise.
	it('draws a vertical where any rise holds across the plot, through the Group point, and says so in each place', () => {
		const { data, notes, members, project, group, system } = condenserCard('base', anyRiseSystem());
		const at = dutyPoint(system);
		expect(at).toMatchObject({ head: null, openHeadBound: 'both', openHead: FAR_OPEN_HEAD });
		const x = fromSI(at.flow, 'L/s');
		expect(data.systemRays).toEqual([{ x, from: FAR_OPEN_HEAD, bound: 'both' }]);
		expect(data.system!.find((p) => p.x === x)).toEqual({ x, y: null, bound: 'both' });
		expect(data.system!.every((p) => p.y === null)).toBe(true);
		// Drawn: its dataset with the ray, its legend entry, the crossing at the Group point.
		const set = datasets(config(data)).find((d) => d.label === GROUP_SYSTEM_CURVE_LABEL)!;
		expect((set as unknown as { rays: unknown }).rays).toEqual(data.systemRays);
		expect(groupLegend(data).map((item) => item.key)).toContain('group-system');
		expect(data.station).toMatchObject({
			onCurve: true,
			onSystem: true,
			crossing: true,
			label: 'Group duty, where the group curve and the group system curve cross',
			tag: 'Group (crossing)'
		});
		expect(groupSummary(data, members, group, project, system)).toContain(
			'; group system curve shown, vertical at 5678 L/s across the whole plot.'
		);
		// The words: any rise, never a rise at the vertical.
		expect(notes.systemDuty).toEqual([
			"At the duty's flow the group system curve is vertical, any rise holding, so the solve's rise, 31.48 m, is one of them: it passes through the Group point, where it crosses the group curve."
		]);
		expect(notes.systemCurve).toEqual({
			kind: 'missing',
			text: "42 of 42 group-system-curve points have no rise: at 5678 L/s it is undetermined, any rise holding, drawn as the curve's vertical part from the foot to the top of the plot; at the 17 flows sampled below 5678 L/s no steady state carries the flow; at the 24 flows sampled beyond 5678 L/s no steady state carries the flow. The data table says why for each."
		});
		expect(systemDutyCheckState(system)).toBe(
			'the group system curve passes through it, on its vertical part'
		);
		const rows = groupSystemRows(system, project.settings.units, { project });
		expect(rows.find((r) => r.duty)!.rise).toBe('any');
		expect(rows.filter((r) => r.rise === '—')).toHaveLength(41);
		// Any rise is on it, however far from openHead (pump_groups._on_vertical with 'both').
		for (const rise of [-500, 0, 31.478088303748272, FAR_OPEN_HEAD * 10])
			expect(riseOnVertical(rise, pointRay(at)!), String(rise)).toBe(true);
		// The tooltip at its point says nothing: no head is drawn there.
		const cfg = config(data);
		const index = datasets(cfg).findIndex((d) => d.label === GROUP_SYSTEM_CURVE_LABEL);
		const label = (
			cfg.options!.plugins!.tooltip as { callbacks: { label: (i: unknown) => string } }
		).callbacks.label;
		const point = (datasets(cfg)[index]!.data as { x: number; y: number | null }[]).find(
			(p) => p.x === x
		)!;
		expect(label({ raw: point, dataset: datasets(cfg)[index], datasetIndex: index })).toBe('');
	});

	it('keeps a verdict that does not agree beside a vertical where any rise holds: its facts, no rise of its own', () => {
		// Made up: the same curve with its check not agreeing (no API since C2 answers so: any rise
		// agrees), to hold the words of the third branch for 'both'.
		const system = anyRiseSystem();
		system.systemDutyCheck = {
			agrees: false,
			head: null,
			message: 'made-up: the group system curve is not shown to pass through the duty'
		};
		const { notes, project, data } = condenserCard('base', system);
		const why = systemPointNote(dutyPoint(system), {
			project,
			units: project.settings.units,
			subject: 'station'
		}).text;
		expect(notes.systemDuty).toEqual([
			`The group system curve has no rise at the duty's flow, so whether it passes through the Group point is not known: ${why.charAt(0).toLowerCase()}${why.slice(1)} The curve is drawn vertical at that flow, from the foot to the top of the plot, any rise holding there; the duty's rise is 31.48 m.`
		]);
		expect(systemDutyCheckState(system)).toBe(
			'not known, the group system curve has no rise at the duty’s flow'
		);
		expect(data.station).toMatchObject({ onSystem: false, crossing: false });
	});
});

// docs/proposals/open-defects-2.md §2 X: a mark below zero flow past the floor is not drawn and
// the notes name it. Synthetic: the recorded station's duty moved 1 L/s below zero flow (an
// oriented station can carry reverse flow; the condenser's does not).
describe('a mark below zero flow (open-defects-2.md X)', () => {
	it('draws no Group point there, keys none in the legend, and names it with its values', () => {
		const c = named('parallel-ideal');
		const group = structuredClone(groupOf(c)!);
		group.duty!.flow = -0.001;
		const { data, notes } = card(c, { status: 'ready', response: group }, null);
		const cfg = config(data);
		expect(datasets(cfg).map((d) => d.label)).not.toContain(data.station!.label);
		expect(groupLegend(data).map((i) => i.key)).not.toContain('station');
		expect(notes.belowZero).toBe(
			`Below zero flow, not drawn: the Group point at -1 L/s and ${m(group.duty!.head)}; the data tables list them.`
		);
		expect(groupNoteLines(notes)).toContain(notes.belowZero);
		// As recorded, nothing below: the Group point drawn and keyed.
		const recorded = card(c, groupState(c), null);
		expect(recorded.notes.belowZero).toBeNull();
		expect(datasets(config(recorded.data)).map((d) => d.label)).toContain(
			recorded.data.station!.label
		);
	});
});

// docs/proposals/loose-ends.md §2 SC-4: the group system curve's limit points (METHOD_VERSION
// 1.6.3, `limitPoints`, /system-curve's SystemCurvePoint), merged with its points as the pump
// chart merges /system-curve's (open-defects-2.md §3 C3), so the curve turns vertical at a flow
// limit no grid flow lands on. The fcv-outside answer: FC passes at most 60 L/s, its default range
// puts no grid flow there, and the API solves a point at 60 L/s, FC at its switch.
describe('the group system curve’s limit points (loose-ends.md SC-4)', () => {
	const c = named('fcv-outside');
	const system = systemOf(c);
	const limit = system.limitPoints[0]!;
	const sorted = [...system.systemPoints].sort((a, b) => a.flow - b.flow);
	const beyond = sorted.filter((p) => p.head === null);

	it('the fixture: one limit point, at FC’s setpoint between two grid flows, FC at its switch', () => {
		expect(system.limitPoints).toHaveLength(1);
		expect(limit).toMatchObject({
			flow: 0.06,
			head: null,
			reason: 'valve_at_switch',
			componentIds: ['FC'],
			openHeadBound: 'lower'
		});
		expect(Number.isFinite(limit.openHead)).toBe(true);
		expect(sorted.map((p) => p.flow)).not.toContain(limit.flow);
		expect(sorted.some((p) => p.flow < limit.flow && p.head !== null)).toBe(true);
		// Every grid point without a rise lies beyond the limit, and says so with its flow.
		expect(beyond.length).toBeGreaterThan(0);
		expect(beyond.every((p) => p.reason === 'beyond_limit' && p.limitFlow === limit.flow)).toBe(
			true
		);
	});

	it('draws the curve vertical at the limit, from its openHead to the top of the plot', () => {
		const { data } = card(c);
		const x = fromSI(limit.flow, 'L/s');
		expect(data.systemRays).toEqual([{ x, from: limit.openHead, bound: 'lower' }]);
		// The line: every grid point and the limit point's foot, in flow order.
		expect(data.system!.map((p) => p.x)).toEqual(
			[...sorted.map((p) => p.flow), limit.flow].sort((a, b) => a - b).map((q) => fromSI(q, 'L/s'))
		);
		expect(data.system!.find((p) => p.x === x)).toEqual({ x, y: limit.openHead, bound: 'lower' });
		expect(data.systemTotal).toBe(sorted.length + 1);
		expect(data.systemMissing).toBe(beyond.length + 1);
		expect(data.systemPast).toEqual([{ limit: x, side: 'beyond', count: beyond.length }]);
		const summary = groupSummary(data, membersOf(c), groupOf(c), c.project, system);
		expect(summary).toContain(
			`; group system curve shown, vertical at ${f4(x)} L/s from ${m(limit.openHead!)} up.`
		);
	});

	it('says so in the notes, counting the limit point with the others', () => {
		const { notes } = card(c);
		expect(notes.systemCurve).toEqual({
			kind: 'missing',
			text:
				`${beyond.length + 1} of ${sorted.length + 1} group-system-curve points have no rise: ` +
				`at ${f4(fromSI(limit.flow, 'L/s'))} L/s it is undetermined, any rise at or above ${m(limit.openHead!)} holding, ` +
				"drawn as the curve's vertical part from there to the top of the plot; " +
				`at the ${beyond.length} flows sampled beyond ${f4(fromSI(limit.flow, 'L/s'))} L/s no steady state carries the flow. ` +
				'The data table says why for each.'
		});
	});

	it('lists it in the data table in flow order, marked, its rise the range that holds there', () => {
		const rows = groupSystemRows(system, prefsOf(c), { project: c.project });
		expect(rows).toHaveLength(sorted.length + 1);
		const at = rows.findIndex((r) => r.atLimit);
		expect(rows.filter((r) => r.atLimit)).toHaveLength(1);
		expect(at).toBe(sorted.filter((p) => p.flow < limit.flow).length);
		expect(rows[at]).toEqual({
			flow: f4(fromSI(limit.flow, 'L/s')),
			rise: `≥ ${f4(limit.openHead!)}`,
			duty: false,
			note: `The rise across the station is undetermined: at this flow Control valve FC passes exactly its flow setpoint, so it could also hold the flow throttled, with any rise across the station at or above ${m(limit.openHead!)} (its rise with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the station.`,
			detail: limit.message,
			atLimit: true
		});
		// The grid's rows as before, unmarked, in their order around it.
		const grid = rows.filter((r) => !r.atLimit);
		expect(grid.map((r) => [r.flow, r.rise, r.duty])).toEqual(
			sorted.map((p) => [f4(fromSI(p.flow, 'L/s')), p.head === null ? '—' : f4(p.head), p.isDuty])
		);
		expect(grid.every((r) => !('atLimit' in r))).toBe(true);
	});

	it('takes a response without limitPoints (an API deployed before 1.6.3) as its grid alone', () => {
		const old = structuredClone(system) as Partial<PumpGroupCurveResponse>;
		delete old.limitPoints;
		const response = old as PumpGroupCurveResponse;
		const { data } = card(c, groupState(c), { status: 'ready', response });
		expect(data.systemRays).toEqual([]);
		expect(data.systemTotal).toBe(sorted.length);
		expect(groupSystemRows(response, prefsOf(c), { project: c.project })).toHaveLength(
			sorted.length
		);
	});
});
