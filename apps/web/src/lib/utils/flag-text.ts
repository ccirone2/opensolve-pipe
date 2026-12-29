/**
 * Flag text for display. The API writes a flag's message in SI with element ids ("pump 'PU1'
 * operates at 0.0475 m³/s"). Here the text is built from the flag's code and details, in the
 * project's display units and with names, for the codes whose details carry the values. Any
 * other flag shows the API's message with element ids replaced by names and SI quantities
 * ("0.0475 m³/s", "-52340.5 Pa", "0.1023 m") converted to display units by their unit symbol.
 *
 * The element a flag is about is shown next to the text (a link, a table row or the trace
 * panel), so the text does not start with it. Every number comes from the flag; only units
 * change. Pipes and fittings are numbered from 1, as in the results tables and the API's
 * messages (the segmentIndex and fittingIndex details are 0-based indexes). A pipe's flag
 * (TRANSITIONAL_FLOW, CORRELATION_OUT_OF_RANGE) is numbered from its segmentIndex, so a copy with
 * the pipe's index as it is now (Build's strip, utils/results.ts) names that pipe.
 *
 * A Crane default's CORRELATION_OUT_OF_RANGE (a valve's default K, or an inline fitting's Crane
 * K, outside the table it is cited for) ends with the advice to enter the manufacturer's
 * coefficient, on the element or in the project library (CLAUDE.md D22, proposal
 * project-library.md §4.3): the flag still fires, and the server's message is unchanged.
 *
 * An orifice plate's validity flags (CORRELATION_OUT_OF_RANGE on the component, proposal
 * orifice-plate.md §3.5) are told from `details.limit` and their SI numbers; the flashing check at
 * its vena contracta (BELOW_VAPOR_PRESSURE) from `details.venaContractaAbsolutePressure`. Its
 * Reynolds-number flag, whose numbers have no unit and whose consequence differs between ISO's and
 * an entered coefficient, keeps the API's words (names for ids).
 *
 * A relief valve's flags (proposal pressure-relief-valve.md §3.6, §4.3) are told from their
 * details: full lift (RELIEF_VALVE_OPEN), closed with no result (RELIEF_VALVE_CLOSED), partial lift
 * and a viscous liquid (CORRELATION_OUT_OF_RANGE, `details.limit`), and flashing at its outlet
 * (BELOW_VAPOR_PRESSURE, `details.backAbsolutePressure`); each falls back to the API's message
 * without its details.
 *
 * A solve that did not converge (NOT_CONVERGED) keeps the API's words, with names for ids and
 * display units. Where the iteration diverged, they name each element whose law gave a value that
 * is not a finite number, a component or a pipe connection (by its piping, "Tank → Pump"), with
 * the flow and the law's loss coefficient c (s²/m⁵, SI: it has no display unit); the convergence
 * report links them (namedElements, nonFiniteLawIds; CLAUDE.md D7). Where it diverged with every
 * law finite, they name each element whose energy balance was not, with the EGLs at its ends and
 * the component that fixes the head it overflows from; where a Newton step's matrix was singular,
 * each element whose weight 1/(dh/dQ) was lost in rounding, with its slope (s/m², SI), flow and
 * coefficient. The report lists these under words of their own, never as laws
 * (nonFiniteBalanceIds, singularStepIds; method 1.6.2).
 */
import type { ConvergenceReport, Flag, Project, UnitPreferences } from '../api/types';
import { componentById, connectionById } from './graph';
import { fittingFallbackName, portLabel } from './labels';
import { connectionName, Formatter, pipeLabel, siText, type ElementRef } from './results';
import { digitsApart, formatValue, type LabelOptions, type UnitCategory } from './units';

export interface FlagTextContext {
	project: Project;
	prefs: UnitPreferences;
	/** Library name of a fitting type (falls back to the built-in names). */
	fittingName?: (type: string) => string;
	/** Valve type by component id (e.g. from the solved valve results), for setpoint units. */
	valveTypes?: Readonly<Record<string, string>>;
}

function number(flag: Flag, key: string): number | null {
	const value = flag.details[key];
	return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function capitalize(text: string): string {
	return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

/** The name the UI uses for an id in a message: a component, a port of one, or a connection. */
function nameOf(project: Project, id: string): string | null {
	const component = componentById(project, id);
	if (component) return component.name;
	const [componentId = '', portId] = id.split(':');
	const owner = portId !== undefined ? componentById(project, componentId) : undefined;
	if (owner && portId) return `${portLabel(portId)} of ${owner.name}`;
	if (connectionById(project, id)) return connectionName(project, id);
	return null;
}

/**
 * An id as the API quotes it in a message: a component's or connection's (Identifier: letters,
 * digits, '_' or '-'), or a node's or port's key ('PU1:suction', 'T1:#center'). Only these: an
 * apostrophe in the text ("fittings' loss coefficient", "ISO 5167-2's") then never pairs with the
 * quote that opens the next id.
 */
const QUOTED_ID = /'([\w-]+(?::[\w#-]+)?)'/g;

/**
 * Text from the API, readable in the project: ids in quotes become names, and SI quantities are
 * shown in display units (a pressure keeps the gauge or absolute wording of the text; no marker
 * is added). The quantities are converted before the names go in, so a name's own numbers stay as
 * the user typed them ("Riser 3 m"). Used for flags (messageText) and the convergence report's
 * message.
 */
export function readableText(text: string, project: Project, prefs: UnitPreferences): string {
	const named = siText(text, prefs).replace(QUOTED_ID, (whole, id: string) => {
		const name = nameOf(project, id);
		return name ? `“${name}”` : whole;
	});
	return capitalize(named);
}

/**
 * The elements that text from the API names (ids in quotes): its components (a port's key names
 * its component) and its pipe connections (a divergence names the connection whose law gave a
 * value that is not a finite number, CLAUDE.md D7), in the order named, each once, leaving out
 * ids the project does not have. A component comes first where an id names both, as in
 * readableText (a project with such an id is not solved: DUPLICATE_ID).
 */
export function namedElements(text: string, project: Project): ElementRef[] {
	const found: ElementRef[] = [];
	const add = (element: ElementRef) => {
		if (!found.some((e) => e.kind === element.kind && e.id === element.id)) found.push(element);
	};
	for (const [, id = ''] of text.matchAll(QUOTED_ID)) {
		const componentId = componentById(project, id) ? id : id.split(':')[0];
		if (componentId && componentById(project, componentId)) {
			add({ kind: 'component', id: componentId });
		} else if (connectionById(project, id)) {
			add({ kind: 'connection', id });
		}
	}
	return found;
}

/**
 * The components and pipe connections a convergence report's message names, as ids, each once:
 * the ids it quotes (namedElements, in `project`), then the report's oscillatingComponents. Those
 * are the controls and branches the message names as the cause, at every exit: statuses that
 * oscillate or still change at the outer limit, active controls whose fallbacks the status rules
 * return from (a solve still converging among them), controls over-controlled or alone feeding
 * assigned flows they cannot pass. The message names each of them, in lists it does not always
 * quote ("(control valves: V)"), and can quote more: a part no reservoir reaches and what closes it
 * off, with the list empty (proposals/solver-limits.md §3 D1). The convergence card links them;
 * the export's About sheet lists them (the review of slice D, D-web-1).
 */
export function convergenceNamedIds(report: ConvergenceReport, project: Project): string[] {
	return [
		...new Set([
			...namedElements(report.message, project).map((e) => e.id),
			...report.oscillatingComponents
		])
	];
}

/**
 * The elements whose laws gave a value that is not a finite number where the iteration diverged,
 * in link order, as a NOT_CONVERGED flag's details list them (`nonFiniteLawAt`: component and
 * connection ids, comma-joined; apps/api solver/results.py, gga.NonFiniteLaw), each once; none
 * for another flag or without that detail.
 */
export function nonFiniteLawIds(flag: Flag | undefined): string[] {
	return listedIds(flag, 'nonFiniteLawAt');
}

/**
 * The elements whose energy balance h − (H_start − H_end) was not a finite number where the
 * iteration diverged with every law finite (`nonFiniteBalanceAt`; apps/api gga.NonFiniteBalance,
 * method 1.6.2), in link order, each once; never a law's (nonFiniteLawIds).
 */
export function nonFiniteBalanceIds(flag: Flag | undefined): string[] {
	return listedIds(flag, 'nonFiniteBalanceAt');
}

/**
 * The elements whose weight 1/(dh/dQ) was lost in rounding where the Newton step's matrix was
 * singular (`singularStepAt`; apps/api gga.LostWeight, method 1.6.2), in link order, each once.
 */
export function singularStepIds(flag: Flag | undefined): string[] {
	return listedIds(flag, 'singularStepAt');
}

/** A NOT_CONVERGED flag's comma-joined list of ids under `key`, each once; none otherwise. */
function listedIds(flag: Flag | undefined, key: string): string[] {
	const listed = flag?.code === 'NOT_CONVERGED' ? flag.details[key] : undefined;
	if (typeof listed !== 'string') return [];
	const ids = listed
		.split(',')
		.map((id) => id.trim())
		.filter(Boolean);
	return [...new Set(ids)];
}

/**
 * The API's message, readable in the project (readableText), with a leading "<kind> '<id>': "
 * naming the flag's own element dropped.
 */
export function messageText(flag: Flag, context: FlagTextContext): string {
	const own = flag.componentId ?? flag.connectionId;
	let text = flag.message;
	if (own) {
		const prefix = new RegExp(`^[A-Za-z ]+ '${own.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}': `);
		text = text.replace(prefix, '');
	}
	return readableText(text, context.project, context.prefs);
}

/** The text after "pipe N: " or "fitting N (type): " in a connection flag's message. */
function reason(message: string): string {
	const match = /(?:pipe \d+|fitting \d+ \([^)]*\)): (.*)$/s.exec(message);
	return match?.[1] ?? message;
}

/** The end of an orifice plate's ISO-range flags: what being outside the range means. */
const OUTSIDE_ISO =
	"ISO 5167-2's discharge coefficient (Reader-Harris/Gallagher) is used outside its validated range.";

/**
 * An orifice plate's validity flag told from its `details.limit` and SI numbers (proposal
 * orifice-plate.md §3.5), or null to keep the API's words: its Reynolds-number flag, a flag of
 * another element, or details not in the form expected. A value and the limit or value it is
 * compared with are shown with as many digits as tell them apart (units.ts digitsApart, as
 * design checks do), so a value just past a limit never reads as the limit.
 */
function orificeText(flag: Flag, f: Formatter): string | null {
	const limit = flag.details.limit;
	if (typeof limit !== 'string' || !flag.componentId) return null;
	const n = (key: string) => number(flag, key);
	const value = n('value');
	const lower = n('lower');
	const upper = n('upper');
	/** The value and the other number in `category`'s display unit, told apart. */
	const apart = (v: number, other: number, category: UnitCategory): [string, string] => {
		const show = (si: number, sig: number) => formatValue(si, category, f.prefs, sig);
		const sig = digitsApart(v, [other], show);
		return [show(v, sig), show(other, sig)];
	};
	const range = (what: string, category: UnitCategory): string | null => {
		if (value === null) return null;
		if (lower !== null) {
			const [v, l] = apart(value, lower, category);
			return `${what} (${v}) is below ISO 5167-2's smallest, ${l}: ${OUTSIDE_ISO}`;
		}
		if (upper !== null) {
			const [v, u] = apart(value, upper, category);
			return `${what} (${v}) is above ISO 5167-2's largest, ${u}: ${OUTSIDE_ISO}`;
		}
		return null;
	};
	switch (limit) {
		case 'boreDiameter':
			return range('Its bore diameter', 'diameter');
		case 'pipeDiameter':
			return range("Its inlet pipe's inner diameter", 'diameter');
		case 'beta':
			return range('Its diameter ratio β = d ÷ D', 'dimensionless');
		case 'outletDiameter': {
			const inlet = n('inlet');
			if (value === null || inlet === null) return null;
			const [outlet, inletText] = apart(value, inlet, 'diameter');
			return `Its outlet pipe's inner diameter (${outlet}) differs from its inlet pipe's (${inletText}): ISO 5167-2's pressure-loss relation assumes the jet recovers in a pipe of the inlet's bore, about 6 D downstream, so the loss is less certain.`;
		}
		case 'laminar': {
			if (value === null || upper === null) return null;
			const [re, top] = apart(value, upper, 'dimensionless');
			return `Its entered discharge coefficient is held at every flow, a square law for turbulent flow, but the flow in its inlet pipe is laminar (Re = ${re}, below ${top}): the loss is likely underestimated.`;
		}
		case 'reverseFlow': {
			const q = n('flow');
			if (q === null) return null;
			return `The flow runs from outlet to inlet (${f.value(q, 'flow')}): ISO 5167-2's coefficient is for flow onto the plate's upstream face, and the loss is taken as for forward flow at the same flow rate.`;
		}
		default:
			return null;
	}
}

/** A ratio (a fraction of something) as a percentage, told apart from `others` (digitsApart). */
function percentApart(f: Formatter, value: number, others: readonly number[]): string {
	const show = (si: number, sig: number) => formatValue(si, 'fraction', f.prefs, sig);
	return show(value, digitsApart(value, others, show));
}

/**
 * A relief valve's validity flags (CORRELATION_OUT_OF_RANGE on the component, proposal
 * pressure-relief-valve.md §3.6), told from `details.limit` ('partial_lift', 'viscosity') and
 * their SI numbers, or null to keep the API's words (another limit, or details not in the form
 * expected). A value near the limit it is compared with gets the digits that tell them apart.
 */
function reliefText(flag: Flag, f: Formatter): string | null {
	const limit = flag.details.limit;
	if (!flag.componentId || (limit !== 'partial_lift' && limit !== 'viscosity')) return null;
	const n = (key: string) => number(flag, key);
	if (limit === 'partial_lift') {
		const lift = n('lift');
		const ratio = n('setRatio');
		const op = n('overpressure');
		if (lift === null || ratio === null || op === null) return null;
		const full = 1 + op;
		return (
			`It relieves at partial lift (${percentApart(f, lift, [0, 1])}, the pressure difference at ` +
			`${percentApart(f, ratio, [1, full])} of its set; full lift at ${percentApart(f, full, [ratio])}): ` +
			'between set and full lift the lift is the linear convention, not a cited law. A typical ' +
			'liquid-trim valve lifts more slowly, surges to full lift near 107 % of set and recloses ' +
			'near 90 % (Pentair TP-V300 Fig. 4-12). A valve that has surged open passes more flow at a ' +
			'lower inlet pressure.'
		);
	}
	const mu = n('value');
	const lower = n('lower');
	const kv = n('kv');
	const re = n('reynoldsNumber');
	if (mu === null || lower === null || kv === null || re === null) return null;
	const show = (si: number, sig: number) => formatValue(si, 'viscosity', f.prefs, sig);
	const sig = digitsApart(mu, [lower], show);
	return (
		`The liquid's viscosity (${show(mu, sig)}) is at or above ${show(lower, sig)}, where API 520 ` +
		`(10th edition) corrects the capacity by its viscosity factor Kv (${f.plain(kv)} at the ` +
		`solved flow, Reynolds number ${f.plain(re)} on the orifice). Kv is not applied, so the ` +
		'capacity solved is likely overstated and the inlet pressure at this flow understated.'
	);
}

/** The advice after a Crane default valve K's range flag (proposal project-library.md §4.3). */
export const VALVE_LIBRARY_ADVICE =
	"Enter the manufacturer's coefficient as a resistance, or in the project library.";
/** The advice after an inline fitting's Crane range flag: its K is the fitting's resistance. */
export const FITTING_LIBRARY_ADVICE =
	"Enter the manufacturer's coefficient as its K, or in the project library.";

/**
 * Whether a CORRELATION_OUT_OF_RANGE flag is on a valve's Crane default K (builder.py: the valve's
 * flag carries the inlet pipe's diameter its default K was evaluated at, `referenceDiameter`).
 */
function onValveDefault(flag: Flag, project: Project): boolean {
	if (!flag.componentId || number(flag, 'referenceDiameter') === null) return false;
	const component = componentById(project, flag.componentId);
	return component === undefined || component.type === 'valve';
}

/** `text` with `advice` after it, as a sentence of its own. */
function withAdvice(text: string, advice: string): string {
	const trimmed = text.trimEnd();
	return `${trimmed}${/[.!?]$/.test(trimmed) ? '' : '.'} ${advice}`;
}

/** Display text of a flag (see the module comment). */
export function flagText(flag: Flag, context: FlagTextContext): string {
	const f = new Formatter(context.prefs);
	const value = (key: string, category: UnitCategory, options: LabelOptions = {}) => {
		const v = number(flag, key);
		return v === null ? null : f.value(v, category, options);
	};
	const fallback = () => messageText(flag, context);

	switch (flag.code) {
		case 'CAVITATION': {
			const a = value('npshAvailable', 'head');
			const r = value('npshRequired', 'head');
			const m = value('npshMargin', 'head');
			if (!a || !r || !m) return fallback();
			return `NPSH available ${a} is below NPSH required ${r} (margin ${m}): the pump would cavitate.`;
		}
		case 'BELOW_VAPOR_PRESSURE': {
			const vapor = value('vaporPressure', 'pressure', { absolute: true });
			const bound = vapor
				? `the vapor pressure (${vapor})`
				: `${f.value(0, 'pressure', { absolute: true })}, below any liquid's vapor pressure (this fluid has none given)`;
			const surface = value('surfaceAbsolutePressure', 'pressure', { absolute: true });
			if (surface)
				return `The liquid surface is at ${surface}, below ${bound}: the liquid would boil.`;
			// A relieving relief valve's jet leaves it at its back pressure (proposal
			// pressure-relief-valve.md decision 15).
			const back = number(flag, 'backAbsolutePressure');
			if (back !== null) {
				const vaporSi = number(flag, 'vaporPressure');
				const show = (si: number, sig: number) =>
					formatValue(si, 'pressure', context.prefs, sig, { absolute: true });
				const sig = digitsApart(back, vaporSi === null ? [0] : [vaporSi], show);
				const limit = vaporSi === null ? bound : `the vapor pressure (${show(vaporSi, sig)})`;
				return `The absolute static pressure at its outlet is ${show(back, sig)}, below ${limit} while it relieves: the jet leaves the valve at that back pressure, so the liquid would flash there and the flow solved is too high.`;
			}
			// An orifice plate's jet (decision 15): at the vena contracta, not at a port.
			const jet = value('venaContractaAbsolutePressure', 'pressure', { absolute: true });
			if (jet)
				return `The absolute pressure at its vena contracta is ${jet}, below ${bound}: the liquid would flash there, and a flashing jet chokes the flow, so the flow solved is too high.`;
			const p = value('absolutePressure', 'pressure', { absolute: true });
			if (!p) return fallback();
			// An assigned-flow node (SDD §4.11) has one port, and its flow is fixed whatever the
			// pressure there: the pressure is what carrying that flow takes.
			const owner = flag.componentId ? componentById(context.project, flag.componentId) : null;
			if (owner?.type === 'assigned_flow') {
				return `The absolute pressure at the node is ${p}, below ${bound}: the liquid would flash. The assigned flow is fixed whatever the pressure, and carrying it takes this pressure.`;
			}
			const where = flag.portId ? `at ${portLabel(flag.portId)} ` : '';
			return `The absolute pressure ${where}is ${p}, below ${bound}: the liquid would flash.`;
		}
		case 'PUMP_FLOW_REVERSAL': {
			// closedOff (the API's details, loose ends CS-1): the side or sides closed off, as in
			// PUMP_SETPOINT_NOT_MET. Without it (an API before it), a pump whose head rise is not
			// above its shutoff head is dead-headed, its side not named. Dead-headed, the side closed
			// off holds it at zero flow, whatever closed that side (a check valve the system head
			// keeps shut, or a PRV its rule closed, where flow would go forward), so the words claim
			// no reversal and no check; with both sides closed off no head is known on either, so
			// they set no system head against its shutoff head (proposals/solver-limits.md §3 D7).
			// peakHead and peakFlow (CS-2): the curve's highest point, where the system head lies
			// above the shutoff head but not above that point's head; no reverse flow is claimed there.
			const shutoff = number(flag, 'shutoffHead');
			const closedOff = flag.details.closedOff;
			if (shutoff === null) return fallback();
			const at = f.value(shutoff, 'head');
			if (closedOff === 'both') {
				return `Both its sides are closed off, so it is held at zero flow (its shutoff head: ${at}).`;
			}
			if (closedOff === 'suction' || closedOff === 'discharge') {
				return `Its ${closedOff} is closed off, so it runs dead-headed at its shutoff head (${at}), held at zero flow.`;
			}
			const rise = number(flag, 'headRise');
			if (rise === null || closedOff !== undefined) return fallback();
			if (rise <= shutoff) {
				return `One of its sides is closed off, so it runs dead-headed at its shutoff head (${at}), held at zero flow.`;
			}
			const across = `The system head across it (${f.value(rise, 'head')}) exceeds its shutoff head (${at})`;
			const peak = number(flag, 'peakHead');
			if (peak === null) {
				return `${across}: flow would reverse, and the pump's check holds it at zero flow.`;
			}
			const peakFlow = number(flag, 'peakFlow');
			const where = peakFlow === null ? '' : ` at ${f.value(peakFlow, 'flow')}`;
			return `${across} but not its curve's peak (${f.value(peak, 'head')}${where}): a running point may exist where the curve is above its shutoff head, which the solver's status rule (EPANET 2.2's, against the shutoff head) does not look for, and the pump's check holds it at zero flow.`;
		}
		case 'PUMP_OUTSIDE_CURVE': {
			const q = value('flow', 'flow');
			const curve = flag.details.curve;
			if (!q) return fallback();
			if (curve === 'efficiency') {
				return `The operating flow (${q}) is outside its efficiency curve: the efficiency is held at the curve's nearest end value.`;
			}
			if (curve === 'npshr') {
				return `The operating flow (${q}) is outside its NPSHr curve: NPSHr is extrapolated along the curve's end slope.`;
			}
			const speed = value('speed', 'fraction');
			const at = speed ? ` at ${speed} speed` : '';
			return `It operates at ${q}, outside the flow range of its curve${at}: the head is extrapolated along the curve's end slope (dashed on the pump chart).`;
		}
		case 'TRANSITIONAL_FLOW': {
			const segment = number(flag, 'segmentIndex');
			const re = number(flag, 'reynoldsNumber');
			if (segment === null) return fallback();
			// The pipe is numbered from segmentIndex, never from the message (the strip renumbers it).
			if (re === null) {
				return `${pipeLabel(segment)}: ${messageText({ ...flag, message: reason(flag.message) }, context)}`;
			}
			return `${pipeLabel(segment)}: Re = ${f.plain(re)} is in the laminar–turbulent transition range: the friction factor is interpolated and the flow may be unsteady.`;
		}
		case 'CORRELATION_OUT_OF_RANGE': {
			const segment = number(flag, 'segmentIndex');
			if (segment !== null && flag.connectionId) {
				return `${pipeLabel(segment)}: ${messageText({ ...flag, message: reason(flag.message) }, context)}`;
			}
			const fitting = number(flag, 'fittingIndex');
			if (fitting !== null && flag.connectionId) {
				const type =
					/fitting \d+ \(([^)]+)\)/.exec(flag.message)?.[1] ??
					connectionById(context.project, flag.connectionId)?.piping.fittings[fitting]?.type;
				const name = type ? (context.fittingName ?? fittingFallbackName)(type) : 'Fitting';
				const text = `${name} (fitting ${fitting + 1}): ${messageText({ ...flag, message: reason(flag.message) }, context)}`;
				// A fitting's Crane table range (fittings.py _range_warning: its size, a bend's or an
				// entrance's ratio) takes the advice; its laminar-flow flag (with the Reynolds number)
				// does not: an entered coefficient is no more valid in laminar flow.
				return number(flag, 'reynoldsNumber') === null
					? withAdvice(text, FITTING_LIBRARY_ADVICE)
					: text;
			}
			if (onValveDefault(flag, context.project)) {
				return withAdvice(fallback(), VALVE_LIBRARY_ADVICE);
			}
			return reliefText(flag, f) ?? orificeText(flag, f) ?? fallback();
		}
		case 'RELIEF_VALVE_OPEN': {
			const q = value('flow', 'flow');
			const dp = value('totalPressureDifference', 'pressure');
			const ratio = number(flag, 'setRatio');
			const flowRatio = number(flag, 'flowRatio');
			if (!q || !dp || ratio === null || flowRatio === null) return fallback();
			const beyond =
				flowRatio > 1
					? ": beyond its rated overpressure, where API 520's equation holds and the flow grows with the square root of the pressure difference."
					: '.';
			return `At full lift: it relieves ${q} at a total-pressure difference of ${dp} (${percentApart(f, ratio, [1])} of its set pressure), ${percentApart(f, flowRatio, [1])} of its capacity at full lift${beyond}`;
		}
		case 'RELIEF_VALVE_CLOSED': {
			const side = flag.details.side;
			const section = flag.details.section;
			const set = value('setPressure', 'pressure');
			if ((side !== 'inlet' && side !== 'outlet') || !set) return fallback();
			if (section !== 'floating' && section !== 'closed_off') return fallback();
			const what =
				section === 'floating'
					? 'has no fixed pressure level (undetermined pressure)'
					: 'is closed off (no flow reaches it)';
			const limit = value('pressureLimit', 'pressure', { gauge: true });
			const level = limit
				? side === 'inlet'
					? `: every inlet static pressure up to ${limit} (its back pressure plus its set)`
					: `: every back pressure down to ${limit} (its inlet pressure less its set)`
				: '';
			// The levels at which this valve stays closed, as the API words them: the other elements
			// around the section have rules of their own, so not each level is a steady state.
			return `Closed, with no result: the section on its ${side} side ${what}, so the pressure difference across it is undetermined. It stays closed at every level of that section at which the difference does not exceed its set pressure (${set})${level}; whether such a level is a steady state depends also on the other elements around that section.`;
		}
		case 'CHECK_VALVE_CLOSED': {
			const dh = value('headDifference', 'head');
			const crack = value('crackingHead', 'head');
			if (!dh || !crack) return fallback();
			return `Closed: the head across it (${dh}) does not exceed its cracking head (${crack}) in the forward direction.`;
		}
		case 'CONTROL_VALVE_SETPOINT_NOT_MET': {
			const setpoint = number(flag, 'setpoint');
			const state = flag.details.state;
			const id = flag.componentId ?? '';
			const component = componentById(context.project, id);
			const type =
				context.valveTypes?.[id] ?? (component?.type === 'valve' ? component.valveType : undefined);
			if (setpoint === null || typeof state !== 'string' || !type) return fallback();
			const target =
				type === 'fcv'
					? `flow setpoint (${f.value(setpoint, 'flow')})`
					: type === 'prv'
						? `outlet pressure setpoint (${f.value(setpoint, 'pressure', { gauge: true })})`
						: type === 'psv'
							? `inlet pressure setpoint (${f.value(setpoint, 'pressure', { gauge: true })})`
							: null;
			if (!target) return fallback();
			return `It is ${state}: it cannot hold its ${target}.`;
		}
		case 'PUMP_SETPOINT_NOT_MET': {
			// A speed-controlled pump at a limit of its drive (CLAUDE.md D11); details from the API.
			const setpoint = value('setpoint', 'flow');
			const q = value('flow', 'flow');
			const state = flag.details.state;
			if (!setpoint || !q) return fallback();
			if (state === 'max_speed') {
				const speed = value('maxSpeed', 'fraction');
				if (!speed) return fallback();
				return `It runs at its maximum speed (${speed}) and delivers ${q}, below its flow setpoint (${setpoint}).`;
			}
			if (state === 'min_speed') {
				const speed = value('minSpeed', 'fraction');
				if (!speed) return fallback();
				return `It runs at its minimum speed (${speed}) and passes ${q}, above its flow setpoint (${setpoint}): the system drives more flow through it even at that speed.`;
			}
			if (state === 'no_flow') {
				const speed = value('maxSpeed', 'fraction');
				if (!speed) return fallback();
				// closedOff (the API's details): the side or sides closed off. Then no head exceeds
				// the shutoff head: a pump with one side closed off develops exactly that head.
				const closedOff = flag.details.closedOff;
				if (closedOff === 'both') {
					return `It is held at no flow at its maximum speed (${speed}) and both its sides are closed off, so it delivers none of its flow setpoint (${setpoint}).`;
				}
				if (closedOff === 'suction' || closedOff === 'discharge') {
					return `It has no flow: its ${closedOff} is closed off, so it runs dead-headed at its shutoff head at its maximum speed (${speed}) and delivers none of its flow setpoint (${setpoint}).`;
				}
				if (closedOff !== undefined) return fallback();
				return `It has no flow: the head across it exceeds its shutoff head at its maximum speed (${speed}), so it delivers none of its flow setpoint (${setpoint}).`;
			}
			return fallback();
		}
		case 'PORT_ABOVE_LIQUID_LEVEL': {
			const port = value('portElevation', 'length');
			const surface = value('liquidSurfaceElevation', 'length');
			if (!port || !surface || !flag.portId) return fallback();
			return `${portLabel(flag.portId)} is above the liquid surface (${port} > ${surface}): it would draw air.`;
		}
		case 'ISOLATED_SECTION': {
			const ids = flag.details.componentIds;
			if (typeof ids !== 'string') return fallback();
			const names = ids
				.split(',')
				.map((id) => id.trim())
				.filter(Boolean)
				.map((id) => nameOf(context.project, id) ?? id);
			return `No flow path to a fixed-pressure boundary (closed off): ${names.join(', ')}. These elements carry no flow and have no computed pressure.`;
		}
		default:
			return fallback();
	}
}
