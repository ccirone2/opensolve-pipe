<!--
	A results table: one row per element, its name (a button that opens the element's results and
	trace) in a first column that stays in view while the table scrolls sideways, unit labels under
	the column headings and right-aligned numbers. The table scrolls inside its own box, never the
	page: sideways, and down when it is long, with the column headings kept in view. The fixed
	first column has a divider and a shadow so cut-off values are seen to run under it, and on
	narrow screens columns snap to its edge.

	Long tables render in chunks of rows, one chunk per frame.

	A row's flag badges and its "details" toggle (a connection's pipes and fittings) sit on a line
	of their own under the row, so the row header a screen reader repeats with every cell is just
	the element's name and detail.

	Sorting and filtering (proposal ui-ux-refinement.md item 9): a column heading is a button that
	sorts by the values shown in that column, ascending, then descending, then back to the table's
	order (the sorted column carries aria-sort); rows without a value stay last. From 640 px the
	heading row is one Tab stop, ←, →, Home and End moving between its buttons, and a heading
	pressed keeps its place under the pointer; a focused heading or name is scrolled clear of the
	sticky column and heading row (pumps-results-layout.md §9 S6, its review).
	"Flagged only" shows the rows with flags, offered when some rows have flags and some do not. A
	`sortRequest` (the Summary's links to a sorted table) sets the sort and shows every row.

	On phones (below 640 px) the same table reads as a list, as the Summary does (owner,
	2026-10-31; proposal build-density.md §14): each row a block headed by the element's name, its
	values as label and value pairs that wrap, its flags under them; the column headings stay for
	screen readers, and a "Sort by" field and a direction button sort it by any column (the
	headings' sort buttons, out of sight there, leave the Tab order: pumps-results-layout.md §9
	S6a). The table keeps explicit ARIA roles, so CSS that unmakes its layout never unmakes its
	semantics. A value the row has none of ("—") is left out of a phone's row.

	Fields (owner, 2026-10-31; proposal build-density.md §15): a menu of the table's columns, each a
	checkbox, chooses which are shown, in the table and in the phone's list; the element's name
	always is. A column may be hidden by default (`Column.hiddenByDefault`: Results per pump's
	hydraulic power, NPSHa, NPSHr and NPSH margin, its ratio shown, and the NPSH margin in the Pumps
	together card's group table and Running combinations; owner, 2026-11-12, nits 3 and 4,
	docs/proposals/pumps-nits.md items 3 and 4; and the Nodes table's dynamic pressure, owner,
	2026-12-06), and the count in Fields' name counts it: "Fields (7 of 11)". What is remembered in this browser per
	table (localStorage: a per-viewer convenience, never project data, never in the link) is the
	user's departure from the defaults; "Show all" shows every column, and "Default fields",
	offered on a table with defaults once the choice differs from them, forgets it. A sort asked for
	from outside (`sortRequest`, the Summary's links) shows the column it sorts by.

	A table in a card that reads no workspace (proposal pumps-results-layout.md §5.3 Station, §9
	S6a: the Pumps together card's group table, and Running combinations in S6b) draws its own
	flag line (`flagLine`: each flag's pill and its text, visible and read once, in place of the
	FlagBadges, whose words are a tooltip and hidden text) and its own row header's content
	(`name`: a trace button only where one fits, the name wrapping at 12 rem; no slot symbol since
	nit 5, owner, 2026-11-12, docs/proposals/pumps-nits.md item 5); its box may be a named region
	and a Tab stop (`labelledby`) while it overflows, as the card's boxes are
	(pumps-results-layout.md §9 S7), so the keyboard can scroll it. Every other table draws as
	before.

	Row groups (`table.groups`; §9 S6b, the owner's answer 3: Running combinations, a group per
	case): in the table's own order each group is a row group headed by its lines (`groupHeading`,
	in one cell across the row), its rows under it; Flagged only keeps the groups with a flagged
	row, Fields hides a column in every group. A sort flattens them into one table with a column
	(`groupColumn`, "Case") naming each row's group, not sortable itself, since the groups are that
	order; clearing the sort brings the groups back. A group out of date is amber, whole in either
	form. A cell's content may be the caller's (`cellContent`: a mark before an invalid value).
-->
<script lang="ts">
	import { tick, untrack, type Snippet } from 'svelte';
	import Icon from '$lib/components/ui/Icon.svelte';
	import { mediaQuery } from '$lib/utils/media.svelte';
	import { scrollRegion } from '$lib/utils/scroll-focus';
	import {
		CELL_NOTE_WRAP,
		NAME_SORT_KEY,
		sortableColumn,
		sortRows,
		type Column,
		type Row,
		type RowGroup,
		type Table,
		type TableSort
	} from '$lib/utils/results';
	import CellValue from './CellValue.svelte';
	import FlagBadge from './FlagBadge.svelte';

	interface Props {
		table: Table;
		/** Accessible name of the table (a visually hidden caption). */
		caption: string;
		/** Heading of the first column. */
		first: string;
		onselect?: (row: Row) => void;
		/** Details shown under a row when it is expanded. */
		detail?: Snippet<[Row]>;
		/** Label of the expand button (e.g. "Pipes and fittings"). */
		detailLabel?: string;
		hasDetail?: (row: Row) => boolean;
		/** A sort to apply (a new `id` applies it again), e.g. from the Summary's links. */
		sortRequest?: (TableSort & { id: number }) | null;
		/**
		 * A flagged row's flags, drawn on the line under it in place of the FlagBadges (which read
		 * the workspace): the Pumps together card's pills and their visible text (proposal
		 * pumps-results-layout.md §5.3 Station, §9 S6a). The line is then `data-label="Flags"`.
		 */
		flagLine?: Snippet<[Row]>;
		/**
		 * A row header's content in place of the name's button (or words): the card's tables, whose
		 * names wrap at 12 rem (§5.3; ui-guide) and are a trace button only where one fits. The
		 * column then takes its width from the name, not ResultsTable's 11 to 16 rem.
		 */
		name?: Snippet<[Row]>;
		/**
		 * The id of the element naming the box: the box is then a region by that name and a Tab
		 * stop while it overflows, so the keyboard can scroll it (the card's tables, §15 item 92;
		 * pumps-results-layout.md §9 S7).
		 */
		labelledby?: string;
		/** Where the Fields choice is remembered, when the caption changes (it names the case). */
		fieldsKey?: string;
		/**
		 * A row group's heading (`table.groups`; §9 S6b): its lines, each a block, in one cell
		 * across the row. Else its label.
		 */
		groupHeading?: Snippet<[RowGroup]>;
		/** The heading of the column a sort adds to a table of row groups, naming each row's. */
		groupColumn?: string;
		/**
		 * A row group's name in that column, in place of its label's words (Running combinations:
		 * the case's number in a box before them, docs/proposals/pumps-nits.md item 5, slice 5b).
		 */
		groupName?: Snippet<[RowGroup]>;
		/** A cell's content, by its row and column, in place of its text (a mark before a value). */
		cellContent?: Snippet<[Row, string]>;
	}

	let {
		table,
		caption,
		first,
		onselect,
		detail,
		detailLabel = 'Details',
		hasDetail = () => true,
		sortRequest = null,
		flagLine,
		name,
		labelledby,
		fieldsKey,
		groupHeading,
		groupColumn = 'Group',
		groupName,
		cellContent
	}: Props = $props();

	const id = $props.id();
	let expanded = $state<string[]>([]);

	/**
	 * The Fields choice in this browser for this table (by its caption, or `fieldsKey`), read and
	 * written safely: the user's departures from the table's defaults (docs/proposals/pumps-nits.md
	 * item 3). A JSON array is the columns the user hid, the format from before a column could be
	 * hidden by default, so a choice stored then is read unchanged and the defaults apply to every
	 * column it never named (no migration, D14); it is still written while no column hidden by
	 * default is shown. `{"hidden": […], "shown": […]}` is written once one is. A choice equal to
	 * the defaults is none: its key goes. A key of a column the table lacks now is kept (Control,
	 * there only while a pump of the solve is speed-controlled), never counted or offered.
	 */
	interface FieldsChoice {
		hidden: string[];
		shown: string[];
	}
	const storageKey = $derived(`opensolve-pipe:results-fields:${fieldsKey ?? caption}`);
	const strings = (value: unknown): string[] =>
		Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
	function readChoice(key: string): FieldsChoice {
		try {
			const value: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
			if (Array.isArray(value)) return { hidden: strings(value), shown: [] };
			if (value && typeof value === 'object') {
				const { hidden, shown } = value as Record<string, unknown>;
				return { hidden: strings(hidden), shown: strings(shown) };
			}
		} catch {
			// Unreadable: the defaults.
		}
		return { hidden: [], shown: [] };
	}
	let choice = $derived(readChoice(storageKey));
	/**
	 * Stored with only what departs from the defaults: a column hidden by default needs no entry to
	 * be hidden, and only such a column one to be shown; a column the user hid stays hidden.
	 */
	function setChoice(next: FieldsChoice) {
		const own = new Map(table.columns.map((c) => [c.key, c]));
		const byDefault = (key: string) => !!own.get(key)?.hiddenByDefault;
		const kept: FieldsChoice = {
			hidden: next.hidden.filter((k) => !byDefault(k)),
			shown: next.shown.filter((k) => !own.has(k) || (byDefault(k) && !next.hidden.includes(k)))
		};
		choice = kept;
		try {
			if (kept.shown.length) localStorage.setItem(storageKey, JSON.stringify(kept));
			else if (kept.hidden.length) localStorage.setItem(storageKey, JSON.stringify(kept.hidden));
			else localStorage.removeItem(storageKey);
		} catch {
			// Storage refused (a private window): the choice holds for this page only.
		}
	}
	/** A column's box checked or unchecked: its departure from its default made or dropped. */
	function setShown(column: Column, show: boolean) {
		const hiddenKeys = choice.hidden.filter((k) => k !== column.key);
		const shownKeys = choice.shown.filter((k) => k !== column.key);
		if (column.hiddenByDefault && show) shownKeys.push(column.key);
		if (!column.hiddenByDefault && !show) hiddenKeys.push(column.key);
		setChoice({ hidden: hiddenKeys, shown: shownKeys });
	}
	/** The table's own columns hidden: by the user, or by default unless the user showed them. */
	const hidden = $derived(
		table.columns
			.filter(
				(c) =>
					choice.hidden.includes(c.key) || (!!c.hiddenByDefault && !choice.shown.includes(c.key))
			)
			.map((c) => c.key)
	);
	const visibleColumns = $derived(table.columns.filter((c) => !hidden.includes(c.key)));
	/** The table's columns hidden by default, and whether what is hidden differs from them. */
	const defaults = $derived(table.columns.filter((c) => c.hiddenByDefault).map((c) => c.key));
	const departed = $derived(
		hidden.length !== defaults.length || hidden.some((k) => !defaults.includes(k))
	);
	/**
	 * Fields' count, and its name: its words, then its table's (an aria-label, since a browser puts
	 * a space before a visually hidden suffix in a flex button), so two tables' Fields have names of
	 * their own (the Pumps tab has three; S6 review A11Y-S6-3; ui-guide): "Fields (7 of 11), Results
	 * per pump", four of that table's eleven fields hidden by default (twelve with a
	 * speed-controlled pump; docs/proposals/pumps-nits.md items 3 and 4). It counts the table's own columns hidden, so a remembered Control in a solve with no
	 * speed-controlled pump is not one (docs/roadmap.md, "Fields (10 of 10)").
	 */
	const fieldsCount = $derived(
		hidden.length ? ` (${visibleColumns.length} of ${table.columns.length})` : ''
	);
	let fieldsOpen = $state(false);
	let fieldsButton: HTMLElement | undefined = $state();
	let fieldsPanel: HTMLElement | undefined = $state();
	// Closed by a press outside it (on a phone, on the dimmed page around the sheet).
	$effect(() => {
		if (!fieldsOpen) return;
		const outside = (event: PointerEvent) => {
			const target = event.target as Node;
			if (!fieldsPanel?.contains(target) && !fieldsButton?.contains(target)) fieldsOpen = false;
		};
		document.addEventListener('pointerdown', outside);
		return () => document.removeEventListener('pointerdown', outside);
	});

	/**
	 * The menu closed from inside it (Escape, Done) gives the focus back to its button, so the
	 * focus never falls to the page with the panel it was in (S6 review A11Y-S6-2; ui-guide,
	 * Pickers; pumps-results-layout.md §7 Focus).
	 */
	function closeFields() {
		const inside = !!fieldsPanel?.contains(document.activeElement);
		fieldsOpen = false;
		if (inside) fieldsButton?.focus();
	}
	/**
	 * Show all and Default fields each go as they are pressed: the focus moves to the first field
	 * first, in the menu (ui-guide, Pickers). Show all stores the defaults as shown (on a table
	 * without defaults, no choice: its key goes, as before); Default fields forgets the choice.
	 */
	const focusFirstField = () =>
		fieldsPanel?.querySelector<HTMLInputElement>('input[type="checkbox"]')?.focus();
	function showAll() {
		focusFirstField();
		setChoice({ hidden: [], shown: [...defaults] });
	}
	function defaultFields() {
		focusFirstField();
		setChoice({ hidden: [], shown: [] });
	}

	function toggle(key: string) {
		expanded = expanded.includes(key) ? expanded.filter((k) => k !== key) : [...expanded, key];
	}

	/** A row's own key in the table: in a table of row groups, its group's and its own. */
	const rowKey = (row: Row) =>
		row.group === undefined ? row.key : JSON.stringify([row.group, row.key]);

	const domId = (key: string) => `${id}-detail-${key.replace(/[^A-Za-z0-9_-]/g, '_')}`;

	/**
	 * Long tables render their rows in chunks, one per frame, so a view of hundreds of rows shows
	 * its first rows at once instead of blocking the page until every row is built.
	 */
	const CHUNK = 60;
	let limit = $state(CHUNK);
	let sort = $state<TableSort | null>(null);
	let flaggedOnly = $state(false);
	let appliedRequest = 0;
	$effect.pre(() => {
		const request = sortRequest;
		if (!request || request.id === appliedRequest) return;
		appliedRequest = request.id;
		// A column it names that is hidden is shown first, stored as if its box were checked, so the
		// sort is not dropped as one on a hidden column (below): the Summary's "Pumps, smallest
		// first" sorts by NPSH margin ratio whatever Fields hid (docs/proposals/pumps-nits.md items 3
		// and 4).
		untrack(() => {
			const column = table.columns.find((c) => c.key === request.key);
			if (column && hidden.includes(column.key)) setShown(column, true);
		});
		sort = { key: request.key, direction: request.direction };
		flaggedOnly = false;
	});
	const flaggedCount = $derived(table.rows.filter((row) => row.flags.length > 0).length);
	/** Offered when it would change what is shown: some rows have flags and some do not. */
	const canFilter = $derived(flaggedCount > 0 && flaggedCount < table.rows.length);
	const shown = $derived(
		sortRows(
			canFilter && flaggedOnly ? table.rows.filter((row) => row.flags.length > 0) : table.rows,
			sort
		)
	);
	const sortable = $derived(
		new Set(
			[NAME_SORT_KEY, ...table.columns.map((c) => c.key)].filter((key) =>
				sortableColumn(table.rows, key)
			)
		)
	);

	/**
	 * Below 640 px the headings are visually hidden (the list) and "Sort by" sorts: their buttons
	 * leave the Tab order there, since a focus on one would be unseen (WCAG 2.4.7) and, under the
	 * Pumps tab's pinned nav, covered (WCAG 2.4.11; proposal pumps-results-layout.md §9 S6a). They
	 * stay buttons for a screen reader, whose table navigation reads them.
	 */
	const phone = mediaQuery('(max-width: 639px)');

	/** Ascending, then descending, then the table's own order. */
	function toggleSort(key: string) {
		sort =
			sort?.key !== key
				? { key, direction: 'ascending' }
				: sort.direction === 'ascending'
					? { key, direction: 'descending' }
					: null;
	}

	/**
	 * A column held wider by a press (below), by less than a pixel: a min-width on its heading
	 * cell. Dropped as the sorted column changes (the press that changes it may hold its own
	 * column again), and when new results or Flagged only change the rows it was measured on. A
	 * press to clear may hold the column it cleared, so an unsorted table can be held until the
	 * next sort or change of rows (S6, the CI fix's review CIFIX-1, TEST-CI-1). Only the heading
	 * cells after the sticky column bind it: the sticky column's words a press never moves. A
	 * phone's list keeps the table's width, so a press there holds nothing.
	 */
	const sortedKey = $derived(sort?.key);
	let held = $derived.by((): { key: string; width: number } | null => {
		void sortedKey;
		void table;
		void flaggedOnly;
		return null;
	});
	const heldWidth = (key: string) => (held?.key === key ? `${held.width}px` : undefined);

	/**
	 * A heading pressed keeps its place in the box: a sort that flattens row groups adds the group
	 * column before it (and clearing the sort takes it away), so the box scrolls by what the
	 * heading moved, and a second press at the same place reverses the order (pumps-results-layout.md
	 * §9 S6b; S6 review LAYOUT-S6-2; ui-guide, a press moves nothing under the pointer). What it
	 * measures is the heading's words (its label and unit), which no sort resizes: the button grows
	 * by its arrow, on its words' left in a numeric column, so its own edge moved with no column
	 * moving (S6 second check S6-FIX-1). A column the arrow widens grows away from its words. A
	 * button whole in view before the press stays whole, its arrow with it: where the arrow would
	 * fall under the sticky column or past the box's edge, the box scrolls just enough to show it,
	 * its ring clear (LAYOUT-S6-2). A heading pressed where it was partly hidden is left there.
	 *
	 * The box scrolls by whole pixels and its scroll range is a whole number of them, so a press
	 * grows the table by whole pixels too (S6, the CI fix: PR #273's desktop run). A sort's arrow
	 * and gap (20 px) widen a column whose values set its width by what its heading with them
	 * needs beyond those values, often a fraction of a pixel; at the end of the box's scroll the
	 * range may not grow with the table, and the box could not follow: in CI's Chromium Nodes'
	 * "HGL (m)" grew 0.8 px, and its words and every other column moved 0.8 px (1.0 on the clear).
	 * So where the table grew by a fraction, the pressed column takes the rest of a pixel (`held`),
	 * and the box scrolls to the whole pixel nearest the words' move. A press to clear is held as
	 * well (the CI fix's review CIFIX-1, TEST-CI-1): a sort whose hold new results or Flagged only
	 * dropped, or which the Summary's link set, is a fraction of a pixel wider than the table
	 * unsorted, and clearing it at the end of the box's scroll moved everything 0.8 px.
	 */
	async function pressHeading(key: string, button: HTMLElement) {
		const words = button.firstElementChild ?? button;
		const grid = button.closest('table');
		const before = words.getBoundingClientRect().left;
		const wide = grid?.getBoundingClientRect().width ?? 0;
		const whole = wholeInBox(button);
		toggleSort(key);
		await tick();
		if (!box || !grid || !words.isConnected) return;
		const grew = grid.getBoundingClientRect().width - wide;
		const rest = Math.ceil(grew - 0.01) - grew;
		const cell = button.closest('th');
		if (rest > 0.01 && cell) {
			held = { key, width: cell.getBoundingClientRect().width + rest };
			await tick();
		}
		const moved = words.getBoundingClientRect().left - before;
		if (Math.abs(moved) > 0.5) box.scrollLeft = Math.round(box.scrollLeft + moved);
		if (whole && !phone.current && !wholeInBox(button)) clearSideways(button);
	}

	/**
	 * From 640 px the headings' sort buttons are one Tab stop, a roving one (S6 review LAYOUT-S6-1,
	 * S6-TABS-1: twelve in the group table made the card's §5.7 row 10 budget 29 stops against
	 * 20): the one last focused, else the first; ←, →, Home and End move between them, and an
	 * arrow at an end is the box's (ui-guide, a grid's rule). Below 640 px none is a Tab stop.
	 */
	const headKeys = $derived(
		[NAME_SORT_KEY, ...visibleColumns.map((c) => c.key)].filter((key) => sortable.has(key))
	);
	let headWanted = $state<string | null>(null);
	const headStop = $derived(
		headWanted !== null && headKeys.includes(headWanted) ? headWanted : (headKeys[0] ?? null)
	);
	function headingKeys(event: KeyboardEvent) {
		const row = (event.currentTarget as HTMLElement).closest('tr');
		const buttons = [...(row?.querySelectorAll<HTMLElement>('button[data-sort-key]') ?? [])];
		const at = buttons.indexOf(event.currentTarget as HTMLElement);
		const to =
			event.key === 'ArrowRight'
				? at + 1
				: event.key === 'ArrowLeft'
					? at - 1
					: event.key === 'Home'
						? 0
						: event.key === 'End'
							? buttons.length - 1
							: -1;
		const target = to >= 0 && to !== at ? buttons[to] : undefined;
		if (!target) return;
		event.preventDefault();
		target.focus();
	}

	/** The columns a phone's "Sort by" offers: those a heading sorts by, named with their unit. */
	const sortChoices = $derived(
		[
			{ key: NAME_SORT_KEY, label: first },
			...visibleColumns.map((c) => ({
				key: c.key,
				label: c.unit ? `${c.label} (${c.unit})` : c.label
			}))
		].filter((c) => sortable.has(c.key))
	);

	/**
	 * A field chosen sorts ascending first, as a heading does; the button then reverses it. The
	 * name's option has a value of its own, since its key (NAME_SORT_KEY) is "", Table order's
	 * value: chosen, "Pump" sorts by name (S6 review STRUCT-3, TBL-1; build-density.md §14).
	 */
	const NAME_CHOICE = ':name';
	const TABLE_ORDER = '';
	const choiceOf = (key: string) => (key === NAME_SORT_KEY ? NAME_CHOICE : key);
	function sortBy(choice: string) {
		const key = choice === NAME_CHOICE ? NAME_SORT_KEY : choice;
		sort = choice === TABLE_ORDER ? null : { key, direction: 'ascending' };
	}

	const rows = $derived(limit >= shown.length ? shown : shown.slice(0, limit));

	/**
	 * Row groups (§9 S6b): in the table's own order, a row group each, in the groups' order, its
	 * rows in the table's; a sort flattens them, with the group column. Flagged only leaves out a
	 * group with no flagged row; the rows drawn so far (`limit`) fill the groups in order.
	 */
	const groupOf = $derived(new Map((table.groups ?? []).map((g) => [g.key, g])));
	const flat = $derived(!!table.groups && !!sort);
	const blocks = $derived.by(() => {
		if (!table.groups || sort) return [];
		const filtering = canFilter && flaggedOnly;
		const drawn: { group: RowGroup; rows: Row[] }[] = [];
		let start = 0;
		for (const group of table.groups) {
			const all = shown.filter((row) => row.group === group.key);
			if (filtering && !all.length) continue;
			if (start > limit || (all.length && start >= limit)) break;
			drawn.push({ group, rows: all.slice(0, Math.max(0, limit - start)) });
			start += all.length;
		}
		return drawn;
	});
	$effect(() => {
		if (limit >= shown.length) return;
		const grow = () => (limit += CHUNK);
		if (typeof requestAnimationFrame === 'function') {
			const frame = requestAnimationFrame(grow);
			return () => cancelAnimationFrame(frame);
		}
		const timer = setTimeout(grow, 16);
		return () => clearTimeout(timer);
	});
	const columns = $derived(visibleColumns.length + 1 + (flat ? 1 : 0));
	// A sort on a column hidden since, or one the table no longer has (Running combinations' Speed
	// once no case runs a pump under control), goes back to the table's order: in a table of row
	// groups, its groups (§9 S6b; S6 review STRUCT-5).
	$effect.pre(() => {
		if (
			sort &&
			sort.key !== NAME_SORT_KEY &&
			(hidden.includes(sort.key) || !table.columns.some((c) => c.key === sort?.key))
		) {
			sort = null;
		}
	});

	/**
	 * The box keeps a focused control clear of what is pinned in it, the fixed first column and the
	 * heading row (WCAG 2.4.11; pumps-results-layout.md §5.4, §7 Focus; S6 review A11Y-S6-1,
	 * LAYOUT-S6-3, S6-TBL-2; ui-guide, a focus ring clear of sticky headers): as the focus comes in,
	 * before the browser brings it into the box's view (which takes no account of them, and leaves
	 * a control already in that view where it is), the box scrolls it clear of them, its ring too.
	 * By the keyboard or a script, never by a press (a press moves nothing under the pointer).
	 * Below 640 px the box does not scroll.
	 *
	 * A press lasts from its pointerdown to the click that follows it, not to its pointerup: a tap
	 * on a touch screen moves the focus after its pointerup, with its compatibility mousedown (S6
	 * second check S6-FIX-2). One with no click ends at a pointercancel (a touch that scrolls), a
	 * context menu, a key pressed (whose focus is the keyboard's) or half a second after its
	 * pointerup.
	 */
	let box: HTMLElement | undefined = $state();
	let fixedHead: HTMLElement | undefined = $state();
	let headRow: HTMLElement | undefined = $state();

	let pressing = false;
	let endPress: (() => void) | undefined;
	const PRESS_ENDS = ['click', 'auxclick', 'contextmenu', 'pointercancel', 'keydown'] as const;
	function pressStart() {
		endPress?.();
		pressing = true;
		let timer: ReturnType<typeof setTimeout> | undefined;
		const lifted = () => {
			clearTimeout(timer);
			timer = setTimeout(end, 500);
		};
		const end = () => {
			pressing = false;
			clearTimeout(timer);
			for (const type of PRESS_ENDS) window.removeEventListener(type, end, true);
			window.removeEventListener('pointerup', lifted, true);
			endPress = undefined;
		};
		for (const type of PRESS_ENDS) window.addEventListener(type, end, true);
		window.addEventListener('pointerup', lifted, true);
		endPress = end;
	}
	$effect(() => () => endPress?.());

	/** The box's view across: from the sticky column's right edge to the box's inner right edge. */
	function across(): [number, number] | null {
		if (!box || !fixedHead) return null;
		const b = box.getBoundingClientRect();
		return [fixedHead.getBoundingClientRect().right, b.left + box.clientLeft + box.clientWidth];
	}
	/** Whether a control lies whole in that view, or is itself held in the sticky column. */
	function wholeInBox(el: HTMLElement): boolean {
		const view = across();
		if (!view || inColumn(el)) return true;
		const r = el.getBoundingClientRect();
		return r.left >= view[0] - 0.5 && r.right <= view[1] + 0.5;
	}
	/**
	 * Itself held at the box's start (the first column, a flag line, a details line): never moved
	 * sideways.
	 */
	function inColumn(el: HTMLElement): boolean {
		const held = el.closest('.left-0');
		return !!held && !!box?.contains(held);
	}
	/** The box scrolled sideways so a control is clear of the sticky column and the box's edge. */
	function clearSideways(el: HTMLElement) {
		const view = across();
		if (!box || !view || inColumn(el)) return;
		const r = el.getBoundingClientRect();
		// Clear by 4 px, the focus ring's (2 px at a 2 px offset).
		const [clearLeft, right] = [view[0] + 4, view[1]];
		if (r.left < clearLeft) box.scrollLeft -= clearLeft - r.left;
		else if (r.right > right - 4)
			box.scrollLeft += Math.min(r.right - right + 4, r.left - clearLeft);
	}
	function keepClear(event: FocusEvent) {
		const el = event.target as HTMLElement;
		if (pressing || phone.current || !box || !fixedHead || !headRow || el === box) return;
		clearSideways(el);
		// In the heading row: not moved down or up.
		if (headRow.contains(el)) return;
		const r = el.getBoundingClientRect();
		const b = box.getBoundingClientRect();
		const bottom = b.top + box.clientTop + box.clientHeight;
		// The heading row's cells are what sticks (its row keeps its place in the table).
		const clearTop = fixedHead.getBoundingClientRect().bottom + 4;
		if (r.top < clearTop) box.scrollTop -= clearTop - r.top;
		else if (r.bottom > bottom - 4)
			box.scrollTop += Math.min(r.bottom - bottom + 4, r.top - clearTop);
	}

	// The fixed first column: a divider and a shadow on its right edge.
	const FIXED =
		'sticky left-0 border-r border-slate-300 shadow-[6px_0_6px_-6px_rgb(15_23_42/0.35)]';
</script>

<!-- A heading's words: its label on one line, or its two lines (Column.heading: "NPSH margin" over
	"ratio", docs/proposals/pumps-nits.md §11, leftover L4) with a space between them, so its name
	and its words read without CSS are its label's. The first column's heading wraps: that column
	keeps its fixed width on phones. -->
{#snippet words(
	key: string,
	label: string,
	lines: readonly [string, string] | undefined,
	pad = false
)}
	{#if lines}<span class={['block whitespace-nowrap', pad && 'px-1']}>{lines[0]}</span>
		<span class={['block whitespace-nowrap', pad && 'px-1']}>{lines[1]}</span>{:else}<span
			class={['block', pad && 'px-1', key !== NAME_SORT_KEY && 'whitespace-nowrap']}>{label}</span
		>{/if}
{/snippet}

{#snippet heading(
	key: string,
	label: string,
	unit: string | undefined,
	numeric: boolean,
	lines?: readonly [string, string]
)}
	{@const active = sort?.key === key}
	{#if sortable.has(key)}
		<!-- Set on its line by its foot, not its baseline: a numeric heading's row is reversed, and a
			browser takes an inline flex box's baseline from its first item along the line, so sorted,
			the arrow's foot gave it, the line's strut hung below the button, and the heading row grew
			(53 to 56 px in the e2e Chromium); the rows under it moved down, and the Results pane,
			anchored on them, scrolled with them under the pointer (S6, the CI fix's review PRE-1;
			ui-guide, a press moves nothing under the pointer). -->
		<button
			type="button"
			class={[
				'inline-flex min-h-11 items-end gap-1 rounded px-1 align-bottom font-medium hover:bg-slate-200/70',
				numeric ? 'flex-row-reverse text-right' : 'text-left'
			]}
			data-sort-key={key}
			tabindex={phone.current || key !== headStop ? -1 : undefined}
			onfocus={() => (headWanted = key)}
			onkeydown={headingKeys}
			onclick={(event) => pressHeading(key, event.currentTarget)}
		>
			<span>
				{@render words(key, label, lines)}
				{#if unit}
					<span class="block text-xs font-normal whitespace-nowrap text-slate-600">{unit}</span>
				{/if}
			</span>
			{#if active}
				<Icon
					name={sort?.direction === 'descending' ? 'down' : 'up'}
					class="mb-0.5 size-4 shrink-0 text-blue-800"
				/>
			{/if}
		</button>
	{:else}
		{@render words(key, label, lines, true)}
		{#if unit}
			<span class="block px-1 text-xs font-normal whitespace-nowrap text-slate-600">{unit}</span>
		{/if}
	{/if}
{/snippet}

<!-- A row of the body, with its flag line and its details under it: in the table's one row
	group, or in its group's (§9 S6b), where every row has a divider above it (its heading's over
	the first). A row out of date is amber (`stale`); on a phone the block that holds it is, its
	group's or, flattened, the row's own (`tintRow`), so it reads as one tone. -->
{#snippet bodyRow(row: Row, index: number, divided: boolean, stale: boolean, tintRow: boolean)}
	{@const key = rowKey(row)}
	{@const open = expanded.includes(key)}
	{@const expandable = !!detail && hasDetail(row)}
	{@const annotated = row.flags.length > 0 || expandable}
	{@const divider = (divided || index > 0) && 'border-t border-slate-200'}
	{@const rowGroup = groupOf.get(row.group ?? '')}
	<!-- svelte-ignore a11y_no_redundant_roles -->
	<tr
		role="row"
		class={[
			'max-sm:flex max-sm:flex-wrap max-sm:items-baseline max-sm:gap-x-3 max-sm:gap-y-0.5 max-sm:px-2 max-sm:pb-1.5',
			index > 0 && 'max-sm:border-t max-sm:border-slate-200',
			tintRow && 'max-sm:bg-amber-50/60'
		]}
	>
		<th
			role="rowheader"
			scope="row"
			class={[
				FIXED,
				divider,
				'z-10 px-1 py-0.5 text-left align-top font-normal sm:w-auto',
				stale ? 'bg-amber-50 max-sm:bg-transparent' : 'bg-white',
				!name && 'sm:max-w-[16rem] sm:min-w-[11rem]',
				'max-sm:static max-sm:-mx-1 max-sm:block max-sm:w-full max-sm:border-0 max-sm:shadow-none'
			]}
		>
			{#if name}
				{@render name(row)}
			{:else if onselect}
				<!-- Its words at most the button's width, so an unbroken name breaks inside its cell
					rather than over the next one (docs/proposals/pumps-nits.md §11, X1). -->
				<button
					type="button"
					class="flex min-h-11 w-full flex-col items-start justify-center rounded px-1 text-left hover:bg-slate-100"
					onclick={() => onselect(row)}
				>
					<span
						class="max-w-full font-medium break-words text-blue-800 underline underline-offset-2"
						>{row.name}</span
					>
					{#if row.detail}<span class="max-w-full text-xs break-words text-slate-600"
							>{row.detail}</span
						>{/if}
				</button>
			{:else}
				<span class="block px-1 py-2">
					<span class="block font-medium break-words">{row.name}</span>
					{#if row.detail}<span class="block text-xs text-slate-600">{row.detail}</span>{/if}
				</span>
			{/if}
		</th>
		{#if flat}
			<!-- A sort flattens the groups (§9 S6b): the row's group named in a column of its own,
				after the name. Its words' own width is their one line up to 12 rem, as a name's, so
				the column is that wide rather than its longest word, and a long name wraps inside it.
				A phone's pair, "Case Base case (shown)", its header kept whole beside the words. -->
			<td
				role="cell"
				data-label={groupColumn}
				class={[
					divider,
					'px-2 py-2 align-top',
					stale && 'bg-amber-50/60 max-sm:bg-transparent',
					'max-sm:flex max-sm:max-w-full max-sm:min-w-0 max-sm:items-baseline max-sm:gap-1 max-sm:border-0 max-sm:p-0 max-sm:text-left',
					'max-sm:before:shrink-0 max-sm:before:text-xs max-sm:before:text-slate-600 max-sm:before:content-[attr(data-label)]'
				]}
				><span
					class="block w-max max-w-48 wrap-break-word max-sm:w-auto max-sm:max-w-none max-sm:min-w-0 max-sm:wrap-anywhere"
					>{#if groupName && rowGroup}{@render groupName(rowGroup)}{:else}{rowGroup?.label ??
							''}{/if}</span
				></td
			>
		{/if}
		{#each visibleColumns as column (column.key)}
			{@const cell = row.cells[column.key] ?? '—'}
			<td
				role="cell"
				data-label={column.unit ? `${column.label} (${column.unit})` : column.label}
				class={[
					divider,
					'px-2 py-2 align-top',
					column.numeric && 'text-right tabular-nums',
					// A note line under a value wraps from 640 px at 11 rem (§11, leftover L3).
					column.numeric && CELL_NOTE_WRAP,
					column.wrap ? 'max-w-[22rem] min-w-[14rem] text-xs break-words' : 'whitespace-nowrap',
					stale && 'bg-amber-50/60 max-sm:bg-transparent',
					// A phone: "Flow (L/s) 18.98", its label from the column (not in its text).
					'max-sm:flex max-sm:max-w-full max-sm:min-w-0 max-sm:items-baseline max-sm:gap-1 max-sm:border-0 max-sm:p-0 max-sm:text-left max-sm:whitespace-normal',
					'max-sm:before:text-xs max-sm:before:text-slate-600 max-sm:before:content-[attr(data-label)]',
					// A phone's row leaves out what it has no value for: out of sight only, so the
					// row keeps its cells, in order, for screen readers.
					cell === '—' && 'max-sm:sr-only'
				]}
			>
				<!-- Plain text inline: a component per cell is slow on tables of hundreds of rows. -->
				{#if cellContent}{@render cellContent(
						row,
						column.key
					)}{:else if typeof cell === 'string'}{cell}{:else}<CellValue {cell} />{/if}
			</td>
		{/each}
	</tr>
	{#if annotated}
		<!-- svelte-ignore a11y_no_redundant_roles -->
		<tr role="row" class={['max-sm:block', tintRow && 'max-sm:bg-amber-50/60']}>
			<td
				role="cell"
				colspan={columns}
				class={['p-0 max-sm:block', stale && 'bg-amber-50/60 max-sm:bg-transparent']}
			>
				<!-- With `flagLine`, the card's flag line (§5.3 Station): its own block of flags
					at the box's visible width, labelled Flags, after the row's values on a
					phone; else the badges in a wrapping row. -->
				<div
					class={flagLine
						? 'sticky left-0 w-[100cqw] px-2 pt-1 pb-1.5 max-sm:static max-sm:w-auto'
						: 'sticky left-0 flex w-[100cqw] flex-wrap items-center gap-1 px-2 pb-1 max-sm:static max-sm:w-auto'}
					data-row-notes={row.key}
					data-label={flagLine ? 'Flags' : undefined}
				>
					{#if flagLine}
						{#if row.flags.length}{@render flagLine(row)}{/if}
					{:else}
						{#each row.flags as flag, i (i)}
							<FlagBadge {flag} />
						{/each}
					{/if}
					{#if expandable}
						<button
							type="button"
							class="inline-flex min-h-11 items-center gap-1 rounded px-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
							aria-expanded={open}
							aria-controls={open ? domId(key) : undefined}
							onclick={() => toggle(key)}
						>
							<Icon name="down" class={['size-4 transition-transform', open && 'rotate-180']} />
							{detailLabel}<span class="sr-only">: {row.name}</span>
						</button>
					{/if}
				</div>
			</td>
		</tr>
	{/if}
	{#if open && detail}
		<!-- svelte-ignore a11y_no_redundant_roles -->
		<tr role="row" class="bg-slate-50/60 max-sm:block">
			<td role="cell" colspan={columns} class="border-t border-slate-100 p-0 max-sm:block">
				<div id={domId(key)} class="sticky left-0 w-[100cqw] px-2 py-2 max-sm:static max-sm:w-auto">
					{@render detail(row)}
				</div>
			</td>
		</tr>
	{/if}
{/snippet}

<!-- One line on a phone: Sort (it takes what is left), its direction and Fields; Flagged only, when
	offered, goes on the next (owner, 2026-10-31; proposal build-density.md §18). The field chosen
	shows whole beside its direction and Fields, down to 320 px: while a sort is on, the word "Sort"
	is for screen readers only (the field and its arrow say what is sorted), and so is Fields'
	count, which its name keeps (a table with default-hidden fields always has one: review
	PUMPS-NITS-A2), and the field keeps no padding of its own for its arrow, which the browser
	draws beyond it (S6 review TBL-4; pumps-results-layout.md §15 item 17). -->
<div class="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1">
	{#if sortChoices.length > 1}
		<!-- Phones: the headings are not shown, so a field sorts the list (the same sort). -->
		<div class="flex min-w-0 grow basis-0 items-center gap-1 sm:hidden">
			<label for="{id}-sort" class={['text-sm whitespace-nowrap text-slate-700', sort && 'sr-only']}
				>Sort</label
			>
			<!-- Named "Sort by" (its visible label, Sort, is part of the name: WCAG 2.5.3), then the
				table's name, so two tables' fields differ (S6 review A11Y-S6-3). -->
			<select
				id="{id}-sort"
				aria-label="Sort by, {caption}"
				class="input w-full min-w-0 py-0 text-sm"
				value={sort ? choiceOf(sort.key) : TABLE_ORDER}
				onchange={(event) => sortBy(event.currentTarget.value)}
			>
				<option value={TABLE_ORDER}>Table order</option>
				{#each sortChoices as choice (choice.key)}
					<option value={choiceOf(choice.key)}>{choice.label}</option>
				{/each}
			</select>
			{#if sort}
				{@const descending = sort.direction === 'descending'}
				<button
					type="button"
					class="btn btn-icon shrink-0"
					aria-label={descending ? 'Descending: highest first' : 'Ascending: lowest first'}
					title={descending ? 'Highest first' : 'Lowest first'}
					onclick={() => {
						if (sort) sort = { key: sort.key, direction: descending ? 'ascending' : 'descending' };
					}}
				>
					<Icon name={descending ? 'down' : 'up'} class="size-5" />
				</button>
			{/if}
		</div>
	{/if}
	{#if table.columns.length > 1}
		<div class="relative shrink-0">
			<button
				bind:this={fieldsButton}
				type="button"
				class="btn btn-quiet gap-1 px-2 text-sm"
				aria-label="Fields{fieldsCount}, {caption}"
				aria-expanded={fieldsOpen}
				aria-controls="{id}-fields"
				onclick={() => (fieldsOpen = !fieldsOpen)}
				onkeydown={(event) => {
					if (event.key === 'Escape') fieldsOpen = false;
				}}
			>
				<Icon name="list" class="size-4" />
				<!-- Below 360 px its icon and count carry it, so Sort keeps its room; while a sort is
					on, below 640 px, the count is for screen readers only (above). -->
				<span class="max-[22.5rem]:sr-only">Fields</span><span
					class={['text-slate-600', sort && 'max-sm:sr-only']}>{fieldsCount}</span
				>
			</button>
			<!-- A phone: a sheet across the screen's width from its foot, over a dimmed page, as the
				native Sort by picker opens (owner, 2026-10-31; proposal build-density.md §16); a
				press on the dimmed page closes it. From 640 px: a menu under the button. -->
			{#if fieldsOpen}
				<div class="fixed inset-0 z-40 bg-slate-900/40 sm:hidden" aria-hidden="true"></div>
			{/if}
			<!-- Escape inside the menu closes it (as from its button). Below 640 px a sheet at z 50,
				over everything; from 640 px a menu at z 40: above the tables' sticky cells (z 10 to
				30) and the section nav (z 35), under the pinned short header (z 45) and the trace's
				side panel, which comes later in the page (docs/proposals/pumps-nits.md §11, leftover
				L23; not `isolate`, which changes paint order everywhere, build-density.md §19). -->
			<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
			<div
				bind:this={fieldsPanel}
				id="{id}-fields"
				hidden={!fieldsOpen}
				role="group"
				aria-label="Fields shown in {caption}"
				class={[
					'z-50 overflow-y-auto border border-slate-200 bg-white shadow-lg sm:z-40',
					'absolute left-0 mt-1 max-h-80 w-64 rounded-lg p-2',
					'max-sm:fixed max-sm:inset-x-0 max-sm:top-auto max-sm:bottom-0 max-sm:mt-0 max-sm:max-h-[75dvh] max-sm:w-full max-sm:rounded-t-xl max-sm:rounded-b-none max-sm:px-3 max-sm:pt-2 max-sm:pb-[max(0.75rem,env(safe-area-inset-bottom))] max-sm:shadow-2xl'
				]}
				onkeydown={(event) => {
					if (event.key === 'Escape') {
						event.stopPropagation();
						closeFields();
					}
				}}
			>
				<div
					class="sticky -top-2 -mx-3 mb-1 flex items-center gap-2 border-b border-slate-200 bg-white px-3 py-1 sm:hidden"
				>
					<span class="min-w-0 flex-1 text-base font-semibold">Fields shown</span>
					<button type="button" class="btn btn-primary" onclick={closeFields}>Done</button>
				</div>
				{#each table.columns as column (column.key)}
					<label
						class="flex min-h-9 items-center gap-2 px-1 text-sm text-slate-800 max-sm:min-h-11 max-sm:border-b max-sm:border-slate-100 max-sm:text-base"
					>
						<input
							type="checkbox"
							class="size-4 max-sm:size-5"
							checked={!hidden.includes(column.key)}
							onchange={(event) => setShown(column, event.currentTarget.checked)}
						/>
						<span
							>{column.label}{#if column.unit}<span class="text-slate-600"
									>&nbsp;({column.unit})</span
								>{/if}</span
						>
					</label>
				{/each}
				{#if hidden.length}
					<button
						type="button"
						class="btn btn-quiet mt-1 w-full text-sm text-blue-800"
						onclick={showAll}>Show all</button
					>
				{/if}
				{#if defaults.length && departed}
					<button
						type="button"
						class="btn btn-quiet mt-1 w-full text-sm text-blue-800"
						onclick={defaultFields}>Default fields</button
					>
				{/if}
			</div>
		</div>
	{/if}
	{#if canFilter}
		<label class="inline-flex min-h-11 items-center gap-2 text-sm text-slate-800 max-sm:basis-full">
			<input type="checkbox" class="size-4" bind:checked={flaggedOnly} />
			Flagged only ({flaggedCount} of {table.rows.length})
		</label>
	{/if}
</div>

<!-- A size container, so the lines under a row can be exactly as wide as the visible box. Given
	`labelledby`, a region by that name and a Tab stop only while it overflows (pumps-results-layout.md
	§9 S7, §5.7: scrollRegion measures both axes), positioned so the flag lines' hidden words
	(absolutely placed) scroll with it (§15 item 92). Its pointerdown and focusin only watch a press
	and a focus, to keep a focused control clear of the sticky cells (§9 S6, its review); its role
	is scrollRegion's, set while it overflows. -->
<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	bind:this={box}
	class={[
		'scroll-shadow-x @container max-h-[max(16rem,calc(100dvh-12rem))] max-w-full overflow-auto overscroll-x-contain rounded-lg border border-slate-200 max-sm:max-h-none max-sm:overflow-visible',
		labelledby && 'relative'
	]}
	onpointerdown={pressStart}
	onfocusin={keepClear}
	use:scrollRegion={labelledby}
>
	<!-- Explicit roles: below 640 px CSS lays the table out as a list (see the header comment). -->
	<!-- svelte-ignore a11y_no_redundant_roles -->
	<table role="table" class="min-w-full border-separate border-spacing-0 text-sm max-sm:block">
		<caption class="sr-only">{caption}</caption>
		<!-- svelte-ignore a11y_no_redundant_roles -->
		<thead role="rowgroup" class="max-sm:sr-only">
			<!-- svelte-ignore a11y_no_redundant_roles -->
			<tr bind:this={headRow} role="row" class="text-slate-700">
				<th
					bind:this={fixedHead}
					role="columnheader"
					scope="col"
					aria-sort={sort?.key === NAME_SORT_KEY ? sort.direction : undefined}
					class={[
						FIXED,
						'top-0 z-30 border-b bg-slate-50 px-1 py-1 text-left align-bottom font-medium'
					]}
				>
					{@render heading(NAME_SORT_KEY, first, undefined, false)}
				</th>
				{#if flat}
					<!-- The group column a sort adds (§9 S6b): not a sort of its own, since the groups,
						brought back by clearing the sort, are its order. -->
					<th
						role="columnheader"
						scope="col"
						class="sticky top-0 z-20 border-b border-slate-300 bg-slate-50 px-1 py-1 text-left align-bottom font-medium"
					>
						<span class="block px-1">{groupColumn}</span>
					</th>
				{/if}
				{#each visibleColumns as column (column.key)}
					<th
						role="columnheader"
						scope="col"
						aria-sort={sort?.key === column.key ? sort.direction : undefined}
						class={[
							'sticky top-0 z-20 border-b border-slate-300 bg-slate-50 px-1 py-1 align-bottom font-medium',
							column.numeric ? 'text-right' : 'text-left'
						]}
						style:min-width={heldWidth(column.key)}
					>
						{@render heading(
							column.key,
							column.label,
							column.unit,
							!!column.numeric,
							column.heading
						)}
					</th>
				{/each}
			</tr>
		</thead>
		{#if table.groups && !sort}
			<!-- Row groups in the table's own order (§9 S6b): a row group each, headed by its lines in
				one cell across the row, a rule above it but the first's; no fill, so the box's
				sideways shadow runs down its edge unbroken (§15 item 157), but a group out of date,
				amber whole (§5.3 Invalid and stale), on a phone its block. -->
			{#each blocks as block, g (block.group.key)}
				<!-- svelte-ignore a11y_no_redundant_roles -->
				<tbody
					role="rowgroup"
					class={['max-sm:block', block.group.stale && 'max-sm:bg-amber-50/60']}
				>
					<!-- svelte-ignore a11y_no_redundant_roles -->
					<tr role="row" class="max-sm:block">
						<th
							role="rowheader"
							scope="rowgroup"
							colspan={columns}
							class={[
								'px-0 pt-2 pb-1 text-left align-top font-normal max-sm:block',
								g > 0 && 'border-t border-slate-300',
								block.group.stale && 'bg-amber-50/60 max-sm:bg-transparent'
							]}
						>
							{#if groupHeading}{@render groupHeading(block.group)}{:else}<span
									class="sticky left-0 block w-[100cqw] px-2 font-medium wrap-break-word max-sm:static max-sm:w-auto"
									>{block.group.label}</span
								>{/if}
						</th>
					</tr>
					{#each block.rows as row, index (row.key)}
						{@render bodyRow(row, index, true, !!block.group.stale, false)}
					{/each}
				</tbody>
			{/each}
		{:else}
			<!-- svelte-ignore a11y_no_redundant_roles -->
			<tbody role="rowgroup" class="max-sm:block">
				{#each rows as row, index (rowKey(row))}
					{@const stale = !!groupOf.get(row.group ?? '')?.stale}
					{@render bodyRow(row, index, false, stale, stale)}
				{/each}
			</tbody>
		{/if}
	</table>
</div>
