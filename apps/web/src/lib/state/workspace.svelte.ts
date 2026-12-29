/**
 * The workspace of an open project: the project store, the API library, the navigator, and
 * the graph-edit actions the panels offer (add after / before, add branch, delete, plug,
 * connect). Each action is one undo step and moves the navigator to where the change is.
 *
 * Scenarios (proposal scenario-manager.md §6.6): `project` is the project of the case shown, the
 * base with the active scenario's changes (utils/scenarios.ts caseProject), so every form shows
 * and edits that case's values. `store.project` stays the stored base; names, display units and
 * topology are the same in every case, so `labelsProject`, `displayUnits` and the navigator read
 * it. In a scenario, edit() sorts an edit into the scenario's changes (allow-listed values), shared
 * labels (names, the project name and description, display units) or a refusal (anything else),
 * as one undo step.
 *
 * Names that follow (CLAUDE.md D24, proposal pump-lineups.md §4.5): every edit of the stored
 * project goes through one private commit path (#commit), used by edit() in the base and, through
 * editScenario() (§8.6, which the Pump lineups table calls for any case), in a scenario,
 * updateStored() (the manager's actions, each field's Reset, goal seek's "as new scenario") and
 * goal seek's Apply. The store's update() renames, in the same undo step, each
 * scenario whose name the app made and whose pumps the edit changed; the commit path makes the
 * undo label from the project after the step (a case is named as it is now on screen) and says
 * the renames in the notice, after a base edit's carry notes.
 *
 * Goal seek (proposal goal-seek.md §6.15): its setup (goals, variables, bounds, targets) is page
 * state here, not in the project or the link, and resets when another project is loaded. While
 * the setup names a component or connection, no new element takes its id (newId's alsoUsed, as
 * scenario changes reserve theirs), so a row never moves to another element. Apply writes the
 * values the API found, as one undo step, then solves the case.
 */
import { getContext, setContext, untrack } from 'svelte';
import type {
	Component,
	Flag,
	Override,
	PipeConnection,
	Project,
	Scenario,
	UnitPreferences
} from '../api/types';
import type { FieldChange } from '../components/ui/field-mode';
import type { CompareRow } from '../utils/compare';
import { flagText } from '../utils/flag-text';
import { fittingFallbackName, inSentence } from '../utils/labels';
import { pipeNominalSize } from '../utils/piping';
import {
	caseProject,
	changesText,
	changeValueText,
	findScenario,
	makeOverride,
	overridesOf,
	scenarioEdit,
	scenariosOf,
	valueOf,
	fieldLabelFor,
	type CaseId,
	type ChangeTarget
} from '../utils/scenarios';
import {
	addBranch,
	addComponentAtPort,
	addOpenDischarge,
	connectPorts,
	deleteComponent,
	disconnect,
	insertComponentInConnection,
	plugPort,
	updateComponent,
	updateConnection
} from '../utils/edit';
import { createComponent, type ComponentKind, type EnteredValues } from '../utils/factory';
import {
	applyProblems,
	applyToCase,
	asNewScenario,
	EMPTY_SETUP,
	foundOverrides,
	foundValueTexts,
	keptByScenarios,
	localDate,
	newScenarioDescription,
	reservedIds,
	solveAllState,
	solveState,
	toRequest,
	type GoalSeekSetup,
	type SolveAllState,
	type SolveState,
	type WordsContext
} from '../utils/goal-seek';
import type { ElementRef } from '../utils/results';
import {
	componentById,
	connectionAtPort,
	connectionsOf,
	portById,
	type PortRef
} from '../utils/graph';
import {
	deepFreeze,
	finishedGoalSeek,
	structuralProblems,
	type GoalSeekRun,
	type ProjectStore,
	type UpdateLabel
} from './project.svelte';
import { historyText, type ManagerTab } from '../utils/lineup-table';
import { renameNotice, type LineupPreset } from '../utils/pump-lineups';
import { LibraryStore } from './library.svelte';
import { NavigatorStore, pathAfterInsert } from './navigator.svelte';

export type Pane = 'build' | 'results';

/**
 * Where the project library dialog opens (CLAUDE.md D22): its pipe specs or its resistances, with
 * an entry in view (`show`, its id), an entry's form (`edit`; in a scenario, where the library is
 * read-only, the entry in view) or a new entry's form (`create`). A picker that opens a new entry's
 * form gives `use`: the saved entry is then used there, in the same undo step.
 */
export interface LibraryFocus {
	list: 'pipe' | 'resistance';
	show?: string;
	edit?: string;
	create?: boolean;
	use?: {
		/** Where it is used, in the undo label: "pipe 2 of Tank → Pump". */
		label: string;
		/** The project with the new entry `id` used there (pure; EditError to refuse). */
		apply: (project: Project, id: string) => Project;
	};
}

export interface Notice {
	kind: 'error' | 'info';
	text: string;
	/** Increments with every notice, so the same text shown twice is announced twice. */
	id: number;
}

/** Some ids' remembered unticks, per list (Workspace.casesUnticked and each chart's own). */
interface Unticks {
	cases: readonly string[];
	pump: readonly string[];
	group: readonly string[];
}
const NO_UNTICKS: Unticks = { cases: [], pump: [], group: [] };

/** What an undo or redo did (Workspace.undoStep, redoStep; proposal pump-lineups.md §8.9). */
export interface HistoryStep {
	step: 'undo' | 'redo';
	/** The step's undo label ("turn Pump PA off in Scenario 2"). */
	label: string;
	/** The case shown changed: the step was made in another case. */
	caseChanged: boolean;
	/** "Undid {label}." or "Redid {label}.", then " Now showing {case words}." when caseChanged. */
	text: string;
}

/**
 * What Workspace.editScenario did (CLAUDE.md D24, proposal pump-lineups.md §8.6). Applied: whether
 * the project changed, and the rename words of the names that followed (§4.5; '' for none).
 * Refused: why, in the words that follow "Could not {label}: " (LIMIT_MESSAGE at 30 changes);
 * 'refused' (not a scenario value) gives "In a scenario you can change only its values.".
 */
export type ScenarioEditResult =
	| { ok: true; changed: boolean; renamed: string }
	| { ok: false; reason: 'refused' | 'limit' | 'failed' | 'invalid'; message: string };

/**
 * What Workspace.updateStoredQuiet did (proposal pump-lineups.md §8.1): whether the project
 * changed and the rename words (§4.5; '' for none), or the refusal in the words updateStored
 * would have notified ("Could not {label}: {problem}").
 */
export type StoredStepResult =
	{ ok: true; changed: boolean; renamed: string } | { ok: false; text: string };

/** Kinds that can be inserted into a connection (separate inlet and outlet ports). */
export const INLINE_KINDS: readonly ComponentKind[] = [
	'pump',
	'gate',
	'ball',
	'butterfly',
	'globe',
	'check',
	'stop_check',
	'prv',
	'psv',
	'fcv',
	'tee',
	'wye',
	'equipment',
	'orifice',
	'relief_valve'
];

export class Workspace {
	readonly store: ProjectStore;
	readonly library: LibraryStore;
	readonly nav: NavigatorStore;
	/** Pane shown on narrow screens (both are shown side by side on wide ones). */
	pane = $state<Pane>('build');
	notice = $state.raw<Notice | null>(null);
	/** The element whose results and trace are open in the results pane (null: none). */
	inspected = $state.raw<ElementRef | null>(null);
	/** The last case switch, said by a polite live region (empty: none yet). */
	announcement = $state('');
	/** The scenario manager is open. */
	managerOpen = $state(false);
	/** Project settings are open (from the header, or a fluid change's Show). */
	settingsOpen = $state(false);
	/** The settings section the dialog opens on (the header's fluid chip: 'fluid'), or null. */
	settingsSection = $state<'fluid' | null>(null);
	/** The scenario whose card the manager opens on (null: the active one). */
	managerFocus = $state<string | null>(null);
	/**
	 * The manager's tab last used (CLAUDE.md D24, proposal pump-lineups.md §8.1): Cases, or Pump
	 * lineups. Page state, reset on load; the tab shown is derived from it (lineup-table.ts
	 * shownManagerTab: Cases unless the project has two pumps or more).
	 */
	managerTab = $state<ManagerTab>('cases');
	/**
	 * The pumps the Pump lineups table shows when opened from the Pumps together card (§8.1: the
	 * card's members), or null: every pump. Page state, cleared when the manager closes.
	 */
	managerPumps = $state.raw<readonly string[] | null>(null);
	/** The project library dialog is open (CLAUDE.md D22). */
	libraryOpen = $state(false);
	/** Where the library dialog opens (null: its pipe specs). */
	libraryFocus = $state.raw<LibraryFocus | null>(null);
	/**
	 * The Results pane shows the Compare cases view instead of the active case's results (page
	 * state; only when the project has scenarios).
	 */
	comparing = $state(false);
	/** The rows of the Compare cases view (null: the defaults, derived from the project). Page state. */
	compareRows = $state.raw<CompareRow[] | null>(null);
	/** The goal-seek dialog is open. */
	goalSeekOpen = $state(false);
	/** The element the dialog's New goal form opens on (Use in goal seek in a trace), or null. */
	goalSeekPrefill = $state.raw<ElementRef | null>(null);
	/**
	 * The target the dialog's New variable form opens on (Use in goal seek on a project library
	 * entry, proposal library-scenarios.md §11), by its targetKey ('pipeSpec:PS1'), or null.
	 */
	goalSeekVariablePrefill = $state.raw<string | null>(null);
	/** The goal-seek setup: goals and variables (SI). Page state: not in the project or the link. */
	goalSeekSetup = $state.raw<GoalSeekSetup>(EMPTY_SETUP);
	/**
	 * The pumps of the Pumps together card by slot (null in a slot: free; a member keeps its slot,
	 * so its colour, while it stays ticked), or null: the group suggested for the pump viewed (CLAUDE.md
	 * D21). Page state: not in the project or the link, not an undo step. The pumps ticked carry
	 * across cases (scenarios never change topology), but the API's answer can differ by case: an
	 * active PRV or PSV inside, a per-case status, makes it refuse the station. Its ids are
	 * reserved (reservedIds), so a pump deleted and a new one added never takes a member's place.
	 */
	pumpGroup = $state.raw<readonly (string | null)[] | null>(null);
	/**
	 * The pumps the card last showed ticked, the suggested group included while pumpGroup is null
	 * (the Pumps view keeps it): reserved too, so a pump of the default group deleted never comes
	 * back ticked as a new pump with its id.
	 */
	pumpGroupShown = $state.raw<readonly (string | null)[]>([]);
	/** The Pumps together card is open (page state; closed by default). */
	pumpGroupOpen = $state(false);
	/**
	 * "Also show the other cases' station duties" on the Pumps together card (slice 4d): each other
	 * case's group curve is asked for, its duty drawn as a ring. Page state, off by default, kept
	 * through a case switch; adding cases on the card turns it on.
	 */
	pumpGroupOthers = $state(false);
	/**
	 * The other cases the user unticked under "Cases on the chart" (the pump chart) or "Cases on
	 * this chart" (the Pumps together card): one set, unticked under both (keys: '' is the base;
	 * proposal pumps-results-layout.md §9 S8, the owner's answer 2; pump-chart.ts CaseChoice).
	 * Page state, kept over a switch of the pump or the case shown.
	 */
	casesUnticked = $state.raw<readonly string[]>([]);
	/**
	 * The pump chart's own: the cases past its cap of five other cases when a case it drew was
	 * unticked (untickedAfter), so the place left stays free. Page state, never shared (§9 S8).
	 */
	pumpChartUnticked = $state.raw<readonly string[]>([]);
	/**
	 * The card's own, "Cases on this chart": the cases past its cap of six other cases when a case
	 * it drew was unticked (untickedAfter), so the place left stays free. Page state, never shared
	 * (§9 S8).
	 */
	pumpGroupUnticked = $state.raw<readonly string[]>([]);
	/**
	 * The user has ticked or unticked a case under "Cases on this chart": the card's cases are then
	 * a set the user chose, which a tick or an untick under "Cases on the chart" keeps while the
	 * card is closed or draws no other case (PumpsView tickChoice; §9 S8, §12 answer 2). Page state.
	 * Not reactive: only a tick or an untick reads it.
	 */
	pumpGroupChosen = false;
	/**
	 * The Add cases block's preset on the Pumps together card (CLAUDE.md D24, proposal
	 * pump-lineups.md §7.3): By number running by default, or Each pump off. Page state.
	 */
	lineupPreset = $state<LineupPreset>('running');
	/**
	 * The stop order the user set on the card (D24 §7.5; the first stops first), written only by
	 * its move buttons and Default order ([]: none). Page state. The order used is derived from it
	 * (pump-lineups.ts effectiveStopOrder: this one while it holds exactly the pumps on in the base
	 * case, else the default), never written by an effect (decision 26).
	 */
	pumpStopOrder = $state.raw<readonly string[]>([]);
	/**
	 * The unticks a step's new scenarios took from the deleted ones whose ids they took
	 * (proposals/open-defects-2.md F2), by each Scenario object the step made: an Undo of that step
	 * gives them back to the ids, now free, and its Redo takes them again (`held` is then the new
	 * scenarios' own). Keyed by the scenarios, not the project: #recordMethodVersion copies the
	 * project but keeps its scenarios, and a scenario object comes and goes only with the step that
	 * made it, undone or redone (copy-on-write gives an edited scenario a new object). So a new
	 * scenario starts ticked, and each keeps its own unticks over Undo and Redo.
	 */
	#takenUnticks = new WeakMap<Scenario, { ids: readonly string[]; held: Unticks }>();
	#noticeId = 0;
	/** The project of the case shown (the base, or the base with the active scenario's changes). */
	#caseProject: Project;

	/** Changes only when the display units change (not on every edit). */
	#unitsKey: string;
	/** Changes only when a name, a kind, the ports or a connection's ends change. */
	#labelsKey: string;

	/**
	 * The display units, as an object that stays the same across edits that keep them, so
	 * results derived from it are not rebuilt on every edit.
	 */
	displayUnits: UnitPreferences;

	/**
	 * The project for labelling results (names, kinds, port order, connection ends): updated
	 * only when one of those changes, so editing a value does not rebuild the result tables.
	 * Never use it for values.
	 */
	labelsProject: Project;

	constructor(store: ProjectStore, library: LibraryStore = new LibraryStore()) {
		this.store = store;
		this.library = library;
		this.nav = new NavigatorStore(store);
		this.#unitsKey = $derived(JSON.stringify(this.store.project.settings.units));
		this.#labelsKey = $derived(labelsKey(this.store.project));
		this.displayUnits = $derived.by(() => {
			void this.#unitsKey;
			return untrack(() => this.store.project.settings.units);
		});
		this.labelsProject = $derived.by(() => {
			void this.#labelsKey;
			return untrack(() => this.store.project);
		});
		this.#caseProject = $derived.by(() => {
			const project = this.store.project;
			const caseId = this.store.activeCase;
			return caseId === null ? project : deepFreeze(caseProject(project, caseId));
		});
		// Another project opened in this page: its page state starts as a reload's would.
		store.onLoad(() => this.#resetPage());
	}

	/**
	 * Forget the page state about the project shown (the trace open, Compare cases and its chosen
	 * rows, the scenario manager with its tab and filter, Settings, the last case announcement, the
	 * pump group, the Add cases block's preset and stop order), as a reload would: the rows and
	 * cards named elements of the project before.
	 */
	#resetPage(): void {
		this.inspected = null;
		this.comparing = false;
		this.compareRows = null;
		this.managerOpen = false;
		this.managerFocus = null;
		this.managerTab = 'cases';
		this.managerPumps = null;
		this.settingsOpen = false;
		this.settingsSection = null;
		this.libraryOpen = false;
		this.libraryFocus = null;
		this.announcement = '';
		this.goalSeekOpen = false;
		this.goalSeekPrefill = null;
		this.goalSeekVariablePrefill = null;
		this.goalSeekSetup = EMPTY_SETUP;
		this.pumpGroup = null;
		this.pumpGroupShown = [];
		this.pumpGroupOpen = false;
		this.pumpGroupOthers = false;
		this.casesUnticked = [];
		this.pumpChartUnticked = [];
		this.pumpGroupUnticked = [];
		this.pumpGroupChosen = false;
		this.lineupPreset = 'running';
		this.pumpStopOrder = [];
	}

	/**
	 * Ids no new element may take (newId's alsoUsed): the components and connections the goal-seek
	 * setup names, deleted ones included, so a row never moves to another element (§6.15); and the
	 * pumps ticked on the Pumps together card, by the user or by default (the group suggested), so
	 * a new pump never comes back ticked in the place of a deleted member (an undo of the delete
	 * brings that member back in its slot).
	 */
	get reservedIds(): string[] {
		const group = [...(this.pumpGroup ?? []), ...this.pumpGroupShown].filter(
			(id): id is string => id !== null
		);
		const ids = [...reservedIds(this.goalSeekSetup), ...group];
		return ids.filter((id, i) => ids.indexOf(id) === i);
	}

	/**
	 * Open the Scenarios manager (CLAUDE.md D24, proposal pump-lineups.md §8.1): on the tab last
	 * used (the header's Scenarios button, the menu's "Manage scenarios…"); on a scenario's card
	 * (`focus`, which always shows Cases); or on Pump lineups showing only `pumps` (the Pumps
	 * together card's members).
	 */
	openManager(options: { focus?: string; pumps?: readonly string[] } = {}): void {
		this.managerFocus = options.focus ?? null;
		this.managerPumps = options.pumps ? [...options.pumps] : null;
		if (options.focus) this.managerTab = 'cases';
		else if (options.pumps) this.managerTab = 'lineups';
		this.managerOpen = true;
	}

	/** Close the Scenarios manager: its card asked for and the table's filter are forgotten (§8.1). */
	closeManager(): void {
		this.managerOpen = false;
		this.managerFocus = null;
		this.managerPumps = null;
	}

	/** Open the project library dialog: on a list, an entry's form or a new entry's form. */
	openLibrary(focus?: LibraryFocus): void {
		this.libraryFocus = focus ?? null;
		this.libraryOpen = true;
	}

	/** Open the library on the entry a scenario's change is of; false for a change of an element. */
	showEntry(change: Override): boolean {
		if (change.kind === 'pipeSpec') this.openLibrary({ list: 'pipe', show: change.specId });
		else if (change.kind === 'resistanceEntry')
			this.openLibrary({ list: 'resistance', show: change.resistanceId });
		else return false;
		return true;
	}

	closeLibrary(): void {
		this.libraryOpen = false;
		this.libraryFocus = null;
	}

	/** Open the goal-seek dialog; `prefill` opens its New goal form on that element. */
	openGoalSeek(prefill?: ElementRef): void {
		this.goalSeekPrefill = prefill ?? null;
		this.goalSeekVariablePrefill = null;
		this.goalSeekOpen = true;
	}

	/**
	 * Open the goal-seek dialog with its New variable form on project library entry `target` (its
	 * targetKey, 'pipeSpec:PS1' or 'resistanceEntry:RS1'), from the library: the library closes
	 * first (modals are never stacked).
	 */
	varyEntryInGoalSeek(targetKey: string): void {
		this.closeLibrary();
		this.goalSeekPrefill = null;
		this.goalSeekVariablePrefill = targetKey;
		this.goalSeekOpen = true;
	}

	closeGoalSeek(): void {
		this.goalSeekOpen = false;
		this.goalSeekPrefill = null;
		this.goalSeekVariablePrefill = null;
	}

	/**
	 * What a goal seek's words need: current names, the project as sent, display units, the case;
	 * with `stale` (the result is out of date), connections named as run (WordsContext).
	 */
	goalSeekWords(run: GoalSeekRun, stale = false): WordsContext {
		return {
			labels: this.labelsProject,
			sent: run.project,
			prefs: this.displayUnits,
			caseWords: this.caseWords(run.caseId),
			caseId: run.caseId,
			...(stale ? { stale } : {})
		};
	}

	/**
	 * Run a goal seek of the setup on the case shown (as Solve does), from the project as it is
	 * now (a pending URL write first). Nothing is sent while a solve runs. When it ends with the
	 * dialog closed, a notice says how (the dialog's live region says it when open; never both).
	 */
	async runGoalSeek(): Promise<void> {
		this.store.flush();
		const caseId = this.store.activeCase;
		const request = toRequest(this.goalSeekSetup, this.store.project, caseId);
		if (!(await this.store.runGoalSeek(request, caseId))) return;
		const state = this.store.goalSeek;
		if (this.goalSeekOpen || !state || 'previous' in state) return;
		if (state.run.request !== request) return;
		const on = `Goal seek on ${this.caseWords(caseId)}`;
		if (state.status === 'failed') {
			this.notify('error', `${on} failed: ${state.error?.message ?? 'no answer.'}`);
			return;
		}
		const result = state.response?.result;
		if (result?.stopReason === 'met_at_start') {
			// The dialog offers no Apply then (§6.9, §6.10): nothing to change.
			this.notify('info', `${on} finished: the case already meets every goal; nothing to change.`);
			return;
		}
		const goals = result?.goals.length ?? 1;
		const outcome = result?.met
			? goals === 1
				? 'goal met'
				: 'every goal met'
			: goals === 1
				? 'goal not met'
				: 'goals not met';
		this.notify(
			'info',
			`${on} finished: ${outcome}. Open Goal seek to ${result?.met ? 'apply the values' : 'see the result'}.`
		);
	}

	/**
	 * Apply the latest goal seek's values (§6.10), as one undo step, then solve: to the case it ran
	 * on (written into the base, or into its scenario), or as a new scenario holding that case's
	 * changes and the values. The exact floats the API found are written, never the text shown.
	 * Refused (with a notice) when it cannot be applied: out of date, no values, the limits. The
	 * result shown again after a cancelled run applies as it did before. When the case already
	 * holds the values, nothing is written (no undo step) and a notice says so (false).
	 */
	applyGoalSeek(mode: 'case' | 'new'): boolean {
		const state = finishedGoalSeek(this.store.goalSeek);
		if (this.store.goalSeek?.status === 'running') return false;
		if (state?.status !== 'done' || !state.response) return false;
		const { run, response } = state;
		const problem = applyProblems(
			this.store.project,
			{ caseId: run.caseId, response, stale: state.stale },
			mode,
			(c) => this.caseName(c)
		);
		if (problem) {
			this.notify('error', problem);
			return false;
		}
		const overrides = foundOverrides(response);
		// Each value by its variable (never by its override, which may be a whole rating or fluid).
		const values = foundValueTexts(response, this.goalSeekWords(run)).join(', ');
		if (this.store.activeCase !== run.caseId) this.setCase(run.caseId);
		if (mode === 'case') {
			const caseId = run.caseId;
			// The commit path (CLAUDE.md D24, proposal pump-lineups.md §6): goal seek's values are
			// numbers, never a status, so a lineup case keeps its pumps' words; but a value written
			// into it is another change, which its name counts (§4.4), and one written into the base
			// can make a scenario's change equal to the base value again.
			const result = this.#commit(
				(draft) => applyToCase(draft, caseId, overrides),
				(project) =>
					caseId === null
						? 'apply goal seek values'
						: `apply goal seek values in ${caseNameIn(project, caseId)}`
			);
			if (!result) return false;
			if (!result.changed) {
				const words = this.caseWords(run.caseId);
				this.closeGoalSeek();
				this.notify(
					'info',
					`${words.charAt(0).toUpperCase()}${words.slice(1)} already holds the values found (${values}): nothing changed.`
				);
				return false;
			}
			this.store.markGoalSeekApplied(run.caseId);
			const kept =
				run.caseId === null
					? keptByScenarios(this.store.project, overrides).map(
							(k) =>
								` ${k.scenarios.join(', ')} ${k.scenarios.length === 1 ? 'sets its' : 'set their'} own ${k.label}, so ${k.scenarios.length === 1 ? 'it keeps it' : 'they keep it'}.`
						)
					: [];
			this.closeGoalSeek();
			const renamed = result.renamed ? ` ${result.renamed}` : '';
			this.notify(
				'info',
				`Applied to ${this.caseWords(run.caseId)}: ${values}. Undo restores the values before.${kept.join('')}${renamed}`
			);
		} else {
			const description = newScenarioDescription(
				response,
				run.request,
				this.goalSeekWords(run),
				localDate(run.startedAt)
			);
			const created = asNewScenario(this.store.project, run.caseId, overrides, description);
			// The undo step records the run's case: Undo returns there.
			if (!this.updateStored(() => created.project, `add scenario ${created.name}`)) return false;
			this.setCase(created.id);
			this.store.markGoalSeekApplied(created.id);
			this.closeGoalSeek();
			this.notify(
				'info',
				`Added scenario ${created.name} with the values found. Rename it in Scenarios; Undo removes it.`
			);
		}
		void this.solve();
		return true;
	}

	/**
	 * The project of the case shown: the base project, or in a scenario the base with its changes
	 * (carrying the base's scenarios). Forms read and edit it through edit().
	 */
	get project(): Project {
		return this.#caseProject;
	}

	/** True while a scenario is shown (its values are edited, the rest is locked). */
	get inScenario(): boolean {
		return this.store.activeCase !== null;
	}

	/** The scenario shown (undefined: the base case). */
	get activeScenario(): Scenario | undefined {
		return findScenario(this.store.project, this.store.activeCase);
	}

	/** The project's scenarios. */
	get scenarios(): readonly Scenario[] {
		return scenariosOf(this.store.project);
	}

	/**
	 * Solve now, the header's: whether it can run and why not (utils/goal-seek.ts solveState). The
	 * one source for the button, its press and Ctrl/⌘+Enter, read from the store as it is: it
	 * waits for an edit while the case shown's results are current (the owner, 2026-11-27) or its
	 * own error is to fix first, as Solve all skips such a case (store.waitsForEdit).
	 */
	get solveState(): SolveState {
		const store = this.store;
		return solveState({
			empty: !store.project.components.length,
			calculating: store.calculating,
			waits: store.waitsForEdit()
		});
	}

	/**
	 * Solve all now: its count, whether it can run and why not (utils/goal-seek.ts solveAllState).
	 * The one source for the Scenarios menu, its badge and Ctrl/⌘+Shift+Enter (build-density.md
	 * §19), read from the store as it is, so a new control cannot miss a reason.
	 */
	get solveAllState(): SolveAllState {
		const store = this.store;
		return solveAllState({
			empty: !store.project.components.length,
			calculating: store.calculating,
			solvingCase: store.solvingCase,
			toSolve: store.casesToSolve().length,
			errors: store.casesWithErrors(),
			caseName: (c) => this.caseName(c)
		});
	}

	/** "Base case" or the scenario's name. */
	caseName(caseId: CaseId): string {
		if (caseId === null) return 'Base case';
		return findScenario(this.store.project, caseId)?.name ?? caseId;
	}

	/** "base case" or "scenario Winter", in a sentence. */
	caseWords(caseId: CaseId): string {
		return caseId === null ? 'the base case' : `scenario ${this.caseName(caseId)}`;
	}

	/** "3 changes" or "3 changes, 1 no longer applies" of a scenario. */
	changesText(scenario: Scenario): string {
		return changesText(this.store.project, scenario);
	}

	/**
	 * Show another case (null: the base case), and say so in the live region. Page state: no undo
	 * step. Build keeps its place (the topology is the same); an open trace stays where the case
	 * has results, and closes otherwise.
	 */
	setCase(caseId: CaseId): void {
		this.store.setCase(caseId);
		const scenario = this.activeScenario;
		this.announcement = scenario
			? `Showing scenario ${scenario.name}, ${this.changesText(scenario)}. Your edits now change this scenario.`
			: 'Showing the base case. Your edits now change the base case and every scenario that does not set its own value.';
		if (!this.store.results.response) this.inspected = null;
	}

	/** Undo the last change; when it was made in another case, show that case and say so. */
	undo(): boolean {
		return this.undoStep() !== null;
	}

	/** Redo the last undone change; when it was made in another case, show that case and say so. */
	redo(): boolean {
		return this.redoStep() !== null;
	}

	/**
	 * undo(), saying what it did (CLAUDE.md D24, proposal pump-lineups.md §8.9): the words for the
	 * Scenarios manager's status line, "Undid {label}." with " Now showing {case words}." when the
	 * case shown changed (the workspace notice, behind the modal, says the latter only, as before).
	 * Null when there was nothing to undo.
	 */
	undoStep(): HistoryStep | null {
		return this.#history('undo');
	}

	/** redo(), saying what it did ("Redid {label}.", undoStep's words); null when nothing. */
	redoStep(): HistoryStep | null {
		return this.#history('redo');
	}

	#history(step: 'undo' | 'redo'): HistoryStep | null {
		const before = this.store.activeCase;
		const from = this.store.project;
		const label = (step === 'undo' ? this.store.undoLabel : this.store.redoLabel) ?? '';
		if (!(step === 'undo' ? this.store.undo() : this.store.redo())) return null;
		// A step that made scenarios in ids taken from deleted ones (F2), undone (its scenarios
		// leave) or redone (they come back): the ids' unticks are swapped back, once per step.
		const [moved, stays] =
			step === 'undo' ? [from, this.store.project] : [this.store.project, from];
		const kept = scenariosOf(stays).map((s) => s.id);
		const swapped: object[] = [];
		for (const scenario of scenariosOf(moved)) {
			const taken = kept.includes(scenario.id) ? undefined : this.#takenUnticks.get(scenario);
			if (!taken || swapped.includes(taken)) continue;
			swapped.push(taken);
			taken.held = this.#swapUnticks(taken.ids, taken.held);
		}
		const after = this.store.activeCase;
		const caseChanged = after !== before;
		const text = historyText(step, label, caseChanged ? this.caseWords(after) : null);
		if (caseChanged) this.notify('info', text);
		return { step, label, caseChanged, text };
	}

	/**
	 * What the form shows about `field` of `target` (FieldChange). `fields` names a value made of
	 * several changes (the fluid: the whole fluid or its temperature); the first is shown.
	 */
	fieldChange(
		target: ChangeTarget,
		fields: string | readonly string[],
		label?: string
	): FieldChange {
		const names = typeof fields === 'string' ? [fields] : fields;
		const field = names[0] as string;
		const base = this.store.project;
		const matches = (o: Override) =>
			names.includes(o.field) &&
			(target.kind === 'project'
				? o.kind === 'project'
				: target.kind === 'component'
					? o.kind === 'component' && o.componentId === target.componentId
					: target.kind === 'pipeSpec'
						? o.kind === 'pipeSpec' && o.specId === target.specId
						: target.kind === 'resistanceEntry'
							? o.kind === 'resistanceEntry' && o.resistanceId === target.resistanceId
							: o.kind === 'pipe' &&
								o.connectionId === target.connectionId &&
								o.pipeIndex === target.pipeIndex);
		const scenario = this.activeScenario;
		const component =
			target.kind === 'component'
				? base.components.find((c) => c.id === target.componentId)
				: undefined;
		const name = label ?? fieldLabelFor(component, field);
		const baseValue = valueOf(base, target, field);
		const baseText =
			baseValue === undefined
				? '—'
				: changeValueText(base, makeOverride(target, field, baseValue), baseValue, this.units, {
						materialName: (id) => this.library.material(id)?.name,
						nominalSizes: this.library.nominalSizes
					});
		const changed = !!scenario && overridesOf(scenario).some(matches);
		return {
			inScenario: !!scenario,
			changed,
			baseText,
			label: name,
			reset: () => {
				const s = this.activeScenario;
				if (!s) return;
				this.updateStored(
					(draft) => {
						const own = draft.scenarios?.find((x) => x.id === s.id);
						if (own) own.overrides = overridesOf(own).filter((o) => !matches(o));
					},
					(after) => `reset ${inSentence(name)} in ${caseNameIn(after, s.id)}`
				);
			},
			setBy: scenario
				? []
				: this.scenarios.filter((s) => overridesOf(s).some(matches)).map((s) => s.name)
		};
	}

	/**
	 * Whether the scenario shown changes project library entry `entryId` of `list` (its bore or
	 * roughness, its coefficient): an element that uses it says so (proposal library-scenarios.md §4).
	 */
	libraryChanged(list: 'pipe' | 'resistance', entryId: string): boolean {
		return overridesOf(this.activeScenario).some((o) =>
			list === 'pipe'
				? o.kind === 'pipeSpec' && o.specId === entryId
				: o.kind === 'resistanceEntry' && o.resistanceId === entryId
		);
	}

	/** fieldChange() of a component's value ('liquidLevel', 'status', 'control.setpoint', ...). */
	componentChange(componentId: string, field: string): FieldChange {
		return this.fieldChange({ kind: 'component', componentId }, field);
	}

	/** fieldChange() of a pipe's value ('spec': its size and material, or 'length'). */
	pipeChange(connectionId: string, pipeIndex: number, field: 'spec' | 'length'): FieldChange {
		return this.fieldChange(
			{ kind: 'pipe', connectionId, pipeIndex },
			field,
			field === 'spec' ? 'Pipe size and material' : 'Length'
		);
	}

	/** fieldChange() of the fluid: the whole fluid, or a built-in fluid's temperature. */
	fluidChange(): FieldChange {
		return this.fieldChange({ kind: 'project' }, ['fluid', 'fluid.temperature'], 'Fluid');
	}

	/**
	 * One undo step on the stored project (the base and its scenarios: the scenario manager's
	 * actions, Reset), with a notice when it is refused, and one when an app-made name followed its
	 * pumps (CLAUDE.md D24). A label that names a case is best made from the project after the step
	 * (`label` as a function), so it names the case as it is then. `notice` is the caller's own
	 * sentence for the step (see edit()).
	 */
	updateStored(
		change: (draft: Project) => Project | void,
		label: UpdateLabel,
		notice = ''
	): boolean {
		const result = this.#commit(change, label);
		if (!result) return false;
		this.#say(result, notice);
		return true;
	}

	/**
	 * updateStored(), saying nothing (CLAUDE.md D24, proposal pump-lineups.md §8.1): the Scenarios
	 * manager's actions, which say what a step did on the manager's own status and alert lines, as
	 * the workspace notice sits behind the modal. Gives whether the project changed and the step's
	 * rename words (§4.5; '' for none), or the words a refusal would have been notified with
	 * ("Could not {label}: {problem}", the label as before the step).
	 */
	updateStoredQuiet(
		change: (draft: Project) => Project | void,
		label: UpdateLabel
	): StoredStepResult {
		const result = this.#step(change, label);
		if (!result.ok) {
			const text = typeof label === 'string' ? label : label(this.store.project);
			return { ok: false, text: `Could not ${text}: ${result.problem}` };
		}
		return { ok: true, changed: result.changed, renamed: result.renamed };
	}

	/**
	 * The one commit path (CLAUDE.md D24, proposal pump-lineups.md §4.5): one undo step through the
	 * store's update(), which follows app-made names in that same step. A refusal is said here
	 * ("Could not {label}: …", the label as before the step) and gives null; otherwise what the step
	 * did to the scenarios, for the caller's notice: the carry notes of a base edit, then the renames.
	 */
	#commit(
		change: (draft: Project) => Project | void,
		label: UpdateLabel
	): { changed: boolean; notes: readonly string[]; renamed: string } | null {
		const result = this.#step(change, label);
		if (!result.ok) {
			const text = typeof label === 'string' ? label : label(this.store.project);
			this.notify('error', `Could not ${text}: ${result.problem}`);
			return null;
		}
		return result;
	}

	/** #commit's step, saying nothing: a refusal gives its problem. */
	#step(
		change: (draft: Project) => Project | void,
		label: UpdateLabel
	):
		| { ok: true; changed: boolean; notes: readonly string[]; renamed: string }
		| { ok: false; problem: string } {
		const before = this.store.project;
		const result = this.store.update(change, label);
		if (!result.ok) {
			return { ok: false, problem: result.problems[0] ?? 'the change is not valid.' };
		}
		if (result.changed) this.#tickCreated(before);
		return {
			ok: true,
			changed: result.changed,
			notes: result.notes ?? [],
			renamed: renameNotice(result.renamed ?? [])
		};
	}

	/**
	 * A new scenario starts ticked under both charts' lists (proposals/open-defects-2.md F2, the
	 * owner's answer of 2026-11-26): the step's new scenarios, which may take a deleted one's id
	 * (newScenarioId), lose the unticks remembered for those ids; #takenUnticks keeps them, under
	 * each scenario made, for the step's Undo. It keeps a record for none taken too, so the Undo
	 * takes a new scenario's own unticks away with it and never gives them to the deleted one whose
	 * id it took. Every step that can make a scenario comes through here (#step): the Scenarios
	 * manager, the Pump lineups table, Add cases and goal seek's Apply.
	 */
	#tickCreated(before: Project): void {
		const had = scenariosOf(before).map((s) => s.id);
		const made = scenariosOf(this.store.project).filter((s) => !had.includes(s.id));
		if (!made.length) return;
		const ids = made.map((s) => s.id);
		const record = { ids, held: this.#swapUnticks(ids, NO_UNTICKS) };
		for (const scenario of made) this.#takenUnticks.set(scenario, record);
	}

	/** Take the unticks of `ids` out of the three lists, put `put` in their place; give those taken. */
	#swapUnticks(ids: readonly string[], put: Unticks): Unticks {
		const of = (list: readonly string[]) => list.filter((k) => ids.includes(k));
		const held = {
			cases: of(this.casesUnticked),
			pump: of(this.pumpChartUnticked),
			group: of(this.pumpGroupUnticked)
		};
		const swap = (list: readonly string[], taken: readonly string[], add: readonly string[]) =>
			taken.length || add.length ? [...list.filter((k) => !ids.includes(k)), ...add] : list;
		this.casesUnticked = swap(this.casesUnticked, held.cases, put.cases);
		this.pumpChartUnticked = swap(this.pumpChartUnticked, held.pump, put.pump);
		this.pumpGroupUnticked = swap(this.pumpGroupUnticked, held.group, put.group);
		return held;
	}

	/**
	 * The notice of a step: the caller's own sentence (`lead`), then its carry notes, then its
	 * renames (§4.5), when there are any; one notice, so none of them replaces another.
	 */
	#say(result: { notes: readonly string[]; renamed: string }, lead = ''): void {
		const said = [lead, ...result.notes, result.renamed].filter(Boolean);
		if (said.length) this.notify('info', said.join(' '));
	}

	get units(): UnitPreferences {
		return this.store.project.settings.units;
	}

	/** A flag's text for display: names and display units (utils/flag-text.ts). */
	flagText(flag: Flag): string {
		const solved = this.store.solved;
		const valveTypes = solved
			? Object.fromEntries(Object.entries(solved.valveResults).map(([id, v]) => [id, v.valveType]))
			: undefined;
		return flagText(flag, {
			project: this.labelsProject,
			prefs: this.displayUnits,
			fittingName: (type) => this.library.fitting(type)?.name ?? fittingFallbackName(type),
			...(valveTypes ? { valveTypes } : {})
		});
	}

	notify(kind: Notice['kind'], text: string): void {
		this.notice = { kind, text, id: ++this.#noticeId };
	}

	dismissNotice(): void {
		this.notice = null;
	}

	/**
	 * Apply a change as one undo step. A refused change (it would make the project invalid)
	 * changes nothing and is reported as a notice. Returns true when the change was applied.
	 *
	 * In a scenario, `change` edits the case's project and the edit is sorted out (see the module
	 * comment): values become the scenario's changes, labels go to the base, and anything else
	 * refuses the whole edit ("Switch to the base case to …"). An edit that would make the case's
	 * project invalid is refused too, as one of the base is. A base edit that moved or retired
	 * scenario changes says so. Both go through the one commit path (#commit): a name the app made
	 * follows its pumps in the same step, said after the carry notes, and in a scenario the undo
	 * label names the case as it is after the step (CLAUDE.md D24, proposal pump-lineups.md §4.5,
	 * §8.6).
	 *
	 * `notice` is the caller's own sentence when the edit is applied ("3 pipes now use …"): the
	 * notice opens with it and the step's carry notes and renames follow, so a caller never says
	 * its own words over them (§4.5: every rename is said).
	 */
	edit(change: (draft: Project) => Project | void, label: string, notice = ''): boolean {
		const scenario = this.activeScenario;
		if (!scenario) {
			const result = this.#commit(change, label);
			if (!result) return false;
			this.#say(result, notice);
			return true;
		}
		return this.editScenario(scenario.id, change, label, { notice }).ok;
	}

	/**
	 * An edit of scenario `scenarioId`'s case, whichever case is shown (CLAUDE.md D24, proposal
	 * pump-lineups.md §8.6): edit()'s scenario path, which edit() calls for the case shown and the
	 * Pump lineups table for any case, so Build and the table run one function. `change` edits a copy
	 * of the case's project; scenarioEdit sorts it into the scenario's changes (a value back at the
	 * base value removes its change; a new one is appended, an existing one changed in its place),
	 * an edit that would make the case's project invalid is refused, and the step goes through the
	 * one commit path (#commit's), so a name the app made follows its pumps in the same step.
	 *
	 * One undo step, labelled "{label} in {scenario name}" with the name after the step (the one on
	 * screen, §8.6 item 3). The step records the case shown (store.update), as the manager's actions
	 * do, so Undo never switches case for a step made in another case from the table; the case
	 * shown is not changed.
	 *
	 * Without `quiet`, a refusal and the step's notice are said as edit() says them ("Could not
	 * {label}: {message}"; `notice` leads the step's carry notes and renames). With `quiet` (the
	 * table, whose manager has its own status and alert lines) nothing is notified: the result
	 * gives the renames, or the refusal's reason and words, for the caller to say.
	 */
	editScenario(
		scenarioId: string,
		change: (draft: Project) => Project | void,
		label: string,
		options: { quiet?: boolean; notice?: string } = {}
	): ScenarioEditResult {
		const { quiet = false, notice = '' } = options;
		const base = this.store.project;
		const edit = scenarioEdit(base, scenarioId, change);
		if (!edit.ok) {
			if (!quiet) {
				this.notify(
					'error',
					edit.reason === 'refused'
						? `In a scenario you can change only its values. Switch to the base case to ${label}.`
						: `Could not ${label}: ${edit.message}`
				);
			}
			return {
				ok: false,
				reason: edit.reason,
				message:
					edit.reason === 'refused' ? 'In a scenario you can change only its values.' : edit.message
			};
		}
		const known = structuralProblems(caseProject(base, scenarioId));
		const result = this.#step(
			(draft) => {
				edit.apply(draft);
				const added = structuralProblems(caseProject(draft, scenarioId)).filter(
					(p) => !known.includes(p)
				);
				if (added.length) throw new Error(added[0]);
			},
			(after) => `${label} in ${caseNameIn(after, scenarioId)}`
		);
		if (!result.ok) {
			if (!quiet) {
				this.notify(
					'error',
					`Could not ${label} in ${caseNameIn(this.store.project, scenarioId)}: ${result.problem}`
				);
			}
			return { ok: false, reason: 'invalid', message: result.problem };
		}
		if (!quiet) this.#say(result, notice);
		return { ok: true, changed: result.changed, renamed: result.renamed };
	}

	/** Edit one component in place (its id and connected ports cannot change). */
	editComponent<T extends Component>(
		id: string,
		label: string,
		change: (component: T) => T | void
	): boolean {
		return this.edit(
			(p) => updateComponent(p, id, (c) => (change(c as T) ?? c) as Component),
			label
		);
	}

	/** Edit one connection in place (its id and ends cannot change). */
	editConnection(
		id: string,
		label: string,
		change: (connection: PipeConnection) => PipeConnection | void
	): boolean {
		return this.edit((p) => updateConnection(p, id, (c) => change(c) ?? c), label);
	}

	/**
	 * Add the first component of an empty project (or a separate one) and show it. `values` are
	 * what the user entered for a kind with no default (an assigned-flow node's flow).
	 */
	addStandalone(kind: ComponentKind, values: EnteredValues = {}): string | null {
		const component = createComponent(kind, this.project, {
			...values,
			reserved: this.reservedIds
		});
		const ok = this.edit(
			(p) => ({ ...p, components: [...p.components, component] }),
			`add ${component.name}`
		);
		if (!ok) return null;
		this.nav.restart(component.id);
		return component.id;
	}

	/**
	 * Add a component at a free port of `componentId`, connected with a default pipe sized to the
	 * port, and walk on to it. The new component starts at the same elevation. `values` are what
	 * the user entered for a kind with no default (an assigned-flow node's flow).
	 */
	addAfter(
		componentId: string,
		portId: string,
		kind: ComponentKind,
		values: EnteredValues = {}
	): string | null {
		const existing = componentById(this.project, componentId);
		const port = existing ? portById(existing, portId) : undefined;
		if (!existing || !port) return null;
		const reserved = this.reservedIds;
		const component = createComponent(kind, this.project, {
			...values,
			elevation: port.elevation ?? existing.elevation,
			nominalSize: port.nominalSize,
			reserved
		});
		const ok = this.edit(
			(p) => addComponentAtPort(p, componentId, portId, component, { reserved }),
			`add ${component.name}`
		);
		if (!ok) return null;
		const connection = connectionsOf(this.project, component.id)[0];
		if (this.nav.current?.id === componentId && connection) {
			this.nav.setPath([
				...this.nav.path,
				{ componentId: component.id, viaConnectionId: connection.id }
			]);
		} else {
			this.nav.jumpTo(component.id);
		}
		return component.id;
	}

	/**
	 * Insert a component into a connection of the current component and show it: in the
	 * connection the walk arrived by it goes before the current component, in any other after.
	 * `values` are what the user entered for a kind with no default (an equipment item's rating, an
	 * orifice plate's bore).
	 */
	insert(connectionId: string, kind: ComponentKind, values: EnteredValues = {}): string | null {
		const connection = this.project.connections.find((c) => c.id === connectionId);
		if (!connection) return null;
		const reserved = this.reservedIds;
		const component = createComponent(kind, this.project, {
			...values,
			...this.#insertOptions(connection),
			reserved
		});
		const attached = this.#attachedToCurrent(connection);
		const ok = this.edit(
			(p) => insertComponentInConnection(p, connectionId, component, { reserved }),
			`add ${component.name}`
		);
		if (!ok) return null;
		this.#reveal(component.id, connectionId, attached);
		return component.id;
	}

	/** Insert a tee (or wye) into a connection and show its free branch port. */
	addBranch(connectionId: string, kind: 'tee' | 'wye' = 'tee'): string | null {
		const connection = this.project.connections.find((c) => c.id === connectionId);
		if (!connection) return null;
		const reserved = this.reservedIds;
		const branch = createComponent(kind, this.project, {
			...this.#insertOptions(connection),
			reserved
		});
		const attached = this.#attachedToCurrent(connection);
		const ok = this.edit(
			(p) => addBranch(p, connectionId, branch, { reserved }),
			`add ${branch.name}`
		);
		if (!ok) return null;
		this.#reveal(branch.id, connectionId, attached);
		const free = branch.ports.find((p) => !connectionAtPort(this.project, branch.id, p.id));
		if (free) this.nav.showConnection(free.id);
		return branch.id;
	}

	/**
	 * A component inserted in `connection` sits at its upstream end's elevation, sized to its last
	 * pipe (a project library spec's nominal size for a pipe of a spec, pipeNominalSize).
	 */
	#insertOptions(connection: PipeConnection): { elevation: number; nominalSize?: number } {
		const from = componentById(this.project, connection.fromComponentId);
		const pipes = connection.piping.pipes;
		const size = pipeNominalSize(this.project, pipes[pipes.length - 1]);
		return { elevation: from?.elevation ?? 0, ...(size ? { nominalSize: size } : {}) };
	}

	#attachedToCurrent(connection: PipeConnection): boolean {
		const id = this.nav.current?.id;
		return !!id && (connection.fromComponentId === id || connection.toComponentId === id);
	}

	#reveal(insertedId: string, connectionId: string, attachedToCurrent: boolean): void {
		if (attachedToCurrent) {
			this.nav.setPath(pathAfterInsert(this.project, this.nav.path, insertedId, connectionId));
		} else {
			this.nav.jumpTo(insertedId);
		}
	}

	/**
	 * Delete a component. With `join`, its two connections become one (see canJoin). The walk
	 * goes back to the previous step, or starts at a former neighbor.
	 */
	remove(componentId: string, join: boolean): boolean {
		const component = componentById(this.project, componentId);
		if (!component) return false;
		const neighbors = connectionsOf(this.project, componentId).map((c) =>
			c.fromComponentId === componentId ? c.toComponentId : c.fromComponentId
		);
		const wasStart = this.nav.startId === componentId;
		const ok = this.edit(
			(p) => deleteComponent(p, componentId, { join }),
			`delete ${component.name}`
		);
		if (!ok) return false;
		if (wasStart) this.nav.restart(neighbors.find((id) => componentById(this.project, id)));
		return true;
	}

	/** Close a free port with a plug. */
	plug(componentId: string, portId: string): boolean {
		const reserved = this.reservedIds;
		return this.edit(
			(p) => plugPort(p, componentId, portId, { reserved }),
			`plug ${componentId} ${portId}`
		);
	}

	/**
	 * Discharge a relief valve's free outlet to atmosphere (edit.ts addOpenDischarge): a reference
	 * node at 0 Pa gauge through 1 m, or 3 ft, of pipe (factory.ts shortPipeLength) with an exit, in
	 * one undo step.
	 */
	openDischarge(componentId: string, portId: string): boolean {
		const reserved = this.reservedIds;
		return this.edit(
			(p) => addOpenDischarge(p, componentId, portId, { reserved }),
			`discharge ${componentId} ${portId} to atmosphere`
		);
	}

	/** Connect a free port of the current component to a free port elsewhere (e.g. to close a loop). */
	connect(from: PortRef, to: PortRef): boolean {
		const reserved = this.reservedIds;
		return this.edit(
			(p) => connectPorts(p, from, to, undefined, { reserved }),
			`connect ${from.componentId} to ${to.componentId}`
		);
	}

	/** Remove a connection, leaving both ports free; `notice` as for edit(). */
	disconnect(connectionId: string, notice = ''): boolean {
		return this.edit(
			(p) => disconnect(p, connectionId),
			`remove connection ${connectionId}`,
			notice
		);
	}

	/** Solve the case shown, and show the results pane on narrow screens. */
	async solve(): Promise<void> {
		this.pane = 'results';
		this.store.flush();
		await this.store.solve();
	}

	/** Solve every case whose results are missing or out of date, one after another. */
	async solveAll(): Promise<void> {
		this.pane = 'results';
		this.store.flush();
		await this.store.solveAll();
	}

	/**
	 * Open an element's results and trace (a row or flag in the results), and point the
	 * navigator at it (see #point). The pane does not change: on narrow screens the results stay
	 * in view, and showElement() goes to Build.
	 */
	inspect(element: ElementRef): void {
		this.inspected = element;
		this.#point(element);
	}

	closeInspector(): void {
		this.inspected = null;
	}

	/** Point the navigator at an element from the results and show it in Build. */
	showElement(element: ElementRef): void {
		this.#point(element);
		this.pane = 'build';
	}

	/**
	 * Clicking an element in the results moves the navigator to it as Jump to does (SDD §3.1.1):
	 * back along the walk if it is on it, else along the shortest path from the walk's start, so
	 * Previous and Next keep naming its neighbours; for a connection, to its 'from' component with
	 * that connection's piping open. Elements no longer in the project leave the navigator as it is.
	 */
	#point(element: ElementRef): void {
		if (element.kind === 'component') {
			if (componentById(this.project, element.id)) this.nav.jumpTo(element.id);
			return;
		}
		const connection = this.project.connections.find((c) => c.id === element.id);
		if (!connection) return;
		this.nav.jumpTo(connection.fromComponentId);
		this.nav.showConnection(connection.fromPortId);
	}

	/**
	 * Show a component in the navigator (from results or issue lists); with `portId`, open the
	 * piping view on that port (e.g. a port that is not connected yet, with its actions).
	 */
	show(componentId: string, portId?: string): void {
		const component = componentById(this.project, componentId);
		if (!component) return;
		this.nav.jumpTo(componentId);
		if (portId && portById(component, portId)) this.nav.showConnection(portId);
		this.pane = 'build';
	}
}

/**
 * A scenario's name in `project` (its id when it is not there): an undo label made after the step
 * names the case as the step left it (CLAUDE.md D24, proposal pump-lineups.md §8.6).
 */
export function caseNameIn(project: Project, scenarioId: string): string {
	return findScenario(project, scenarioId)?.name ?? scenarioId;
}

/** What results labels depend on: names, kinds, port order and connection ends. */
export function labelsKey(project: Project): string {
	const parts: string[] = [];
	for (const c of project.components) {
		const kind = c.type === 'valve' ? c.valveType : c.type === 'branch' ? c.branchType : c.type;
		parts.push(`${c.id}\u0000${c.name}\u0000${kind}\u0000${c.ports.map((p) => p.id).join(',')}`);
	}
	for (const c of project.connections) {
		parts.push(
			`${c.id}\u0000${c.fromComponentId}:${c.fromPortId}\u0000${c.toComponentId}:${c.toPortId}\u0000${c.piping.fittings.map((f) => f.type).join(',')}`
		);
	}
	return parts.join('\n');
}

const WORKSPACE_KEY = Symbol('opensolve-pipe:workspace');

export function provideWorkspace(workspace: Workspace): Workspace {
	return setContext(WORKSPACE_KEY, workspace);
}

export function useWorkspace(): Workspace {
	const workspace = getContext<Workspace | undefined>(WORKSPACE_KEY);
	if (!workspace) throw new Error('No Workspace: call provideWorkspace in a parent component.');
	return workspace;
}
