import { expect, test } from '@playwright/test';
import { cellText, openCurveTable, resultsView, solveConverged } from './support';

/**
 * The pump chart's panels (proposal pump-chart.md §4), against the real app and API, on desktop
 * and on a phone: the pump example's efficiency, shaft-power and NPSH panels from the API's
 * curves, NPSHa along the computed system curve, the readout at the duty agreeing with the Pumps
 * table, a panel folded to its strip from its axis (remembered after a reload), and no sideways
 * scrolling.
 */

test('draws the efficiency, power and NPSH panels and reads them at the duty', async ({
	page,
	isMobile
}) => {
	await page.goto('/');
	await page.getByRole('link', { name: /Pump transfer/ }).click();
	await expect(page).toHaveURL(/\/p#[A-Za-z0-9_-]+$/);
	await solveConverged(page);
	const pumps = await resultsView(page, 'Pumps');
	const figure = pumps.getByRole('figure').first();
	await expect(figure.getByText(/System curve: the network/)).toBeVisible({ timeout: 30_000 });

	const chart = figure.getByRole('img');
	await expect(chart).toHaveAccessibleName(
		/below, on the same flow axis: efficiency, shaft power, npsh/
	);
	// Each panel open, folded from its axis (owner, 2026-12-20: the panels opened and folded inside
	// the chart).
	for (const name of ['efficiency', 'shaft power', 'npsh'])
		await expect(figure.getByRole('button', { name: `Fold the ${name} panel` })).toHaveAttribute(
			'aria-expanded',
			'true'
		);

	// At the duty, the efficiency read from the chart is the table's (the duty is a sample's
	// neighbour, so the drawn line agrees to the table's four figures within a few units).
	const readAt = figure.locator('[data-pump-reading] p').first();
	await expect(readAt).toHaveText(/^At the duty /);
	const readout = figure.locator('[data-pump-readout]');
	await expect(readout).toContainText('Efficiency');
	await expect(readout).toContainText('NPSHa');
	const table = pumps.getByRole('table').first();
	const efficiency = Number(
		(await cellText(table, 'Transfer pump', 'Efficiency %')).replace(/[^\d.]/g, '')
	);
	const read = Number(/Efficiency\s+([\d.]+) %/.exec(await readout.innerText())![1]);
	expect(Math.abs(read - efficiency)).toBeLessThan(0.05 * efficiency);

	// No slider in sight (owner, 2026-12-20): the pointer over the chart reads, and a mouse that
	// leaves it gives the readout back to the duty; every field stays where it is meanwhile.
	const slider = figure.getByRole('slider', { name: 'Read at flow' });
	const before = await readout.boundingBox();
	if (!isMobile) {
		const box = (await chart.boundingBox())!;
		await chart.hover({ position: { x: box.width * 0.55, y: box.height * 0.3 } });
		await expect(readAt).toHaveText(/^At \d/);
		expect((await readout.boundingBox())!.height).toBe(before!.height);
		await figure.getByRole('button', { name: 'Show data table of the pump chart' }).hover();
		await expect(readAt).toHaveText(/^At the duty /);
	}
	// The slider, for the keyboard, shows once it has the focus; Escape returns to the duty.
	await slider.focus();
	await expect(slider).toBeInViewport();
	await page.keyboard.press('Home');
	await expect(readAt).toHaveText(/^At 0 /);
	expect((await readout.boundingBox())!.height).toBe(before!.height);
	await page.keyboard.press('Escape');
	await expect(readAt).toHaveText(/^At the duty /);

	// Folding a panel is remembered in this browser.
	await figure.getByRole('button', { name: 'Fold the shaft power panel' }).click();
	await expect(figure.getByRole('button', { name: 'Open the shaft power panel' })).toHaveAttribute(
		'aria-expanded',
		'false'
	);
	await expect(chart).toHaveAccessibleName(/below, on the same flow axis: efficiency, npsh/);
	await figure.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	// Each curve table in its disclosure, opened first (proposal pumps-results-layout.md §9 S7).
	await expect(await openCurveTable(figure, 'Efficiency curve at 100 % speed')).toBeVisible();
	// Gone, not folded away: hidden ones counted too.
	await expect(
		figure.getByRole('table', { name: /Shaft power curve/, includeHidden: true })
	).toHaveCount(0);
	await openCurveTable(figure, 'System curve');
	await expect(figure.getByRole('columnheader', { name: /NPSHa/ })).toBeVisible();
	expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
		true
	);
	await page.reload();
	await solveConverged(page);
	const again = await resultsView(page, 'Pumps');
	await expect(again.getByRole('button', { name: 'Open the shaft power panel' })).toHaveAttribute(
		'aria-expanded',
		'false',
		{ timeout: 30_000 }
	);
});
