/**
 * Unit-aware numeric input (D4): shows SI values in the display unit, converts what is typed to
 * SI, checks bounds, and never stores NaN.
 */
import { createEvent, fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it, vi } from 'vitest';
import WorkspaceView from '$lib/components/workspace/Workspace.svelte';
import { testWorkspace } from '$lib/testing/workspace';
import { pumpTransferExample } from '$lib/utils/examples';
import { IMPERIAL_UNITS, SI_UNITS, toSI } from '$lib/utils/units';
import NumberField from './NumberField.svelte';

async function type(input: HTMLElement, text: string) {
	await fireEvent.input(input, { target: { value: text } });
	await fireEvent.change(input);
}

describe('NumberField', () => {
	it('shows the SI value in the display unit and converts typed values to SI', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Liquid level',
			value: 3.048,
			category: 'length',
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Liquid level (ft)' });
		expect(input).toHaveValue('10');
		expect(screen.getByText('ft')).toBeInTheDocument();

		await type(input, '12.5');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(toSI(12.5, 'ft'));
		expect(onchange.mock.calls[0]?.[0]).toBeCloseTo(3.81, 12);
	});

	it('right-aligns a value beside its unit box; an empty field with a default reads "Default" and says what it is', async () => {
		render(NumberField, {
			label: 'Port elevation',
			value: null,
			category: 'length',
			units: IMPERIAL_UNITS,
			optional: true,
			defaultNote: "Default: the component's elevation.",
			onchange: vi.fn()
		});
		const input = screen.getByRole('textbox', { name: 'Port elevation (ft)' });
		expect(input).toHaveClass('text-right');
		expect(input).toHaveAttribute('placeholder', 'Default');
		expect(input).toHaveAttribute('title', "Default: the component's elevation.");
		expect(input).toHaveAccessibleDescription("Default: the component's elevation.");
	});

	it('says nothing of its default while it holds a value, and again once it is cleared', async () => {
		const props = {
			label: 'Density override',
			value: 999.5 as number | null,
			category: 'density' as const,
			units: SI_UNITS,
			optional: true,
			defaultNote: 'Default: the value calculated for the fluid.',
			onchange: vi.fn()
		};
		const { rerender } = render(NumberField, props);
		const input = screen.getByRole('textbox', { name: /^Density override/ });
		// "999.5, Default: the value calculated for the fluid." would call the user's value a default.
		expect(input).toHaveValue('999.5');
		expect(input).not.toHaveAccessibleDescription();
		expect(input).not.toHaveAttribute('title');
		expect(screen.queryByText(/^Default: /)).not.toBeInTheDocument();
		await rerender({ ...props, value: null });
		expect(input).toHaveAttribute('placeholder', 'Default');
		expect(input).toHaveAttribute('title', 'Default: the value calculated for the fluid.');
		expect(input).toHaveAccessibleDescription('Default: the value calculated for the fluid.');
		// As it is typed in, before anything is stored: what the field shows is what is described.
		await fireEvent.input(input, { target: { value: '998' } });
		expect(input).not.toHaveAccessibleDescription();
		expect(input).not.toHaveAttribute('title');
		await fireEvent.input(input, { target: { value: '' } });
		expect(input).toHaveAccessibleDescription('Default: the value calculated for the fluid.');
	});

	it('keeps a hint as the only description of a default it already explains, and a compact field unaligned', async () => {
		render(NumberField, {
			label: 'Roughness',
			value: null,
			category: 'diameter',
			units: SI_UNITS,
			optional: true,
			hint: "Blank: the material's cited roughness at this bore.",
			defaultNote: "Default: the material's cited roughness at this bore.",
			onchange: vi.fn()
		});
		expect(screen.getByRole('textbox', { name: 'Roughness (mm)' })).toHaveAccessibleDescription(
			"Blank: the material's cited roughness at this bore."
		);
		render(NumberField, {
			label: 'Flow',
			value: 0.01,
			category: 'flow',
			units: SI_UNITS,
			compact: true,
			onchange: vi.fn()
		});
		expect(screen.getByRole('textbox', { name: /^Flow/ })).not.toHaveClass('text-right');
	});

	it('labels gauge pressures and converts psig to Pa', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Surface pressure',
			value: 0,
			category: 'pressure',
			gauge: true,
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Surface pressure (psig)' });
		await type(input, '10');
		// 1 psi = 1 lbf/in² = 0.45359237 kg × 9.80665 m/s² / (0.0254 m)²
		expect(onchange.mock.calls[0]?.[0]).toBeCloseTo((10 * 0.45359237 * 9.80665) / 0.0254 ** 2, 9);
	});

	it('converts temperatures with an offset', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Temperature',
			value: 293.15,
			category: 'temperature',
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: /Temperature/ });
		expect(input).toHaveValue('68');
		await type(input, '212');
		expect(onchange.mock.calls[0]?.[0]).toBeCloseTo(373.15, 10);
	});

	it('rejects text that is not a number, without storing anything', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Length',
			value: 10,
			category: 'length',
			units: SI_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: /Length/ });
		for (const text of ['abc', '1,5', '1e', 'NaN', 'Infinity', '--1']) {
			await type(input, text);
		}
		expect(onchange).not.toHaveBeenCalled();
		expect(input).toHaveAttribute('aria-invalid', 'true');
		expect(input).toHaveAccessibleDescription(/Enter a number/);
	});

	it('checks bounds in SI and reports them in the display unit', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Liquid level',
			value: 1,
			category: 'length',
			units: IMPERIAL_UNITS,
			bounds: { minimum: 0, maximum: 1000 },
			onchange
		});
		const input = screen.getByRole('textbox', { name: /Liquid level/ });
		await type(input, '-1');
		expect(screen.getByText('Must be at least 0 ft.')).toBeInTheDocument();
		await type(input, '4000');
		expect(screen.getByText('Must be at most 3280.84 ft.')).toBeInTheDocument();
		expect(onchange).not.toHaveBeenCalled();
		await type(input, '3000');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(toSI(3000, 'ft'));
	});

	it('stores an emptied optional field as null, and refuses to empty a required one', async () => {
		const optional = vi.fn();
		render(NumberField, {
			label: 'Override',
			value: 0.1,
			category: 'diameter',
			units: SI_UNITS,
			optional: true,
			onchange: optional
		});
		await type(screen.getByRole('textbox', { name: /Override/ }), '  ');
		expect(optional).toHaveBeenCalledExactlyOnceWith(null);

		const required = vi.fn();
		render(NumberField, {
			label: 'Length',
			value: 10,
			category: 'length',
			units: SI_UNITS,
			onchange: required
		});
		await type(screen.getByRole('textbox', { name: /^Length/ }), '');
		expect(required).not.toHaveBeenCalled();
		expect(screen.getByText('Enter a value.')).toBeInTheDocument();
	});

	it('edits a component in the display units and stores SI', async () => {
		const ws = testWorkspace(pumpTransferExample());
		ws.store.update((p) => {
			p.settings.units = { ...IMPERIAL_UNITS };
		}, 'use US customary units');
		render(WorkspaceView, { workspace: ws });
		const build = within(screen.getByRole('region', { name: 'Build' }));
		const level = build.getByRole('textbox', { name: 'Liquid level (ft)' });
		expect(level).toHaveValue('9.84252'); // 3 m, to 6 significant digits

		await type(level, '10');
		const reservoir = ws.project.components.find((c) => c.id === 'R1');
		expect(reservoir).toMatchObject({ liquidLevel: toSI(10, 'ft') });
		expect(ws.project.settings.units.length).toBe('ft');
		expect(level).toHaveValue('10');
		expect(ws.store.undoLabel).toBe('change liquid level');

		const pressure = build.getByRole('textbox', { name: 'Surface pressure (psig)' });
		await type(pressure, '-20');
		// Below the schema minimum (-100 kPa gauge): refused before it reaches the project.
		expect(build.getByText(/Must be at least -14\.50\d* psig\./)).toBeInTheDocument();
		expect(ws.project.components.find((c) => c.id === 'R1')).toMatchObject({ surfacePressure: 0 });
	});

	it('shows 6 significant digits, and Enter on the shown text stores nothing', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Length',
			value: 3,
			category: 'length',
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Length (ft)' });
		expect(input).toHaveValue('9.84252');
		// Storing the display would round 3 m to 2.99999990 m.
		await fireEvent.keyDown(input, { key: 'Enter' });
		await fireEvent.change(input);
		expect(onchange).not.toHaveBeenCalled();
	});

	it('Escape reverts edited text without letting a dialog close', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Site elevation',
			value: 0,
			category: 'length',
			units: SI_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Site elevation (m)' });
		await fireEvent.input(input, { target: { value: '123' } });
		const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		input.dispatchEvent(escape);
		// A cancelled keydown is what keeps the <dialog> from treating Escape as a close request.
		expect(escape.defaultPrevented).toBe(true);
		await tick();
		expect(input).toHaveValue('0');
		expect(onchange).not.toHaveBeenCalled();
		// With nothing to revert, Escape is left to the dialog.
		const again = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		input.dispatchEvent(again);
		expect(again.defaultPrevented).toBe(false);
	});

	it('announces an error and keeps it in view', async () => {
		const scrolled = vi.fn();
		const original = Element.prototype.scrollIntoView;
		Element.prototype.scrollIntoView = scrolled;
		try {
			render(NumberField, {
				label: 'Length',
				value: 10,
				category: 'length',
				units: SI_UNITS,
				onchange: vi.fn()
			});
			await type(screen.getByRole('textbox', { name: /Length/ }), 'abc');
			expect(screen.getByRole('alert')).toHaveTextContent('Enter a number, e.g. 12.5 or 1.2e-3.');
			expect(scrolled).toHaveBeenCalledWith({ block: 'nearest' });
		} finally {
			Element.prototype.scrollIntoView = original;
		}
	});

	it('shows an error its owner reports (a required value not entered), after its own', async () => {
		const onchange = vi.fn();
		const { rerender } = render(NumberField, {
			label: 'Flow',
			value: null,
			category: 'flow',
			units: SI_UNITS,
			error: 'Enter the flow first.',
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Flow (L/s)' });
		expect(input).toHaveValue('');
		expect(input).toHaveAttribute('aria-invalid', 'true');
		expect(input).toHaveAccessibleDescription('Enter the flow first.');
		expect(screen.getByRole('alert')).toHaveTextContent('Enter the flow first.');

		// Its own problem with the typed text comes first; the owner's shows again once it is gone.
		await type(input, 'abc');
		expect(screen.getByRole('alert')).toHaveTextContent('Enter a number, e.g. 12.5 or 1.2e-3.');
		await fireEvent.keyDown(input, { key: 'Escape' });
		expect(screen.getByRole('alert')).toHaveTextContent('Enter the flow first.');

		await type(input, '3');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(toSI(3, 'L/s'));
		await rerender({ error: null });
		expect(screen.queryByRole('alert')).toBeNull();
		expect(input).not.toHaveAttribute('aria-invalid');
	});

	it('takes a unit after the number: its own, or another of its quantity, saying what it converted (usability-entry.md §3)', async () => {
		const onchange = vi.fn();
		const { rerender } = render(NumberField, {
			label: 'Length',
			value: 3.048,
			category: 'length',
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Length (ft)' });
		await type(input, '100 ft');
		expect(onchange).toHaveBeenLastCalledWith(toSI(100, 'ft'));
		await rerender({ value: toSI(100, 'ft') });
		expect(input).toHaveValue('100');
		expect(screen.queryByText(/Converted from/)).toBeNull();

		await type(input, '25 m');
		expect(onchange).toHaveBeenLastCalledWith(25);
		await rerender({ value: 25 });
		expect(input).toHaveValue('82.021');
		expect(screen.getByText('Converted from 25 m.')).toBeInTheDocument();
		expect(input).toHaveAccessibleDescription('Converted from 25 m.');

		// The project's units changing to the unit typed drops the note: nothing is converted now.
		await rerender({ units: SI_UNITS });
		expect(input).toHaveValue('25');
		expect(screen.queryByText(/Converted from/)).toBeNull();
		await rerender({ units: IMPERIAL_UNITS });

		// Another stored value (an undo) drops the note.
		await type(input, '10 m');
		await rerender({ value: 10 });
		expect(screen.getByText('Converted from 10 m.')).toBeInTheDocument();
		await rerender({ value: 3.048 });
		expect(screen.queryByText(/Converted from/)).toBeNull();

		// So does the next keystroke.
		await type(input, '10 m');
		await rerender({ value: 10 });
		expect(screen.getByText('Converted from 10 m.')).toBeInTheDocument();
		await fireEvent.input(input, { target: { value: '8' } });
		expect(screen.queryByText(/Converted from/)).toBeNull();
	});

	it('refuses an absolute pressure in a gauge field, storing nothing', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Surface pressure',
			value: 0,
			category: 'pressure',
			gauge: true,
			units: SI_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Surface pressure (kPa(g))' });
		await type(input, '14.7 psia');
		expect(onchange).not.toHaveBeenCalled();
		expect(screen.getByRole('alert')).toHaveTextContent(
			'This is a gauge pressure (kPa(g)): an absolute value needs the atmospheric pressure subtracted first.'
		);
		await type(input, '10 psig');
		expect(onchange.mock.calls[0]?.[0]).toBeCloseTo((10 * 0.45359237 * 9.80665) / 0.0254 ** 2, 9);
	});

	it('checks the bounds on the converted value, not on the number typed', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Length',
			value: 1,
			category: 'length',
			units: SI_UNITS,
			bounds: { maximum: 10 },
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Length (m)' });
		// 20 ft = 20 × 0.3048 m = 6.096 m: within 10 m, though 20 is not.
		await type(input, '20 ft');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(20 * 0.3048);
		// 33 ft = 33 × 0.3048 m = 10.0584 m: beyond 10 m.
		await type(input, '33 ft');
		expect(onchange).toHaveBeenCalledOnce();
		expect(screen.getByRole('alert')).toHaveTextContent('Must be at most 10 m.');
	});

	it('says the conversion in a polite line drawn by it, empty first (none before)', async () => {
		const { rerender } = render(NumberField, {
			label: 'Length',
			value: 3.048,
			category: 'length',
			units: IMPERIAL_UNITS,
			onchange: vi.fn()
		});
		const input = screen.getByRole('textbox', { name: 'Length (ft)' });
		const live = () => input.closest('.field')!.querySelector('[aria-live="polite"]');
		// Nothing in a form is live before the user converts a value (ResultsPanel's rule).
		expect(live()).toBeNull();
		await type(input, '2 m');
		await rerender({ value: 2 });
		const line = live()!;
		expect(line).toHaveTextContent('');
		await vi.waitFor(() => expect(line).toHaveTextContent('Converted from 2 m.'));
		// The same words again (an undo and the same text typed) are said again: emptied first.
		await rerender({ value: 3.048 });
		await vi.waitFor(() => expect(line).toHaveTextContent(''));
		await type(input, '2 m');
		await rerender({ value: 2 });
		expect(live()).toBe(line);
		expect(line).toHaveTextContent('');
		await vi.waitFor(() => expect(line).toHaveTextContent('Converted from 2 m.'));
		// Once gone, the note does not come back with the value (a redo).
		await rerender({ value: 3.048 });
		await rerender({ value: 2 });
		expect(screen.queryByText(/Converted from/)).toBeNull();
	});

	it('drops its own unstored text when its table takes a paste', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Flow',
			value: 0,
			category: 'flow',
			units: IMPERIAL_UNITS,
			onchange,
			onpaste: () => true
		});
		const input = screen.getByRole('textbox', { name: 'Flow (gpm)' });
		await fireEvent.input(input, { target: { value: '5' } });
		const event = createEvent.paste(input);
		Object.defineProperty(event, 'clipboardData', { value: { getData: () => '0\n12\n22' } });
		await fireEvent(input, event);
		expect(event.defaultPrevented).toBe(true);
		expect(input).toHaveValue('0');
		await fireEvent.change(input);
		expect(onchange).not.toHaveBeenCalled();
	});

	// loose-ends.md §4 WEB-1: the other end of a pair moved (`partner`). A refusal may have been
	// about its old value, so it goes with the text it refused; the note is about this field's own
	// value, so it stays, and still goes by its own rule (usability-entry.md §3, Shown).
	it('drops its refusal and unstored text when its partner moves, and keeps its note', async () => {
		const onchange = vi.fn();
		const { rerender } = render(NumberField, {
			label: 'Minimum velocity',
			value: undefined,
			category: 'velocity',
			units: SI_UNITS,
			optional: true,
			bounds: { exclusiveMaximum: 3.048 },
			partner: 3.048,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Minimum velocity (m/s)' });
		// 3 ft/s = 3 × 0.3048 m/s = 0.9144 m/s.
		await type(input, '3 ft/s');
		expect(onchange).toHaveBeenLastCalledWith(3 * 0.3048);
		await rerender({ value: 3 * 0.3048 });
		expect(input).toHaveValue('0.9144');
		expect(input).toHaveAccessibleDescription('Converted from 3 ft/s.');
		await rerender({ partner: 4, bounds: { exclusiveMaximum: 4 } });
		expect(input).toHaveAccessibleDescription('Converted from 3 ft/s.');
		expect(screen.getByText('Converted from 3 ft/s.')).toBeInTheDocument();

		// A refusal against the partner's value, and its text, go when the partner moves.
		await type(input, '5');
		expect(input).toHaveAttribute('aria-invalid', 'true');
		expect(input).toHaveAccessibleDescription(/Must be less than 4 m\/s\./);
		await rerender({ partner: 6, bounds: { exclusiveMaximum: 6 } });
		expect(input).not.toHaveAttribute('aria-invalid');
		expect(input).toHaveValue('0.9144');
		// Unstored text too.
		await fireEvent.input(input, { target: { value: '2' } });
		await rerender({ partner: 7, bounds: { exclusiveMaximum: 7 } });
		expect(input).toHaveValue('0.9144');
		await fireEvent.change(input);
		expect(onchange).toHaveBeenCalledOnce();
		// Not given and null are one value: no move, the text stays.
		await rerender({ partner: undefined, bounds: {} });
		await fireEvent.input(input, { target: { value: '2' } });
		await rerender({ partner: null });
		expect(input).toHaveValue('2');
	});

	it('shows a value typed in another unit back in its own, though the value is unchanged', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Length',
			value: 3.048,
			category: 'length',
			units: IMPERIAL_UNITS,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Length (ft)' });
		await type(input, '3.048 m');
		expect(onchange).toHaveBeenCalledWith(3.048);
		expect(input).toHaveValue('10');
		expect(screen.getByText('Converted from 3.048 m.')).toBeInTheDocument();
	});

	it('takes only its own unit when asked (an NPS designation, in inches)', async () => {
		const onchange = vi.fn();
		render(NumberField, {
			label: 'Size (NPS)',
			value: 4 * 0.0254,
			category: 'diameter',
			units: { ...IMPERIAL_UNITS, diameter: 'in' },
			ownUnitOnly: true,
			onchange
		});
		const input = screen.getByRole('textbox', { name: 'Size (NPS) (in)' });
		await type(input, '100 mm');
		expect(onchange).not.toHaveBeenCalled();
		expect(screen.getByRole('alert')).toHaveTextContent(
			'“mm” is not a unit this field takes. Enter it in in.'
		);
		await type(input, '6 in');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(6 * 0.0254);
	});

	it('opens the text keyboard on phones for every field, so a unit or a minus sign can be typed', () => {
		// The owner's answer of 2026-11-25 (proposals/open-defects.md W4): the decimal keypad has
		// no letters, so "100 ft" could not be typed where the display unit takes no negative value.
		render(NumberField, {
			label: 'Liquid level',
			value: 3.048,
			category: 'length',
			units: IMPERIAL_UNITS,
			bounds: { minimum: 0 },
			onchange: vi.fn()
		});
		// A points table's cell ("120 gpm" typed in it).
		render(NumberField, {
			label: 'Point 1 flow',
			value: 0.01,
			category: 'flow',
			units: SI_UNITS,
			bounds: { minimum: 0 },
			hideLabel: true,
			compact: true,
			optional: true,
			onchange: vi.fn()
		});
		// 0 K is −273.15 °C: a negative °C is valid, and the text keyboard has the minus sign.
		render(NumberField, {
			label: 'Temperature',
			value: 293.15,
			category: 'temperature',
			units: SI_UNITS,
			bounds: { exclusiveMinimum: 0 },
			onchange: vi.fn()
		});
		for (const name of ['Liquid level (ft)', 'Point 1 flow (L/s)', 'Temperature (°C)']) {
			const field = screen.getByRole('textbox', { name });
			expect(field).toHaveAttribute('inputmode', 'text');
			// The text keyboard corrects and capitalizes by default (MDN, autocorrect: "Editable
			// elements have auto-correction enabled by default"; autocapitalize: "Chrome and Safari
			// default to on/sentences"): neither may change a typed unit ("gpm").
			expect(field).toHaveAttribute('autocorrect', 'off');
			expect(field).toHaveAttribute('autocapitalize', 'off');
		}
	});
});
