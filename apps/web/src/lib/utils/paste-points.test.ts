/**
 * Points pasted into a curve's table (proposal usability-entry.md §6). Expected values are the
 * unit definitions restated (NIST SP 811, the 1959 yard and pound), never the code under test.
 */
import { describe, expect, it } from 'vitest';
import { readPastedPoints, type PasteAxis } from './paste-points';
import { IMPERIAL_UNITS, SI_UNITS } from './units';

const ft = 0.3048;
const gpm = (231 * 0.0254 ** 3) / 60;

const FLOW: PasteAxis = { label: 'Flow', category: 'flow', bounds: { minimum: 0 } };
const HEAD: PasteAxis = { label: 'Head', category: 'head', bounds: {} };
const NPSHR: PasteAxis = { label: 'NPSHr', category: 'head', bounds: { minimum: 0 } };
const EFFICIENCY: PasteAxis = {
	label: 'Efficiency',
	category: 'fraction',
	bounds: { exclusiveMinimum: 0, maximum: 1 }
};

function close(actual: number | undefined, expected: number) {
	expect(actual).toBeDefined();
	expect(Math.abs((actual as number) - expected)).toBeLessThanOrEqual(Math.abs(expected) * 1e-14);
}

function ok(result: ReturnType<typeof readPastedPoints>) {
	if (!result?.ok) throw new Error(result ? result.error : 'not a paste');
	return result;
}

function refused(result: ReturnType<typeof readPastedPoints>) {
	if (!result || result.ok) throw new Error('accepted');
	return result.error;
}

describe('readPastedPoints', () => {
	it('leaves one value to the field: no tab, one line', () => {
		expect(readPastedPoints('300', 'x', FLOW, HEAD, IMPERIAL_UNITS)).toBeNull();
		expect(readPastedPoints('300 gpm', 'x', FLOW, HEAD, IMPERIAL_UNITS)).toBeNull();
		expect(readPastedPoints('  300\n', 'x', FLOW, HEAD, IMPERIAL_UNITS)).toBeNull();
	});

	it('reads a spreadsheet table (tabs), in the display units without a heading', () => {
		const pasted = ok(
			readPastedPoints('0\t150\r\n300\t130\r\n500\t100\r\n', 'x', FLOW, HEAD, IMPERIAL_UNITS)
		);
		expect(pasted.columns).toEqual(['x', 'y']);
		expect(pasted.rows).toHaveLength(3);
		close(pasted.rows[1]?.x, 300 * gpm);
		close(pasted.rows[1]?.y, 130 * ft);
		expect(pasted.rows[0]?.x).toBe(0);
		expect(pasted.summary).toBe('Pasted 3 points: flow in gpm, head in ft.');
	});

	it('reads a two-column paste as both columns, whichever cell it was pasted into', () => {
		const pasted = ok(readPastedPoints('0\t150\n300\t130', 'y', FLOW, HEAD, IMPERIAL_UNITS));
		expect(pasted.columns).toEqual(['x', 'y']);
		close(pasted.rows[1]?.y, 130 * ft);
	});

	it('reads a column into the column pasted into', () => {
		const pasted = ok(readPastedPoints('150\n130\n100', 'y', FLOW, HEAD, IMPERIAL_UNITS));
		expect(pasted.columns).toEqual(['y']);
		expect(pasted.rows.map((r) => r.x)).toEqual([undefined, undefined, undefined]);
		close(pasted.rows[2]?.y, 100 * ft);
		expect(pasted.summary).toBe('Pasted 3 values of head in ft.');
	});

	it('reads the units of a heading row and converts them', () => {
		const pasted = ok(
			readPastedPoints('Flow (m3/h)\tHead [m]\n0\t45\n36\t40', 'x', FLOW, HEAD, IMPERIAL_UNITS)
		);
		expect(pasted.rows).toHaveLength(2);
		close(pasted.rows[1]?.x, 36 / 3600);
		expect(pasted.rows[1]?.y).toBe(40);
		expect(pasted.summary).toBe('Pasted 2 points: flow in m³/h, head in m.');
	});

	it('takes a heading without a unit as the display unit', () => {
		const pasted = ok(readPastedPoints('Q\tH\n10\t20\n20\t18', 'x', FLOW, HEAD, SI_UNITS));
		close(pasted.rows[0]?.x, 10e-3);
		expect(pasted.rows[0]?.y).toBe(20);
	});

	it('reads a data sheet copied with spaces, and a unit on each cell', () => {
		const spaced = ok(
			readPastedPoints('0   150\n300 130\n500  100', 'x', FLOW, HEAD, IMPERIAL_UNITS)
		);
		close(spaced.rows[2]?.x, 500 * gpm);
		const unitInCells = ok(
			readPastedPoints('0 gpm\t150 ft\n300 gpm\t40 m', 'x', FLOW, HEAD, IMPERIAL_UNITS)
		);
		expect(unitInCells.rows[1]?.y).toBe(40);
	});

	it('drops a first column that numbers the points (this table, or a data sheet)', () => {
		const pasted = ok(
			readPastedPoints(
				'#\tFlow (gpm)\tHead (ft)\n1\t0\t150\n2\t300\t130',
				'x',
				FLOW,
				HEAD,
				IMPERIAL_UNITS
			)
		);
		expect(pasted.rows).toHaveLength(2);
		close(pasted.rows[1]?.x, 300 * gpm);
		close(pasted.rows[1]?.y, 130 * ft);
	});

	it('reads percentages for an efficiency curve', () => {
		const pasted = ok(readPastedPoints('70\n82\n78', 'y', FLOW, EFFICIENCY, SI_UNITS));
		close(pasted.rows[0]?.y, 0.7);
		close(pasted.rows[1]?.y, 0.82);
		close(pasted.rows[2]?.y, 0.78);
	});

	it('refuses the whole paste for one bad cell, naming its row and column', () => {
		expect(refused(readPastedPoints('0\t150\n3OO\t130', 'x', FLOW, HEAD, IMPERIAL_UNITS))).toBe(
			'Nothing was pasted: row 2, flow, “3OO”: “OO” is not a unit this field takes. Enter it in m³/s, m³/h, L/s, L/min or gpm.'
		);
		expect(refused(readPastedPoints('0\t150\n-5\t130', 'x', FLOW, HEAD, IMPERIAL_UNITS))).toBe(
			'Nothing was pasted: row 2, flow, “-5”: Must be at least 0 gpm.'
		);
		expect(
			refused(
				readPastedPoints('Flow (psi)\tHead (ft)\n1\t2\n3\t4', 'x', FLOW, HEAD, IMPERIAL_UNITS)
			)
		).toBe(
			'Nothing was pasted: the flow column’s unit in the heading, “psi”: “psi” is not a unit this field takes. Enter it in m³/s, m³/h, L/s, L/min or gpm.'
		);
	});

	it('refuses commas, which it cannot read without guessing', () => {
		expect(refused(readPastedPoints('1,000\n2,000', 'x', FLOW, HEAD, IMPERIAL_UNITS))).toMatch(
			/a comma can be a decimal mark, a thousands separator or a list/
		);
	});

	it('refuses more than two columns, and ragged rows', () => {
		expect(
			refused(readPastedPoints('0\t150\t0.5\n300\t130\t0.7', 'x', FLOW, HEAD, IMPERIAL_UNITS))
		).toBe(
			'Nothing was pasted: this table takes one column or two (Flow, Head), and 3 were copied. Copy the two columns alone, or with a first column of point numbers headed “#”.'
		);
		expect(refused(readPastedPoints('0\t150\n300', 'x', FLOW, HEAD, IMPERIAL_UNITS))).toBe(
			'Nothing was pasted: some rows have fewer cells than others.'
		);
		expect(refused(readPastedPoints('Flow\tHead\n', 'x', FLOW, HEAD, IMPERIAL_UNITS))).toBe(
			'Nothing was pasted: no rows of numbers.'
		);
	});

	// The review of 2026-11-24 (usability-entry.md §10): each of these was misread before.
	it("reads the unit of a single column's heading, though spaces split the heading", () => {
		const pasted = ok(readPastedPoints('Flow (gpm)\r\n0\r\n100\r\n200', 'x', FLOW, HEAD, SI_UNITS));
		expect(pasted.rows).toHaveLength(3);
		close(pasted.rows[1]?.x, 100 * gpm);
		expect(pasted.summary).toBe('Pasted 3 values of flow in gpm.');
		const spaced = ok(
			readPastedPoints('Flow (gpm) Head (ft)\n0 150\n300 130', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(spaced.rows[1]?.x, 300 * gpm);
		close(spaced.rows[1]?.y, 130 * ft);
	});

	it('reads a heading of bare units, one per column', () => {
		const pasted = ok(readPastedPoints('gpm\tft\n0\t150\n300\t130', 'x', FLOW, HEAD, SI_UNITS));
		close(pasted.rows[1]?.x, 300 * gpm);
		close(pasted.rows[1]?.y, 130 * ft);
	});

	it('refuses a heading whose units cannot be put one to a column', () => {
		expect(
			refused(
				readPastedPoints('Q [gpm]\tH [ft]\tEff (%)\n0\t150\n300\t130', 'x', FLOW, HEAD, SI_UNITS)
			)
		).toBe(
			'Nothing was pasted: the heading has 3 cells over 2 columns. Put each column’s unit in brackets after its name, “Flow (gpm)”, or leave the heading out.'
		);
		// "in" is a unit (inches) as well as a word: refused, never read as one or the other.
		expect(refused(readPastedPoints('Flow in gpm\n0\n100', 'x', FLOW, HEAD, SI_UNITS))).toMatch(
			/names 2 units \(in, gpm\) for 1 column/
		);
	});

	it('takes a first row with no letter as data, refusing it rather than dropping it', () => {
		expect(refused(readPastedPoints('-\n2.1\n2.8\n3.5', 'y', FLOW, HEAD, SI_UNITS))).toBe(
			'Nothing was pasted: row 1, head, “-”: Enter a number, e.g. 12.5 or 1.2e-3.'
		);
		expect(refused(readPastedPoints('0\t—\n300\t130', 'x', FLOW, HEAD, SI_UNITS))).toMatch(
			/^Nothing was pasted: row 1, head, “—”/
		);
	});

	it('keeps a first column counting 1, 2, 3 unless its heading names point numbers', () => {
		expect(
			refused(readPastedPoints('1\t50\t0.6\n2\t45\t0.7\n3\t38\t0.65', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/and 3 were copied/);
		expect(
			refused(
				readPastedPoints('Q (L/s)\tH (m)\tEff\n1\t50\t0.6\n2\t45\t0.7', 'x', FLOW, HEAD, SI_UNITS)
			)
		).toMatch(/and 3 were copied/);
		const numbered = ok(
			readPastedPoints('No.\tQ (L/s)\tH (m)\n1\t0\t50\n2\t10\t45', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(numbered.rows[1]?.x, 10e-3);
		expect(numbered.rows[1]?.y).toBe(45);
	});

	it('says capitals matter in a heading too', () => {
		expect(refused(readPastedPoints('MM\n1\n2', 'y', FLOW, HEAD, SI_UNITS))).toMatch(
			/mind the capitals/
		);
	});
	// The second review (usability-entry.md §10 item 5): each of these was misread before.
	it('refuses an empty cell, never closing the column up; a trailing line break is no row', () => {
		expect(
			refused(readPastedPoints('151\r\n\r\n101\r\n81\r\n', 'y', FLOW, HEAD, IMPERIAL_UNITS))
		).toBe('Nothing was pasted: row 2, head is empty.');
		expect(refused(readPastedPoints('\r\n100\r\n80', 'y', FLOW, HEAD, IMPERIAL_UNITS))).toBe(
			'Nothing was pasted: row 1, head is empty.'
		);
		expect(
			refused(readPastedPoints('0\t150\r\n\t\r\n500\t100', 'x', FLOW, HEAD, IMPERIAL_UNITS))
		).toBe('Nothing was pasted: row 2, flow is empty.');
		expect(
			ok(readPastedPoints('150\r\n130\r\n\r\n', 'y', FLOW, HEAD, IMPERIAL_UNITS)).rows
		).toHaveLength(2);
		expect(readPastedPoints('300\r\n', 'x', FLOW, HEAD, IMPERIAL_UNITS)).toBeNull();
	});

	it('refuses a heading word it cannot read, rather than passing it over', () => {
		for (const heading of [
			'Flow l/sec',
			'Flow m3/hour',
			'Flow MGD',
			'Flow m^3/h',
			'Flow Imp gpm',
			'Q UK gpm'
		]) {
			expect(
				refused(readPastedPoints(`${heading}\n0\n20`, 'x', FLOW, HEAD, IMPERIAL_UNITS)),
				heading
			).toMatch(
				/^Nothing was pasted: the heading has “[^”]+”(, “[^”]+”)*, which this table does not read as a column’s name or a unit it takes\./
			);
		}
		expect(refused(readPastedPoints('Head mWC\n10\n20', 'y', FLOW, HEAD, IMPERIAL_UNITS))).toMatch(
			/“mWC”/
		);
		// A first cell such as "n/a" or "Shutoff" is a heading it cannot read, not one dropped.
		expect(refused(readPastedPoints('n/a\n2.1\n2.8', 'y', FLOW, NPSHR, SI_UNITS))).toMatch(
			/“n\/a”/
		);
		expect(refused(readPastedPoints('Shutoff\n150\n130', 'y', FLOW, HEAD, SI_UNITS))).toMatch(
			/“Shutoff”/
		);
	});

	it('reads a name and a unit run together, and "US gpm"', () => {
		const slashed = ok(readPastedPoints('Q/gpm\tH/ft\n0\t150\n500\t80', 'x', FLOW, HEAD, SI_UNITS));
		close(slashed.rows[1]?.x, 500 * gpm);
		close(slashed.rows[1]?.y, 80 * ft);
		const joined = ok(
			readPastedPoints('flow_gpm\thead_ft\n0\t150\n500\t80', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(joined.rows[1]?.x, 500 * gpm);
		const us = ok(readPastedPoints('Flow US gpm\n0\n500', 'x', FLOW, HEAD, SI_UNITS));
		close(us.rows[1]?.x, 500 * gpm);
	});

	it('refuses a heading naming another column, or the columns in the other order', () => {
		expect(
			refused(readPastedPoints('Head (ft)\tFlow (gpm)\n150\t0\n80\t500', 'x', FLOW, HEAD, SI_UNITS))
		).toBe(
			'Nothing was pasted: the heading names the columns in the other order. This table takes flow, then head.'
		);
		expect(
			refused(
				readPastedPoints('Flow (gpm)\tEfficiency (%)\n0\t0\n500\t80', 'x', FLOW, HEAD, SI_UNITS)
			)
		).toBe(
			'Nothing was pasted: the heading names efficiency. This paste fills flow, then head: name each column over its own, or name none.'
		);
		expect(refused(readPastedPoints('Head (ft)\n150\n80', 'x', FLOW, HEAD, SI_UNITS))).toBe(
			'Nothing was pasted: the heading names head. This paste fills flow: name it so, or name nothing.'
		);
	});

	it('refuses rows that could be numbers grouped by a space ("1 000"), unless shown to be a table', () => {
		for (const text of ['1 000\r\n2 000\r\n3 000', '1 200\n2 400\n3 600']) {
			expect(refused(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS)), text).toMatch(
				/each row could be one number with its thousands grouped by a space/
			);
		}
		// A no-break or thin space inside a number keeps it one cell, refused as a number.
		const nbsp = String.fromCodePoint(0xa0);
		const thin = String.fromCodePoint(0x202f);
		expect(refused(readPastedPoints(`1${nbsp}000\n2${thin}000`, 'x', FLOW, HEAD, SI_UNITS))).toBe(
			`Nothing was pasted: row 1, flow, “1${nbsp}000”: Enter a number, e.g. 12.5 or 1.2e-3.`
		);
		// "0 150" cannot be a grouped number (a group never starts with 0): a table.
		expect(
			ok(readPastedPoints('0 150\n300 130\n500 100', 'x', FLOW, HEAD, SI_UNITS)).rows
		).toHaveLength(3);
		// A heading naming two columns says it is a table.
		const headed = ok(
			readPastedPoints('Flow (gpm) Head (ft)\n300 130\n500 100', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(headed.rows[0]?.x, 300 * gpm);
	});

	it('reads semicolons as separators in text without tabs, never inside tabbed cells', () => {
		const semi = ok(readPastedPoints('0;50\n10;45', 'x', FLOW, HEAD, SI_UNITS));
		close(semi.rows[1]?.x, 10e-3);
		expect(semi.rows[1]?.y).toBe(45);
		expect(ok(readPastedPoints('0 ; 50\n10 ; 45', 'x', FLOW, HEAD, SI_UNITS)).rows[1]?.y).toBe(45);
		expect(refused(readPastedPoints('0;1\t50\n10\t45', 'x', FLOW, HEAD, SI_UNITS))).toMatch(
			/row 1, flow, “0;1”/
		);
	});

	it('reads a spreadsheet heading cell with a line break in it (in quotes)', () => {
		const pasted = ok(
			readPastedPoints(
				'"Flow\n(gpm)"\t"Head\n(ft)"\r\n0\t100\r\n500\t80\r\n',
				'x',
				FLOW,
				HEAD,
				SI_UNITS
			)
		);
		close(pasted.rows[1]?.x, 500 * gpm);
		close(pasted.rows[1]?.y, 80 * ft);
	});

	it('refuses efficiencies that may be fractions unless a unit says which', () => {
		expect(refused(readPastedPoints('0.6\n0.75\n0.7', 'y', FLOW, EFFICIENCY, SI_UNITS))).toBe(
			'Nothing was pasted: every efficiency is 1 % or less, so they may be fractions (0.75 for 75 %). Head the column “Efficiency (%)” if they are percentages, or “Efficiency (-)” if they are fractions.'
		);
		const fractions = ok(
			readPastedPoints('Efficiency (-)\n0.6\n0.75', 'y', FLOW, EFFICIENCY, SI_UNITS)
		);
		expect(fractions.rows.map((row) => row.y)).toEqual([0.6, 0.75]);
		expect(fractions.summary).toBe('Pasted 2 values of efficiency as a fraction.');
		expect(
			ok(readPastedPoints('η [-]\n0.6\n0.8', 'y', FLOW, EFFICIENCY, SI_UNITS)).rows[1]?.y
		).toBe(0.8);
		const percent = ok(readPastedPoints('Eff (%)\n0.6\n0.75', 'y', FLOW, EFFICIENCY, SI_UNITS));
		close(percent.rows[1]?.y, 0.0075);
	});

	it('names the units the cells were in, and refuses a cell against its heading', () => {
		const cells = ok(readPastedPoints('100 gpm\t50 ft\n200 gpm\t40 ft', 'x', FLOW, HEAD, SI_UNITS));
		expect(cells.summary).toBe('Pasted 2 points: flow in gpm, head in ft.');
		const mixed = ok(readPastedPoints('100 gpm\t50\n10\t40', 'x', FLOW, HEAD, SI_UNITS));
		expect(mixed.summary).toBe('Pasted 2 points: flow in gpm and L/s, head in m.');
		expect(
			refused(readPastedPoints('Flow (L/s)\tHead (m)\n100 gpm\t50', 'x', FLOW, HEAD, SI_UNITS))
		).toBe('Nothing was pasted: row 1, flow, “100 gpm”: the heading says L/s.');
	});

	it('keeps an acronym as written in its messages', () => {
		expect(ok(readPastedPoints('NPSHr (m)\n2\n3', 'y', FLOW, NPSHR, SI_UNITS)).summary).toBe(
			'Pasted 2 values of NPSHr in m.'
		);
	});

	// The third review (usability-entry.md §10 item 6): each of these was misread before.
	it('refuses a heading that names a column over another, or point numbers over values', () => {
		for (const [text, at] of [
			['#\tFlow\n1\t0\n2\t100\n3\t200', 'x'],
			['No.\tHead\n1\t150\n2\t140\n3\t120', 'y'],
			['Pt.\tHead\n1\t150\n2\t140', 'y'],
			['No. Flow\n1 0\n2 100\n3 200', 'x'],
			['Head\t#\n150\t1\n140\t2', 'x']
		] as const) {
			expect(refused(readPastedPoints(text, at, FLOW, HEAD, SI_UNITS)), text).toMatch(
				/^Nothing was pasted: the heading names point numbers over a column of values\./
			);
		}
		expect(refused(readPastedPoints('\tFlow\n1\t0\n2\t100', 'x', FLOW, HEAD, SI_UNITS))).toMatch(
			/^Nothing was pasted: the heading does not name the columns one over each\./
		);
		// "Discharge head" is a head, not a flow and a head: "discharge" is not read.
		expect(
			refused(readPastedPoints('Discharge head\tFlow\n150\t0\n140\t100', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/“Discharge”/);
		expect(
			refused(readPastedPoints('Total head\tFlow\n150\t0\n140\t100', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/the columns in the other order/);
		// Still read: each column named over itself, or none named, and numbered rows dropped.
		for (const text of [
			'Flow\tHead\n0\t150\n10\t140',
			'Rate (gpm)\tHead (ft)\n0\t150\n10\t140',
			'gpm ft\n0 150\n10 140',
			'#\tFlow\tHead\n1\t0\t150\n2\t10\t140'
		]) {
			expect(ok(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS)).rows, text).toHaveLength(2);
		}
	});

	it('refuses grouped thousands with a decimal part ("1 000.0")', () => {
		for (const text of [
			'1 000.0\n2 000.0\n3 000.0',
			'12 500.5\n13 000.0\n14 250.0',
			'1 000\n1 200\n1 500.5'
		]) {
			expect(refused(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS)), text).toMatch(
				/each row could be one number with its thousands grouped by a space/
			);
		}
		expect(
			ok(readPastedPoints('Flow (gpm) Head (ft)\n300 130.5\n500 100.0', 'x', FLOW, HEAD, SI_UNITS))
				.rows
		).toHaveLength(2);
		expect(ok(readPastedPoints('0 150.5\n300 130.0', 'x', FLOW, HEAD, SI_UNITS)).rows).toHaveLength(
			2
		);
	});

	it('reads ordinary headings: a comma before the unit, "(US gpm)", "ft.", two lines, two-word names', () => {
		const comma = ok(readPastedPoints('Capacity, gpm\n100\n200\n300', 'x', FLOW, HEAD, SI_UNITS));
		close(comma.rows[0]?.x, 100 * gpm);
		const commaTab = ok(
			readPastedPoints('Capacity, gpm\tTotal head, ft\n0\t150\n100\t140', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(commaTab.rows[1]?.y, 140 * ft);
		const us = ok(readPastedPoints('Capacity (US gpm)\r\n0\r\n100\r\n', 'x', FLOW, HEAD, SI_UNITS));
		close(us.rows[1]?.x, 100 * gpm);
		const usPdf = ok(
			readPastedPoints('Flow (U.S. gpm) Head (ft.)\n0 150\n100 140', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(usPdf.rows[1]?.y, 140 * ft);
		const twoLines = ok(
			readPastedPoints('Flow Head\n(gpm) (ft)\n0 150\n100 140', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(twoLines.rows[1]?.x, 100 * gpm);
		close(twoLines.rows[1]?.y, 140 * ft);
		const quoted = ok(readPastedPoints('"Flow\n(gpm)"\n0\n100\n200\n', 'x', FLOW, HEAD, SI_UNITS));
		close(quoted.rows[1]?.x, 100 * gpm);
		for (const text of [
			'Flow rate (gpm)\tDeveloped head (ft)\n0\t150\n100\t140',
			'Flow-rate (gpm)\tTDH (ft)\n0\t150\n100\t140'
		]) {
			expect(ok(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS)).rows, text).toHaveLength(2);
		}
		expect(
			ok(
				readPastedPoints(
					'Flow (gpm)\tBowl efficiency (%)\n0\t1\n100\t70',
					'x',
					FLOW,
					EFFICIENCY,
					SI_UNITS
				)
			).rows
		).toHaveLength(2);
		expect(
			ok(readPastedPoints("NPSH req'd (ft)\n10\n12", 'y', FLOW, NPSHR, SI_UNITS)).rows
		).toHaveLength(2);
		// A comma in a value is still refused, tabs or not.
		expect(
			refused(readPastedPoints('Flow\tHead\n1,000\t150\n2,000\t140', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/a comma can be a decimal mark/);
	});

	// The fourth review (usability-entry.md §10 item 7).
	it('reads a spaced heading line by line: a wrapped first column cannot pass for the second', () => {
		for (const [text, axis] of [
			['Required Flow (gpm)\nNPSH (ft)\n5 0\n6 300\n9 500', NPSHR],
			['Pump Flow (gpm)\nhead (ft)\n150 0\n130 300\n100 500', HEAD],
			['Total Capacity\nHead\n150 0\n130 300', HEAD],
			['Flow Total\n(gpm) Head (ft)\n0 150\n300 130', HEAD]
		] as const) {
			expect(refused(readPastedPoints(text, 'x', FLOW, axis, IMPERIAL_UNITS)), text).toMatch(
				/^Nothing was pasted: (the heading does not name the columns one over each|a line of the heading gives)/
			);
		}
		// Names on one line, symbols and units on the next: read.
		const symbols = ok(
			readPastedPoints('Flow rate Head\nQ [m³/h] H [m]\n0 50\n10 45', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(symbols.rows[1]?.x, 10 / 3600);
		expect(symbols.rows[1]?.y).toBe(45);
		// A one-column name wrapped onto two lines: read.
		expect(
			ok(readPastedPoints('Total dynamic\nhead (ft)\n150\n130', 'y', FLOW, HEAD, IMPERIAL_UNITS))
				.rows
		).toHaveLength(2);
		expect(
			refused(readPastedPoints('Flow Head\nH Q\n0 50\n10 45', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/the columns in the other order/);
	});

	it('refuses empty brackets, which name no unit', () => {
		for (const text of [
			'Q [m3/h]\tη [ ]\n10\t0.5\n30\t0.75',
			'Efficiency ( )\n0.5\n0.75\n0.7',
			'Flow\tEfficiency\n(gpm)\t( )\n10\t0.5\n30\t0.75'
		]) {
			expect(refused(readPastedPoints(text, 'y', FLOW, EFFICIENCY, SI_UNITS)), text).toBe(
				'Nothing was pasted: the heading has empty brackets. Name the unit in them, write (-) for fractions, or leave them out.'
			);
		}
		expect(
			refused(readPastedPoints('Flow ()\tHead ()\n0\t150 ft', 'x', FLOW, HEAD, SI_UNITS))
		).toBe(
			'Nothing was pasted: the heading has empty brackets. Name the unit in them or leave them out.'
		);
	});

	it('drops a first column headed by two point-number words', () => {
		for (const text of [
			'Point No.\tFlow (gpm)\tHead (ft)\n1\t0\t150\n2\t300\t130\n3\t500\t100',
			'Pt. No.\tFlow (gpm)\tHead (ft)\n1\t0\t150\n2\t300\t130',
			'Point Flow Head\nNo. (gpm) (ft)\n1 0 150\n2 300 130\n3 500 100'
		]) {
			const pasted = ok(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS));
			close(pasted.rows[1]?.x, 300 * gpm);
			close(pasted.rows[1]?.y, 130 * ft);
		}
	});

	it('reads a line of units alone under the names ("%", "(-)")', () => {
		const percent = ok(
			readPastedPoints('Efficiency\n%\n50\n75\n70', 'y', FLOW, EFFICIENCY, SI_UNITS)
		);
		close(percent.rows[1]?.y, 0.75);
		const fractions = ok(
			readPastedPoints('η\n[-]\n0.5\n0.75\n0.7', 'y', FLOW, EFFICIENCY, SI_UNITS)
		);
		expect(fractions.rows[1]?.y).toBe(0.75);
		// A bare dash is no fraction unit: "Pump - efficiency" over percentages reads them as %.
		close(
			ok(readPastedPoints('Pump - efficiency\n50\n75', 'y', FLOW, EFFICIENCY, SI_UNITS)).rows[1]?.y,
			0.75
		);
	});

	it('says why a fraction column refuses a value over 1', () => {
		expect(
			refused(readPastedPoints('Efficiency (-)\n50\n75', 'y', FLOW, EFFICIENCY, SI_UNITS))
		).toBe(
			'Nothing was pasted: row 1, efficiency, “50”: the heading reads this column as fractions (0.75 for 75 %), and 50 is more than 1. Head it “Efficiency (%)” if it holds percentages.'
		);
	});

	it('tells a headed column of grouped numbers it may be grouped, and names NPSHr as written', () => {
		expect(
			refused(readPastedPoints('Flow (gpm)\n1 000\n1 500', 'x', FLOW, HEAD, SI_UNITS))
		).toMatch(/each row could be one number with its thousands grouped by a space/);
		expect(refused(readPastedPoints('NPSHr (ft)\n15\n13', 'y', FLOW, HEAD, SI_UNITS))).toBe(
			'Nothing was pasted: the heading names NPSHr. This paste fills head: name it so, or name nothing.'
		);
	});

	// loose-ends.md §4 CS-14: a flow or head column that a sheet may have grouped by points
	// ("1.000" for one thousand) is read as decimals, as everywhere, and the note warns: never a
	// refusal, and nothing stored changes. 1 L/s = 0.001 m³/s; 1 m³/h = 1/3600 m³/s.
	const GROUPED_WARNING = (example: string, read: string, grouped: string, columns: string) =>
		`Read as decimals: “${example}” is ${read}, not ${grouped}. If the data sheet groups thousands with points, ${columns} 1000 times too small: take the points out and paste again.`;

	it('warns where a flow or head column may group its thousands with points, storing decimals', () => {
		const flows = ok(readPastedPoints('1.000\n1.500\n2.000', 'x', FLOW, HEAD, SI_UNITS));
		close(flows.rows[0]?.x, 1e-3);
		close(flows.rows[1]?.x, 1.5e-3);
		close(flows.rows[2]?.x, 2e-3);
		expect(flows.summary).toBe('Pasted 3 values of flow in L/s.');
		expect(flows.warning).toBe(GROUPED_WARNING('1.000', '1', '1000', 'the flows are'));
		// A curve's shutoff row and values under a thousand are whole numbers on such a sheet.
		const table = ok(
			readPastedPoints('0\t46\n500\t40\n1.000\t30\n1.500\t24', 'x', FLOW, HEAD, SI_UNITS)
		);
		expect(table.rows[2]).toEqual({ x: expect.closeTo(1e-3, 15), y: 30 });
		expect(table.summary).toBe('Pasted 4 points: flow in L/s, head in m.');
		expect(table.warning).toBe(GROUPED_WARNING('1.000', '1', '1000', 'the flows are'));
		// Both columns, a head column alone, and one row.
		expect(
			ok(readPastedPoints('1.200\t1.100\n1.500\t1.050', 'x', FLOW, HEAD, SI_UNITS)).warning
		).toBe(GROUPED_WARNING('1.200', '1.2', '1200', 'the flows and heads are'));
		expect(ok(readPastedPoints('1.250\n1.100', 'y', FLOW, HEAD, SI_UNITS)).warning).toBe(
			GROUPED_WARNING('1.250', '1.25', '1250', 'the heads are')
		);
		expect(ok(readPastedPoints('250.000\t20', 'x', FLOW, HEAD, SI_UNITS)).warning).toBe(
			GROUPED_WARNING('250.000', '250', '250000', 'the flow is')
		);
		// A leading sign, a unit on each cell, a heading's units: the number is what is read.
		expect(ok(readPastedPoints('+1.000\n+1.500', 'x', FLOW, HEAD, SI_UNITS)).warning).toBe(
			GROUPED_WARNING('1.000', '1', '1000', 'the flows are')
		);
		expect(
			ok(readPastedPoints('1.000 L/s\t20\n1.500 L/s\t18', 'x', FLOW, HEAD, SI_UNITS)).warning
		).toBe(GROUPED_WARNING('1.000', '1', '1000', 'the flows are'));
		const headed = ok(
			readPastedPoints('Flow (m3/h)\tHead (m)\n1.000\t40\n1.500\t30', 'x', FLOW, HEAD, SI_UNITS)
		);
		close(headed.rows[0]?.x, 1 / 3600);
		expect(headed.summary).toBe('Pasted 2 points: flow in m³/h, head in m.');
		expect(headed.warning).toBe(GROUPED_WARNING('1.000', '1', '1000', 'the flows are'));
	});

	it('does not warn where a column shows decimals, or holds what no sheet groups', () => {
		const warning = (text: string, at: 'x' | 'y' = 'x', y: PasteAxis = HEAD) =>
			ok(readPastedPoints(text, at, FLOW, y, SI_UNITS)).warning;
		// A group never starts with 0, nor has other than three digits after its point.
		expect(warning('0.500\n0.750')).toBeNull();
		expect(warning('12.5\n1.000')).toBeNull();
		expect(warning('1.25\n1.500')).toBeNull();
		expect(warning('1.0000\n1.5000')).toBeNull();
		expect(warning('1000.000\n2000.000')).toBeNull();
		// An exponent is decimal notation; a whole thousand or more would be written grouped.
		expect(warning('1.000e3\n1.500e3')).toBeNull();
		expect(warning('1500\n1.000')).toBeNull();
		// No point at all.
		expect(warning('0\t46\n500\t40\n750\t30')).toBeNull();
		// NPSHr and efficiency never reach a thousand: three decimals there are decimals.
		expect(warning('3.250\n3.500', 'y', NPSHR)).toBeNull();
		expect(warning('Efficiency (-)\n0.750\n0.820', 'y', EFFICIENCY)).toBeNull();
		expect(warning('75.000\n82.000', 'y', EFFICIENCY)).toBeNull();
	});

	it('reads a very long paste without failing (the table refuses it by its rows)', () => {
		const text = Array.from({ length: 130_000 }, (_, i) => `${i}\t${i}`).join('\n');
		expect(ok(readPastedPoints(text, 'x', FLOW, HEAD, SI_UNITS)).rows).toHaveLength(130_000);
	});
});
