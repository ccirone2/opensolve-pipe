/**
 * The Build pane's density budgets (proposal build-density.md §3), measured in the running app at
 * the two project viewports, so a later field or toolbar that breaks them fails CI:
 * - every component's core fields are on the first screen at 390×844 (no scroll);
 * - chrome (buttons, tabs, disclosure rows) takes at most 15 % of the Build pane at 1280×800;
 * - the commonest edits are at most 2 actions after opening the panel;
 * - axe-core finds no WCAG 2.2 A/AA violation in Build, with its disclosures open.
 */
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Locator, type Page } from '@playwright/test';
import type { Project } from '../src/lib/api/types';
import { gzip } from 'pako';
import { exampleProject } from '../src/lib/utils/examples';
import { IMPERIAL_UNITS, SI_UNITS } from '../src/lib/utils/units';
import {
	COMPONENT_KINDS,
	createComponent,
	createConnection,
	createEmptyProject,
	defaultPiping,
	type EnteredValues
} from '../src/lib/utils/factory';
import { canonicalJson } from '../src/lib/utils/json';
import { buildPane, chooseCase, showPane, solve } from './support';

/**
 * One of every kind of component, in a chain, with the values the kinds without defaults need;
 * every port left free is plugged, every control valve has a setpoint and the pump has the pump
 * example's curve, so each panel shows its normal state (an unconnected port, a setpoint of 0 or a
 * pump without a curve is an exception the panel raises, by design).
 */
function everyKind(): Project {
	const project = createEmptyProject({ name: 'Every kind', now: '2026-10-30T00:00:00Z' });
	const entered: Partial<Record<string, EnteredValues>> = {
		assigned_flow: { flow: 0.01 },
		equipment: { rating: { kind: 'point', pressureLoss: 50000, flow: 0.02, density: 998 } },
		orifice: { boreDiameter: 0.05 },
		relief_valve: { setPressure: 500000, capacity: { kind: 'api526', letter: 'D' } }
	};
	project.pumpLibrary = exampleProject('pump-transfer')!.pumpLibrary;
	for (const kind of COMPONENT_KINDS) {
		const component = createComponent(kind, project, entered[kind] ?? {});
		if (component.type === 'pump') component.curveId = project.pumpLibrary[0]!.id;
		if (component.type === 'valve' && 'setpoint' in component) {
			component.setpoint = component.valveType === 'fcv' ? 0.01 : 300000;
		}
		project.components.push(component);
	}
	const used = new Set<string>();
	for (let i = 0; i + 1 < project.components.length; i++) {
		const [a, b] = [project.components[i]!, project.components[i + 1]!];
		const pa = a.ports.find((p) => !used.has(`${a.id}/${p.id}`));
		const pb = b.ports.find((p) => !used.has(`${b.id}/${p.id}`));
		if (!pa || !pb) continue;
		used.add(`${a.id}/${pa.id}`).add(`${b.id}/${pb.id}`);
		project.connections.push(
			createConnection(
				project,
				{ componentId: a.id, portId: pa.id },
				{ componentId: b.id, portId: pb.id },
				defaultPiping(0.1016)
			)
		);
	}
	for (const component of [...project.components]) {
		for (const port of component.ports) {
			if (used.has(`${component.id}/${port.id}`)) continue;
			const plug = createComponent('plug', project);
			project.components.push(plug);
			used.add(`${component.id}/${port.id}`);
			project.connections.push(
				createConnection(
					project,
					{ componentId: component.id, portId: port.id },
					{ componentId: plug.id, portId: plug.ports[0]!.id },
					defaultPiping(0.1016)
				)
			);
		}
	}
	return project;
}

/**
 * The link fragment of a project, as utils/encoding.ts writes it (canonical JSON, gzip, base64url):
 * encoding.ts itself loads the schema, which Playwright's loader cannot import.
 */
function fragment(project: Project): string {
	const bytes = gzip(new TextEncoder().encode(canonicalJson(project)), { level: 9 });
	return Buffer.from(bytes).toString('base64url');
}

async function open(page: Page, project: Project) {
	await page.goto(`/p#${fragment(project)}`);
	await expect(buildPane(page).getByRole('heading', { level: 2 })).toBeVisible();
}

async function jumpTo(page: Page, name: string) {
	await buildPane(page).getByRole('button', { name: 'Jump to a component' }).click();
	const dialog = page.getByRole('dialog', { name: 'Jump to a component' });
	const filter = dialog.getByRole('searchbox', { name: 'Filter' });
	if (await filter.count()) await filter.fill(name);
	await dialog.getByRole('button', { name: new RegExp(`^${name}`) }).click();
	await expect(dialog).toBeHidden();
	await expect(buildPane(page).getByRole('heading', { level: 2 })).toHaveText(name);
}

/** The first control of every core field that lies below the Build pane's scrolling area. */
async function coreFieldsBelowFold(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Build"]')!;
		const scroller = pane.querySelector('.overflow-y-auto')!;
		const bottom = scroller.getBoundingClientRect().bottom;
		const below: string[] = [];
		for (const field of pane.querySelectorAll('[data-tier="core"] [data-field]')) {
			const control = [...field.querySelectorAll('input, select, textarea, button')].find(
				(c) => (c as HTMLElement).getBoundingClientRect().height > 0
			);
			if (control && control.getBoundingClientRect().bottom > bottom + 0.5) {
				below.push(field.getAttribute('data-field')!);
			}
		}
		return below;
	});
}

/**
 * The share of the Build pane's height (as shown, scrolled to its top) covered by chrome, row by
 * row: a row is chrome when a button, tab or disclosure row covers it and no input or result does.
 * Buttons that enter a field's value (a preset, `data-input`) are inputs, not chrome.
 */
async function chromeShare(page: Page): Promise<number> {
	return page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Build"]')!;
		const top = pane.getBoundingClientRect().top;
		const height = Math.round(pane.getBoundingClientRect().height);
		const rows = new Array<number>(height).fill(0);
		// Inside a closed <details> an element keeps a box but is not shown (checkVisibility).
		const shown = (e: Element) => {
			const r = e.getBoundingClientRect();
			return r.height > 0 && r.width > 0 && !e.closest('.sr-only') && e.checkVisibility();
		};
		const visibleIn = (e: Element) => {
			const scroller = e.closest('.overflow-y-auto');
			if (!scroller) return true;
			const r = e.getBoundingClientRect();
			const s = scroller.getBoundingClientRect();
			return r.bottom > s.top && r.top < s.bottom;
		};
		const clip = (e: Element) => {
			const scroller = e.closest('.overflow-y-auto');
			const r = e.getBoundingClientRect();
			if (!scroller) return r;
			const s = scroller.getBoundingClientRect();
			return { top: Math.max(r.top, s.top), bottom: Math.min(r.bottom, s.bottom) };
		};
		const markClipped = (e: Element, value: number) => {
			const r = clip(e);
			for (let y = Math.max(0, Math.floor(r.top - top)); y < Math.min(height, r.bottom - top); y++)
				rows[y] = Math.max(rows[y]!, value);
		};
		for (const e of pane.querySelectorAll('button, [role="tab"], summary, a')) {
			if (shown(e) && visibleIn(e) && !e.closest('[role="group"][aria-labelledby], [data-input]'))
				markClipped(e, 1);
		}
		for (const e of pane.querySelectorAll(
			'input, select, textarea, [role="group"][aria-labelledby], [data-input]'
		)) {
			if (shown(e) && visibleIn(e)) markClipped(e, 2);
		}
		return rows.filter((r) => r === 1).length / height;
	});
}

const DESKTOP = (name: string) => name === 'desktop';

test('every component’s core fields are on the first screen of a phone', async ({ page }, info) => {
	test.skip(DESKTOP(info.project.name), 'the budget is set at 390×844');
	const project = everyKind();
	await open(page, project);
	await showPane(page, 'Build');
	const misses: string[] = [];
	for (const component of project.components) {
		await jumpTo(page, component.name);
		for (const path of await coreFieldsBelowFold(page)) misses.push(`${component.name}: ${path}`);
	}
	expect(misses).toEqual([]);
});

test('with a solve shown, the core fields are still on the first screen of a phone', async ({
	page
}, info) => {
	test.skip(DESKTOP(info.project.name), 'the budget is set at 390×844');
	const project = exampleProject('pump-transfer')!;
	await open(page, project);
	await solve(page);
	await showPane(page, 'Build');
	const misses: string[] = [];
	for (const component of project.components) {
		await jumpTo(page, component.name);
		await expect(buildPane(page).getByRole('group', { name: /^Last solve/ })).toBeVisible();
		for (const path of await coreFieldsBelowFold(page)) misses.push(`${component.name}: ${path}`);
	}
	expect(misses).toEqual([]);
});

test('chrome takes at most 15 % of the Build pane on a laptop', async ({ page }, info) => {
	test.skip(!DESKTOP(info.project.name), 'the budget is set at 1280×800');
	const project = everyKind();
	await open(page, project);
	const shares: Record<string, number> = {};
	for (const component of project.components) {
		await jumpTo(page, component.name);
		shares[component.name] = Math.round((await chromeShare(page)) * 1000) / 10;
	}
	const solved = exampleProject('pump-transfer')!;
	await open(page, solved);
	await solve(page);
	for (const component of solved.components) {
		await jumpTo(page, component.name);
		shares[`solved ${component.name}`] = Math.round((await chromeShare(page)) * 1000) / 10;
	}
	const over = Object.entries(shares).filter(([, share]) => share > 15);
	expect(over, JSON.stringify(shares)).toEqual([]);
});

test('a pipe size is 2 actions from its component: Piping, then the size', async ({ page }) => {
	await open(page, exampleProject('pump-transfer')!);
	await showPane(page, 'Build');
	await jumpTo(page, 'Transfer pump');
	const panel = buildPane(page);
	await panel.getByRole('tab', { name: 'Piping' }).click(); // 1
	const size = panel.getByRole('combobox', { name: 'Size' }).first();
	await expect(size).toBeInViewport({ ratio: 1 });
	await size.selectOption({ index: 0 }); // 2
});

test('solved, a pipe size is still 2 actions with no scroll, beside both result strips', async ({
	page
}) => {
	await open(page, exampleProject('pump-transfer')!);
	await solve(page);
	await showPane(page, 'Build');
	await jumpTo(page, 'Transfer pump');
	const panel = buildPane(page);
	await panel.getByRole('tab', { name: 'Piping' }).click(); // 1
	await expect(panel.getByRole('group', { name: /^Last solve/ })).toHaveCount(2);
	await expect(panel.getByRole('combobox', { name: 'Size' }).first()).toBeInViewport({ ratio: 1 });
});

test('solved, a pump curve’s first point is 1 action from its panel, with no scroll', async ({
	page
}) => {
	await open(page, exampleProject('pump-transfer')!);
	await solve(page);
	await showPane(page, 'Build');
	await jumpTo(page, 'Transfer pump');
	const panel = buildPane(page);
	await expect(panel.getByRole('group', { name: /^Last solve/ })).toBeVisible();
	const head = panel.getByRole('table', { name: 'Head curve (at rated speed)' });
	await expect(head.getByRole('textbox', { name: /^Point 1 flow/ })).toBeInViewport({ ratio: 1 });
	await expect(head.getByRole('textbox', { name: /^Point 1 head/ })).toBeInViewport({ ratio: 1 });
});

test('a valve’s status is 1 action from its panel: one tap on its segment', async ({ page }) => {
	await open(page, exampleProject('pump-transfer')!);
	await showPane(page, 'Build');
	await jumpTo(page, 'Discharge isolation valve');
	const status = buildPane(page).getByRole('radiogroup', { name: 'Status' });
	await expect(status).toBeInViewport({ ratio: 1 });
	const closed = status.getByRole('radio', { name: 'Closed (isolated)' });
	await closed.click(); // 1
	await expect(closed).toBeChecked();
	await expect(status.getByRole('radio', { name: 'Open' })).not.toBeChecked();
});

test('at 400 % zoom (320×256) the form is reached by scrolling the page, never sideways', async ({
	page
}, info) => {
	test.skip(!DESKTOP(info.project.name), 'a laptop zoomed to 400 % (WCAG 1.4.10)');
	await open(page, exampleProject('pump-transfer')!);
	await page.setViewportSize({ width: 320, height: 256 });
	const level = buildPane(page).getByRole('textbox', { name: /^Liquid level/ });
	await level.scrollIntoViewIfNeeded();
	await expect(level).toBeInViewport({ ratio: 1 });
	const sideways = await page.evaluate(
		() => document.scrollingElement!.scrollWidth - document.scrollingElement!.clientWidth
	);
	expect(sideways).toBe(0);
});

test('a reservoir named with no spaces: its entrance and exit buttons wrap inside their box, and nothing scrolls sideways, at 390, 360 and 320 px', async ({
	page
}, info) => {
	// docs/proposals/pumps-nits.md §11.4, leftover L24; ui-guide, Phones: a button whose label holds
	// a name takes `wrap-anywhere`, since a name may have no spaces.
	test.skip(DESKTOP(info.project.name), 'a phone’s widths; the laptop’s pane is wide enough');
	const LONG = 'DischargeTankNorthSideOfTheBoilerHouse01';
	const project = exampleProject('pump-transfer')!;
	const l3 = project.connections.find((c) => c.id === 'L3')!;
	l3.piping.fittings = l3.piping.fittings.filter((f) => f.type !== 'exit');
	project.components.find((c) => c.id === 'R2')!.name = LONG;
	await open(page, project);
	await showPane(page, 'Build');
	await jumpTo(page, LONG);
	const panel = buildPane(page);
	await panel.getByRole('tab', { name: 'Piping' }).click();
	const exit = panel.getByRole('button', { name: `Exit (flow enters ${LONG})` });
	await expect(exit).toBeVisible();
	for (const size of [
		{ width: 390, height: 844 },
		{ width: 360, height: 740 },
		{ width: 320, height: 640 }
	]) {
		await page.setViewportSize(size);
		await exit.scrollIntoViewIfNeeded();
		const m = await exit.evaluate((button) => {
			const pane = document.querySelector('section[aria-label="Build"]')!;
			const box = button.closest('.rounded-md')!.getBoundingClientRect();
			const inside = (e: Element) => {
				const r = e.getBoundingClientRect();
				return r.left >= box.left - 0.5 && r.right <= box.right + 0.5;
			};
			const sentence = button.closest('.rounded-md')!.querySelector('p')!;
			const range = document.createRange();
			range.selectNodeContents(sentence);
			const words = [...range.getClientRects()];
			const buttons = [...button.parentElement!.querySelectorAll('button')];
			const sideways = [...pane.querySelectorAll<HTMLElement>('*')]
				.filter((e) => /(auto|scroll)/.test(getComputedStyle(e).overflowX))
				.filter((e) => e.scrollWidth > e.clientWidth + 1)
				// The path's own row scrolls sideways by design (Breadcrumb.svelte).
				.filter((e) => !e.closest('nav[aria-label="Path"]'))
				.map((e) => `${e.tagName} ${e.scrollWidth}/${e.clientWidth}`);
			const root = document.scrollingElement!;
			return {
				buttons: buttons.map((b) => inside(b)),
				sentence: words.every((r) => r.left >= box.left - 0.5 && r.right <= box.right + 0.5),
				sideways,
				page: root.scrollWidth - root.clientWidth
			};
		});
		const at = `${size.width}×${size.height}`;
		expect.soft(m.buttons, `${at}: both buttons inside the box`).toEqual([true, true]);
		expect.soft(m.sentence, `${at}: the sentence inside the box`).toBe(true);
		expect.soft(m.sideways, `${at}: no scroller of the Build pane scrolls sideways`).toEqual([]);
		expect.soft(m.page, `${at}: the page does not scroll sideways`).toBe(0);
	}
});

/**
 * Every unit box shown in the Build pane: its field's left edge (the column it sits in) and its
 * own edges, and whether its words fit inside it.
 */
async function unitBoxes(page: Page) {
	return page.evaluate(() => {
		const pane = document.querySelector('section[aria-label="Build"]')!;
		return [...pane.querySelectorAll<HTMLElement>('[data-unit]')]
			.filter((u) => u.checkVisibility() && u.getBoundingClientRect().width > 0)
			.map((u) => {
				const field = u.closest('.field')!.getBoundingClientRect();
				const r = u.getBoundingClientRect();
				return {
					text: u.textContent!.trim(),
					column: Math.round(field.left),
					fieldRight: Math.round(field.right),
					left: r.left,
					right: r.right,
					fits: u.scrollWidth <= u.clientWidth
				};
			});
	});
}

test('the unit boxes in a column of fields line up on both edges, across sections, in US and SI units', async ({
	page
}) => {
	// ui-guide, Declare, don't lay out: one width for every unit box (--spacing-unit), the owner's
	// request of 2026-12-20. MPa and L/min stand in for the widest labels a Build form shows.
	for (const units of [
		IMPERIAL_UNITS,
		SI_UNITS,
		{ ...SI_UNITS, pressure: 'MPa', flow: 'L/min' } as const
	]) {
		const project = everyKind();
		project.settings.units = { ...units };
		await open(page, project);
		await showPane(page, 'Build');
		for (const name of ['Reservoir R1', 'Pump P1', 'Relief valve RV1', 'Orifice O1']) {
			await jumpTo(page, name);
			await page.evaluate(() =>
				document.querySelectorAll('section[aria-label="Build"] details').forEach((d) => {
					(d as HTMLDetailsElement).open = true;
				})
			);
			const boxes = await unitBoxes(page);
			const at = `${name}, pressure in ${units.pressure}`;
			expect(boxes.length, `${at}: unit boxes shown`).toBeGreaterThan(1);
			for (const box of boxes)
				expect.soft(box.fits, `${at}: “${box.text}” fits its box`).toBe(true);
			// Fields of one width (one column, the same right edge) put their unit boxes at one place.
			const byColumn = new Map<string, typeof boxes>();
			for (const b of boxes) {
				const key = `${b.column}/${b.fieldRight}`;
				byColumn.set(key, [...(byColumn.get(key) ?? []), b]);
			}
			for (const [column, inColumn] of byColumn) {
				const spread = (xs: number[]) => Math.max(...xs) - Math.min(...xs);
				const lefts = inColumn.map((b) => b.left);
				const rights = inColumn.map((b) => b.right);
				expect
					.soft(spread(lefts), `${at}: left edges in column ${column}: ${lefts}`)
					.toBeLessThan(1);
				expect
					.soft(spread(rights), `${at}: right edges in column ${column}: ${rights}`)
					.toBeLessThan(1);
			}
		}
	}
});

test('a value beside a unit box is right-aligned, and every placeholder fits its input, a default explained on hover', async ({
	page
}) => {
	// ui-guide, Spend vertical space on content: the owner's request of 2026-12-20, "right align
	// the inputs values in fields with units" and "resolve the cut-off placeholder text".
	await open(page, everyKind());
	await showPane(page, 'Build');
	for (const name of ['Reservoir R1', 'Pump P1']) {
		await jumpTo(page, name);
		await page.evaluate(() =>
			document.querySelectorAll('section[aria-label="Build"] details').forEach((d) => {
				(d as HTMLDetailsElement).open = true;
			})
		);
		const inputs = await page.evaluate(() => {
			const pane = document.querySelector('section[aria-label="Build"]')!;
			const canvas = document.createElement('canvas').getContext('2d')!;
			return [...pane.querySelectorAll<HTMLInputElement>('input[type="text"]')]
				.filter((i) => i.checkVisibility() && i.getBoundingClientRect().width > 0)
				.map((i) => {
					const style = getComputedStyle(i);
					const room =
						i.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
					canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
					return {
						label: i.getAttribute('aria-label') ?? i.id,
						boxed: !!i.parentElement?.parentElement?.querySelector(':scope > [data-unit]'),
						align: style.textAlign,
						placeholder: i.placeholder,
						title: i.title,
						fits: !i.placeholder || canvas.measureText(i.placeholder).width <= room
					};
				});
		});
		expect(inputs.filter((i) => i.boxed).length, `${name}: fields with a unit box`).toBeGreaterThan(
			1
		);
		for (const input of inputs) {
			const at = `${name}, ${input.label}`;
			if (input.boxed) expect.soft(input.align, `${at}: aligned`).toBe('right');
			expect.soft(input.fits, `${at}: “${input.placeholder}” fits`).toBe(true);
			if (input.placeholder === 'Default')
				expect.soft(input.title, `${at}: says what its default is`).toMatch(/^Default: /);
		}
		// A port's elevation: blank is the component's.
		const elevation = buildPane(page)
			.getByRole('textbox', { name: /^Port elevation/ })
			.first();
		await expect(elevation).toHaveAttribute('placeholder', 'Default');
		await expect(elevation).toHaveAttribute('title', "Default: the component's elevation.");
	}
});

/**
 * Expects every number field with a unit box in `root` to have room for the text it shows (its
 * value, else its placeholder), and returns those texts.
 */
async function expectReadable(page: Page, root: Locator, at: string): Promise<string[]> {
	const inputs = await root.evaluate((element) => {
		const canvas = document.createElement('canvas').getContext('2d')!;
		return [...element.querySelectorAll<HTMLInputElement>('input[type="text"]')]
			.filter((i) => i.checkVisibility() && i.getBoundingClientRect().width > 0)
			.filter((i) => i.parentElement?.parentElement?.querySelector(':scope > [data-unit]'))
			.map((i) => {
				const style = getComputedStyle(i);
				canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
				const text = i.value || i.placeholder;
				return {
					label: i.labels?.[0]?.textContent?.trim() ?? i.id,
					text,
					// Less its edges and padding (Chromium's clientWidth of an input leaves its padding out).
					room:
						i.getBoundingClientRect().width -
						['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
							.map((edge) => parseFloat(style[edge as 'paddingLeft']))
							.reduce((a, b) => a + b),
					needs: canvas.measureText(text).width
				};
			});
	});
	for (const { label, text, room, needs } of inputs)
		expect
			.soft(room, `${at}, ${label}: “${text}” needs ${needs.toFixed(0)} px`)
			.toBeGreaterThanOrEqual(needs);
	return inputs.map((i) => i.text);
}

/*
 * Two columns of prompt, value and unit need a 44 rem container (layout.css `.fields-pairs`), not a
 * wide window: in a Build pane beside the schematic, or in a dialog, a pair of columns left the
 * value of "1200 gpm" the room of "120".
 */
const paneWidths = (project: string) =>
	project === 'mobile' ? [320, 360, 368, 375, 390, 412] : [640, 800, 1024, 1280, 1920];

test("a pump's manufacturer data is readable at every pane width", async ({ page }, info) => {
	const project = everyKind();
	project.settings.units = { ...IMPERIAL_UNITS };
	const gpm = 0.0000630901964;
	project.pumpLibrary[0]!.allowableOperatingRegion = { flowMin: 1200 * gpm, flowMax: 1500 * gpm };
	for (const width of paneWidths(info.project.name)) {
		await page.setViewportSize({ width, height: 800 });
		await open(page, project);
		await showPane(page, 'Build');
		await jumpTo(page, 'Pump P1');
		const data = buildPane(page).locator('details', { hasText: 'Motor rated power' }).last();
		await data.evaluate((d) => ((d as HTMLDetailsElement).open = true));
		expect(await expectReadable(page, data, `${width} px`)).toEqual([
			'1200',
			'1500',
			'Not given',
			'Not given',
			'Not given'
		]);
	}
});

test("a new component's values are readable at every pane width, on a free port", async ({
	page
}, info) => {
	const project = createEmptyProject({ name: 'One tank', now: '2026-10-30T00:00:00Z' });
	project.settings.units = { ...IMPERIAL_UNITS };
	project.components.push(createComponent('reservoir', project));
	for (const width of paneWidths(info.project.name)) {
		await page.setViewportSize({ width, height: 800 });
		await open(page, project);
		await showPane(page, 'Build');
		const panel = buildPane(page);
		await panel.getByRole('button', { name: 'Next: connect port 1' }).click();
		for (const [kind, count] of [
			['assigned_flow', 1],
			['equipment', 3],
			['relief_valve', 1],
			['orifice', 1]
		] as const) {
			await panel.getByRole('combobox', { name: 'Add a component here' }).selectOption(kind);
			for (const field of await panel.getByRole('textbox').all()) await field.fill('1200');
			const texts = await expectReadable(page, panel, `${width} px, new ${kind}`);
			expect(texts, `${width} px, ${kind}`).toEqual(Array(count).fill('1200'));
		}
	}
});

test("the project library's and the design checks' values are readable at every width", async ({
	page
}, info) => {
	const project = createEmptyProject({ name: 'Library', now: '2026-10-30T00:00:00Z' });
	project.settings.units = { ...IMPERIAL_UNITS };
	project.components.push(createComponent('reservoir', project));
	const source = 'Test input: made up';
	// 59.5 in, and a roughness of 0.000486047 in, as long as six figures make it.
	project.pipeLibrary = [
		{
			id: 'PS1',
			name: 'Header',
			materialId: 'custom',
			innerDiameter: 1.5113,
			roughness: 1.23456e-5,
			source
		}
	];
	project.resistanceLibrary = [
		{ id: 'RS1', name: 'Elbow', kind: 'K', value: 0.3, referenceDiameter: 0.7366, source }
	];
	project.settings.designChecks = {
		npshMargin: { minimumMargin: 1, minimumRatio: 1.1, source: { kind: 'user' } },
		operatingRegion: { preferredMin: 0.7, preferredMax: 1.2, source: { kind: 'user' } },
		pipeVelocity: { minimum: 1, maximum: 3, source: { kind: 'user' } }
	};
	for (const width of paneWidths(info.project.name)) {
		await page.setViewportSize({ width, height: 800 });
		await open(page, project);
		await page
			.getByRole('toolbar', { name: 'Project' })
			.getByRole('button', { name: 'Project library' })
			.click();
		const library = page.getByRole('dialog', { name: 'Project library' });
		await library.getByRole('button', { name: /^Edit/ }).click();
		expect(await expectReadable(page, library, `${width} px, pipe spec`)).toHaveLength(4);
		// The same value changed in a scenario, whose 2 px edge takes room of its own.
		const bore = library.getByRole('textbox', { name: /^Roughness/ });
		await bore.evaluate((i) => i.classList.add('border-2'));
		await expectReadable(page, library, `${width} px, pipe spec changed in a scenario`);
		await library.getByRole('button', { name: 'Cancel' }).click();
		await library.getByRole('tab', { name: /^Resistances/ }).click();
		await library.getByRole('button', { name: /^Edit/ }).click();
		expect(await expectReadable(page, library, `${width} px, resistance`)).toEqual(['29']);
		await library.getByRole('button', { name: 'Cancel' }).click();
		await library.getByRole('button', { name: 'Close' }).click();

		await page.getByRole('button', { name: 'Settings' }).click();
		const settings = page.getByRole('dialog', { name: 'Settings' });
		const checks = settings.locator('details', { hasText: 'Design checks' }).last();
		await checks.evaluate((d) => ((d as HTMLDetailsElement).open = true));
		const texts = await expectReadable(page, checks, `${width} px, design checks`);
		expect(texts, `${width} px, design checks`).toContain('3.28084');
		await settings.getByRole('button', { name: 'Close' }).click();
	}
});

test('each prompt beside its control is a box joined to it, coloured by the field’s state, and a pair of fields shares a top', async ({
	page
}, info) => {
	// layout.css, the owner's requests of 2026-12-20: the prompt was "disconnected" from its input;
	// a joined box was chosen, in the app's own colours. A phone stacks its fields (label above),
	// with no box.
	// Of two cases: Winter sets the reservoir's level and the pump's status.
	const project = everyKind();
	project.scenarios = [
		{
			id: 'S1',
			name: 'Winter',
			overrides: [
				{ kind: 'component', componentId: 'R1', field: 'liquidLevel', value: 7 },
				{ kind: 'component', componentId: 'P1', field: 'status', value: 'off' }
			]
		}
	];
	await open(page, project);
	await showPane(page, 'Build');
	await jumpTo(page, 'Reservoir R1');
	const measure = () =>
		page.evaluate(() => {
			const pane = document.querySelector('section[aria-label="Build"]')!;
			return [...pane.querySelectorAll<HTMLElement>('.field > .label')]
				.map((label) => ({
					label,
					// A segmented choice's prompt is a span, its control the group beside it.
					control:
						label instanceof HTMLLabelElement
							? label.control
							: label.parentElement!.querySelector<HTMLElement>(':scope > [role="radiogroup"]')
				}))
				.filter(
					({ label, control }) =>
						label.checkVisibility() &&
						label.getBoundingClientRect().width > 0 &&
						!!control?.checkVisibility()
				)
				.map(({ label, control: found }) => {
					const control = found!;
					const own = getComputedStyle(label);
					const box = getComputedStyle(control);
					const l = label.getBoundingClientRect();
					const c = control.getBoundingClientRect();
					return {
						text: label.textContent!.trim(),
						beside:
							c.left > l.left + 8 &&
							Math.abs(c.top + c.height / 2 - (l.top + l.height / 2)) < c.height,
						filled: own.backgroundColor !== 'rgba(0, 0, 0, 0)',
						fill: own.backgroundColor,
						edge: own.borderTopColor,
						controlEdge: box.borderTopColor,
						controlCorner: parseFloat(box.borderTopLeftRadius),
						gap: c.left - l.right,
						top: c.top - l.top,
						height: c.height - l.height
					};
				});
		});
	const rows = await measure();
	expect(rows.length, 'prompts in the reservoir’s form').toBeGreaterThan(2);
	await jumpTo(page, 'Pump P1');
	await page.evaluate(() =>
		document.querySelectorAll('section[aria-label="Build"] details').forEach((d) => {
			(d as HTMLDetailsElement).open = true; // the manufacturer data's long prompts
		})
	);
	const pumpRows = await measure();
	expect(pumpRows.map((r) => r.text)).toContain('Status'); // a segmented choice
	await jumpTo(page, 'Reservoir R1');
	for (const row of [...rows, ...pumpRows]) {
		if (!row.beside) {
			expect.soft(row.filled, `${row.text}: stacked, no box`).toBe(false);
			continue;
		}
		expect.soft(row.filled, `${row.text}: a filled box`).toBe(true);
		// Joined: no gap, one top, one height, the control's left corners square.
		expect.soft(Math.abs(row.gap), `${row.text}: gap to the control`).toBeLessThanOrEqual(1);
		expect.soft(Math.abs(row.top), `${row.text}: top`).toBeLessThanOrEqual(1);
		expect.soft(Math.abs(row.height), `${row.text}: height`).toBeLessThanOrEqual(1);
		expect.soft(row.controlCorner, `${row.text}: control's left corner`).toBe(0);
	}
	if (info.project.name === 'desktop') {
		expect(
			rows.some((r) => r.beside),
			'a laptop puts prompts beside their controls'
		).toBe(true);
		// In use, the prompt box takes another fill; refused, it takes the control's red edge. Each
		// colour eases in (`transition-colors`), so the reads wait for it to settle.
		const level = buildPane(page).getByRole('textbox', { name: /^Liquid level/ });
		const rest = rows.find((r) => r.text === 'Liquid level')!;
		const now = async () => (await measure()).find((r) => r.text === 'Liquid level')!;
		await level.focus();
		await expect
			.poll(async () => (await now()).fill, { message: 'Liquid level in use: another fill' })
			.not.toBe(rest.fill);
		await level.fill('abc');
		await level.press('Tab');
		await expect
			.poll(
				async () => {
					const r = await now();
					return r.edge === r.controlEdge && r.edge !== rest.edge;
				},
				{ message: 'Liquid level refused: the control’s red edge, not the resting edge' }
			)
			.toBe(true);
		const red = (await now()).edge;
		// Changed in the case shown, the prompt is teal as its control; in use, blue all the same;
		// refused, both are red.
		await level.fill('5');
		await level.press('Tab');
		await chooseCase(page, 'Winter (2 changes)');
		await expect
			.poll(async () => {
				const r = await now();
				return r.edge === r.controlEdge && r.edge !== rest.edge && r.edge !== red;
			})
			.toBe(true);
		const teal = await now();
		await level.focus();
		await expect.poll(async () => (await now()).fill).not.toBe(teal.fill);
		await level.fill('abc');
		await level.press('Tab');
		await expect
			.poll(async () => [(await now()).edge, (await now()).controlEdge])
			.toEqual([red, red]);
	}

	// Two fields side by side start at one top, even when one has a note under it: a port's size
	// (with its note) and its elevation.
	await page.evaluate(() =>
		document.querySelectorAll('section[aria-label="Build"] details').forEach((d) => {
			(d as HTMLDetailsElement).open = true;
		})
	);
	const size = await buildPane(page)
		.getByLabel(/^Port size/)
		.first()
		.boundingBox();
	const elevation = await buildPane(page)
		.getByLabel(/^Port elevation/)
		.first()
		.boundingBox();
	if (size && elevation && size.x + size.width < elevation.x + 1)
		expect(Math.abs(size.y - elevation.y), 'a port’s size and elevation share a top').toBeLessThan(
			1
		);
});

test('axe finds no violation in Build, with its disclosures open', async ({ page }) => {
	const project = everyKind();
	await open(page, project);
	await showPane(page, 'Build');
	for (const name of ['Pump P1', 'Relief valve RV1', 'Check valve V5', 'Orifice O1']) {
		await jumpTo(page, name);
		await page.evaluate(() =>
			document.querySelectorAll('section[aria-label="Build"] details').forEach((d) => {
				(d as HTMLDetailsElement).open = true;
			})
		);
		const scan = await new AxeBuilder({ page })
			.include('section[aria-label="Build"]')
			.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
			.analyze();
		expect(scan.violations.map((v) => `${name}: ${v.id} (${v.nodes.length})`)).toEqual([]);
	}
	await buildPane(page).getByRole('tab', { name: 'Piping' }).click();
	const piping = await new AxeBuilder({ page })
		.include('section[aria-label="Build"]')
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
		.analyze();
	expect(piping.violations.map((v) => `Piping: ${v.id} (${v.nodes.length})`)).toEqual([]);
});
