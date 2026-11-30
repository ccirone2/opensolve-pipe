/**
 * Settings → Design checks (CLAUDE.md D19; proposal design-checks.md §5): off by default; a switch
 * per check; a preset fills its limits with the API's published values and labels them with
 * its citation; a limit typed by hand makes the source the user's; a pair out of order is
 * refused with the reason at its field; turning every check off leaves the project as it was.
 * One undo step per change. The API is replaced by fakes.
 */
import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it } from 'vitest';
import WorkspaceView from '$lib/components/workspace/Workspace.svelte';
import { testWorkspace } from '$lib/testing/workspace';
import { pumpTransferExample } from '$lib/utils/examples';
import { designCheckPresets } from '$lib/utils/model-rules';
import { withScenarios } from '$lib/utils/scenarios';
import { IMPERIAL_UNITS, SI_UNITS } from '$lib/utils/units';

async function openSettings() {
	const ws = testWorkspace(pumpTransferExample());
	render(WorkspaceView, { workspace: ws });
	await fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
	const dialog = within(await screen.findByRole('dialog', { name: 'Project settings' }));
	return { ws, dialog };
}

async function enter(field: HTMLElement, text: string) {
	field.focus();
	await fireEvent.input(field, { target: { value: text } });
	await fireEvent.keyDown(field, { key: 'Enter' });
}

describe('DesignChecksSettings', () => {
	it('is off by default, and a project without checks has no field', async () => {
		const { ws, dialog } = await openSettings();
		for (const name of ['NPSH margin', 'Pump operating region', 'Pipe velocity'])
			expect(dialog.getByRole('checkbox', { name })).not.toBeChecked();
		expect('designChecks' in ws.project.settings).toBe(false);
	});

	it('fills a check from a preset, labelled with its citation, and a typed limit is the user’s', async () => {
		const { ws, dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pump operating region' }));
		expect(ws.project.settings.designChecks).toEqual({
			operatingRegion: { source: { kind: 'user' } }
		});
		const api610 = designCheckPresets().find((p) => p.id === 'api610_por')!;
		const button = dialog.getByRole('button', { name: 'Use API 610' });
		expect(button).toHaveAccessibleDescription(api610.citation);
		await fireEvent.click(button);
		expect(ws.project.settings.designChecks?.operatingRegion).toEqual({
			preferredMin: 0.7,
			preferredMax: 1.2,
			source: { kind: 'preset', preset: 'api610_por' }
		});
		expect(dialog.getByRole('textbox', { name: /^Lowest flow, of BEP flow/ })).toHaveValue('70');
		const source = () => dialog.getByText('Source:').parentElement!;
		expect(source()).toHaveTextContent(`Source: ${api610.citation}`);
		await enter(dialog.getByRole('textbox', { name: /^Highest flow, of BEP flow/ }), '110');
		expect(ws.project.settings.designChecks?.operatingRegion).toEqual({
			preferredMin: 0.7,
			preferredMax: 1.1,
			source: { kind: 'user' }
		});
		expect(source()).toHaveTextContent('Source: your values');
	});

	it('refuses a lower limit above the upper one and says why', async () => {
		const { ws, dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pipe velocity' }));
		await enter(dialog.getByRole('textbox', { name: /^Maximum velocity/ }), '3');
		const minimum = dialog.getByRole('textbox', { name: /^Minimum velocity/ });
		await enter(minimum, '4');
		expect(ws.project.settings.designChecks?.pipeVelocity).toEqual({
			maximum: 3,
			source: { kind: 'user' }
		});
		expect(minimum).toHaveAttribute('aria-invalid', 'true');
		expect(minimum).toHaveAccessibleDescription(/Must be less than 3 m\/s\./);
		await enter(minimum, '0.5');
		expect(minimum).not.toHaveAttribute('aria-invalid');
		expect(ws.project.settings.designChecks?.pipeVelocity?.minimum).toBe(0.5);
	});

	it('drops a refusal once either end as stored changes (a preset, the other end, an undo)', async () => {
		const { ws, dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pump operating region' }));
		const highest = () => dialog.getByRole('textbox', { name: /^Highest flow, of BEP flow/ });
		const lowest = () => dialog.getByRole('textbox', { name: /^Lowest flow, of BEP flow/ });
		await enter(highest(), '100');
		await enter(lowest(), '110');
		expect(lowest()).toHaveAttribute('aria-invalid', 'true');
		// A preset that leaves nothing the refusal was about: the field shows the preset's value.
		await fireEvent.click(dialog.getByRole('button', { name: 'Use API 610' }));
		expect(lowest()).not.toHaveAttribute('aria-invalid');
		expect(lowest()).toHaveValue('70');
		// The other end moved: the refusal against its old value goes.
		await enter(lowest(), '130');
		expect(lowest()).toHaveAccessibleDescription(/Must be less than 120 %\./);
		await enter(highest(), '150');
		expect(lowest()).not.toHaveAttribute('aria-invalid');
		await enter(lowest(), '130');
		expect(ws.project.settings.designChecks?.operatingRegion?.preferredMin).toBe(1.3);
		// An undo of the other end too.
		await enter(highest(), '140');
		await enter(lowest(), '145');
		expect(lowest()).toHaveAttribute('aria-invalid', 'true');
		ws.undo();
		await tick();
		expect(lowest()).not.toHaveAttribute('aria-invalid');
		expect(lowest()).toHaveValue('130');
	});

	// proposals/open-defects.md F4: the pump curve's region ends lost the focus on their first
	// entry; these pairs, keyed on the other end as stored (undefined until set), keep it.
	it('keeps the focus in a paired limit as it is entered, changed and cleared', async () => {
		const { dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pump operating region' }));
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pipe velocity' }));
		const pairs = [
			[/^Lowest flow, of BEP flow/, '70', /^Highest flow, of BEP flow/, '120', '80'],
			[/^Minimum velocity/, '1 ft/s', /^Maximum velocity/, '10 ft/s', '2 ft/s']
		] as const;
		for (const [lowName, low, highName, high, lowAgain] of pairs) {
			for (const [name, text] of [
				[lowName, low],
				[highName, high],
				[lowName, lowAgain],
				[lowName, ''],
				[highName, '']
			] as const) {
				const field = dialog.getByRole('textbox', { name });
				await enter(field, text);
				expect(dialog.getByRole('textbox', { name })).toBe(field);
				expect(field).toHaveFocus();
				expect(field).not.toHaveAttribute('aria-invalid');
			}
		}
	});

	// loose-ends.md §4 WEB-1: each end of a pair was drawn again whenever the other end's stored
	// value changed, which dropped its "Converted from" note. The note keeps its own rule
	// (usability-entry.md §3, Shown): it goes on the field's next keystroke, on another value
	// stored in it, and on a change of the project's units, never on the other end's. The BEP
	// pair shows % and takes % alone (units.ts, fraction), so it has no note to keep; the test
	// below pins that its fields are not drawn again.
	it('keeps a limit’s “Converted from” note when the other end is stored', async () => {
		const { ws, dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pipe velocity' }));
		const minimum = () => dialog.getByRole('textbox', { name: /^Minimum velocity/ });
		const maximum = () => dialog.getByRole('textbox', { name: /^Maximum velocity/ });
		/** The note shown under a field, or null. */
		const noteOf = (field: HTMLElement) =>
			field.closest('.field')!.querySelector('[id$="-converted"]')?.textContent ?? null;
		// 3 ft/s = 0.9144 m/s and 10 ft/s = 3.048 m/s (0.3048 m to the foot).
		await enter(minimum(), '3 ft/s');
		expect(minimum()).toHaveValue('0.9144');
		expect(noteOf(minimum())).toBe('Converted from 3 ft/s.');
		await enter(maximum(), '10 ft/s');
		expect(ws.project.settings.designChecks?.pipeVelocity).toEqual({
			minimum: expect.closeTo(0.9144, 12),
			maximum: expect.closeTo(3.048, 12),
			source: { kind: 'user' }
		});
		expect(noteOf(maximum())).toBe('Converted from 10 ft/s.');
		expect(noteOf(minimum())).toBe('Converted from 3 ft/s.');
		expect(minimum()).toHaveAccessibleDescription('Converted from 3 ft/s.');
		expect(minimum()).toHaveValue('0.9144');

		// Its next keystroke drops it; the other end's note stays.
		await fireEvent.input(minimum(), { target: { value: '0.9' } });
		expect(noteOf(minimum())).toBeNull();
		expect(noteOf(maximum())).toBe('Converted from 10 ft/s.');
		// Another value stored in the field drops it: 1 ft/s = 0.3048 m/s, then a bare 3.5 m/s.
		await enter(minimum(), '1 ft/s');
		expect(noteOf(minimum())).toBe('Converted from 1 ft/s.');
		expect(noteOf(maximum())).toBe('Converted from 10 ft/s.');
		await enter(maximum(), '3.5');
		expect(noteOf(maximum())).toBeNull();
		expect(noteOf(minimum())).toBe('Converted from 1 ft/s.');
		// A change of the project's units drops it, for good.
		await enter(maximum(), '12 ft/s');
		expect(noteOf(maximum())).toBe('Converted from 12 ft/s.');
		ws.store.update((p) => {
			p.settings.units = { ...IMPERIAL_UNITS };
		}, 'use US customary units');
		await tick();
		expect(minimum()).toHaveValue('1');
		expect(noteOf(minimum())).toBeNull();
		expect(noteOf(maximum())).toBeNull();
		ws.store.update((p) => {
			p.settings.units = { ...SI_UNITS };
		}, 'use SI units');
		await tick();
		expect(noteOf(minimum())).toBeNull();
		expect(noteOf(maximum())).toBeNull();
	});

	it('still drops a velocity limit’s refusal once the other end as stored moves', async () => {
		const { ws, dialog } = await openSettings();
		await fireEvent.click(dialog.getByRole('checkbox', { name: 'Pipe velocity' }));
		const minimum = () => dialog.getByRole('textbox', { name: /^Minimum velocity/ });
		const maximum = () => dialog.getByRole('textbox', { name: /^Maximum velocity/ });
		await enter(maximum(), '3');
		await enter(minimum(), '4');
		expect(minimum()).toHaveAccessibleDescription(/Must be less than 3 m\/s\./);
		await enter(maximum(), '5');
		expect(minimum()).not.toHaveAttribute('aria-invalid');
		expect(minimum()).toHaveValue('');
		await enter(minimum(), '1');
		await enter(maximum(), '0.5');
		expect(maximum()).toHaveAccessibleDescription(/Must be greater than 1 m\/s\./);
		await enter(minimum(), '0.2');
		expect(maximum()).not.toHaveAttribute('aria-invalid');
		expect(maximum()).toHaveValue('5');
		expect(ws.project.settings.designChecks?.pipeVelocity).toEqual({
			minimum: 0.2,
			maximum: 5,
			source: { kind: 'user' }
		});
	});

	// loose-ends.md §4 WEB-1b: storing one end (as Tab does, leaving it) drew the other end again,
	// taking away the field the focus was in or going to. Every pair keeps it, the BEP pair too.
	it.each([
		[
			'Pump operating region',
			/^Lowest flow, of BEP flow/,
			'80',
			/^Highest flow, of BEP flow/,
			'120'
		],
		['Pipe velocity', /^Minimum velocity/, '1 ft/s', /^Maximum velocity/, '2']
	] as const)(
		'keeps the other end of %s, and the focus in it, as one end is stored',
		async (check, lowName, low, highName, high) => {
			const { dialog } = await openSettings();
			await fireEvent.click(dialog.getByRole('checkbox', { name: check }));
			const lowField = dialog.getByRole('textbox', { name: lowName });
			const highField = dialog.getByRole('textbox', { name: highName });
			// The low end typed in, then left for the high end: the browser reports the change.
			lowField.focus();
			await fireEvent.input(lowField, { target: { value: low } });
			highField.focus();
			await fireEvent.change(lowField);
			expect(lowField).not.toHaveAttribute('aria-invalid');
			expect(dialog.getByRole('textbox', { name: highName })).toBe(highField);
			expect(highField).toHaveFocus();
			// And back, the high end stored as the focus goes to the low end.
			await fireEvent.input(highField, { target: { value: high } });
			lowField.focus();
			await fireEvent.change(highField);
			expect(highField).not.toHaveAttribute('aria-invalid');
			expect(dialog.getByRole('textbox', { name: lowName })).toBe(lowField);
			expect(lowField).toHaveFocus();
		}
	);

	it('removes the field when the last check goes off, one undo step per change', async () => {
		const { ws, dialog } = await openSettings();
		const npsh = dialog.getByRole('checkbox', { name: 'NPSH margin' });
		await fireEvent.click(npsh);
		await fireEvent.click(dialog.getByRole('button', { name: 'Use HI 9.6.1-2012 (general)' }));
		expect(ws.project.settings.designChecks?.npshMargin).toEqual({
			minimumRatio: 1.1,
			minimumMargin: 1,
			source: { kind: 'preset', preset: 'hi961_2012_general' }
		});
		await fireEvent.click(npsh);
		expect('designChecks' in ws.project.settings).toBe(false);
		ws.undo();
		expect(ws.project.settings.designChecks?.npshMargin?.minimumRatio).toBe(1.1);
		ws.undo();
		expect(ws.project.settings.designChecks).toEqual({ npshMargin: { source: { kind: 'user' } } });
		ws.undo();
		expect('designChecks' in ws.project.settings).toBe(false);
	});

	it('is the same in every case: locked in a scenario, as the site and solver are', async () => {
		const project = withScenarios(pumpTransferExample(), [
			{ id: 'S1', name: 'Winter', overrides: [] }
		]);
		project.settings.designChecks = {
			pipeVelocity: { maximum: 3, source: { kind: 'user' } }
		};
		const ws = testWorkspace(project);
		ws.setCase('S1');
		render(WorkspaceView, { workspace: ws });
		await fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
		const dialog = within(await screen.findByRole('dialog', { name: 'Project settings' }));
		expect(dialog.getByRole('checkbox', { name: 'Pipe velocity' })).toBeDisabled();
		expect(dialog.getByRole('checkbox', { name: 'NPSH margin' })).toBeDisabled();
		expect(dialog.getByRole('textbox', { name: /^Maximum velocity/ })).toHaveAttribute('readonly');
		expect(dialog.queryByRole('button', { name: /^Use / })).toBeNull();
		expect(dialog.getByText(/change them in the base case/)).toBeInTheDocument();
	});
});
