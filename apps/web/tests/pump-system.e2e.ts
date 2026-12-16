import { gzipSync } from 'node:zlib';
import { expect, test, type Page, type Request } from '@playwright/test';
import type {
	ControlValve,
	Project,
	SolveRequest,
	SystemCurveRequest,
	SystemCurveResponse
} from '../src/lib/api/types';
import type { SystemRayDrawn } from '../src/lib/utils/pump-chart-config';
import { pumpTransferExample } from '../src/lib/utils/examples';
import { IMPERIAL_UNITS } from '../src/lib/utils/units';
import {
	addAfter,
	addFirst,
	ALLOWED_ORIGINS,
	buildPane,
	cellText,
	closeTrace,
	currentHeading,
	curveTableFold,
	halfUlp,
	newProject,
	openCurveTable,
	resultsPane,
	resultsView,
	setNumber,
	showPane,
	sig4,
	solveConverged,
	tableTexts,
	toldText,
	traceOf
} from './support';
import { WEB_ORIGIN } from './servers';

/**
 * Build a pump system through the UI from a new project, solve it, read the results, share it,
 * and reopen the link: the same project gives the same results.
 *
 * Network (illustrative test input: made-up elevations and pump curve):
 *   Reservoir R1 (0 m) → 10 m pipe → Pump P1 → 10 m pipe → Gate valve V1 → 10 m pipe → Reservoir R2
 *   (10 m higher). Pipes: the default carbon steel schedule 40, NPS 4. Pump curve at rated
 *   speed: 0 L/s at 20 m, 10 L/s at 19 m, 20 L/s at 16 m, 30 L/s at 11 m.
 */
const CURVE = [
	{ flow: '0', head: '20' },
	{ flow: '10', head: '19' },
	{ flow: '20', head: '16' },
	{ flow: '30', head: '11' }
];
const LIFT = 10; // m, R2 above R1 (both open to the air, liquid level 0)

/** The system-curve requests a page makes (D10: on demand, cached per solve). */
function systemCurveRequests(page: Page): Request[] {
	const requests: Request[] = [];
	page.on('request', (r) => {
		if (r.url().endsWith('/api/v1/system-curve')) requests.push(r);
	});
	return requests;
}

/** The results as displayed: tables and texts compared between the two solves. */
async function displayedResults(page: Page) {
	await showPane(page, 'Results');
	const summary = await resultsView(page, 'Summary');
	const pumpLine = (
		await summary.getByRole('region', { name: 'Pumps' }).getByRole('listitem').innerText()
	).replace(/\s+/g, ' ');
	const tables: Record<string, string[]> = {};
	for (const [view, caption] of [
		['Nodes', 'Results per component port'],
		['Links', 'Results per pipe connection'],
		['Pumps', 'Results per pump'],
		['Valves', 'Results per valve'],
		['Boundaries', 'Results per boundary']
	] as const) {
		const panel = await resultsView(page, view);
		tables[view] = await tableTexts(panel.getByRole('table', { name: caption }));
		if (view === 'Pumps') {
			// The chart shows the pump's system curve once computed for this solve.
			await expect(
				panel.getByRole('figure', { name: 'Pump and system curves: Pump P1' }).getByRole('img')
			).toHaveAccessibleName(/ and system curve; operating point /);
		}
	}
	return { pumpLine, tables };
}

test('build a pump system from a new project, solve, share and reopen it', async ({
	page,
	context,
	baseURL
}) => {
	const origins = new Set<string>();
	context.on('request', (request) => origins.add(new URL(request.url()).origin));
	const curveRequests = systemCurveRequests(page);
	// Run as in the oldest browsers of the build target (Vite's 'baseline-widely-available',
	// e.g. Safari 16.4–17.3), which have no AbortSignal.any: Vite does not polyfill APIs.
	await context.addInitScript(() => {
		Reflect.deleteProperty(AbortSignal, 'any');
	});
	await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: baseURL });

	// --- Build, entirely through the panel navigator.
	await newProject(page);
	expect(await page.evaluate(() => 'any' in AbortSignal)).toBe(false);
	const panel = buildPane(page);
	await addFirst(page, 'Reservoir', 'Reservoir R1');
	await addAfter(page, 'Pump', 'Pump P1');

	// The new pump has no curve yet: enter four points in the curve table.
	const curve = panel.getByRole('region', { name: 'Pump curve' });
	await expect(curve.getByText('This pump needs a curve.')).toBeVisible();
	await curve.getByRole('button', { name: 'Add point' }).click();
	for (const [i, point] of CURVE.entries()) {
		await setNumber(curve, `Point ${i + 1} flow (L/s)`, point.flow);
		await setNumber(curve, `Point ${i + 1} head (m)`, point.head);
	}
	// Saved to the project's pump library and used by the pump (its select is in Rating, above the
	// curve's region: proposal build-density.md §5 D16).
	await expect(curve.getByText('This pump needs a curve.')).toBeHidden();
	await expect(panel.getByRole('combobox', { name: 'Pump curve' })).toHaveValue('C1');
	await expect(curve.getByRole('table', { name: 'Head curve (at rated speed)' })).toBeVisible();
	for (const [i, point] of CURVE.entries()) {
		await expect(curve.getByRole('textbox', { name: `Point ${i + 1} head (m)` })).toHaveValue(
			point.head
		);
	}

	await addAfter(page, 'Gate valve', 'Gate valve V1');
	await addAfter(page, 'Reservoir', 'Reservoir R2');
	await setNumber(panel, /^Elevation/, String(LIFT));

	// The walk so far, and nothing left unconnected.
	await expect(page.getByRole('navigation', { name: 'Path' }).getByRole('button')).toHaveText([
		'Reservoir R1',
		'Pump P1',
		'Gate valve V1',
		'Reservoir R2'
	]);
	await expect(panel.getByRole('button', { name: /^Next/ })).toBeDisabled();
	await showPane(page, 'Results');
	await expect(resultsPane(page).getByRole('heading', { name: /^Inputs to check/ })).toHaveCount(0);

	// --- Solve and read the results. The solve carries no system curve (D10).
	const solveSent = page.waitForRequest(
		(r) => r.url().endsWith('/api/v1/solve') && r.method() === 'POST'
	);
	const solved = await solveConverged(page);
	const solveRequest = (await solveSent).postDataJSON() as SolveRequest;
	expect(solved.pumpResults.P1!.systemCurve).toBeNull();
	expect(curveRequests).toHaveLength(0);
	const pump = solved.pumpResults.P1!;
	const flow = pump.operatingFlow * 1000; // L/s
	const head = pump.operatingHead; // m
	// The operating point is on the entered curve, between its 20 and 30 L/s points, and the
	// pump lifts the water the 10 m to R2 plus the losses.
	expect(flow).toBeGreaterThan(20);
	expect(flow).toBeLessThan(30);
	expect(head).toBeGreaterThan(LIFT);
	expect(head).toBeLessThan(16);

	// Summary: the pump's operating point as displayed.
	await showPane(page, 'Results');
	const summary = await resultsView(page, 'Summary');
	const operating = `${sig4(flow)} L/s at ${sig4(head)} m`;
	await expect(summary.getByRole('region', { name: 'Pumps' }).getByRole('listitem')).toContainText(
		`Pump P1 ${operating}`
	);

	// Links: one series path, so every connection carries the pump's flow.
	const links = (await resultsView(page, 'Links')).getByRole('table', {
		name: 'Results per pipe connection'
	});
	const lossesShown: string[] = [];
	for (const name of [
		'Reservoir R1 → Pump P1',
		'Pump P1 → Gate valve V1',
		'Gate valve V1 → Reservoir R2'
	]) {
		expect(await cellText(links, name, 'Flow L/s')).toBe(sig4(flow));
		lossesShown.push(await cellText(links, name, 'Head loss m'));
	}
	const valves = (await resultsView(page, 'Valves')).getByRole('table', {
		name: 'Results per valve'
	});
	lossesShown.push(await cellText(valves, 'Gate valve V1', 'Head loss m'));
	expect(await cellText(valves, 'Gate valve V1', 'State')).toBe('Open');

	// Energy balance from the displayed numbers: pump head = lift + pipe and valve losses,
	// within the rounding of the values shown. Showing the pump computes its system curve, for
	// the project exactly as solved.
	const curveAnswer = page.waitForResponse((r) => r.url().endsWith('/api/v1/system-curve'));
	const pumps = await resultsView(page, 'Pumps');
	const curveResponse = await curveAnswer;
	expect(curveResponse.status()).toBe(200);
	const curveRequest = curveResponse.request().postDataJSON() as SystemCurveRequest;
	expect(curveRequest.pumpId).toBe('P1');
	expect(curveRequest.project).toEqual(solveRequest.project);
	const systemCurve = (await curveResponse.json()) as SystemCurveResponse;
	expect(systemCurve.points).toHaveLength(41);
	expect(systemCurve.converged.every(Boolean)).toBe(true);
	// The operating point lies on the system curve: the system heads at the flows either side of
	// it bracket the pump's head there.
	const below = systemCurve.points.filter((p) => p.flow <= pump.operatingFlow).at(-1)!;
	const above = systemCurve.points.find((p) => p.flow >= pump.operatingFlow)!;
	expect(below.head!).toBeLessThanOrEqual(pump.operatingHead);
	expect(above.head!).toBeGreaterThanOrEqual(pump.operatingHead);
	const table = pumps.getByRole('table', { name: 'Results per pump' });
	const headShown = await cellText(table, 'Pump P1', 'Head m');
	expect(headShown).toBe(sig4(head));
	expect(await cellText(table, 'Pump P1', 'Flow L/s')).toBe(sig4(flow));
	expect(await cellText(table, 'Pump P1', 'Status')).toBe('Running');
	const losses = lossesShown.reduce((sum, text) => sum + Number(text), 0);
	const rounding = [headShown, ...lossesShown].reduce((sum, text) => sum + halfUlp(text), 0);
	expect(Math.abs(Number(headShown) - (LIFT + losses))).toBeLessThanOrEqual(rounding);

	// The pump chart's data table: the entered curve and the same operating point.
	const chart = pumps.getByRole('figure', { name: 'Pump and system curves: Pump P1' });
	await expect(chart.getByRole('img')).toHaveAccessibleName(
		new RegExp(`operating point ${sig4(flow)} L/s at ${sig4(head)} m`)
	);
	await chart.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	await expect(chart.getByText(`Operating point: ${operating}`)).toBeVisible();
	// Each curve table in its disclosure, opened first (proposal pumps-results-layout.md §9 S7).
	const curveTable = await openCurveTable(chart, 'Pump curve at 100 % speed');
	await expect(curveTable.getByRole('row').nth(1)).toHaveText(/^\s*0\s*20\s*Curve\s*$/);
	const systemTable = await openCurveTable(chart, 'System curve');
	await expect(systemTable).toBeVisible();
	await expect(systemTable.getByRole('row')).toHaveCount(1 + systemCurve.points.length);
	await expect(systemTable.getByRole('row').nth(1)).toHaveText(
		// Flow, head and NPSHa (the water's vapor pressure is known).
		new RegExp(
			`^\\s*0\\s*${sig4(systemCurve.points[0]!.head!)}\\s*${sig4(systemCurve.points[0]!.npshAvailable!)}\\s*$`
		)
	);
	await expect(chart.getByText(/Computing the system curve/)).toHaveCount(0);
	await chart.getByRole('button', { name: 'Hide data table of the pump chart' }).click();
	await expect(curveTable).toBeHidden();

	// Where the curve is shown, how it was computed (its response has no trace), and a link to
	// the pump's trace, which defines it (GOALS §4.2).
	await expect(chart.getByText(/^System curve: /)).toContainText(
		`replaced by each of 41 evenly spaced flows from 0 to ` +
			`${sig4(systemCurve.flowRange.max * 1000)} L/s`
	);
	await chart.getByRole('button', { name: 'Trace of Pump P1' }).click();
	await expect(
		traceOf(page, 'Pump P1').getByText(/^H_sys\(Q\) = EGL_discharge − EGL_suction/)
	).toBeVisible();
	await closeTrace(page, 'Pump P1');

	// The pump's trace: the curve points entered above, as user inputs, numbered as in the curve
	// table (the fourth point is 30 L/s), and the equations.
	await table.getByRole('button', { name: /^Pump P1/ }).click();
	const trace = traceOf(page, 'Pump P1');
	await expect(trace).toBeVisible();
	const inputs = trace.getByRole('heading', { name: 'Inputs' });
	await expect(inputs).toBeVisible();
	const point = trace.getByRole('listitem').filter({ hasText: 'Head curve point 4: flow' });
	await expect(point).toContainText('30 L/s');
	await expect(point).toContainText('User');
	await expect(trace.getByRole('heading', { name: 'Equations' })).toBeVisible();
	await expect(trace.getByText(/H = EGL_discharge − EGL_suction/)).toBeVisible();
	await closeTrace(page, 'Pump P1');

	const before = await displayedResults(page);
	// The curve is cached with the solve: showing the pump again sent nothing more.
	expect(curveRequests).toHaveLength(1);

	// --- Share: the link is copied and shown.
	await page.getByRole('button', { name: 'Share' }).click();
	const dialog = page.getByRole('dialog', { name: 'Share this project' });
	await expect(dialog.getByRole('status')).toHaveText('Link copied to the clipboard.');
	const field = dialog.getByRole('textbox', { name: 'Link to this version of the project' });
	expect(new URL(await field.inputValue()).origin).toBe(WEB_ORIGIN);
	await expect(field).toHaveValue(/\/p#[A-Za-z0-9_-]+$/);
	const link = await field.inputValue();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);
	expect(link.length).toBeLessThan(8000);
	await expect(dialog.getByText('This link is longer than')).toHaveCount(0);
	await dialog.getByRole('button', { name: 'Close' }).click();
	await expect(dialog).toBeHidden();

	// --- Reopen the link in a new page and solve again: the same results, as displayed.
	const reopened = await context.newPage();
	await reopened.goto(link);
	await expect(currentHeading(reopened)).toHaveText('Reservoir R1');
	const again = await solveConverged(reopened);
	expect(again.pumpResults.P1!.operatingFlow).toBeCloseTo(pump.operatingFlow, 12);
	expect(again.pumpResults.P1!.operatingHead).toBeCloseTo(pump.operatingHead, 10);
	const after = await displayedResults(reopened);
	expect(after).toEqual(before);
	expect(after.pumpLine).toContain(operating);
	// Solved with the same calculation methods as the shared link: no notice.
	await expect(resultsPane(reopened).getByText('Calculation methods changed')).toHaveCount(0);

	// Only the app and its calculation server were contacted (GOALS §4.5).
	expect([...origins].filter((o) => !ALLOWED_ORIGINS.has(o))).toEqual([]);
});

test('a system-curve point without a head says why, with names and in the display units', async ({
	page
}) => {
	// The pump-transfer example in US units, with its isolation valve replaced by an FCV named
	// "Flow limiter" set to 15 L/s (made-up test inputs): every way from the pump's discharge back
	// to its suction passes the FCV, so no forced flow above 15 L/s has a steady state.
	const project = pumpTransferExample();
	project.settings.units = { ...IMPERIAL_UNITS };
	const fcv: ControlValve = {
		type: 'valve',
		valveType: 'fcv',
		id: 'V1',
		name: 'Flow limiter',
		elevation: 0,
		status: 'active',
		setpoint: 0.015,
		ports: project.components[2]!.ports
	};
	project.components[2] = fcv;
	const encoded = gzipSync(Buffer.from(JSON.stringify(project))).toString('base64url');
	await page.goto(`/p#${encoded}`);
	await expect(currentHeading(page)).toHaveText('Suction tank');
	await solveConverged(page);

	const answer = page.waitForResponse((r) => r.url().endsWith('/api/v1/system-curve'));
	const pumps = await resultsView(page, 'Pumps');
	const curve = (await (await answer).json()) as SystemCurveResponse;
	const index = curve.points.findIndex((p) => p.head === null);
	const point = curve.points[index]!;
	expect(point.flow).toBeGreaterThan(0.015);
	expect(point).toMatchObject({
		reason: 'beyond_limit',
		componentIds: ['V1'],
		assignedFlowNodeIds: [],
		limitFlow: 0.015,
		passedFlow: 0.015
	});
	expect(point.message).toContain("passes FCV 'V1', which passes at most 0.015 m³/s that way");
	// The FCV's setpoint is no grid flow, so the API solves a limit point there (open-defects-2.md
	// §3 C3): the FCV at its switch, every head at or above the open valve's holding, so the curve
	// is drawn vertical there, through the operating point the FCV holds (C1).
	expect(curve.points.some((p) => Math.abs(p.flow - 0.015) <= 1e-9)).toBe(false);
	const [limit] = curve.limitPoints;
	expect(curve.limitPoints).toHaveLength(1);
	expect(limit!.flow).toBeCloseTo(0.015, 9);
	expect(limit).toMatchObject({
		head: null,
		reason: 'valve_at_switch',
		componentIds: ['V1'],
		openHeadBound: 'lower'
	});
	const GPM = (231 * 0.0254 ** 3) / 60; // m³/s
	const FT = 0.3048; // m
	const at = sig4(limit!.flow / GPM);
	const chart = pumps.getByRole('figure', { name: 'Pump and system curves: Transfer pump' });
	await expect(chart.getByRole('img')).toHaveAccessibleName(
		new RegExp(
			` and system curve, vertical at ${at.replace('.', '\\.')} gpm from ` +
				`${sig4(limit!.openHead! / FT).replace('.', '\\.')} ft up; operating point ${at.replace('.', '\\.')} gpm `
		)
	);
	await chart.getByRole('button', { name: 'Show data table of the pump chart' }).click();
	// Open by default: its Why no head column has an entry (proposal pumps-results-layout.md §9 S7).
	await expect(curveTableFold(chart, 'System curve')).toHaveAttribute('open', '');
	const table = chart.getByRole('table', { name: 'System curve' });
	await expect(table.getByRole('columnheader')).toHaveText([
		'Flow (gpm)',
		'Head (ft)',
		'NPSHa (ft)',
		'Why no head'
	]);
	// The table lists the grid and the limit point in flow order, the limit point's row marked.
	const rows = [...curve.points, ...curve.limitPoints].sort((a, b) => a.flow - b.flow);
	await expect(table.getByRole('row')).toHaveCount(rows.length + 1);
	await expect(
		table
			.getByRole('row')
			.nth(rows.indexOf(limit!) + 1)
			.getByRole('cell')
			.first()
	).toHaveText(`${at} (limit point)`);
	expect(rows.indexOf(point)).toBe(index + 1);
	const row = table.getByRole('row').nth(rows.indexOf(point) + 1);
	await expect(row.getByRole('cell').first()).toHaveText(sig4(point.flow / GPM));
	const why = row.getByRole('cell').nth(3);
	expect(await toldText(why)).toBe(
		"No steady state carries this flow: every way from the pump's discharge back to its suction, " +
			'through the network or a reservoir or reference node, passes Flow limiter, which passes at ' +
			`most ${sig4(0.015 / GPM)} gpm that way (an FCV passes neither reverse flow nor more than ` +
			'its flow setpoint).'
	);
	// The API's own sentence is kept under Details, closed until asked for.
	const server = why.getByText(`Calculation server's message: ${point.message}`);
	await expect(server).toBeHidden();
	// Named for its point by a visually hidden suffix (pumps-results-layout.md §6.2).
	await why
		.getByText(`Details of the point at ${sig4(point.flow / GPM)} gpm`, { exact: true })
		.click();
	await expect(server).toBeVisible();
	// The words fit the screen: no sideways scroll of the page, on a phone too.
	expect(
		await page.evaluate(
			() => document.documentElement.scrollWidth - document.documentElement.clientWidth
		)
	).toBe(0);
});

/**
 * docs/proposals/solver-limits.md §6.2: two of the API's test networks as its unit tests build
 * them (illustrative test inputs: apps/api/tests/unit/test_system_curve_closed_at_limit.py
 * `_floor_at_the_limit`, the skeptics' H2, and test_system_curve_bounds.py `_overflow`): 10 m pipes
 * of 0.1 m bore and 0.045 mm roughness, ideal tees, a liquid of 998 kg/m³ and 1 mPa·s, the pump
 * PU on a curve of its own (C1).
 */
function testNetwork(
	components: object[],
	connections: [string, [string, string], [string, string]][],
	curve: [number, number][]
): Project {
	const piping = {
		pipes: [
			{
				materialId: 'custom',
				schedule: null,
				nominalSize: null,
				innerDiameter: 0.1,
				length: 10,
				roughness: 4.5e-5
			}
		],
		fittings: []
	};
	return {
		schemaVersion: 1,
		methodVersion: '',
		id: 'test',
		metadata: { name: 'test', description: null, created: '2026-10-21', modified: '2026-10-21' },
		settings: {
			units: {
				length: 'm',
				diameter: 'mm',
				pressure: 'kPa',
				head: 'm',
				flow: 'L/s',
				velocity: 'm/s',
				temperature: 'C',
				density: 'kg/m3',
				viscosity: 'mPa.s'
			},
			siteElevation: 0,
			atmosphericPressure: null,
			solverOptions: { frictionMethod: 'colebrook', maxIterations: 100, tolerance: 1e-9 }
		},
		fluid: {
			kind: 'custom',
			name: 'test liquid',
			temperature: null,
			density: 998,
			dynamicViscosity: 0.001,
			vaporPressure: null
		},
		components,
		connections: connections.map(([id, [from, fromPort], [to, toPort]]) => ({
			id,
			fromComponentId: from,
			fromPortId: fromPort,
			toComponentId: to,
			toPortId: toPort,
			piping
		})),
		pumpLibrary: [
			{
				id: 'C1',
				name: 'C1',
				manufacturer: null,
				model: null,
				points: curve.map(([flow, head]) => ({ flow, head })),
				efficiencyCurve: null,
				npshrCurve: null,
				allowableOperatingRegion: null,
				minimumContinuousStableFlow: null,
				minimumThermalFlow: null,
				motorRatedPower: null
			}
		]
	} as unknown as Project;
}
const port = (id: string) => ({
	id,
	nominalSize: 0.1,
	direction: 'bidirectional',
	elevation: null
});
const base = (id: string, ports: string[]) => ({
	id,
	name: id,
	elevation: 0,
	ports: ports.map(port)
});
const reservoir = (id: string, level: number) => ({
	...base(id, ['port_1']),
	type: 'reservoir',
	liquidLevel: level,
	surfacePressure: 0
});
const check = (id: string) => ({
	...base(id, ['inlet', 'outlet']),
	type: 'valve',
	valveType: 'check',
	status: 'active',
	resistance: null,
	crackingPressure: 0
});
const tee = (id: string) => ({
	...base(id, ['run_inlet', 'run_outlet', 'branch']),
	type: 'branch',
	branchType: 'tee',
	lossModel: 'ideal'
});
const assigned = (id: string, flow: number) => ({
	...base(id, ['port_1']),
	type: 'assigned_flow',
	flow
});
const PU = {
	...base('PU', ['suction', 'discharge']),
	type: 'pump',
	curveId: 'C1',
	speed: 1,
	status: 'on',
	control: null
};

/**
 * H2: S1 supplies 0.02 m³/s into TS, which R1 (20 m) can feed only through check valve CVa; D1
 * draws 0.02 m³/s from T1, which R0 (20 m) can feed only through check valve V1. The pump passes
 * at most D1's flow and at least S1's: its floor is its limit, 0.02 m³/s, and any head holds there
 * (V1 closed lets T1 rise, CVa closed lets TS rise, from one state).
 */
const H2 = testNetwork(
	[
		reservoir('R1', 20),
		check('CVa'),
		tee('TS'),
		assigned('S1', -0.02),
		PU,
		tee('T1'),
		reservoir('R0', 20),
		check('V1'),
		assigned('D1', 0.02)
	],
	[
		['LA', ['R1', 'port_1'], ['CVa', 'inlet']],
		['LB', ['CVa', 'outlet'], ['TS', 'run_inlet']],
		['LS', ['S1', 'port_1'], ['TS', 'branch']],
		['L1', ['TS', 'run_outlet'], ['PU', 'suction']],
		['L2', ['PU', 'discharge'], ['T1', 'run_inlet']],
		['L0', ['R0', 'port_1'], ['V1', 'inlet']],
		['L3', ['V1', 'outlet'], ['T1', 'branch']],
		['L4', ['T1', 'run_outlet'], ['D1', 'port_1']]
	],
	[
		[0, 10],
		[0.02, 0.5],
		[0.03, 0.1]
	]
);

/**
 * The overflow: R1 (20 m) → PU → T1; D1 draws 0.0125 m³/s from T1's branch, and T1 overflows to
 * R2 (80 m) through check valve CV. The pump passes at least D1's flow (its floor); there CV
 * passes nothing, and closed it lets T1 fall: every head at or below the open one holds.
 */
const OVERFLOW = testNetwork(
	[reservoir('R1', 20), PU, tee('T1'), assigned('D1', 0.0125), check('CV'), reservoir('R2', 80)],
	[
		['L1', ['R1', 'port_1'], ['PU', 'suction']],
		['L2', ['PU', 'discharge'], ['T1', 'run_inlet']],
		['L3', ['T1', 'branch'], ['D1', 'port_1']],
		['L4', ['T1', 'run_outlet'], ['CV', 'inlet']],
		['L5', ['CV', 'outlet'], ['R2', 'port_1']]
	],
	[
		[0, 45],
		[0.01, 44],
		[0.02, 41],
		[0.03, 35.5],
		[0.04, 27]
	]
);

test('a system curve where any head holds at its flow is drawn across the plot, the floor’s vertical down from its foot, and each says so (solver-limits.md §6.2)', async ({
	page
}) => {
	test.setTimeout(120_000);
	const drawn: Record<string, SystemRayDrawn> = {};
	for (const [name, project, flow, bound] of [
		['H2', H2, 0.02, 'both'],
		['overflow', OVERFLOW, 0.0125, 'upper']
	] as const) {
		const encoded = gzipSync(Buffer.from(JSON.stringify(project))).toString('base64url');
		await page.goto(`/p#${encoded}`);
		// Asked for before the solve: with the Pumps view already shown (the second project), the
		// chart asks for its curve as the solve's results arrive.
		const answer = page.waitForResponse((r) => r.url().endsWith('/api/v1/system-curve'));
		await solveConverged(page);
		const pumps = await resultsView(page, 'Pumps');
		const curve = (await (await answer).json()) as SystemCurveResponse;
		// The API's limit point: no head, the vertical's bound, at the network's own flow.
		expect(curve.limitPoints, name).toHaveLength(1);
		const limit = curve.limitPoints[0]!;
		expect(limit, name).toMatchObject({
			head: null,
			reason: 'valve_at_switch',
			openHeadBound: bound
		});
		expect(Math.abs(limit.flow - flow), name).toBeLessThanOrEqual(1e-12);
		const open = sig4(limit.openHead!);
		console.log(`${name}: limit point ${limit.flow} m³/s, openHead ${limit.openHead} m, ${bound}`);

		// The canvas draws one vertical at that flow: across the head axis where any head holds,
		// from the foot down at the floor.
		const chart = pumps.getByRole('figure', { name: 'Pump and system curves: PU' });
		const canvas = chart.locator('canvas').first();
		const rays = async () =>
			JSON.parse((await canvas.getAttribute('data-system-rays')) ?? '[]') as SystemRayDrawn[];
		await expect.poll(async () => (await rays()).length, { timeout: 30_000 }).toBe(1);
		const [ray] = await rays();
		expect(ray, name).toMatchObject({ label: 'System curve', bound });
		expect(Math.abs(ray!.flow - limit.flow * 1000), name).toBeLessThanOrEqual(1e-9);
		expect(ray!.head).toBe(limit.openHead);
		drawn[name] = ray!;

		// Its words: the chart's name, the readout at the duty, the data table's row.
		await expect(chart.getByRole('img')).toHaveAccessibleName(
			bound === 'both'
				? / and system curve, vertical at 20 L\/s across the whole plot; operating point 20 L\/s at /
				: new RegExp(
						` and system curve, vertical at 12\\.5 L/s from ${open.replace('.', '\\.')} m down; operating point 12\\.5 L/s at `
					)
		);
		await expect(chart.locator('[data-pump-readout]')).toContainText(
			bound === 'both' ? 'System head any' : `System head ≤ ${open} m`
		);
		// Shown once, it stays shown for the next project (this browser remembers it).
		const show = chart.getByRole('button', { name: 'Show data table of the pump chart' });
		if (name === 'H2') await show.click();
		else await expect(show).toHaveCount(0);
		await expect(curveTableFold(chart, 'System curve')).toHaveAttribute('open', '');
		const table = chart.getByRole('table', { name: 'System curve', exact: true });
		const row = table
			.getByRole('row')
			.filter({ has: page.getByRole('cell', { name: /\(limit point\)$/ }) });
		await expect(row).toHaveCount(1);
		await expect(row.getByRole('cell').nth(1)).toHaveText(bound === 'both' ? 'any' : `≤ ${open}`);
		// Its Why no head, the last column (no NPSHa column here: no point has one).
		expect(await toldText(row.getByRole('cell').last())).toBe(
			bound === 'both'
				? 'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
						`closed, V1 (passing no flow, with it open at zero flow) could hold any head across the pump at or above ${open} m, ` +
						'and closed, CVa (passing no flow, with it open at zero flow) any at or below it (a check valve passes no reverse flow), ' +
						'and no reservoir or reference node fixes the pressure between them and the pump.'
				: 'The head across the pump is undetermined: at this flow, the floor, CV passes no flow (a check valve passes no reverse flow), ' +
						`so it could also be closed, with any head across the pump at or below ${open} m (with it open at zero flow), ` +
						'and no reservoir or reference node fixes the pressure between it and the pump.'
		);
		// The method sentence names the limit point by what holds on each side of it.
		await expect(chart).toContainText(
			bound === 'both'
				? 'then by 20 L/s, the flow limit and the flow floor, above and below which no steady state carries the flow'
				: 'then by 12.5 L/s, the flow floor, below which no steady state carries the flow'
		);
		expect(
			await page.evaluate(
				() => document.documentElement.scrollWidth - document.documentElement.clientWidth
			)
		).toBe(0);
	}
	// Drawn at one size on one layout, the head axis's foot is the same pixel on both charts: the
	// vertical where any head holds runs from it to the top, above the floor's foot; the floor's
	// from its foot down to it.
	expect(drawn.H2!.y1).toBeCloseTo(drawn.overflow!.y2, 6);
	expect(drawn.H2!.y2).toBeLessThan(drawn.overflow!.y1);
	expect(drawn.overflow!.y1).toBeLessThan(drawn.overflow!.y2);
});
