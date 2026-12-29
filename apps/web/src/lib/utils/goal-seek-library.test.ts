/**
 * Goal seek on a valve that takes its resistance from the project library (CLAUDE.md D22,
 * proposal project-library.md §5.2): the search starts at the entry's value when it is of the
 * variable's kind (a K on the valve's inlet bore, K₀ (D/d₀)⁴), the middle of the bounds otherwise,
 * and the values found are the valve's own coefficient. The shared fixture's library cases
 * (goal-seek-cases.json, by the API's real trial builder) are checked in goal-seek.test.ts with
 * every other case. Made-up test inputs.
 */
import { describe, expect, it } from 'vitest';
import type { Override, Project } from '../api/types';
import { deepFreeze, libraryProject } from '../testing/helpers';
import { TEST_LIBRARY } from '../testing/library';
import {
	applyToCase,
	caseValueText,
	defaultBounds,
	draftsOf,
	entryStart,
	foundValueTexts,
	keptByScenarios,
	reservedIds,
	runProblems,
	variableBounds,
	variableLapse,
	newVariable,
	nowText,
	toRequest,
	variableChoices,
	variableLabel,
	variableValue,
	variableView,
	withCaseKind,
	type VariableDraft
} from './goal-seek';
import { setResistanceSpec, type PipeSizeLookup } from './project-library';
import { caseProject, withScenarios } from './scenarios';
import { SI_UNITS } from './units';

/** The pipe library of TEST_LIBRARY (carbon steel Sch 40 at NPS 3, 4 and 6). */
const sizes: PipeSizeLookup = {
	size: (materialId, schedule, nominal) =>
		TEST_LIBRARY.materials
			.find((m) => m.id === materialId)
			?.schedules.find((s) => s.id === schedule)
			?.sizes.find((s) => nominal != null && Math.abs(s.nominalSize - nominal) < 1e-9)
};

const V1 = { kind: 'component', componentId: 'V1' } as const;

/** The test project with V1's inlet pipe (L1's last) of spec PS1 (D = 0.1 m), on entry `entry`. */
function onEntry(entry: string, specInlet = true): Project {
	const project = libraryProject();
	if (specInlet) project.connections[0]!.piping.pipes[1] = { specId: 'PS1', length: 12 };
	const valve = project.components.find((c) => c.id === 'V1')!;
	if (valve.type === 'valve') valve.resistance = { kind: 'library', id: entry };
	return deepFreeze(project);
}

function draft(project: Project, coefficient: 'K' | 'Cv' | 'Kv'): VariableDraft {
	return newVariable(project, { target: V1, field: 'resistance', coefficient });
}

describe('the start of a resistance from an entry', () => {
	it("is the entry's Cv or Kv, of the variable's kind", () => {
		const project = onEntry('RS1');
		expect(variableChoices(project).find((c) => c.field === 'resistance')?.coefficient).toBe('Cv');
		expect(variableValue(project, { target: V1, field: 'resistance', coefficient: 'Cv' })).toBe(
			900
		);
		expect(
			variableValue(project, { target: V1, field: 'resistance', coefficient: 'K' })
		).toBeNull();
		expect(defaultBounds(project, { target: V1, field: 'resistance', coefficient: 'Cv' })).toEqual({
			lower: 9,
			upper: 90000
		});
	});

	it("is a K entry's K on the valve's inlet bore, K₀ (D/d₀)⁴", () => {
		const project = onEntry('RS2');
		expect(variableChoices(project).find((c) => c.field === 'resistance')?.coefficient).toBe('K');
		// RS2: K₀ = 0.3 at d₀ = 0.09 m; V1's inlet pipe is spec PS1, D = 0.1 m.
		const k = 0.3 * (0.1 / 0.09) ** 4;
		expect(entryStart(project, { target: V1, field: 'resistance', coefficient: 'K' })).toBe(k);
		expect(entryStart(project, { target: V1, field: 'resistance', coefficient: 'Cv' })).toBeNull();
	});

	it("falls back to the current solve's K where the browser does not know the bore", () => {
		const project = onEntry('RS2', false);
		const variable = { target: V1, field: 'resistance', coefficient: 'K' as const };
		expect(entryStart(project, variable)).toBeNull();
		expect(entryStart(project, variable, { kOpen: 0.42 })).toBe(0.42);
		expect(variableValue(project, variable, { kOpen: 0.42 })).toBe(0.42);
		// Never an out-of-date solve's: the entry or the inlet pipe may have changed since.
		expect(entryStart(project, variable, { kOpen: 0.42, kOpenStale: true })).toBeNull();
		expect(variableValue(project, variable, { kOpen: 0.42, kOpenStale: true })).toBeNull();
	});

	it('takes the bore of a library inlet pipe from the pipe library, as the server does', () => {
		// V1's inlet pipe is carbon steel NPS 4 Sch 40 (D = 0.10226 m in TEST_LIBRARY), no override.
		const solved = onEntry('RS2', false);
		const variable = { target: V1, field: 'resistance', coefficient: 'K' as const };
		const kSolved = 0.3 * (0.10226 / 0.09) ** 4; // the solve's kOpen, 0.500005
		expect(entryStart(solved, variable, { sizes })).toBe(kSolved);
		// The entry is edited to K₀ = 3 after the solve: the results are out of date, and the start
		// is the new K on the same bore (the API's), never the solve's.
		const edited = deepFreeze(
			setResistanceSpec(solved, { ...solved.resistanceLibrary![1]!, value: 3 })
		);
		const k = 3 * (0.10226 / 0.09) ** 4;
		const stale = { kOpen: kSolved, kOpenStale: true, sizes };
		expect(entryStart(edited, variable, stale)).toBe(k);
		expect(nowText(edited, draft(edited, 'K'), { prefs: SI_UNITS, ...stale })).toBe(
			"Now “Elbow (K)” (project library, K 3 at 90 mm); the search starts at its K on this valve's inlet pipe, 5.00005; a value found is the valve's own K, in place of the entry"
		);
		expect(newVariable(edited, variable, stale).defaults).toEqual({
			lower: k / 100,
			upper: 100 * k
		});
		// Before the pipe library loads, an out-of-date K is not shown nor used for the bounds.
		const loading = { kOpen: kSolved, kOpenStale: true };
		expect(nowText(edited, draft(edited, 'K'), { prefs: SI_UNITS, ...loading })).toContain(
			"the search starts at its K on this valve's inlet pipe (solve to see it)"
		);
		expect(newVariable(edited, variable, loading).defaults).toEqual({ lower: 0.01, upper: 100 });
	});

	it('is said with the entry in "Now", and that a value found replaces it', () => {
		const cv = onEntry('RS1');
		expect(nowText(cv, draft(cv, 'Cv'), { prefs: SI_UNITS })).toBe(
			"Now “Gate, open” (project library, Cv 900); a value found is the valve's own Cv, in place of the entry"
		);
		expect(nowText(cv, draft(cv, 'K'), { prefs: SI_UNITS })).toBe(
			"Now “Gate, open” (project library, Cv 900); the search starts at the middle of the bounds (it varies K); a value found is the valve's own K, in place of the entry"
		);
		const k = onEntry('RS2');
		expect(nowText(k, draft(k, 'K'), { prefs: SI_UNITS })).toBe(
			"Now “Elbow (K)” (project library, K 0.3 at 90 mm); the search starts at its K on this valve's inlet pipe, 0.457247; a value found is the valve's own K, in place of the entry"
		);
		const unknown = onEntry('RS2', false);
		expect(nowText(unknown, draft(unknown, 'K'), { prefs: SI_UNITS })).toContain(
			"the search starts at its K on this valve's inlet pipe (solve to see it)"
		);
	});
});

describe('applying a value found', () => {
	const override: Override = {
		kind: 'component',
		componentId: 'V1',
		field: 'resistance',
		value: { kind: 'Cv', value: 1234.5678 }
	};

	it('writes the inline coefficient in place of the reference, in the base', () => {
		const project = onEntry('RS1');
		const next = applyToCase(project, null, [override]);
		expect(next.components.find((c) => c.id === 'V1')).toMatchObject({
			resistance: { kind: 'Cv', value: 1234.5678 }
		});
		// The entry stays in the library (another element may use it).
		expect(next.resistanceLibrary).toEqual(project.resistanceLibrary);
	});

	it('upserts it as the scenario change it ran on', () => {
		const project = deepFreeze(
			withScenarios(onEntry('RS1'), [
				{
					id: 'S1',
					name: 'Winter',
					overrides: [
						{
							kind: 'component',
							componentId: 'V1',
							field: 'resistance',
							value: { kind: 'library', id: 'RS2' }
						}
					]
				}
			])
		);
		const next = applyToCase(project, 'S1', [override]);
		expect(next.scenarios![0]!.overrides).toEqual([override]);
		expect(next.components.find((c) => c.id === 'V1')).toMatchObject({
			resistance: { kind: 'library', id: 'RS1' }
		});
	});

	it("names the case's entry in the result's case value", () => {
		const project = onEntry('RS1');
		const text = caseValueText(
			{ labels: project, sent: project, prefs: SI_UNITS, caseWords: 'the base case' },
			{
				index: 0,
				variable: {
					kind: 'component',
					componentId: 'V1',
					field: 'resistance',
					coefficient: 'Cv',
					lower: 10,
					upper: 5000
				},
				value: 1234.5678,
				caseValue: { kind: 'library', id: 'RS1' },
				override
			} as never
		);
		expect(text).toBe('“Gate, open” (project library, Cv 900)');
	});
});

/**
 * A project library entry as the variable itself (proposal library-scenarios.md §3, web slice 3):
 * a spec's bore or roughness, an entry's value, offered for the entries an element uses, with
 * default bounds, sent and read back as the API's library variables, and applied as an entry change.
 */
describe('an entry as the variable', () => {
	const PS1 = { kind: 'pipeSpec', specId: 'PS1' } as const;
	const PS2 = { kind: 'pipeSpec', specId: 'PS2' } as const;
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;

	it('is offered under Project library for each entry an element uses', () => {
		const project = libraryProject();
		// PS2 is used by no element: no choice (the API refuses it).
		project.pipeLibrary = [
			...project.pipeLibrary!,
			{ ...project.pipeLibrary![1]!, id: 'PS3', name: 'Unused' }
		];
		const library = variableChoices(project).filter((c) => c.group === 'library');
		expect(library.map((c) => [c.label, c.field])).toEqual([
			['Pipe spec PS1 “NPS 4 measured” · Inner diameter', 'innerDiameter'],
			['Pipe spec PS1 “NPS 4 measured” · Roughness', 'roughness'],
			['Resistance entry RS1 “Gate, open” · Cv', 'value'],
			['Resistance entry RS2 “Elbow (K)” · K', 'value']
		]);
		expect(library.some((c) => c.target.kind === 'pipeSpec' && c.target.specId === 'PS3')).toBe(
			false
		);
	});

	it('takes default bounds from the case: a bore halved and doubled, a value a factor of 100', () => {
		const project = libraryProject();
		expect(newVariable(project, { target: PS1, field: 'innerDiameter' })).toMatchObject({
			lower: 0.05,
			upper: 0.2
		});
		expect(newVariable(project, { target: RS1, field: 'value' })).toMatchObject({
			lower: 9,
			upper: 90000
		});
		// A custom spec's roughness, a factor of 10; a spec with none: the material's, unknown here.
		expect(newVariable(project, { target: PS2, field: 'roughness' })).toMatchObject({
			lower: 1.5e-7,
			upper: 1.5e-5
		});
		const blank = newVariable(project, { target: PS1, field: 'roughness' });
		expect(blank).toMatchObject({ lower: 1e-6, upper: 1e-3 });
		expect(blank.lower).toBeGreaterThan(0);
		expect(nowText(project, blank, { prefs: SI_UNITS })).toBe(
			"Now the material's cited roughness at this bore (computed when solving); the search starts at the roughness its pipes take"
		);
	});

	it("is sent as the API's library variable and read back the same", () => {
		const project = libraryProject();
		const spec = newVariable(project, { target: PS1, field: 'innerDiameter' });
		const entry = newVariable(project, { target: RS1, field: 'value' });
		const request = toRequest({ goals: [], variables: [spec, entry] }, project, null);
		expect(request.variables).toEqual([
			{ kind: 'pipeSpec', specId: 'PS1', field: 'innerDiameter', lower: 0.05, upper: 0.2 },
			{ kind: 'resistanceEntry', resistanceId: 'RS1', field: 'value', lower: 9, upper: 90000 }
		]);
		const back = draftsOf(request).variables;
		expect(back.map((v) => [v.target, v.field])).toEqual([
			[PS1, 'innerDiameter'],
			[RS1, 'value']
		]);
	});

	it('applies a value found as the entry change, in the base or the scenario it ran on', () => {
		const found: Override = {
			kind: 'resistanceEntry',
			resistanceId: 'RS1',
			field: 'value',
			value: 640
		};
		const base = deepFreeze(libraryProject());
		expect(applyToCase(base, null, [found]).resistanceLibrary![0]).toMatchObject({
			kind: 'Cv',
			value: 640
		});
		const project = deepFreeze(withScenarios(libraryProject(), [{ id: 'S1', name: 'Winter' }]));
		const applied = applyToCase(project, 'S1', [found]);
		expect(applied.scenarios![0]!.overrides).toEqual([found]);
		expect(applied.resistanceLibrary![0]!.value).toBe(900);
		// A scenario's whole coefficient keeps its own when the value is applied to the base.
		const kept = withScenarios(libraryProject(), [
			{
				id: 'S1',
				name: 'Winter',
				overrides: [
					{
						kind: 'resistanceEntry',
						resistanceId: 'RS1',
						field: 'coefficient',
						value: { kind: 'Kv', value: 700 }
					}
				]
			}
		]);
		expect(keptByScenarios(kept, [found]).map((k) => k.scenarios)).toEqual([['Winter']]);
	});
});

/**
 * A scenario may give the entry another kind of coefficient (its whole coefficient changed), and the
 * search then varies that kind: the words of the run name the case's, as they do for an equipment
 * item's Cv or Kv (equipment.test.ts), never the base's.
 */
describe('an entry whose kind the scenario changes', () => {
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;
	// RS1 is Cv 900 in the base.
	const project = deepFreeze(
		withScenarios(libraryProject(), [
			{
				id: 'S1',
				name: 'Winter',
				overrides: [{ ...RS1, field: 'coefficient', value: { kind: 'Kv', value: 650 } }]
			}
		])
	);
	const context = { labels: project, sent: project, prefs: SI_UNITS };
	const variable = { ...RS1, field: 'value', lower: 65, upper: 65000 } as const;
	const result = {
		index: 0,
		variable,
		value: 700.25,
		caseValue: 650,
		override: { ...RS1, field: 'coefficient', value: { kind: 'Kv', value: 700.25 } }
	};

	it("is named and written by the case's kind in the run's views", () => {
		const winter = variableView(
			{ ...context, caseWords: 'scenario Winter', caseId: 'S1' },
			variable
		);
		expect(winter.label).toBe('Resistance entry RS1 “Gate, open” · Kv');
		expect(winter.text(700.25)).toBe('Kv 700.25');
		expect(winter.pair(65, 65000)).toEqual(['Kv 65', 'Kv 65000']);
		const base = variableView({ ...context, caseWords: 'the base case' }, variable);
		expect([base.label, base.text(700.25)]).toEqual([
			'Resistance entry RS1 “Gate, open” · Cv',
			'Cv 700.25'
		]);
		// The label names the kind once: a table's heading adds no "(Kv)" to it.
		expect([winter.unit, base.unit]).toEqual(['', '']);
	});

	it("reads the case's value in the case's kind", () => {
		const text = (caseId: string | null, caseValue: number) =>
			caseValueText({ ...context, caseWords: '', caseId }, {
				...result,
				caseValue
			} as never);
		expect(text('S1', 650)).toBe('Kv 650');
		expect(text(null, 900)).toBe('Cv 900');
	});

	it("names a setup's variable by the case shown, whatever the names project says", () => {
		const draft = { target: RS1, field: 'value' };
		expect(variableLabel(project, draft)).toBe('Resistance entry RS1 “Gate, open” · Cv');
		expect(variableLabel(project, withCaseKind(caseProject(project, 'S1'), draft))).toBe(
			'Resistance entry RS1 “Gate, open” · Kv'
		);
		// An entry the case does not hold is left as it is.
		const gone = { target: { ...RS1, resistanceId: 'RS9' }, field: 'value' };
		expect(withCaseKind(project, gone)).toBe(gone);
	});

	it("names what a scenario keeps by the scenario's own kind", () => {
		const found: Override = { ...RS1, field: 'value', value: 640 };
		const both = withScenarios(project, [
			...project.scenarios!,
			{ id: 'S2', name: 'Summer', overrides: [{ ...RS1, field: 'value', value: 800 }] }
		]);
		expect(keptByScenarios(both, [found])).toEqual([
			{ label: 'Resistance entry RS1 “Gate, open” Kv', scenarios: ['Winter'] },
			{ label: 'Resistance entry RS1 “Gate, open” Cv', scenarios: ['Summer'] }
		]);
	});

	it('says a value found once, by the kind it was found in', () => {
		const response = { result: { variables: [result] } } as never;
		expect(foundValueTexts(response, { ...context, caseId: 'S1' })).toEqual([
			'Resistance entry RS1 “Gate, open” Kv 700.25'
		]);
	});
});

describe('an entry variable the API would refuse', () => {
	const RS1 = { kind: 'resistanceEntry', resistanceId: 'RS1' } as const;
	const PS1 = { kind: 'pipeSpec', specId: 'PS1' } as const;
	const draft = (target: VariableDraft['target'], field: string, more = {}): VariableDraft => ({
		target,
		field,
		lower: 0.05,
		upper: 0.2,
		defaults: { lower: 0.05, upper: 0.2 },
		...more
	});
	/** libraryProject's elements off their entries: L1's first pipe on PS2, V1 with a Cv of its own. */
	function off(what: 'spec' | 'fitting'): Project {
		const project = structuredClone(libraryProject());
		const piping = project.connections[0]!.piping;
		if (what === 'spec') piping.pipes[0]!.specId = 'PS2';
		else piping.fittings.splice(1, 1); // RS1 is then V1's alone
		return project;
	}

	it('lapses once no element of the case uses the entry, and Run says so', () => {
		const bore = draft(PS1, 'innerDiameter');
		expect(variableLapse(libraryProject(), bore)).toBeNull();
		expect(variableLapse(off('spec'), bore)).toBe('No element of this case uses pipe spec PS1');
		const setup = { goals: [], variables: [bore] };
		const removal = 'Remove the goals and variables that no longer apply.';
		expect(runProblems(setup, off('spec'), null as never, SI_UNITS)).toContain(removal);
		expect(runProblems(setup, libraryProject(), null as never, SI_UNITS)).not.toContain(removal);
	});

	it("lapses where every user's own resistance is varied in its place", () => {
		const entry = draft(RS1, 'value');
		const own = draft({ kind: 'component', componentId: 'V1' }, 'resistance', {
			coefficient: 'Cv'
		});
		expect(variableLapse(off('fitting'), entry, [entry, own])).toBe(
			'Every element that uses resistance entry RS1 has its own resistance varied in its place'
		);
		expect(variableLapse(off('fitting'), entry, [entry])).toBeNull();
		// A fitting still uses it.
		expect(variableLapse(libraryProject(), entry, [entry, own])).toBeNull();
	});

	it('takes a lower bound of a roughness above 0 only, as published (lowerAbove)', () => {
		const rough = draft(PS1, 'roughness', { lower: 1e-6, upper: 1e-3 });
		const { lower, upper } = variableBounds(libraryProject(), rough);
		expect(lower.exclusiveMinimum).toBe(0);
		expect(upper.exclusiveMinimum).toBe(1e-6);
	});

	it('reserves the ids of the entries it names, so no new entry takes a lapsed row', () => {
		const names = { goals: [], variables: [draft(PS1, 'innerDiameter'), draft(RS1, 'value')] };
		expect(reservedIds(names)).toEqual(['PS1', 'RS1']);
	});
});
