import { gzipSync } from 'node:zlib';
import { expect, test, type Page } from '@playwright/test';
import { pumpTransferExample } from '../src/lib/utils/examples';
import {
	buildPane,
	cellText,
	currentHeading,
	resultsPane,
	resultsView,
	showPane,
	sig4,
	solveConverged
} from './support';

/**
 * Opt-in design checks (CLAUDE.md D19; proposal design-checks.md), against the real app and API,
 * on desktop and on a phone. The pump example runs at about 127 % of its best efficiency flow
 * (19.0 of 15 L/s) and moves 2.3 and 4.0 m/s in its pipes: with API 610's preferred region and a
 * 3 m/s maximum velocity, its operating region and two pipes fail; its NPSH margin passes the
 * HI 9.6.1-2012 preset, and its manufacturer data (allowable region, minimum flows, a 5.5 kW
 * motor under 6.1 kW of shaft power) give one more failure.
 */

function checkedExample() {
	const project = pumpTransferExample();
	project.settings.designChecks = {
		npshMargin: {
			minimumRatio: 1.1,
			minimumMargin: 1.0,
			source: { kind: 'preset', preset: 'hi961_2012_general' }
		},
		operatingRegion: {
			preferredMin: 0.7,
			preferredMax: 1.2,
			source: { kind: 'preset', preset: 'api610_por' }
		},
		pipeVelocity: { maximum: 3, source: { kind: 'user' } }
	};
	Object.assign(project.pumpLibrary[0]!, {
		allowableOperatingRegion: { flowMin: 0.006, flowMax: 0.026 },
		minimumContinuousStableFlow: 0.004,
		minimumThermalFlow: 0.003,
		motorRatedPower: 5500
	});
	return project;
}

test('lists the checks not met first, and draws their limits on the pump chart', async ({
	page
}) => {
	const encoded = gzipSync(Buffer.from(JSON.stringify(checkedExample()))).toString('base64url');
	await page.goto(`/p#${encoded}`);
	const solved = await solveConverged(page);
	await showPane(page, 'Results');

	// The Summary counts them and names those not met.
	const summary = resultsPane(page).getByRole('region', { name: 'Design checks' });
	await expect(summary).toContainText('4 not met · 4 met');
	await expect(summary).toContainText(
		'Operating region: Flow 126.6 % of the best efficiency flow, outside 70 % to 120 %'
	);
	await expect(summary).toContainText('and 1 more not met');

	// Checks: not met first, each naming its element, its value and its limit's source.
	await summary.getByRole('button', { name: 'All checks' }).click();
	const checks = resultsPane(page).getByRole('tabpanel', { name: 'Checks' });
	const notMet = checks.getByRole('region', { name: /^Not met/ });
	await expect(notMet.getByRole('heading')).toHaveText(/Not met \(4\)/);
	await expect(notMet).toContainText("Shaft power 6.119 kW, above the motor's rated 5.5 kW");
	await expect(notMet).toContainText('Velocity 3.981 m/s in pipe 1, above 3 m/s');
	await expect(notMet).toContainText('Limits: API 610 preset');
	const met = checks.getByRole('region', { name: /^Met/ });
	await expect(met).toContainText('NPSHa 12.74 m, at least the 4.039 m required');
	await expect(met).toContainText('Limits: HI 9.6.1-2012 (general) preset');
	await expect(checks).toContainText('as quoted by Datacor');
	// The API's own words are under Details.
	await met.getByText(/HI 9\.6\.1-2012 \(general\) preset · Details/).click();
	await expect(met.getByText(/= max\(NPSHr 3\.03913 m \+ 1 m, 1\.1 × NPSHr/)).toBeVisible();
	// A check not met never marks the Results tab (checks are not flags; it is a tab on phones).
	const tab = page.getByRole('tablist', { name: 'View' }).getByRole('tab', { name: /^Results/ });
	if (await tab.isVisible()) await expect(tab).toHaveAccessibleName('Results');

	// The pump chart: the limits shown, in notes, behind a chip.
	const pumps = await resultsView(page, 'Pumps');
	// Results per pump's NPSH reading is the ratio the check's minimum ratio limits: the API's NPSHa
	// ÷ NPSHr (12.74 m ÷ 3.039 m), shown by default, the absolute margin not (the owner,
	// 2026-11-12, nit 4; docs/proposals/pumps-nits.md item 4).
	const p1 = solved.pumpResults.P1!;
	const perPump = pumps.getByRole('table', { name: 'Results per pump' });
	expect(await cellText(perPump, 'Transfer pump', 'NPSH margin ratio')).toBe(
		sig4(p1.npshMarginRatio!)
	);
	expect(sig4(p1.npshMarginRatio!)).toBe(sig4(p1.npshAvailable! / p1.npshRequired!));
	await expect(perPump.getByRole('columnheader', { name: /^NPSH margin(?! ratio)/ })).toHaveCount(
		0
	);
	const figure = pumps.getByRole('figure').first();
	await expect(figure.getByText(/System curve: the network/)).toBeVisible({ timeout: 30_000 });
	const por = figure.getByText(
		/^Shaded blue \(POR\): the preferred operating region, 70 % to 120 %/
	);
	await expect(por).toContainText('10.5 to 18 L/s; API 610 preset');
	await expect(figure.getByText(/^Shaded grey \(AOR\)/)).toContainText('6 to 26 L/s at this speed');
	await expect(
		figure.getByText(/^Dash-dot line: the minimum continuous stable flow, 4 L\/s/)
	).toBeVisible();
	await expect(figure.getByText(/^Dotted on the NPSH panel/)).toContainText(
		'the greater of NPSHr + 1 m and 1.1 × NPSHr (HI 9.6.1-2012 (general) preset)'
	);
	await expect(
		figure.getByText(/^Dashed on the power panel: the motor's rated power, 5.5 kW/)
	).toBeVisible();
	await expect(figure.getByRole('img')).toHaveAccessibleName(/with the design checks' limits/);
	// No switch for them all (owner, 2026-12-20: the chips gone from the chart): each limit's legend
	// entry, a button over the canvas legend, hides what it names on the chart and shows it again;
	// the notes still tell it.
	const entry = figure.getByRole('button', { name: 'Preferred operating region (POR)' });
	await expect(entry).toHaveAttribute('aria-pressed', 'true');
	await entry.click();
	await expect(entry).toHaveAttribute('aria-pressed', 'false');
	await expect(por).toBeVisible();
	await entry.click();
	await expect(entry).toHaveAttribute('aria-pressed', 'true');
	expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
		true
	);
});

test('turns a check on in Settings, fills it from a preset, and solves with it', async ({
	page
}) => {
	const encoded = gzipSync(Buffer.from(JSON.stringify(pumpTransferExample()))).toString(
		'base64url'
	);
	await page.goto(`/p#${encoded}`);
	await page.getByRole('button', { name: 'Settings' }).click();
	const dialog = page.getByRole('dialog', { name: 'Settings' });
	// Opt-in, so behind their disclosure while all are off (proposal build-density.md §13).
	await dialog.getByText('Design checks', { exact: true }).click();
	const npsh = dialog.getByRole('checkbox', { name: 'NPSH margin' });
	await expect(npsh).not.toBeChecked();
	await npsh.check();
	await dialog.getByRole('button', { name: 'Use HI 9.6.1-2012 (general)' }).click();
	await expect(dialog.getByRole('textbox', { name: 'Minimum margin NPSHa − NPSHr' })).toHaveValue(
		'1'
	);
	await expect(dialog.getByRole('textbox', { name: 'Minimum ratio NPSHa / NPSHr' })).toHaveValue(
		'1.1'
	);
	await expect(dialog.getByText(/^Source: ANSI\/HI 9\.6\.1-2012/)).toBeVisible();
	// A limit typed by hand makes the source the user's.
	const velocity = dialog.getByRole('checkbox', { name: 'Pipe velocity' });
	await velocity.check();
	const maximum = dialog.getByRole('textbox', { name: 'Maximum velocity' });
	await maximum.fill('3');
	await maximum.press('Enter');
	await dialog.getByRole('button', { name: 'Done' }).click();
	await expect(dialog).toBeHidden();

	await solveConverged(page);
	await showPane(page, 'Results');
	const checks = await resultsView(page, 'Checks');
	await expect(checks.getByRole('region', { name: /^Not met \(2\)/ })).toBeVisible();
	await expect(checks.getByRole('region', { name: /^Met \(2\)/ })).toContainText(
		'Limits: your values'
	);
	// The checks travel with the link.
	await expect(page).toHaveURL(/\/p#/);
	const url = page.url();
	await page.goto('about:blank');
	await page.goto(url);
	await page.getByRole('button', { name: 'Settings' }).click();
	await expect(
		page.getByRole('dialog', { name: 'Settings' }).getByRole('checkbox', { name: 'NPSH margin' })
	).toBeChecked();
});

/** The accessible name of the focused element, or its tag where it has none ("BODY"). */
function focusedName(page: Page): Promise<string | null> {
	return page.evaluate(() => {
		const element = document.activeElement;
		if (!element) return null;
		return element.getAttribute('aria-label') ?? element.tagName;
	});
}

// loose-ends.md §4 WEB-1b: Tab from a pair's low limit stores it as the focus leaves; that drew
// the high limit again, the field the focus was going to (and Shift+Tab from the high limit the
// low one). The focus must land in the other end, and the keys typed next go into it. WEB-1: the
// low limit's "Converted from" note stays.
test('Tab from a design check’s low limit to its high limit, and Shift+Tab back: the focus and the keys typed land there', async ({
	page
}) => {
	const encoded = gzipSync(Buffer.from(JSON.stringify(pumpTransferExample()))).toString(
		'base64url'
	);
	await page.goto(`/p#${encoded}`);
	await page.getByRole('button', { name: 'Settings' }).click();
	const dialog = page.getByRole('dialog', { name: 'Settings' });
	await dialog.getByText('Design checks', { exact: true }).click();
	await dialog.getByRole('checkbox', { name: 'Pump operating region' }).check();
	await dialog.getByRole('checkbox', { name: 'Pipe velocity' }).check();
	const pairs = [
		['Lowest flow, of BEP flow (%)', '80', 'Highest flow, of BEP flow (%)', '120', '125', null],
		// 3 ft/s = 0.9144 m/s (0.3048 m to the foot).
		[
			'Minimum velocity (m/s)',
			'3 ft/s',
			'Maximum velocity (m/s)',
			'4',
			'5',
			'Converted from 3 ft/s.'
		]
	] as const;
	for (const [lowName, low, highName, high, higher, note] of pairs) {
		const lowField = dialog.getByRole('textbox', { name: lowName, exact: true });
		const highField = dialog.getByRole('textbox', { name: highName, exact: true });
		await lowField.focus();
		await page.keyboard.type(low);
		await page.keyboard.press('Tab');
		await expect.poll(() => focusedName(page)).toBe(highName);
		await expect(highField).toBeFocused();
		await page.keyboard.type(high);
		await expect(highField).toHaveValue(high);
		await page.keyboard.press('Enter');
		await expect(highField).toHaveValue(high);
		await expect(highField).not.toHaveAttribute('aria-invalid', 'true');
		if (note) await expect(lowField).toHaveAccessibleDescription(note);
		// Shift+Tab back, the high limit stored as the focus leaves: the same (on main the focus
		// went to the page, as with Tab), and the low limit's note stays.
		await page.keyboard.press('ControlOrMeta+a');
		await page.keyboard.type(higher);
		await page.keyboard.press('Shift+Tab');
		await expect.poll(() => focusedName(page)).toBe(lowName);
		await expect(lowField).toBeFocused();
		await expect(highField).toHaveValue(higher);
		if (note) await expect(lowField).toHaveAccessibleDescription(note);
		await page.keyboard.press('ControlOrMeta+a');
		await page.keyboard.type(low);
		await expect(lowField).toHaveValue(low);
		await page.keyboard.press('Enter');
		await expect(lowField).not.toHaveAttribute('aria-invalid', 'true');
	}
	await expect(dialog.getByRole('textbox', { name: 'Minimum velocity (m/s)' })).toHaveValue(
		'0.9144'
	);
});

test('Tab from the allowable region’s lowest flow to its highest, and Shift+Tab back: the focus and the keys typed land there', async ({
	page
}) => {
	const encoded = gzipSync(Buffer.from(JSON.stringify(pumpTransferExample()))).toString(
		'base64url'
	);
	await page.goto(`/p#${encoded}`);
	await showPane(page, 'Build');
	await buildPane(page).getByRole('button', { name: /^Next/ }).click();
	await expect(currentHeading(page)).toHaveText('Transfer pump');
	const curve = buildPane(page).getByRole('region', { name: 'Pump curve' });
	await curve.getByText('Manufacturer data (optional)').click();
	const lowName = 'Allowable operating region, lowest flow (L/s)';
	const highName = 'Allowable operating region, highest flow (L/s)';
	const low = curve.getByRole('textbox', { name: lowName, exact: true });
	const high = curve.getByRole('textbox', { name: highName, exact: true });
	// 100 gpm = 100 × 231 in³ × 0.0254³ m³/in³ / 60 s = 6.30902 L/s; 400 gpm = 25.2361 L/s.
	await low.focus();
	await page.keyboard.type('100 gpm');
	await page.keyboard.press('Tab');
	await expect.poll(() => focusedName(page)).toBe(highName);
	await expect(high).toBeFocused();
	await page.keyboard.type('400 gpm');
	await expect(high).toHaveValue('400 gpm');
	await page.keyboard.press('Enter');
	await expect(high).toHaveValue('25.2361');
	await expect(high).toHaveAccessibleDescription('Converted from 400 gpm.');
	await expect(low).toHaveValue('6.30902');
	await expect(low).toHaveAccessibleDescription('Converted from 100 gpm.');
	// Shift+Tab back, the highest flow stored as the focus leaves: the same, and the lowest flow's
	// note stays. 450 gpm = 28.3906 L/s, as above.
	await page.keyboard.press('ControlOrMeta+a');
	await page.keyboard.type('450 gpm');
	await page.keyboard.press('Shift+Tab');
	await expect.poll(() => focusedName(page)).toBe(lowName);
	await expect(low).toBeFocused();
	await expect(high).toHaveValue('28.3906');
	await expect(high).toHaveAccessibleDescription('Converted from 450 gpm.');
	await expect(low).toHaveAccessibleDescription('Converted from 100 gpm.');
	await page.keyboard.press('ControlOrMeta+a');
	await page.keyboard.type('110 gpm');
	await expect(low).toHaveValue('110 gpm');
});
