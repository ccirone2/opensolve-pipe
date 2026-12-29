/**
 * Compare cases (proposal scenario-manager.md §6.12): chosen results of each case side by side,
 * with each scenario's difference from the base case.
 *
 * Every value comes from a case's solved state; nothing is computed here but differences of
 * values the API returned, in the display units. A difference is the scenario's value minus the
 * base case's, with a true minus sign and + for an increase. A relative difference is given only
 * for quantities with a true zero (flows, velocities, a pump's head, head losses, a relief valve's
 * flow (never its inlet pressure, Δp ÷ set or static drop), an equipment
 * item's pressure loss, an orifice plate's permanent loss and differential pressure, power, speed),
 * never for gauge pressures, static pressure drops, grade lines, elevations, NPSH margins or NPSH
 * margin ratios (whose limit is 1, not a zero). "Same" means the two values
 * display the same: there is no tolerance snapping (D6 and D13 are acceptance rules for solver
 * changes; differences between cases are real results of changed inputs). A case that did not
 * converge shows no values, since they are not a solution; its status row says so. A
 * connection's row is named by its ends now, so each case's flow and head loss are read on the
 * connection as it is now (results.ts linkReading): a case solved before a reversal gives them with
 * the other sign, and one solved before an end moved or its pipes changed gives what it cannot
 * place as no value, with a note saying why.
 */
import type {
	Component,
	Flag,
	Project,
	SolvedState,
	SolveResponse,
	UnitPreferences
} from '../api/types';
import type { CaseStatus, ResultsState } from '../state/project.svelte';
import { componentById, connectionById } from './graph';
import { portLabel } from './labels';
import { reliefStateLabel } from './relief';
import {
	connectionName,
	fastestLink,
	Formatter,
	linkReading,
	linkSpeed,
	lowestPressureNode,
	npshRatioNote,
	pumpStatusLabel,
	RELIEF_NO_RESULT,
	valveStateLabel,
	type ElementRef
} from './results';
import { entryChangeElements, isEntryChange } from './project-library';
import { caseProject, overridesOf, scenariosOf } from './scenarios';
import { formatNumber, type LabelOptions, type UnitCategory } from './units';

/** What a comparison row shows. */
export type Quantity =
	| 'status'
	| 'lowestPressure'
	| 'highestVelocity'
	| 'fluidDensity'
	| 'fluidVaporPressure'
	| 'pumpFlow'
	| 'pumpHead'
	| 'pumpSpeed'
	| 'pumpEfficiency'
	| 'pumpShaftPower'
	| 'pumpNpsha'
	| 'pumpNpshMargin'
	| 'pumpNpshMarginRatio'
	| 'pumpStatus'
	| 'valveFlow'
	| 'valveHeadLoss'
	| 'valvePressureDrop'
	| 'valveState'
	| 'valveSetpointMet'
	| 'reliefFlow'
	| 'reliefState'
	| 'reliefInletPressure'
	| 'reliefSetRatio'
	| 'reliefPressureDrop'
	| 'equipmentFlow'
	| 'equipmentPressureLoss'
	| 'equipmentPressureDrop'
	| 'orificeFlow'
	| 'orificePressureLoss'
	| 'orificeDifferentialPressure'
	| 'orificePressureDrop'
	| 'linkFlow'
	| 'linkVelocity'
	| 'linkHeadLoss'
	| 'portPressure'
	| 'portAbsolutePressure'
	| 'portHgl'
	| 'portEgl'
	| 'boundaryOutflow'
	| 'boundaryEgl'
	| 'assignedPressure'
	| 'assignedHgl';

/** One row: a quantity of an element (a component, a connection, a port) or of the network. */
export interface CompareRow {
	quantity: Quantity;
	/** The component or connection; absent for a quantity of the whole network. */
	elementId?: string;
	/** The port, for a port's quantity. */
	portId?: string;
}

/** The kinds of element a row can be on (the Choose results dialog's groups). */
export type ElementKind =
	| 'network'
	| 'pump'
	| 'valve'
	| 'relief'
	| 'equipment'
	| 'orifice'
	| 'connection'
	| 'port'
	| 'boundary'
	| 'assigned';

interface Spec {
	label: string;
	/** Numbers are compared; text is shown as it is. */
	category?: UnitCategory;
	options?: LabelOptions;
	/** A relative difference is meaningful (a true zero). */
	relative?: boolean;
	element: ElementKind;
	/**
	 * The row's value in a case's solved state; `inputs` is that case's project as solved (null or
	 * absent: not known), for a value that also reads an input (a relief valve's status).
	 */
	value: (
		solved: SolvedState,
		row: CompareRow,
		inputs?: Project | null
	) => number | string | null | undefined;
	/**
	 * Where a network extreme occurs, for the cell's second line, named from `project`. `order`
	 * (default `project`) orders exact ties as the Summary's tables do: the project as it is now,
	 * which an out-of-date case's names project (the project as sent) may not be (review S1-R1).
	 */
	where?: (solved: SolvedState, project: Project, order?: Project) => string;
	/**
	 * Words for a case with no value where none is no sign of a safe one, as the cell's note: a
	 * pump with no NPSH margin ratio that cavitates, or whose NPSHr is 0 (npshRatioNote; §11,
	 * leftover L1). Null: nothing to say.
	 */
	noValueNote?: (solved: SolvedState, row: CompareRow, f: Formatter) => string | null;
}

const pump = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.pumpResults[r.elementId] : undefined;
const valve = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.valveResults[r.elementId] : undefined;
const relief = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.reliefValveResults?.[r.elementId] : undefined;
const equipment = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.equipmentResults[r.elementId] : undefined;
const orifice = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.orificeResults?.[r.elementId] : undefined;
const link = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.linkResults[r.elementId] : undefined;
const node = (s: SolvedState, r: CompareRow) =>
	r.elementId && r.portId ? s.nodeResults[`${r.elementId}:${r.portId}`] : undefined;
const boundary = (s: SolvedState, r: CompareRow) =>
	r.elementId ? s.boundaryResults[r.elementId] : undefined;
const assignedNode = (s: SolvedState, r: CompareRow) => {
	const b = boundary(s, r);
	const port = b ? Object.keys(b.portOutflows)[0] : undefined;
	return port === undefined ? undefined : s.nodeResults[`${r.elementId}:${port}`];
};

/** The least of some values; null for none. */
function least(values: readonly number[]): number | null {
	return values.reduce<number | null>((a, v) => (a === null || v < a ? v : a), null);
}

/** The greatest of some values; null for none. */
function greatest(values: readonly number[]): number | null {
	return values.reduce<number | null>((a, v) => (a === null || v > a ? v : a), null);
}

/** Invalid flags of the network (convergence) and their count, for the status row. */
function statusText(solved: SolvedState, success: boolean): string {
	if (!(success && solved.converged)) return 'Did not converge';
	const invalid = solved.flags.filter((f) => f.severity === 'invalid').length;
	return invalid ? `${invalid} physically invalid` : 'Converged, 0 physically invalid';
}

export const QUANTITIES: Readonly<Record<Quantity, Spec>> = {
	status: { label: 'Status', element: 'network', value: () => null },
	// The network's extremes name the element the Summary names, the first row of the table its
	// link sorts (results.ts lowestPressureNode, fastestLink; proposals/open-defects.md S1). Its
	// value is the least pressure or the greatest speed of the solve, which elements tied with it
	// have exactly, so it is read without the project that orders them.
	lowestPressure: {
		label: 'Lowest pressure',
		category: 'pressure',
		options: { gauge: true },
		element: 'network',
		value: (s) => least(Object.values(s.nodeResults).map((n) => n.pressure)),
		where: (s, p, order = p) => {
			const n = lowestPressureNode(s, order);
			return n
				? `${portLabel(n.portId)} of ${componentById(p, n.componentId)?.name ?? n.componentId}`
				: '';
		}
	},
	highestVelocity: {
		label: 'Highest velocity',
		category: 'velocity',
		relative: true,
		element: 'network',
		value: (s) => greatest(Object.values(s.linkResults).map(linkSpeed)),
		where: (s, p, order = p) => {
			const l = fastestLink(s, order);
			return l ? connectionName(p, l.id) : '';
		}
	},
	fluidDensity: {
		label: 'Fluid density',
		category: 'density',
		element: 'network',
		value: (s) => s.fluid.density
	},
	fluidVaporPressure: {
		label: 'Fluid vapor pressure',
		category: 'pressure',
		options: { absolute: true },
		element: 'network',
		value: (s) => s.fluid.vaporPressure
	},
	pumpFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'pump',
		value: (s, r) => pump(s, r)?.operatingFlow
	},
	pumpHead: {
		label: 'Head',
		category: 'head',
		relative: true,
		element: 'pump',
		value: (s, r) => pump(s, r)?.operatingHead
	},
	pumpSpeed: {
		label: 'Speed',
		category: 'fraction',
		relative: true,
		element: 'pump',
		value: (s, r) => {
			const p = pump(s, r);
			return p && p.status !== 'off' ? p.speed : null;
		}
	},
	pumpEfficiency: {
		label: 'Efficiency',
		category: 'fraction',
		element: 'pump',
		value: (s, r) => pump(s, r)?.efficiency
	},
	pumpShaftPower: {
		label: 'Shaft power',
		category: 'power',
		relative: true,
		element: 'pump',
		value: (s, r) => pump(s, r)?.shaftPower
	},
	pumpNpsha: {
		label: 'NPSHa',
		category: 'head',
		element: 'pump',
		value: (s, r) => pump(s, r)?.npshAvailable
	},
	pumpNpshMargin: {
		label: 'NPSH margin',
		category: 'head',
		element: 'pump',
		value: (s, r) => pump(s, r)?.npshMargin
	},
	pumpNpshMarginRatio: {
		// NPSHa ÷ NPSHr from the API (PumpResult.npshMarginRatio; docs/proposals/pumps-nits.md item
		// 4): a pure number whose limit is 1, not a zero, so no relative difference.
		label: 'NPSH margin ratio',
		category: 'dimensionless',
		element: 'pump',
		value: (s, r) => pump(s, r)?.npshMarginRatio,
		noValueNote: (s, r, f) => {
			const p = pump(s, r);
			return p ? npshRatioNote(p, f) : null;
		}
	},
	pumpStatus: {
		label: 'Status',
		element: 'pump',
		value: (s, r) => {
			const p = pump(s, r);
			return p ? pumpStatusLabel(p, flagsOf(s.flags, r)) : null;
		}
	},
	valveFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'valve',
		value: (s, r) => valve(s, r)?.flow
	},
	valveHeadLoss: {
		label: 'Head loss',
		category: 'head',
		relative: true,
		element: 'valve',
		value: (s, r) => valve(s, r)?.headLoss
	},
	valvePressureDrop: {
		label: 'Pressure drop',
		category: 'pressure',
		element: 'valve',
		value: (s, r) => valve(s, r)?.pressureDrop
	},
	valveState: {
		label: 'State',
		element: 'valve',
		value: (s, r) => {
			const v = valve(s, r);
			return v ? valveStateLabel(v.state) : null;
		}
	},
	valveSetpointMet: {
		label: 'Setpoint met',
		element: 'valve',
		value: (s, r) => {
			const met = valve(s, r)?.setpointAchieved;
			return met === null || met === undefined ? null : met ? 'Yes' : 'No';
		}
	},
	reliefFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'relief',
		value: (s, r) => relief(s, r)?.flow
	},
	reliefState: {
		label: 'State',
		element: 'relief',
		value: (s, r, inputs) => {
			const v = relief(s, r);
			// A locked-closed valve reads "Closed (locked)", from its status as that case was solved.
			if (v && r.elementId) return reliefStateLabel(v.state, r.elementId, inputs);
			// No result: a side closed off or on an undetermined level (its flag says which).
			return flagsOf(s.flags, r).some((flag) => flag.code === 'RELIEF_VALVE_CLOSED')
				? RELIEF_NO_RESULT
				: null;
		}
	},
	reliefInletPressure: {
		// A gauge pressure: no true zero.
		label: 'Inlet pressure',
		category: 'pressure',
		options: { gauge: true },
		element: 'relief',
		value: (s, r) => relief(s, r)?.inletPressure
	},
	reliefSetRatio: {
		// Δp_t ÷ Δp_s: 100 % is the set, not a zero.
		label: 'Δp ÷ set',
		category: 'fraction',
		element: 'relief',
		value: (s, r) => relief(s, r)?.setRatio
	},
	reliefPressureDrop: {
		// The static difference holds the ports' elevation and velocity terms: no true zero.
		label: 'Pressure drop',
		category: 'pressure',
		element: 'relief',
		value: (s, r) => relief(s, r)?.pressureDrop
	},
	equipmentFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'equipment',
		value: (s, r) => equipment(s, r)?.flow
	},
	equipmentPressureLoss: {
		// The rating scaled to the solved flow and density (ρg × head loss): a true zero.
		label: 'Pressure loss',
		category: 'pressure',
		relative: true,
		element: 'equipment',
		value: (s, r) => equipment(s, r)?.pressureLoss
	},
	equipmentPressureDrop: {
		// The static difference holds the ports' elevation and velocity terms: no true zero.
		label: 'Pressure drop',
		category: 'pressure',
		element: 'equipment',
		value: (s, r) => equipment(s, r)?.pressureDrop
	},
	orificeFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'orifice',
		value: (s, r) => orifice(s, r)?.flow
	},
	orificePressureLoss: {
		// ISO 5167-2's permanent pressure loss (ρg × head loss): a true zero.
		label: 'Permanent loss',
		category: 'pressure',
		relative: true,
		element: 'orifice',
		value: (s, r) => orifice(s, r)?.pressureLoss
	},
	orificeDifferentialPressure: {
		// A meter's reading at its taps, signed as the flow (none without taps): a true zero.
		label: 'Differential pressure (taps)',
		category: 'pressure',
		relative: true,
		element: 'orifice',
		value: (s, r) => orifice(s, r)?.differentialPressure
	},
	orificePressureDrop: {
		// The static difference holds the ports' elevation and velocity terms: no true zero.
		label: 'Pressure drop',
		category: 'pressure',
		element: 'orifice',
		value: (s, r) => orifice(s, r)?.pressureDrop
	},
	linkFlow: {
		label: 'Flow',
		category: 'flow',
		relative: true,
		element: 'connection',
		value: (s, r) => link(s, r)?.flow
	},
	linkVelocity: {
		label: 'Largest velocity',
		category: 'velocity',
		relative: true,
		element: 'connection',
		value: (s, r) => {
			const l = link(s, r);
			return l ? linkSpeed(l) : null;
		}
	},
	linkHeadLoss: {
		label: 'Head loss',
		category: 'head',
		relative: true,
		element: 'connection',
		value: (s, r) => link(s, r)?.headLoss
	},
	portPressure: {
		label: 'Pressure',
		category: 'pressure',
		options: { gauge: true },
		element: 'port',
		value: (s, r) => node(s, r)?.pressure
	},
	portAbsolutePressure: {
		label: 'Absolute pressure',
		category: 'pressure',
		options: { absolute: true },
		element: 'port',
		value: (s, r) => node(s, r)?.absolutePressure
	},
	portHgl: { label: 'HGL', category: 'head', element: 'port', value: (s, r) => node(s, r)?.hgl },
	portEgl: { label: 'EGL', category: 'head', element: 'port', value: (s, r) => node(s, r)?.egl },
	boundaryOutflow: {
		label: 'Outflow',
		category: 'flow',
		relative: true,
		element: 'boundary',
		value: (s, r) => boundary(s, r)?.outflow
	},
	boundaryEgl: {
		label: 'EGL',
		category: 'head',
		element: 'boundary',
		value: (s, r) => boundary(s, r)?.egl
	},
	assignedPressure: {
		label: 'Pressure',
		category: 'pressure',
		options: { gauge: true },
		element: 'assigned',
		value: (s, r) => assignedNode(s, r)?.pressure
	},
	assignedHgl: {
		label: 'HGL',
		category: 'head',
		element: 'assigned',
		value: (s, r) => assignedNode(s, r)?.hgl
	}
};

/** The quantities that can be compared for each kind of element (the Choose results dialog). */
export const ELEMENT_QUANTITIES: Readonly<Record<Spec['element'], readonly Quantity[]>> = {
	network: ['status', 'lowestPressure', 'highestVelocity', 'fluidDensity', 'fluidVaporPressure'],
	pump: [
		'pumpFlow',
		'pumpHead',
		'pumpSpeed',
		'pumpEfficiency',
		'pumpShaftPower',
		'pumpNpsha',
		'pumpNpshMargin',
		'pumpNpshMarginRatio',
		'pumpStatus'
	],
	valve: ['valveFlow', 'valveHeadLoss', 'valvePressureDrop', 'valveState', 'valveSetpointMet'],
	relief: [
		'reliefFlow',
		'reliefState',
		'reliefInletPressure',
		'reliefSetRatio',
		'reliefPressureDrop'
	],
	equipment: ['equipmentFlow', 'equipmentPressureLoss', 'equipmentPressureDrop'],
	orifice: [
		'orificeFlow',
		'orificePressureLoss',
		'orificeDifferentialPressure',
		'orificePressureDrop'
	],
	connection: ['linkFlow', 'linkVelocity', 'linkHeadLoss'],
	port: ['portPressure', 'portAbsolutePressure', 'portHgl', 'portEgl'],
	boundary: ['boundaryOutflow', 'boundaryEgl'],
	assigned: ['assignedPressure', 'assignedHgl']
};

/**
 * The kind of element a component's own rows are of (its group in Choose results, the rows its
 * trace's Add to comparison adds), or null for a component with none (a tee, a plug: its ports'
 * rows are under Ports). The one mapping from a component's type, so no view repeats it.
 */
export function compareElementKind(component: Component): ElementKind | null {
	switch (component.type) {
		case 'pump':
			return 'pump';
		case 'valve':
			return 'valve';
		case 'relief_valve':
			return 'relief';
		case 'equipment':
			return 'equipment';
		case 'orifice':
			return 'orifice';
		case 'reservoir':
		case 'reference_node':
			return 'boundary';
		case 'assigned_flow':
			return 'assigned';
		default:
			return null;
	}
}

function flagsOf(flags: readonly Flag[], row: CompareRow): Flag[] {
	if (!row.elementId) return [];
	return flags.filter(
		(f) => f.componentId === row.elementId || (!f.componentId && f.connectionId === row.elementId)
	);
}

/** A row's identity (rows are unique by it). */
export function rowKey(row: CompareRow): string {
	return [row.quantity, row.elementId ?? '', row.portId ?? ''].join('\u0000');
}

/** "Pump A · Flow", "Network · Lowest pressure", "Outlet of Gate valve V1 · Pressure". */
export function rowLabel(project: Project, row: CompareRow): string {
	const spec = QUANTITIES[row.quantity];
	if (!row.elementId) return `Network · ${spec.label}`;
	if (spec.element === 'connection')
		return `${connectionName(project, row.elementId)} · ${spec.label}`;
	const name = componentById(project, row.elementId)?.name ?? row.elementId;
	if (spec.element === 'port' && row.portId)
		return `${portLabel(row.portId)} of ${name} · ${spec.label}`;
	return `${name} · ${spec.label}`;
}

/** The unit of a row's numbers in the display units ("L/s"); '' for text. */
export function rowUnit(row: CompareRow, prefs: UnitPreferences): string {
	const spec = QUANTITIES[row.quantity];
	return spec.category ? new Formatter(prefs).unit(spec.category, spec.options ?? {}) : '';
}

/** The element a row opens (its trace), if any. */
export function rowElement(project: Project, row: CompareRow): ElementRef | null {
	if (!row.elementId) return null;
	if (QUANTITIES[row.quantity].element === 'connection') {
		return connectionById(project, row.elementId)
			? { kind: 'connection', id: row.elementId }
			: null;
	}
	return componentById(project, row.elementId) ? { kind: 'component', id: row.elementId } : null;
}

/** At most this many default rows. */
export const DEFAULT_ROW_LIMIT = 40;

/** What Compare shows by default of an element a scenario changes (none: deleted, or a kind without). */
function changedRows(project: Project, id: string): CompareRow[] {
	const of = (...quantities: Quantity[]) =>
		quantities.map((quantity) => ({ quantity, elementId: id }));
	switch (componentById(project, id)?.type) {
		case 'valve':
			return of('valveFlow', 'valveState');
		case 'relief_valve':
			return of('reliefFlow', 'reliefState');
		case 'equipment':
			return of('equipmentFlow', 'equipmentPressureLoss');
		case 'orifice':
			return of('orificeFlow', 'orificePressureLoss');
		case 'reservoir':
		case 'reference_node':
			return of('boundaryOutflow');
	}
	return connectionById(project, id) ? of('linkFlow', 'linkHeadLoss') : [];
}

/**
 * The default rows (proposal §6.12): the network's status; each pump's flow and head, its NPSH
 * margin ratio where the base case has an NPSH margin (the ratio in the margin's place, the owner's
 * Q3, 2026-11-12: "Ratio everywhere"; docs/proposals/pumps-nits.md item 4; a case with no ratio
 * whose pump cavitates says so in its cell), and its speed where a case flow-controls it or changes its
 * speed; each relief valve's flow, state and inlet pressure (proposal pressure-relief-valve.md
 * decision 20); each element a scenario changes (a valve's flow and state, an equipment item's flow and
 * pressure loss, an orifice plate's flow and permanent loss, a reservoir's or reference node's
 * outflow, a pipe's connection flow and head loss, the fluid's density and vapor pressure; for a
 * project library entry's change, of each element that uses the entry in that case); each
 * assigned-flow node's pressure; the lowest
 * pressure and the highest velocity.
 * Pumps, relief valves and changed elements first, at most 40.
 */
export function defaultRows(
	project: Project,
	cases: readonly (SolvedState | null)[]
): CompareRow[] {
	const rows: CompareRow[] = [{ quantity: 'status' }];
	const base = cases[0] ?? null;
	const changes = scenariosOf(project).flatMap((s) => [...overridesOf(s)]);
	for (const component of project.components) {
		if (component.type !== 'pump') continue;
		const id = component.id;
		rows.push({ quantity: 'pumpFlow', elementId: id }, { quantity: 'pumpHead', elementId: id });
		const margin = base?.pumpResults[id]?.npshMargin;
		if (margin !== null && margin !== undefined)
			rows.push({ quantity: 'pumpNpshMarginRatio', elementId: id });
		const controlled =
			component.control ||
			cases.some((s) => s?.pumpResults[id]?.control) ||
			changes.some((o) => o.kind === 'component' && o.componentId === id && o.field === 'speed');
		if (controlled) rows.push({ quantity: 'pumpSpeed', elementId: id });
	}
	// Each relief valve's flow, state and inlet pressure, after the pumps' (proposal
	// pressure-relief-valve.md decision 20): its relieving cases come from changing other elements
	// (a blocked discharge), so changed elements alone would hide them.
	for (const component of project.components) {
		if (component.type !== 'relief_valve') continue;
		const id = component.id;
		rows.push(
			{ quantity: 'reliefFlow', elementId: id },
			{ quantity: 'reliefState', elementId: id },
			{ quantity: 'reliefInletPressure', elementId: id }
		);
	}
	for (const scenario of scenariosOf(project)) {
		const own = overridesOf(scenario);
		// An entry's change is one of every element that uses the entry in that case (D22).
		const inCase = own.some(isEntryChange) ? caseProject(project, scenario.id) : project;
		for (const o of own) {
			if (o.kind === 'component') rows.push(...changedRows(project, o.componentId));
			else if (o.kind === 'pipe') rows.push(...changedRows(project, o.connectionId));
			else if (isEntryChange(o)) {
				for (const id of entryChangeElements(inCase, o)) rows.push(...changedRows(project, id));
			} else rows.push({ quantity: 'fluidDensity' }, { quantity: 'fluidVaporPressure' });
		}
	}
	for (const component of project.components) {
		if (component.type === 'assigned_flow')
			rows.push({ quantity: 'assignedPressure', elementId: component.id });
	}
	const seen = new Set<string>();
	const unique = rows.filter((r) => !seen.has(rowKey(r)) && !!seen.add(rowKey(r)));
	// The network's extremes always end the defaults; the rows before them are cut to fit.
	const extremes: CompareRow[] = [{ quantity: 'lowestPressure' }, { quantity: 'highestVelocity' }];
	return [...unique.slice(0, DEFAULT_ROW_LIMIT - extremes.length), ...extremes];
}

/**
 * The response a case's values come from, by Compare's rule (D15): none when its latest solve of
 * the project failed or a stopped Solve all run did not reach it (a response it kept is from an
 * earlier version of the project), else its latest response (null without one). Compare cases,
 * the other cases on the pump chart and the export read a case through this one rule (proposal
 * export.md §2.1); whether the response has values (it converged) is decided after it.
 */
export function caseResponse(status: CaseStatus, results: ResultsState): SolveResponse | null {
	return status === 'failed' || status === 'not_reached' ? null : results.response;
}

/** One case's column: its solved state (null: none) and whether its values can be shown. */
export interface CompareColumn {
	solved: SolvedState | null;
	/** The solve converged (false: no values are shown, as they are not a solution). */
	converged: boolean;
	/**
	 * The project as sent for its solve, while its results are out of date (null or absent: they
	 * are current), so its connections' values are read on the connections as they are now.
	 */
	sent?: Project | null;
	/**
	 * The case's project as solved (the store's caseInputs; null or absent: not known), for the
	 * inputs a value is read with: a relief valve's status (a locked-closed valve's state).
	 */
	inputs?: Project | null;
}

/** Why a connection's value in a case reads otherwise, or is not given (a cell's note). */
export const REVERSED_NOTE = 'Reversed since solved';
export const ENDS_NOTE = 'Ends changed since solved';
export const PIPES_NOTE = 'Pipes changed since solved';

/**
 * A row's value in a case (SI; null: none) and, for a connection's, its note. A connection's flow
 * and head loss are signed from its 'from' end as that case was solved: they are given in its
 * direction now (the other sign after a reversal), its flow only while it refers to the
 * connection now (linkReading's flow), its head loss only while it is the connection solved
 * between the same two ports (linkReading's ends), and its largest velocity only while its pipes
 * are the pipes solved in it (linkReading's samePipes). `structure` is the stored project as it is
 * now (its pipes carry their identity).
 */
export function compareValue(
	row: CompareRow,
	column: CompareColumn,
	structure: Project
): { value: number | string | null; note?: string } {
	const spec = QUANTITIES[row.quantity];
	if (!column.solved) return { value: null };
	const value = spec.value(column.solved, row, column.inputs ?? null) ?? null;
	if (spec.element !== 'connection' || typeof value !== 'number' || !row.elementId) {
		return { value };
	}
	const reading = linkReading(structure, column.sent ?? null, column.solved, row.elementId);
	if (!reading) return { value };
	if (row.quantity === 'linkVelocity') {
		return reading.samePipes ? { value } : { value: null, note: PIPES_NOTE };
	}
	const sign = row.quantity === 'linkHeadLoss' ? reading.ends : reading.flow;
	if (sign === null) {
		return { value: null, note: reading.changed === 'pipes' ? PIPES_NOTE : ENDS_NOTE };
	}
	return sign === -1 ? { value: -value, note: REVERSED_NOTE } : { value };
}

export interface CompareDiff {
	/** "+1.20 (+9.8 %)", "−2.20", or "Same". */
	text: string;
	/** The exact difference, for a title (and "Same" values that differ beyond the display). */
	title: string;
	same: boolean;
}

export interface CompareCell {
	/** The value as shown ("12.30", "Open"), or "—". */
	text: string;
	/** Where a network extreme occurs ("Suction of Pump A"). */
	where?: string;
	/** Scenario columns only: its difference from the base case, when both have numbers. */
	diff?: CompareDiff;
	/** For text that differs from the base case's: the base's ("Open"). */
	baseText?: string;
	/** The element has a physically invalid flag in this case. */
	invalid: boolean;
	/**
	 * Why a connection's value reads otherwise in this case, or is not given (compareValue); or why
	 * no value is no sign of a safe one (a pump with no NPSH margin ratio that cavitates: the
	 * quantity's noValueNote).
	 */
	note?: string;
}

const MINUS = '−';

function signed(text: string, positive: boolean): string {
	if (text === '0') return '0';
	return positive ? `+${text}` : `${MINUS}${text.replace(/^-/, '')}`;
}

/**
 * The cells of one row: the base case first, then each scenario with its difference. `project`
 * names; `structure`, the stored project as it is now, reads connections (compareValue).
 */
export function compareCells(
	row: CompareRow,
	columns: readonly CompareColumn[],
	project: Project,
	prefs: UnitPreferences,
	structure: Project = project
): CompareCell[] {
	const spec = QUANTITIES[row.quantity];
	const f = new Formatter(prefs);
	const read = columns.map((c) => {
		if (!c.solved) return { value: null };
		if (row.quantity === 'status') return { value: statusText(c.solved, c.converged) };
		if (!c.converged) return { value: null };
		return compareValue(row, c, structure);
	});
	const raw = read.map((r) => r.value);
	const shown = (v: number | string | null) =>
		v === null
			? '—'
			: typeof v === 'number'
				? spec.category
					? f.num(v, spec.category)
					: f.plain(v)
				: v;
	const base = raw[0] ?? null;
	return columns.map((column, i) => {
		const value = raw[i] ?? null;
		const invalid =
			!!column.solved &&
			!!row.elementId &&
			flagsOf(column.solved.flags, row).some((flag) => flag.severity === 'invalid');
		const note =
			read[i]?.note ??
			(value === null && column.solved && column.converged
				? (spec.noValueNote?.(column.solved, row, f) ?? undefined)
				: undefined);
		const cell: CompareCell = { text: shown(value), invalid, ...(note ? { note } : {}) };
		if (spec.where && column.solved && column.converged && value !== null) {
			cell.where = spec.where(column.solved, project);
		}
		if (i === 0 || value === null || base === null) return cell;
		if (typeof value === 'number' && typeof base === 'number' && spec.category) {
			const exact = value - base;
			const exactText = f.value(exact, spec.category, {});
			if (shown(value) === shown(base)) {
				cell.diff = { text: 'Same', title: `Difference: ${exactText}`, same: true };
				return cell;
			}
			let text = signed(f.num(Math.abs(exact), spec.category), exact > 0);
			if (spec.relative && base !== 0) {
				const percent = (exact / Math.abs(base)) * 100;
				text += ` (${signed(formatNumber(Math.abs(percent), 3), percent > 0)} %)`;
			}
			cell.diff = { text, title: `Difference: ${exactText}`, same: false };
		} else if (typeof value === 'string' && value !== base) {
			cell.baseText = String(base);
		}
		return cell;
	});
}
