/**
 * A new pump curve is created once its third complete point is entered; the entry table is then
 * replaced by the curve's own. Entering that last value with Enter, after which the browser
 * reports a change on the field as it is removed, must store the curve once and read nothing
 * from the removed table (Svelte's derived_inert warning).
 */
import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import WorkspaceView from '$lib/components/workspace/Workspace.svelte';
import { testWorkspace } from '$lib/testing/workspace';
import { pumpTransferExample } from '$lib/utils/examples';
import { IMPERIAL_UNITS, SI_UNITS } from '$lib/utils/units';

afterEach(() => {
	vi.restoreAllMocks();
});

async function enter(field: HTMLElement, text: string) {
	field.focus();
	await fireEvent.input(field, { target: { value: text } });
	await fireEvent.keyDown(field, { key: 'Enter' });
}

/**
 * Chrome reports a change on a focused text field whose value changed when the field is removed
 * from the page, before it is detached; jsdom does not. Simulate it.
 */
function changeOnRemoval() {
	const remove = Element.prototype.remove;
	vi.spyOn(Element.prototype, 'remove').mockImplementation(function (this: Element) {
		const active = document.activeElement;
		if (active instanceof HTMLInputElement && this.contains(active)) {
			active.dispatchEvent(new Event('change', { bubbles: true }));
		}
		remove.call(this);
	});
}

describe('PumpCurveEditor', () => {
	it('creates the curve on the third point without warnings', async () => {
		const warn = vi.spyOn(console, 'warn');
		changeOnRemoval();
		const project = pumpTransferExample();
		project.pumpLibrary = [];
		const ws = testWorkspace(project);
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const points: [string, string][] = [
			['0', '20'],
			['10', '16'],
			['15', '11']
		];
		let last: HTMLElement | undefined;
		for (const [i, [q, h]] of points.entries()) {
			await enter(curve.getByRole('textbox', { name: `Point ${i + 1} flow (L/s)` }), q);
			last = curve.getByRole('textbox', { name: `Point ${i + 1} head (m)` });
			await enter(last, h);
		}
		expect(ws.project.pumpLibrary).toHaveLength(1);
		expect(ws.project.pumpLibrary[0]!.points).toEqual([
			{ flow: 0, head: 20 },
			{ flow: 0.01, head: 16 },
			{ flow: 0.015, head: 11 }
		]);
		// The entry table is the saved curve's now, the same cells kept (focus and a cell's note
		// stay; usability-entry.md §10 item 5), under the saved curve's caption.
		expect(last!.isConnected).toBe(true);
		expect(last).toHaveValue('11');
		expect(curve.getByRole('table', { name: 'Head curve (at rated speed)' })).toContainElement(
			last!
		);
		expect(warn.mock.calls.map((c) => String(c[0]))).not.toContainEqual(
			expect.stringMatching(/derived_inert/)
		);
		expect(ws.store.undoLabel).toBe('add pump curve');
	});

	it('stores the manufacturer data the design checks read, an allowable region with both ends', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
		expect(details.open).toBe(false);
		const field = (name: RegExp) => within(details).getByRole('textbox', { name });
		const stored = () => ws.project.pumpLibrary[0]!;

		// One end alone is kept on the page, not stored: the API needs both.
		const low = field(/^Allowable operating region, lowest flow/);
		await enter(low, '6');
		expect(stored().allowableOperatingRegion).toBeUndefined();
		const high = field(/^Allowable operating region, highest flow/);
		expect(high).toHaveAccessibleDescription(/Enter both ends of the allowable operating region\./);
		// The upper end below the lower one is refused, and says why.
		await enter(high, '5');
		expect(high).toHaveAccessibleDescription(/Must be greater than 6 L\/s\./);
		expect(stored().allowableOperatingRegion).toBeUndefined();
		await enter(high, '26');
		expect(stored().allowableOperatingRegion).toEqual({
			flowMin: expect.closeTo(0.006, 15),
			flowMax: expect.closeTo(0.026, 15)
		});
		expect(high).not.toHaveAttribute('aria-invalid');

		await enter(field(/^Minimum continuous stable flow/), '4');
		await enter(field(/^Minimum thermal flow/), '3');
		await enter(field(/^Motor rated power/), '5.5');
		expect(stored()).toMatchObject({
			minimumContinuousStableFlow: expect.closeTo(0.004, 15),
			minimumThermalFlow: expect.closeTo(0.003, 15),
			motorRatedPower: expect.closeTo(5500, 9)
		});
		expect(ws.store.undoLabel).toBe('change motor rated power');
		// Clearing a value removes it.
		await enter(field(/^Motor rated power/), '');
		expect('motorRatedPower' in stored()).toBe(false);
	});

	it('keeps the manufacturer data section open while the user clears the last value', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
		details.open = true;
		await fireEvent(details, new Event('toggle'));
		const thermal = within(details).getByRole('textbox', { name: /^Minimum thermal flow/ });
		await enter(thermal, '3');
		await enter(thermal, '');
		expect('minimumThermalFlow' in ws.project.pumpLibrary[0]!).toBe(false);
		expect(details.open).toBe(true);
	});

	it('drops a region refusal when the other end changes, by an undo or by clearing a draft', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
		const low = () =>
			within(details).getByRole('textbox', { name: /^Allowable operating region, lowest flow/ });
		const high = () =>
			within(details).getByRole('textbox', { name: /^Allowable operating region, highest flow/ });
		await enter(low(), '6');
		await enter(high(), '26');
		await enter(high(), '40');
		await enter(low(), '50');
		expect(low()).toHaveAccessibleDescription(/Must be less than 40 L\/s\./);
		ws.undo(); // the highest flow back to 26
		await tick();
		expect(low()).not.toHaveAttribute('aria-invalid');
		expect(low()).toHaveValue('6');
		// A drafted end cleared: the refusal against it goes.
		ws.undo(); // no region
		await tick();
		await enter(low(), '6');
		await enter(high(), '5');
		expect(high()).toHaveAccessibleDescription(/Must be greater than 6 L\/s\./);
		await enter(low(), '');
		expect(high()).not.toHaveAttribute('aria-invalid');
	});

	// loose-ends.md §4 WEB-1: each end was drawn again whenever the other end's stored value
	// changed, which dropped its "Converted from" note. The note keeps its own rule
	// (usability-entry.md §3, Shown): it goes on the field's next keystroke, on another value
	// stored in it, and on a change of the project's units, never on the other end's.
	it('keeps an end’s “Converted from” note when the other end is stored', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
		const end = (which: string) =>
			within(details).getByRole('textbox', {
				name: new RegExp(`^Allowable operating region, ${which} flow`)
			});
		/** The note shown under a field, or null. */
		const noteOf = (field: HTMLElement) =>
			field.closest('.field')!.querySelector('[id$="-converted"]')?.textContent ?? null;
		// 100 gpm = 100 × 231 in³ × 0.0254³ m³/in³ / 60 s = 6.30902 L/s; 400 gpm = 25.2361 L/s.
		await enter(end('lowest'), '100 gpm');
		expect(end('lowest')).toHaveValue('6.30902');
		expect(noteOf(end('lowest'))).toBe('Converted from 100 gpm.');
		await enter(end('highest'), '400 gpm');
		const gpm = (231 * 0.0254 ** 3) / 60;
		expect(ws.project.pumpLibrary[0]!.allowableOperatingRegion).toEqual({
			flowMin: expect.closeTo(100 * gpm, 15),
			flowMax: expect.closeTo(400 * gpm, 15)
		});
		expect(end('highest')).toHaveValue('25.2361');
		expect(noteOf(end('highest'))).toBe('Converted from 400 gpm.');
		expect(noteOf(end('lowest'))).toBe('Converted from 100 gpm.');
		expect(end('lowest')).toHaveAccessibleDescription('Converted from 100 gpm.');
		expect(end('lowest')).toHaveValue('6.30902');

		// Its next keystroke drops it; the other end's note stays.
		await fireEvent.input(end('lowest'), { target: { value: '6' } });
		expect(noteOf(end('lowest'))).toBeNull();
		expect(noteOf(end('highest'))).toBe('Converted from 400 gpm.');
		// Another value stored in the field drops it: 50 gpm, then a bare 20 L/s.
		await enter(end('lowest'), '50 gpm');
		expect(noteOf(end('lowest'))).toBe('Converted from 50 gpm.');
		expect(noteOf(end('highest'))).toBe('Converted from 400 gpm.');
		await enter(end('highest'), '20');
		expect(noteOf(end('highest'))).toBeNull();
		expect(noteOf(end('lowest'))).toBe('Converted from 50 gpm.');
		// A change of the project's units drops it, for good.
		await enter(end('highest'), '300 gpm');
		expect(noteOf(end('highest'))).toBe('Converted from 300 gpm.');
		ws.store.update((p) => {
			p.settings.units = { ...IMPERIAL_UNITS };
		}, 'use US customary units');
		await tick();
		expect(end('lowest')).toHaveValue('50');
		expect(noteOf(end('lowest'))).toBeNull();
		expect(noteOf(end('highest'))).toBeNull();
		ws.store.update((p) => {
			p.settings.units = { ...SI_UNITS };
		}, 'use SI units');
		await tick();
		expect(noteOf(end('lowest'))).toBeNull();
		expect(noteOf(end('highest'))).toBeNull();
	});

	// loose-ends.md §4 WEB-1b: storing one end (as Tab does, leaving it) drew the other end again,
	// taking away the field the focus was going to.
	it('keeps the other end of the region, and the focus in it, as one end is stored', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.nav.jumpTo('P1');
		render(WorkspaceView, { workspace: ws });
		const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
		const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
		const end = (which: string) =>
			within(details).getByRole('textbox', {
				name: new RegExp(`^Allowable operating region, ${which} flow`)
			});
		const low = end('lowest');
		const high = end('highest');
		// The low end typed in, then left for the high end: the browser reports the change.
		low.focus();
		await fireEvent.input(low, { target: { value: '6' } });
		high.focus();
		await fireEvent.change(low);
		expect(end('highest')).toBe(high);
		expect(high).toHaveFocus();
		// And back, the high end stored (the region now whole) as the focus goes to the low end.
		await fireEvent.input(high, { target: { value: '26' } });
		low.focus();
		await fireEvent.change(high);
		expect(ws.project.pumpLibrary[0]!.allowableOperatingRegion).toEqual({
			flowMin: expect.closeTo(0.006, 15),
			flowMax: expect.closeTo(0.026, 15)
		});
		expect(end('lowest')).toBe(low);
		expect(low).toHaveFocus();
	});

	// proposals/open-defects.md F4: the first end entered with no region yet was drawn again by its
	// own entry, so Enter dropped the focus to the page (and its "Converted from" note went).
	it.each([
		['lowest', 'highest', '5', /Must be greater than 6\.30902 L\/s\./, '4'],
		['highest', 'lowest', '7', /Must be less than 6\.30902 L\/s\./, '8']
	] as const)(
		'keeps the focus in the %s flow, the first end of the region entered, and in it cleared',
		async (first, other, refused, reason, moved) => {
			const ws = testWorkspace(pumpTransferExample());
			ws.nav.jumpTo('P1');
			render(WorkspaceView, { workspace: ws });
			expect(ws.project.pumpLibrary[0]!.allowableOperatingRegion).toBeUndefined();
			const curve = within(screen.getByRole('region', { name: 'Pump curve' }));
			const details = curve.getByText('Manufacturer data (optional)').closest('details')!;
			const end = (which: string) =>
				within(details).getByRole('textbox', {
					name: new RegExp(`^Allowable operating region, ${which} flow`)
				});
			const field = end(first);
			await enter(field, '100 gpm');
			expect(end(first)).toBe(field);
			expect(field).toHaveFocus();
			expect(field).toHaveValue('6.30902');
			expect(field).toHaveAccessibleDescription(/Converted from 100 gpm\./);
			// A refusal against this end still goes when it changes (the other end's `partner`).
			await enter(end(other), refused);
			expect(end(other)).toHaveAccessibleDescription(reason);
			await enter(field, moved);
			expect(end(first)).toBe(field);
			expect(field).toHaveFocus();
			expect(end(other)).not.toHaveAccessibleDescription(reason);
			expect(end(other)).toHaveAccessibleDescription(
				/Enter both ends of the allowable operating region\./
			);
			// The draft's only end cleared: no region again, the same field still focused.
			await enter(field, '');
			expect(end(first)).toBe(field);
			expect(field).toHaveFocus();
			expect(ws.project.pumpLibrary[0]!.allowableOperatingRegion).toBeUndefined();
		}
	);
});
