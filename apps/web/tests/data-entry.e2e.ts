import { expect, test, type Locator } from '@playwright/test';
import { addFirst, buildPane, currentHeading, setNumber, solveConverged } from './support';

/**
 * Data entry (proposal usability-entry.md): a new project in US units, as a first-time user
 * meets it, built through the panel navigator with values typed in other units, a pump curve
 * pasted from a spreadsheet in metric, and solved against the real API.
 *
 *   Reservoir R1 → Pump P1 → Reservoir R2
 *
 * Illustrative test input: made-up levels and a made-up pump curve, not a real pump's data.
 */

/** Paste `text` into a field as the browser does from the clipboard. */
async function pasteInto(field: Locator, text: string): Promise<void> {
	await field.evaluate((element, pasted) => {
		const data = new DataTransfer();
		data.setData('text/plain', pasted);
		element.dispatchEvent(
			new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true })
		);
	}, text);
}

/** True when an element's text is cut off (its content is wider than its box). */
async function cutOff(locator: Locator): Promise<boolean> {
	return locator.evaluate((element) => element.scrollWidth > element.clientWidth + 0.5);
}

test('a new US project: round pipe lengths, units typed and checked, a curve pasted, solved', async ({
	page
}) => {
	await page.goto('/');
	await page.getByRole('link', { name: 'New project' }).click();
	const panel = buildPane(page);
	await expect(panel.getByRole('heading', { name: 'Start the network' })).toBeVisible();
	await addFirst(page, 'Reservoir', 'Reservoir R1');
	await setNumber(panel, /^Liquid level/, '10');

	// A new connection's pipe is a round 30 ft where lengths show in feet (§5).
	await panel.getByRole('button', { name: 'Add after' }).click();
	const dialog = page.getByRole('dialog', { name: /^Add after/ });
	await expect(dialog).toContainText('with 30 ft of carbon steel schedule 40 pipe');
	await dialog.getByRole('combobox', { name: 'Component' }).selectOption({ label: 'Pump' });
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect(currentHeading(page)).toHaveText('Pump P1');

	// Previous names the reservoir in full; "Previous" is in its name, not beside it (§4).
	const previous = panel.getByRole('button', { name: /^Previous/ });
	await expect(previous).toHaveAccessibleName('Previous: Reservoir R1');
	await expect(previous).toHaveText('Reservoir R1');
	expect(await cutOff(previous.locator('span.truncate'))).toBe(false);
	const next = panel.getByRole('button', { name: /^Next/ });
	await expect(next).toHaveAccessibleName('Next: connect discharge');
	expect(await cutOff(next.locator('span.truncate'))).toBe(false);
	// At the wide layout's narrowest (1024 px) too: each button is sized by its name, so the
	// short one leaves the room to "connect discharge" (cut there by equal halves; §10 item 5).
	const viewport = page.viewportSize();
	if (viewport && viewport.width >= 1024) {
		await page.setViewportSize({ width: 1024, height: 768 });
		expect(await cutOff(previous.locator('span.truncate'))).toBe(false);
		expect(await cutOff(next.locator('span.truncate'))).toBe(false);
		await page.setViewportSize(viewport);
	}

	// The pump's curve pasted from a spreadsheet with metric headings (§6): converted, stored.
	const first = panel.getByRole('textbox', { name: 'Point 1 flow (gpm)' });
	await pasteInto(first, 'Flow (m3/h)\tHead (m)\n0\t46\n68\t40\n114\t30\n136\t24\n');
	// Shown under the table, and said by the polite line the paste drew (§6, Said).
	const said = 'Pasted 4 points: flow in m³/h, head in m.';
	await expect(panel.locator('p').filter({ hasText: said })).toBeVisible();
	await expect(panel.locator('[aria-live="polite"]').filter({ hasText: said })).toHaveCount(1);
	// 68 m³/h = 68/3600 m³/s ÷ (231 × 0.0254³ / 60) m³/s per gpm = 299.4 gpm (6 digits shown).
	const gpm = (231 * 0.0254 ** 3) / 60;
	await expect(panel.getByRole('textbox', { name: 'Point 2 flow (gpm)' })).toHaveValue(
		String(Number((68 / 3600 / gpm).toPrecision(6)))
	);
	await expect(panel.getByRole('textbox', { name: 'Point 4 head (ft)' })).toHaveValue(
		String(Number((24 / 0.3048).toPrecision(6)))
	);
	await expect(panel.getByText(/needs a curve/)).toHaveCount(0);

	// The suction pipe: 30 ft, and a length typed in metres is converted and said so (§3).
	await panel.getByRole('tab', { name: 'Piping' }).click();
	await panel.getByRole('button', { name: /^Suction/ }).click();
	const length = panel.getByRole('textbox', { name: 'Length (ft)' });
	await expect(length).toHaveValue('30');
	await length.fill('12 m');
	await length.press('Enter');
	await expect(length).toHaveValue(String(Number((12 / 0.3048).toPrecision(6))));
	await expect(length).toHaveAccessibleDescription(/Converted from 12 m\./);
	await length.fill('40 ft');
	await length.press('Enter');
	await expect(length).toHaveValue('40');

	// The discharge tank: a gauge field refuses an absolute pressure, and takes a gauge one.
	await panel.getByRole('tab', { name: 'Properties' }).click();
	await panel.getByRole('button', { name: 'Add after' }).click();
	await dialog.getByRole('combobox', { name: 'Component' }).selectOption({ label: 'Reservoir' });
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect(currentHeading(page)).toHaveText('Reservoir R2');
	await setNumber(panel, /^Liquid level/, '20');
	// Surface pressure is a core field: in sight without opening anything.
	const surface = panel.getByRole('textbox', { name: 'Surface pressure (psig)' });
	await surface.fill('14.7 psia');
	await surface.press('Enter');
	await expect(surface).toHaveAttribute('aria-invalid', 'true');
	await expect(panel.getByRole('alert')).toHaveText(
		'This is a gauge pressure (psig): an absolute value needs the atmospheric pressure subtracted first.'
	);
	await surface.fill('2 psig');
	await surface.press('Enter');
	await expect(surface).not.toHaveAttribute('aria-invalid', 'true');
	await expect(surface).toHaveValue('2');

	const solved = await solveConverged(page);
	expect(solved.converged).toBe(true);
});

// loose-ends.md §4 CS-14: a flow column a sheet may have grouped by points ("1.000" for one
// thousand) is read as decimals, as everywhere, and the note under the table warns of it.
test('a pasted column that may group its thousands with points: read as decimals, with a warning', async ({
	page
}) => {
	await page.goto('/');
	await page.getByRole('link', { name: /^Pump transfer/ }).click();
	await expect(currentHeading(page)).toHaveText('Suction tank');
	const panel = buildPane(page);
	await panel.getByRole('button', { name: /^Next/ }).click();
	await expect(currentHeading(page)).toHaveText('Transfer pump');
	const head = panel.getByRole('table', { name: 'Head curve (at rated speed)' });
	const first = head.getByRole('textbox', { name: 'Point 1 flow (L/s)' });
	await pasteInto(first, 'Flow (m3/h)\tHead (m)\n0\t46\n1.000\t40\n1.500\t30\n2.000\t24\n');
	await expect(
		panel.locator('p').filter({ hasText: 'Pasted 4 points: flow in m³/h, head in m.' })
	).toBeVisible();
	const warning =
		'Read as decimals: “1.000” is 1, not 1000. If the data sheet groups thousands with points, the flows are 1000 times too small: take the points out and paste again.';
	await expect(panel.getByText(warning, { exact: true })).toBeVisible();
	await expect(panel.locator('[aria-live="polite"]').filter({ hasText: warning })).toHaveCount(1);
	// Stored as read: 1 m³/h = 1/3600 m³/s = 1/3.6 L/s (6 digits shown).
	await expect(head.getByRole('textbox', { name: 'Point 2 flow (L/s)' })).toHaveValue(
		String(Number((1 / 3.6).toPrecision(6)))
	);
	expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
		true
	);
});
