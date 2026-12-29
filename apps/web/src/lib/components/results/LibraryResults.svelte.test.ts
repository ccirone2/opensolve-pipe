/**
 * The project library in the results (CLAUDE.md D22; proposal project-library.md §4.3, §6.2,
 * §6.4): a valve's Crane default K outside its table says to enter the manufacturer's coefficient
 * and offers "Enter a datasheet value", which shows the valve's resistance in Build; a trace's
 * note naming a library entry links to it in the library, whose card offers Use in goal seek. The solve results are made-up test
 * inputs (testing/results.ts); the API is replaced by fakes.
 */
import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it, vi } from 'vitest';
import { TopologyError, ValidationError, type ApiError } from '$lib/api/client';
import type { Override, Project, SolvedState } from '$lib/api/types';
import WorkspaceView from '$lib/components/workspace/Workspace.svelte';
import { flag, pumpTransferSolved, response, SAMPLE_TRACE } from '$lib/testing/results';
import { testWorkspace } from '$lib/testing/workspace';
import { pumpTransferExample } from '$lib/utils/examples';
import { VALVE_LIBRARY_ADVICE } from '$lib/utils/flag-text';

const results = () => within(screen.getByRole('region', { name: 'Results' }));

/** The pump transfer example with its valve on a Cv entry of the library (test inputs). */
function withEntry(): Project {
	const project = pumpTransferExample();
	project.resistanceLibrary = [
		{ id: 'RS1', name: 'Gate, open', source: 'test input: a made-up Cv', kind: 'Cv', value: 250 }
	];
	return project;
}

async function solveWith(solved: SolvedState, project: Project) {
	const solve = vi.fn(() => Promise.resolve(response(solved)));
	const ws = testWorkspace(project, { solver: { solve } });
	render(WorkspaceView, { workspace: ws });
	await ws.solve();
	await results().findByRole('heading', { name: 'Converged' });
	return ws;
}

describe('the project library in the results', () => {
	it("a valve's Crane default out of its table offers to enter a datasheet value", async () => {
		const outOfTable = flag({
			code: 'CORRELATION_OUT_OF_RANGE',
			severity: 'warning',
			message: "valve 'V1': made-up reason",
			componentId: 'V1',
			details: { referenceDiameter: 0.7366 }
		});
		const ws = await solveWith(pumpTransferSolved({ flags: [outOfTable] }), withEntry());
		const flags = within(results().getByRole('region', { name: /^Flags/ }));
		expect(
			flags.getByRole('button', { name: /^Show Discharge isolation valve:/ })
		).toHaveTextContent(VALVE_LIBRARY_ADVICE);
		await fireEvent.click(
			flags.getByRole('button', { name: 'Enter a datasheet value for Discharge isolation valve' })
		);
		await tick();
		expect(ws.pane).toBe('build');
		expect(ws.nav.current?.id).toBe('V1');
		const resistance = screen.getByRole('combobox', { name: 'Resistance given as' });
		expect(resistance).toHaveFocus();
		expect(within(resistance).getByRole('option', { name: /^“Gate, open”/ })).toBeInTheDocument();
	});

	it('no datasheet action for a flag that is not on a valve default', async () => {
		const laminar = flag({
			code: 'CORRELATION_OUT_OF_RANGE',
			severity: 'warning',
			message: "valve 'V1': made-up laminar flow",
			componentId: 'V1',
			details: { reynoldsNumber: 900 }
		});
		await solveWith(pumpTransferSolved({ flags: [laminar] }), withEntry());
		expect(results().queryByRole('button', { name: /^Enter a datasheet value/ })).toBeNull();
	});

	it("a trace's mention of an entry opens it in the library", async () => {
		const project = withEntry();
		const valve = project.components.find((c) => c.id === 'V1');
		if (valve?.type === 'valve') valve.resistance = { kind: 'library', id: 'RS1' };
		const note =
			'Resistance: project library resistance "Gate, open" (RS1): test input: a made-up Cv';
		const solved = pumpTransferSolved();
		solved.trace = {
			...solved.trace,
			elements: { V1: { ...SAMPLE_TRACE, elementId: 'V1', elementType: 'valve', notes: [note] } }
		};
		const ws = await solveWith(solved, project);
		ws.inspect({ kind: 'component', id: 'V1' });
		await tick();
		const link = await screen.findByRole('button', {
			name: 'project library resistance "Gate, open" (RS1)'
		});
		expect(link.closest('li')).toHaveTextContent(note);
		await fireEvent.click(link);
		const dialog = within(await screen.findByRole('dialog', { name: 'Project library' }));
		expect(dialog.getByRole('tab', { name: 'Resistances (1)' })).toHaveAttribute(
			'aria-selected',
			'true'
		);
		await tick();
		expect(dialog.getByRole('heading', { name: /^Gate, open/ })).toHaveFocus();

		// Use in goal seek on the entry (proposal library-scenarios.md §11): the library closes and
		// goal seek's New variable form opens on the entry, its one value chosen.
		await fireEvent.click(dialog.getByRole('button', { name: 'Use Gate, open in goal seek' }));
		expect(screen.queryByRole('dialog', { name: 'Project library' })).toBeNull();
		const seek = within(await screen.findByRole('dialog', { name: 'Goal seek' }));
		const form = within(seek.getByRole('group', { name: 'New variable' }));
		const element = form.getByRole('combobox', { name: 'Element' }) as HTMLSelectElement;
		expect(element.selectedOptions[0]?.textContent).toBe('Resistance entry RS1 “Gate, open”');
		expect(form.getByRole('radio', { name: 'Cv' })).toBeChecked();
		await fireEvent.click(form.getByRole('button', { name: 'Add variable' }));
		expect(ws.goalSeekSetup.variables).toMatchObject([
			{ target: { kind: 'resistanceEntry', resistanceId: 'RS1' }, field: 'value' }
		]);
		expect(ws.goalSeekVariablePrefill).toBeNull();
	});

	it('offers Use in goal seek only on an entry an element uses', async () => {
		// The API refuses a goal seek on an entry nothing uses: no button there.
		const ws = await solveWith(pumpTransferSolved(), withEntry());
		ws.openLibrary({ list: 'resistance' });
		const dialog = within(await screen.findByRole('dialog', { name: 'Project library' }));
		expect(dialog.getByText('Not used.')).toBeInTheDocument();
		expect(dialog.queryByRole('button', { name: /in goal seek$/ })).toBeNull();
	});

	it("marks the elements that use an entry the scenario changed, and lists the entry's change", async () => {
		const project = withEntry();
		const valve = project.components.find((c) => c.id === 'V1');
		if (valve?.type === 'valve') valve.resistance = { kind: 'library', id: 'RS1' };
		const change = {
			kind: 'resistanceEntry',
			resistanceId: 'RS1',
			field: 'value',
			value: 200
		} as const;
		project.scenarios = [{ id: 'S1', name: 'Winter', overrides: [change] }];
		const scenario = {
			id: 'S1',
			name: 'Winter',
			description: '',
			overrides: [
				{
					index: 0,
					override: change,
					state: 'applied',
					value: 200,
					baseValue: 250,
					unit: '',
					message: ''
				}
			]
		} as never;
		const ws = testWorkspace(project, {
			solver: { solve: vi.fn(() => Promise.resolve(response(pumpTransferSolved(), { scenario }))) }
		});
		render(WorkspaceView, { workspace: ws });
		ws.setCase('S1');
		await ws.solve();
		await fireEvent.click(await results().findByRole('tab', { name: /^Valves/ }));
		const row = results().getByRole('row', { name: /Discharge isolation valve/ });
		expect(row).toHaveTextContent('changed');
		ws.inspect({ kind: 'component', id: 'V1' });
		const block = await screen.findByRole('region', { name: 'Changed by this scenario' });
		expect(block).toHaveTextContent(
			'Resistance entry RS1 “Gate, open” · Cv: Cv 200 (base: Cv 250)'
		);
		// An element that does not use the entry has none.
		ws.inspect({ kind: 'component', id: 'R1' });
		await tick();
		expect(screen.queryByRole('region', { name: 'Changed by this scenario' })).toBeNull();
	});

	/** Winter with changes of two entries, one refused by the server as `error` says. */
	async function refused(error: () => ApiError, overrides: Override[]) {
		const project = withEntry();
		const valve = project.components.find((c) => c.id === 'V1');
		if (valve?.type === 'valve') valve.resistance = { kind: 'library', id: 'RS1' };
		project.resistanceLibrary!.push({
			id: 'RS2',
			name: 'Strainer',
			source: 'test input: a made-up Cv',
			kind: 'Cv',
			value: 90
		});
		project.scenarios = [{ id: 'S1', name: 'Winter', overrides }];
		const ws = testWorkspace(project, { solver: { solve: vi.fn(() => Promise.reject(error())) } });
		render(WorkspaceView, { workspace: ws });
		ws.setCase('S1');
		await ws.solve();
		await tick();
		return ws;
	}
	const cv = (resistanceId: string, value: number): Override => ({
		kind: 'resistanceEntry',
		resistanceId,
		field: 'value',
		value
	});

	it("Reset to base of an entry's refused value keeps the other entries' changes, and Show opens it", async () => {
		const ws = await refused(
			() =>
				new ValidationError(
					'made-up',
					['body.project.scenarios.0.overrides.0.value: made-up reason'],
					400
				),
			[cv('RS1', 200), cv('RS2', 80)]
		);
		await fireEvent.click(results().getByRole('button', { name: 'Show' }));
		expect(ws.libraryFocus).toEqual({ list: 'resistance', show: 'RS1' });
		ws.closeLibrary();
		await tick();
		await fireEvent.click(results().getByRole('button', { name: 'Reset to base' }));
		expect(ws.store.project.scenarios![0]!.overrides).toEqual([cv('RS2', 80)]);
	});

	it('a topology issue of an element offers the reset of the entry it uses, and of no other', async () => {
		const ws = await refused(
			() =>
				new TopologyError('made-up', [
					{
						code: 'VALVE_RESISTANCE_OUT_OF_RANGE',
						message: "valve 'V1': made-up reason",
						componentIds: ['V1'],
						connectionIds: [],
						portIds: []
					} as never
				]),
			[cv('RS2', 80), cv('RS1', 1e-200)]
		);
		expect(results().getByText(/^Set by this scenario:/)).toHaveTextContent(
			'Set by this scenario: Resistance entry RS1 “Gate, open” · Cv.'
		);
		await fireEvent.click(results().getByRole('button', { name: 'Reset to base' }));
		expect(ws.store.project.scenarios![0]!.overrides).toEqual([cv('RS2', 80)]);
	});
});
