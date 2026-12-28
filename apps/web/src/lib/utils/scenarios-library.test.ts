/**
 * Scenarios with the project library (CLAUDE.md D22, proposal project-library.md §5.1, §6.3): a
 * pipe's spec change may switch it to or from a pipe spec, a valve's resistance change may point it
 * at an entry, and an entry's allow-listed values (a spec's bore and roughness, an entry's coefficient)
 * become entry changes when edited in a scenario (proposal library-scenarios.md §4). The shared
 * fixture's library cases (scenario-cases.json, by the API's real apply_scenario) are checked in
 * scenarios.test.ts with every other case. Made-up test inputs.
 */
import { describe, expect, it } from 'vitest';
import type { Override, Project } from '../api/types';
import { deepFreeze, libraryProject } from '../testing/helpers';
import {
	applyPipeSpec,
	newPipeSpecId,
	newResistanceId,
	setPipeSpec,
	setResistanceSpec,
	setValveResistance
} from './project-library';
import {
	applyScenario,
	carryChanges,
	changeValueText,
	overlappingChanges,
	scenarioEdit,
	trackPipes,
	valueOf,
	withScenarios
} from './scenarios';
import { scenarioProblems } from './scenario-problems';
import { SI_UNITS } from './units';

function withScenario(overrides: Override[] = []): Project {
	return deepFreeze(withScenarios(libraryProject(), [{ id: 'S1', name: 'Winter', overrides }]));
}

function editIn(project: Project, change: (draft: Project) => Project | void): Project {
	const edit = scenarioEdit(project, 'S1', change);
	if (!edit.ok) throw new Error(edit.reason);
	const draft = structuredClone(project);
	edit.apply(draft);
	return draft;
}

const L2 = { kind: 'pipe', connectionId: 'L2', pipeIndex: 0 } as const;
const L1 = { kind: 'pipe', connectionId: 'L1', pipeIndex: 0 } as const;
const V1 = { kind: 'component', componentId: 'V1' } as const;

describe('values that refer to the library', () => {
	it('read and apply as one spec value, or one resistance value', () => {
		const project = withScenario([
			{ kind: 'pipe', connectionId: 'L2', pipeIndex: 0, field: 'spec', value: { specId: 'PS2' } },
			{
				kind: 'pipe',
				connectionId: 'L1',
				pipeIndex: 0,
				field: 'spec',
				value: { materialId: 'custom', innerDiameter: 0.1, roughness: 1e-5 }
			},
			{
				kind: 'component',
				componentId: 'V1',
				field: 'resistance',
				value: { kind: 'Kv', value: 80 }
			}
		]);
		expect(valueOf(project, L1, 'spec')).toEqual({ specId: 'PS1' });
		const applied = applyScenario(project, 'S1').project;
		expect(applied.connections[1]!.piping.pipes[0]).toEqual({ specId: 'PS2', length: 10 });
		expect(applied.connections[0]!.piping.pipes[0]).toEqual({
			materialId: 'custom',
			innerDiameter: 0.1,
			roughness: 1e-5,
			length: 30
		});
		expect(applied.components.find((c) => c.id === 'V1')).toMatchObject({
			resistance: { kind: 'Kv', value: 80 }
		});
		// The library is the base's, in the case too.
		expect(applied.pipeLibrary).toEqual(project.pipeLibrary);
		expect(scenarioProblems(project, 'S1')).toEqual([]);
	});

	it('are named by their entries in the change texts, by id when the library lacks one', () => {
		const project = libraryProject();
		const spec: Override = {
			kind: 'pipe',
			connectionId: 'L2',
			pipeIndex: 0,
			field: 'spec',
			value: { specId: 'PS2' }
		};
		expect(changeValueText(project, spec, spec.value, SI_UNITS)).toBe(
			'“Lined 80 mm” (project library pipe spec)'
		);
		expect(changeValueText(project, spec, { specId: 'PS9' }, SI_UNITS)).toBe(
			'project library pipe spec PS9 (not in the library)'
		);
		const resistance: Override = {
			kind: 'component',
			componentId: 'V1',
			field: 'resistance',
			value: { kind: 'library', id: 'RS2' }
		};
		expect(changeValueText(project, resistance, resistance.value, SI_UNITS)).toBe(
			'“Elbow (K)” (project library, K 0.3 at 90 mm)'
		);
		expect(changeValueText(project, resistance, { kind: 'Cv', value: 120 }, SI_UNITS)).toBe(
			'Cv 120'
		);
		expect(changeValueText(project, resistance, null, SI_UNITS)).toBe('Default');
	});
});

describe('editing in a scenario', () => {
	it("records a pipe switched to a spec, or to its own values, as that pipe's spec change", () => {
		const base = withScenario();
		const switched = editIn(
			base,
			(draft) =>
				applyPipeSpec(draft, 'PS2', { kind: 'pipe', connectionId: 'L2', pipeIndex: 0 }).project
		);
		expect(switched.scenarios![0]!.overrides).toEqual([
			{ kind: 'pipe', connectionId: 'L2', pipeIndex: 0, field: 'spec', value: { specId: 'PS2' } }
		]);
		// The base is unchanged; switching back to the base's value removes the change.
		expect(switched.connections[1]!.piping.pipes[0]!.specId).toBeUndefined();
		const back = editIn(switched, (draft) => {
			draft.connections[1]!.piping.pipes[0] = {
				materialId: 'carbon_steel',
				schedule: '40',
				nominalSize: 0.1016,
				length: 10
			};
		});
		expect(back.scenarios![0]!.overrides).toEqual([]);
	});

	it('records "every pipe of the same size" as one spec change per pipe', () => {
		const base = withScenario();
		const edited = editIn(
			base,
			(draft) =>
				applyPipeSpec(draft, 'PS2', { kind: 'same', connectionId: 'L2', pipeIndex: 0 }).project
		);
		expect(edited.scenarios![0]!.overrides!.map((o) => [o.kind, o.field, o.value])).toEqual([
			['pipe', 'spec', { specId: 'PS2' }],
			['pipe', 'spec', { specId: 'PS2' }]
		]);
	});

	it('records a valve pointed at an entry as its resistance change', () => {
		const base = withScenario();
		const edited = editIn(base, (draft) =>
			setValveResistance(draft, 'V1', { kind: 'library', id: 'RS2' })
		);
		expect(edited.scenarios![0]!.overrides).toEqual([
			{
				kind: 'component',
				componentId: 'V1',
				field: 'resistance',
				value: { kind: 'library', id: 'RS2' }
			}
		]);
		expect(valueOf(base, V1, 'resistance')).toEqual({ kind: 'library', id: 'RS1' });
	});

	it('refuses a fitting pointed at an entry: fittings are not on the allow-list', () => {
		const base = withScenario();
		const fitting = scenarioEdit(base, 'S1', (draft) => {
			draft.connections[0]!.piping.fittings[0]!.resistanceId = 'RS1';
		});
		expect(fitting).toMatchObject({ ok: false, reason: 'refused' });
		expect(valueOf(base, L2, 'spec')).toEqual({
			materialId: 'carbon_steel',
			schedule: '40',
			nominalSize: 0.1016
		});
	});
});

describe("editing the library's values in a scenario (proposal library-scenarios.md §4)", () => {
	const PS1 = { kind: 'pipeSpec', specId: 'PS1' } as const;
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;
	const RS2 = { kind: 'resistanceEntry', resistanceId: 'RS2' } as const;
	const spec = (project: Project, id: string) => project.pipeLibrary!.find((e) => e.id === id)!;
	const entry = (project: Project, id: string) =>
		project.resistanceLibrary!.find((e) => e.id === id)!;

	it("records a spec's bore and roughness as entry changes, and a value back at the base removes it", () => {
		const base = withScenario();
		const changed = editIn(base, (draft) =>
			setPipeSpec(draft, { ...spec(draft, 'PS1'), innerDiameter: 0.12, roughness: 3e-5 })
		);
		expect(changed.scenarios![0]!.overrides).toEqual([
			{ kind: 'pipeSpec', specId: 'PS1', field: 'innerDiameter', value: 0.12 },
			{ kind: 'pipeSpec', specId: 'PS1', field: 'roughness', value: 3e-5 }
		]);
		// The base is untouched: the library is the base's, the change the scenario's.
		expect(spec(changed, 'PS1').innerDiameter).toBe(0.1);
		expect(valueOf(applyScenario(changed, 'S1').project, PS1, 'innerDiameter')).toBe(0.12);
		const back = editIn(deepFreeze(changed), (draft) =>
			setPipeSpec(draft, { ...spec(draft, 'PS1'), innerDiameter: 0.1 })
		);
		expect(back.scenarios![0]!.overrides).toEqual([
			{ kind: 'pipeSpec', specId: 'PS1', field: 'roughness', value: 3e-5 }
		]);
	});

	it("records a blank roughness as a change to null (the material's cited one)", () => {
		const project = libraryProject();
		project.pipeLibrary![0]!.roughness = 4e-5;
		const base = deepFreeze(withScenarios(project, [{ id: 'S1', name: 'Winter', overrides: [] }]));
		const changed = editIn(base, (draft) => {
			const { roughness: _drop, ...rest } = spec(draft, 'PS1');
			void _drop;
			return setPipeSpec(draft, rest);
		});
		expect(changed.scenarios![0]!.overrides).toEqual([
			{ kind: 'pipeSpec', specId: 'PS1', field: 'roughness', value: null }
		]);
	});

	it("records an entry's value of its kind as a value change, and a new kind as its coefficient", () => {
		const base = withScenario();
		const value = editIn(base, (draft) =>
			setResistanceSpec(draft, { ...entry(draft, 'RS1'), value: 750 })
		);
		expect(value.scenarios![0]!.overrides).toEqual([
			{ kind: 'resistanceEntry', resistanceId: 'RS1', field: 'value', value: 750 }
		]);
		// A new kind is the whole coefficient, which takes the place of the value change.
		const kind = editIn(deepFreeze(value), (draft) =>
			setResistanceSpec(draft, { ...entry(draft, 'RS1'), kind: 'Kv', value: 650 })
		);
		expect(kind.scenarios![0]!.overrides).toEqual([
			{
				kind: 'resistanceEntry',
				resistanceId: 'RS1',
				field: 'coefficient',
				value: { kind: 'Kv', value: 650 }
			}
		]);
		// A K's bore is part of its coefficient too.
		const bore = editIn(base, (draft) =>
			setResistanceSpec(draft, { ...entry(draft, 'RS2'), referenceDiameter: 0.1 })
		);
		expect(bore.scenarios![0]!.overrides).toEqual([
			{
				kind: 'resistanceEntry',
				resistanceId: 'RS2',
				field: 'coefficient',
				value: { kind: 'K', value: 0.3, referenceDiameter: 0.1 }
			}
		]);
		expect(valueOf(applyScenario(bore, 'S1').project, RS2, 'coefficient')).toEqual({
			kind: 'K',
			value: 0.3,
			referenceDiameter: 0.1
		});
		// Back at the base's coefficient: no change at all.
		const back = editIn(deepFreeze(kind), (draft) =>
			setResistanceSpec(draft, { ...entry(draft, 'RS1'), kind: 'Cv', value: 900 })
		);
		expect(back.scenarios![0]!.overrides).toEqual([]);
		expect(valueOf(base, RS1, 'value')).toBe(900);
	});

	it("refuses an entry's name, source or other values, a new entry and a deleted one", () => {
		const base = withScenario();
		const refused = (change: (draft: Project) => Project | void) =>
			expect(scenarioEdit(base, 'S1', change)).toMatchObject({ ok: false, reason: 'refused' });
		refused((draft) => setPipeSpec(draft, { ...spec(draft, 'PS1'), name: 'Other' }));
		refused((draft) => setPipeSpec(draft, { ...spec(draft, 'PS2'), outerDiameter: 0.095 }));
		refused((draft) => setPipeSpec(draft, { ...spec(draft, 'PS2'), materialId: 'carbon_steel' }));
		refused((draft) => setResistanceSpec(draft, { ...entry(draft, 'RS1'), source: 'other' }));
		refused((draft) =>
			setResistanceSpec(draft, { id: 'RS3', name: 'New', source: 's', kind: 'Cv', value: 1 })
		);
		refused((draft) => {
			draft.resistanceLibrary = draft.resistanceLibrary!.slice(1);
		});
	});
});

describe("a base edit of an entry's kind (the rule of an equipment item's Cv and Kv)", () => {
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;
	const RS2 = { kind: 'resistanceEntry', resistanceId: 'RS2' } as const;
	const value = (target: typeof RS1 | typeof RS2, x: number): Override => ({
		...target,
		field: 'value',
		value: x
	});
	/** `before` with the entry `id` edited in the base, and the scenarios' changes carried. */
	function editBase(before: Project, id: string, coefficient: Record<string, unknown>) {
		const next = structuredClone(before);
		const list = next.resistanceLibrary!;
		const at = list.findIndex((e) => e.id === id);
		const { kind: _k, value: _v, referenceDiameter: _d, ...rest } = list[at]!;
		void [_k, _v, _d];
		list[at] = { ...rest, ...coefficient } as (typeof list)[number];
		return carryChanges(before, trackPipes(before, structuredClone(before)), next);
	}

	it('removes the value changes of the old kind, which the new kind would misread, and says so', () => {
		// RS1 is Cv 900; the scenario sets 750, a Cv. Read as a K it would be a K of 750.
		const before = withScenario([value(RS1, 750), value(RS2, 0.4)]);
		const carried = editBase(before, 'RS1', { kind: 'K', value: 0.3, referenceDiameter: 0.09 });
		expect(carried.project.scenarios![0]!.overrides).toEqual([value(RS2, 0.4)]);
		expect(carried.notes).toEqual([
			'The Cv changes of resistance entry RS1 “Gate, open” in Winter were removed: it is a K now, and a Cv is not a K.'
		]);
		expect(valueOf(applyScenario(carried.project, 'S1').project, RS1, 'coefficient')).toEqual({
			kind: 'K',
			value: 0.3,
			referenceDiameter: 0.09
		});
	});

	it('does so between any two kinds, and names every scenario that held one', () => {
		const two = deepFreeze(
			withScenarios(libraryProject(), [
				{ id: 'S1', name: 'Winter', overrides: [value(RS1, 750)] },
				{ id: 'S2', name: 'Summer', overrides: [value(RS1, 800)] },
				{ id: 'S3', name: 'Other', overrides: [value(RS2, 0.4)] }
			])
		);
		const kv = editBase(two, 'RS1', { kind: 'Kv', value: 780 });
		expect(kv.project.scenarios!.map((s) => s.overrides)).toEqual([[], [], [value(RS2, 0.4)]]);
		expect(kv.notes).toEqual([
			'The Cv changes of resistance entry RS1 “Gate, open” in Winter and Summer were removed: it is a Kv now, and a Cv is not a Kv.'
		]);
		const cv = editBase(two, 'RS2', { kind: 'Cv', value: 400 });
		expect(cv.project.scenarios![2]!.overrides).toEqual([]);
		expect(cv.notes).toEqual([
			'The K changes of resistance entry RS2 “Elbow (K)” in Other were removed: it is a Cv now, and a K is not a Cv.'
		]);
	});

	it("keeps a scenario's whole coefficient, which holds its own kind, and any change of the same kind", () => {
		const whole: Override = {
			...RS1,
			field: 'coefficient',
			value: { kind: 'Kv', value: 650 }
		};
		const own = withScenario([whole]);
		const kept = editBase(own, 'RS1', { kind: 'K', value: 0.3, referenceDiameter: 0.09 });
		expect(kept.project.scenarios![0]!.overrides).toEqual([whole]);
		expect(kept.notes).toEqual([]);
		// A new value, or a K's new bore, is still the kind the change was made in.
		const before = withScenario([value(RS1, 750), value(RS2, 0.4)]);
		const same = editBase(before, 'RS1', { kind: 'Cv', value: 950 });
		expect(same.project.scenarios![0]!.overrides).toEqual([value(RS1, 750), value(RS2, 0.4)]);
		const bore = editBase(before, 'RS2', { kind: 'K', value: 0.3, referenceDiameter: 0.1 });
		expect(bore.project.scenarios![0]!.overrides).toEqual([value(RS1, 750), value(RS2, 0.4)]);
		expect([...same.notes, ...bore.notes]).toEqual([]);
	});
});

describe('rules on the changes of an entry', () => {
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;
	const whole: Override = { ...RS1, field: 'coefficient', value: { kind: 'Kv', value: 650 } };
	const part: Override = { ...RS1, field: 'value', value: 750 };

	it('finds a coefficient and a value of one entry, in either order, as the API does', () => {
		expect(overlappingChanges([whole, part])).toEqual([{ first: 0, second: 1, part: true }]);
		expect(overlappingChanges([part, whole])).toEqual([{ first: 0, second: 1, part: true }]);
		expect(overlappingChanges([whole, { ...part, resistanceId: 'RS2' }])).toEqual([]);
		// A spec's two values are no parts of each other.
		const spec = { kind: 'pipeSpec', specId: 'PS1' } as const;
		expect(
			overlappingChanges([
				{ ...spec, field: 'innerDiameter', value: 0.1 },
				{ ...spec, field: 'roughness', value: 1e-5 }
			])
		).toEqual([]);
	});

	it('keeps the id of a deleted entry a scenario still changes from a new entry', () => {
		const orphaned = withScenario([
			{ ...RS1, resistanceId: 'RS3', field: 'value', value: 750 },
			{ kind: 'pipeSpec', specId: 'PS3', field: 'innerDiameter', value: 0.1 }
		]);
		expect(newResistanceId(orphaned)).toBe('RS4');
		expect(newPipeSpecId(orphaned)).toBe('PS4');
		expect([newResistanceId(libraryProject()), newPipeSpecId(libraryProject())]).toEqual([
			'RS3',
			'PS3'
		]);
	});
});
