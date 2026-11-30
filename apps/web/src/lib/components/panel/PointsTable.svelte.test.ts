/**
 * Pasting into a curve's table (proposal usability-entry.md §6): a column, or a table, fills it
 * from the row pasted into; a paste it cannot read changes nothing and says why.
 */
import { createEvent, fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import { IMPERIAL_UNITS } from '$lib/utils/units';
import PointsTable, { type Point } from './PointsTable.svelte';

const ft = 0.3048;
const gpm = (231 * 0.0254 ** 3) / 60;

function table(rows: Point[] = [], onchange = vi.fn()) {
	render(PointsTable, {
		caption: 'Head curve',
		rows,
		x: { label: 'Flow', category: 'flow', bounds: { minimum: 0 } },
		y: { label: 'Head', category: 'head', bounds: {} },
		units: IMPERIAL_UNITS,
		minRows: 3,
		onchange
	});
	return onchange;
}

async function paste(input: HTMLElement, text: string) {
	const event = createEvent.paste(input);
	Object.defineProperty(event, 'clipboardData', { value: { getData: () => text } });
	await fireEvent(input, event);
	return event;
}

function close(actual: number | undefined, expected: number) {
	expect(Math.abs((actual ?? NaN) - expected)).toBeLessThanOrEqual(Math.abs(expected) * 1e-14);
}

describe('PointsTable paste', () => {
	it('fills an empty curve from a spreadsheet table with headings, and stores it', async () => {
		const onchange = table();
		const first = screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' });
		const event = await paste(
			first,
			'Flow (gpm)\tHead (ft)\n0\t150\n300\t130\n500\t100\n600\t80\n'
		);
		expect(event.defaultPrevented).toBe(true);
		expect(onchange).toHaveBeenCalledOnce();
		const rows = onchange.mock.calls[0]?.[0] as Point[];
		expect(rows).toHaveLength(4);
		close(rows[1]?.x, 300 * gpm);
		close(rows[3]?.y, 80 * ft);
		expect(screen.getByText('Pasted 4 points: flow in gpm, head in ft.')).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: 'Point 4 head (ft)' })).toHaveValue('80');
	});

	it('fills one column from the row pasted into, keeping the other', async () => {
		const onchange = table([
			{ x: 0, y: 150 * ft },
			{ x: 300 * gpm, y: 130 * ft },
			{ x: 500 * gpm, y: 100 * ft }
		]);
		await paste(screen.getByRole('textbox', { name: 'Point 2 head (ft)' }), '131\n101\n');
		const rows = onchange.mock.calls[0]?.[0] as Point[];
		expect(rows).toHaveLength(3);
		close(rows[0]?.y ?? NaN, 150 * ft);
		close(rows[1]?.y, 131 * ft);
		close(rows[2]?.y, 101 * ft);
		close(rows[2]?.x, 500 * gpm);
		expect(screen.getByText('Pasted 2 values of head in ft.')).toBeInTheDocument();
	});

	it('pastes nothing for one bad cell, and says which', async () => {
		const onchange = table();
		await paste(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }), '0\t150\nabc\t130');
		expect(onchange).not.toHaveBeenCalled();
		expect(
			screen.getByText(
				'Nothing was pasted: row 2, flow, “abc”: Enter a number, e.g. 12.5 or 1.2e-3.'
			)
		).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' })).toHaveValue('');
	});

	it('leaves a single value to the field', async () => {
		const onchange = table();
		const event = await paste(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }), '300');
		expect(event.defaultPrevented).toBe(false);
		expect(onchange).not.toHaveBeenCalled();
	});

	it('says that a column or a table can be pasted', () => {
		table();
		expect(
			screen.getByText(
				'Paste a column, or both columns with their headings, from a spreadsheet or data sheet.'
			)
		).toBeInTheDocument();
	});

	it('takes a pasted table as the curve from that point on, saying which points it removed', async () => {
		const onchange = table([
			{ x: 0, y: 40 * ft },
			{ x: 10 * gpm, y: 39 * ft },
			{ x: 20 * gpm, y: 38 * ft },
			{ x: 30 * gpm, y: 37 * ft },
			{ x: 40 * gpm, y: 30 * ft }
		]);
		await paste(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }), '0\t30\n2\t28\n5\t24');
		const rows = onchange.mock.calls[0]?.[0] as Point[];
		expect(rows).toHaveLength(3);
		close(rows[2]?.x, 5 * gpm);
		close(rows[2]?.y, 24 * ft);
		expect(
			screen.getByText(
				'Pasted 3 points: flow in gpm, head in ft. The points after them (points 4 and 5) were removed.'
			)
		).toBeInTheDocument();
	});

	it('says which points keep their values when a column is shorter than the curve', async () => {
		const onchange = table([
			{ x: 0, y: 40 * ft },
			{ x: 10 * gpm, y: 39 * ft },
			{ x: 20 * gpm, y: 38 * ft },
			{ x: 30 * gpm, y: 37 * ft }
		]);
		await paste(screen.getByRole('textbox', { name: 'Point 1 head (ft)' }), '41\n40\n');
		const rows = onchange.mock.calls[0]?.[0] as Point[];
		expect(rows).toHaveLength(4);
		close(rows[1]?.y, 40 * ft);
		close(rows[3]?.y, 37 * ft);
		expect(
			screen.getByText('Pasted 2 values of head in ft. Points 3 and 4 keep their earlier head.')
		).toBeInTheDocument();
	});

	// The second review (usability-entry.md §10 item 5).
	it('keeps the points above a table pasted into a later row, whichever cell took it', async () => {
		const rows: Point[] = [
			{ x: 0, y: 40 * ft },
			{ x: 10 * gpm, y: 39 * ft },
			{ x: 20 * gpm, y: 38 * ft },
			{ x: 30 * gpm, y: 37 * ft },
			{ x: 40 * gpm, y: 30 * ft }
		];
		const onchange = table(rows);
		await paste(screen.getByRole('textbox', { name: 'Point 3 head (ft)' }), '25\t36\n35\t30');
		const stored = onchange.mock.calls[0]?.[0] as Point[];
		expect(stored).toHaveLength(4);
		expect(stored.slice(0, 2)).toEqual(rows.slice(0, 2));
		close(stored[2]?.x, 25 * gpm);
		close(stored[3]?.y, 30 * ft);
		expect(
			screen.getByText(
				'Pasted 2 points: flow in gpm, head in ft. The point after them (point 5) was removed.'
			)
		).toBeInTheDocument();
	});

	it('pastes nothing past the table’s last row', async () => {
		const onchange = table();
		const text = Array.from({ length: 51 }, (_, i) => `${i}\t${100 - i}`).join('\n');
		await paste(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }), text);
		expect(onchange).not.toHaveBeenCalled();
		expect(screen.getAllByRole('row')).toHaveLength(4);
		expect(
			screen.getByText(
				'Nothing was pasted: this table takes at most 50 points, and 51 from point 1 would make 51.'
			)
		).toBeInTheDocument();
	});

	it('drops its note when the rows change from outside (an undo)', async () => {
		const onchange = vi.fn();
		const props = {
			caption: 'Head curve',
			rows: [
				{ x: 0, y: 40 * ft },
				{ x: 10 * gpm, y: 39 * ft },
				{ x: 20 * gpm, y: 38 * ft }
			] as Point[],
			x: { label: 'Flow', category: 'flow' as const, bounds: { minimum: 0 } },
			y: { label: 'Head', category: 'head' as const, bounds: {} },
			units: IMPERIAL_UNITS,
			minRows: 3,
			onchange
		};
		const { rerender } = render(PointsTable, props);
		await paste(screen.getByRole('textbox', { name: 'Point 1 head (ft)' }), '41\n40\n39');
		const stored = onchange.mock.calls[0]?.[0] as Point[];
		await rerender({ rows: stored });
		expect(screen.getByText('Pasted 3 values of head in ft.')).toBeInTheDocument();
		await rerender({ rows: props.rows });
		expect(screen.queryByText(/Pasted/)).toBeNull();
	});

	it('says a paste in a polite line drawn by it, the same words twice said twice', async () => {
		table();
		const hint =
			'Paste a column, or both columns with their headings, from a spreadsheet or data sheet.';
		expect(screen.getByText(hint)).toBeInTheDocument();
		expect(document.querySelector('[aria-live]')).toBeNull();
		const first = screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' });
		await paste(first, '0\tabc\n500\t80');
		const line = document.querySelector('[aria-live="polite"]')!;
		const refusal = 'Nothing was pasted: row 1, head, “abc”: Enter a number, e.g. 12.5 or 1.2e-3.';
		await vi.waitFor(() => expect(line).toHaveTextContent(refusal));
		expect(line).not.toHaveTextContent(hint);
		// The same refusal again: emptied at the paste, said again.
		await paste(first, '0\tabc\n500\t80');
		expect(line).toHaveTextContent('');
		await vi.waitFor(() => expect(line).toHaveTextContent(refusal));
		// A paste of a new curve (row 3 was blank: no point said to be removed).
		await paste(first, '0\t100\n500\t80');
		await vi.waitFor(() =>
			expect(line).toHaveTextContent('Pasted 2 points: flow in gpm, head in ft.')
		);
		expect(
			screen.getByText('Pasted 2 points: flow in gpm, head in ft.', { selector: 'p' })
		).toBeInTheDocument();
		expect(screen.queryByText(hint)).toBeNull();
	});

	// loose-ends.md §4 CS-14: a column a sheet may have grouped by points is read as decimals and
	// stored so; the note warns under its summary, is said with it, and goes with it.
	it('warns under its note where a column may group thousands with points, storing the decimals', async () => {
		const onchange = vi.fn();
		const props = {
			caption: 'Head curve',
			rows: [
				{ x: 0, y: 40 * ft },
				{ x: 10 * gpm, y: 39 * ft },
				{ x: 20 * gpm, y: 38 * ft }
			] as Point[],
			x: { label: 'Flow', category: 'flow' as const, bounds: { minimum: 0 } },
			y: { label: 'Head', category: 'head' as const, bounds: {} },
			units: IMPERIAL_UNITS,
			minRows: 3,
			onchange
		};
		const { rerender } = render(PointsTable, props);
		await paste(
			screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }),
			'Flow (gpm)\tHead (ft)\n0\t150\n1.000\t130\n1.500\t100\n'
		);
		expect(onchange).toHaveBeenCalledOnce();
		const stored = onchange.mock.calls[0]?.[0] as Point[];
		close(stored[1]?.x, 1 * gpm);
		close(stored[2]?.x, 1.5 * gpm);
		const summary = 'Pasted 3 points: flow in gpm, head in ft.';
		const warning =
			'Read as decimals: “1.000” is 1, not 1000. If the data sheet groups thousands with points, the flows are 1000 times too small: take the points out and paste again.';
		await rerender({ rows: stored });
		expect(screen.getByText(summary, { selector: 'p' })).toBeInTheDocument();
		expect(screen.getByText(warning)).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: 'Point 2 flow (gpm)' })).toHaveValue('1');
		const line = document.querySelector('[aria-live="polite"]')!;
		await vi.waitFor(() => expect(line).toHaveTextContent(`${summary} ${warning}`));
		// It goes with the note: the rows changed from outside (an undo).
		await rerender({ rows: props.rows });
		expect(screen.queryByText(summary)).toBeNull();
		expect(screen.queryByText(warning)).toBeNull();
		// A paste that shows decimals has none.
		await paste(
			screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }),
			'0\t150\n1.25\t130\n1.500\t100'
		);
		expect(screen.getByText(summary, { selector: 'p' })).toBeInTheDocument();
		expect(screen.queryByText(/^Read as decimals/)).toBeNull();
	});

	it('keeps the pasted value in the cell pasted into, whatever was typed there', async () => {
		const onchange = table([
			{ x: 0, y: 46 * ft },
			{ x: 10 * gpm, y: 40 * ft },
			{ x: 20 * gpm, y: 30 * ft }
		]);
		const first = screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' });
		await fireEvent.input(first, { target: { value: '5' } });
		await paste(first, '0\n12\n22\n');
		expect(first).toHaveValue('0');
		await fireEvent.change(first);
		expect(onchange).toHaveBeenCalledOnce();
		const rows = onchange.mock.calls[0]?.[0] as Point[];
		expect(rows[0]?.x).toBe(0);
		close(rows[2]?.x, 22 * gpm);
		expect(
			screen.getByText('Pasted 3 values of flow in gpm.', { selector: 'p' })
		).toBeInTheDocument();
	});

	it('names the NPSHr cells with its capitals', () => {
		render(PointsTable, {
			caption: 'NPSH required (optional)',
			rows: [],
			x: { label: 'Flow', category: 'flow', bounds: {} },
			y: { label: 'NPSHr', category: 'head', bounds: {} },
			units: IMPERIAL_UNITS,
			minRows: 2,
			onchange: vi.fn()
		});
		expect(screen.getByRole('textbox', { name: 'Point 1 NPSHr (ft)' })).toBeInTheDocument();
	});

	it('clears every written cell’s own text and error, though the value pasted is the one it held', async () => {
		const onchange = table([
			{ x: 0, y: 46 * ft },
			{ x: 10 * gpm, y: 40 * ft },
			{ x: 20 * gpm, y: 30 * ft }
		]);
		const second = screen.getByRole('textbox', { name: 'Point 2 flow (gpm)' });
		await fireEvent.input(second, { target: { value: '3OO' } });
		await fireEvent.change(second);
		expect(second).toHaveAttribute('aria-invalid', 'true');
		await paste(screen.getByRole('textbox', { name: 'Point 1 flow (gpm)' }), '0\n10\n20');
		expect(second).toHaveValue('10');
		expect(second).not.toHaveAttribute('aria-invalid');
		await fireEvent.change(second);
		expect(onchange).toHaveBeenCalledOnce();
	});
});
