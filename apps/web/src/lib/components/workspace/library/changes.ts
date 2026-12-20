/**
 * The project library's forms in a scenario (proposal library-scenarios.md §4): an entry's
 * allow-listed values (a pipe spec's inner diameter and roughness; a resistance entry's
 * coefficient, its kind, value and the bore a K is stated at) are the scenario's to change, edited
 * in the form's draft and saved as one undo step. Each of those fields shows, against the base
 * entry, whether the draft changes it ("Changed"), the base value and a Reset that puts the base
 * value back in the draft (Save then removes the change); every other field is locked.
 */
import type { PipeSpec, ResistanceSpec, UnitPreferences } from '$lib/api/types';
import type { FieldChange } from '$lib/components/ui/field-mode';
import { formatValue } from '$lib/utils/units';
import type { PipeSpecDraft, ResistanceDraft } from './drafts';

/** The fields of a pipe spec a scenario may change, by the form's names. */
export const SPEC_SCENARIO_FIELDS = ['innerDiameter', 'roughness'] as const;
/** The fields of a resistance entry's coefficient (one scenario value), by the form's names. */
export const ENTRY_SCENARIO_FIELDS = ['kind', 'value', 'referenceDiameter'] as const;

const LABELS: Record<string, string> = {
	innerDiameter: 'Inner diameter',
	roughness: 'Roughness',
	kind: 'Given as',
	value: 'Value',
	referenceDiameter: 'Stated at bore'
};

/** The draft's value of `field`, null for one not entered. */
const draftValue = (draft: object, field: string): unknown =>
	(draft as Record<string, unknown>)[field] ?? null;

/**
 * A pipe spec draft's FieldChange of `field` in a scenario against `base` (the base's entry):
 * `baseText` is the base value as the Scenarios manager shows it. Null for a field a scenario
 * cannot change.
 */
export function specDraftChange(
	draft: PipeSpecDraft,
	base: PipeSpec,
	field: string,
	baseText: string,
	update: (next: PipeSpecDraft) => void
): FieldChange | null {
	if (!(SPEC_SCENARIO_FIELDS as readonly string[]).includes(field)) return null;
	const key = field as (typeof SPEC_SCENARIO_FIELDS)[number];
	return {
		inScenario: true,
		changed: draftValue(draft, key) !== (base[key] ?? null),
		baseText,
		label: LABELS[key] as string,
		reset: () => {
			const next = { ...draft };
			if (base[key] == null) delete next[key];
			else next[key] = base[key];
			update(next);
		},
		setBy: []
	};
}

/** The base coefficient in a draft: its kind, value and a K's bore, the rest kept. */
function withBaseCoefficient(draft: ResistanceDraft, base: ResistanceSpec): ResistanceDraft {
	const next: ResistanceDraft = { ...draft, kind: base.kind, value: base.value };
	if (base.referenceDiameter == null) delete next.referenceDiameter;
	else next.referenceDiameter = base.referenceDiameter;
	return next;
}

/** "Cv 900", "K 0.3", "a bore of 90.0 mm", as the base entry gives the field. */
export function entryBaseText(base: ResistanceSpec, field: string, units: UnitPreferences): string {
	if (field === 'kind') return base.kind;
	if (field === 'value') return `${base.kind} ${formatValue(base.value, 'dimensionless', units)}`;
	return base.kind === 'K' && base.referenceDiameter != null
		? formatValue(base.referenceDiameter, 'diameter', units, 4)
		: `none (a ${base.kind} needs no bore)`;
}

/**
 * A resistance draft's FieldChange of `field` (kind, value or referenceDiameter) in a scenario
 * against `base`. The three are one value, the coefficient: a value of another kind than the
 * base's is changed with it, and Reset puts the field back alone while the kind is the base's,
 * the whole coefficient otherwise (a Kv's value against a Cv's means nothing).
 */
export function entryDraftChange(
	draft: ResistanceDraft,
	base: ResistanceSpec,
	field: string,
	units: UnitPreferences,
	update: (next: ResistanceDraft) => void
): FieldChange | null {
	if (!(ENTRY_SCENARIO_FIELDS as readonly string[]).includes(field)) return null;
	const kindChanged = draft.kind !== base.kind;
	const own = (key: 'value' | 'referenceDiameter') =>
		draftValue(draft, key) !== (base[key] ?? null);
	const changed = field === 'kind' ? kindChanged : kindChanged || own(field as 'value');
	return {
		inScenario: true,
		changed,
		baseText: entryBaseText(base, field, units),
		label: LABELS[field] as string,
		reset: () => {
			if (field === 'kind' || kindChanged) {
				update(withBaseCoefficient(draft, base));
				return;
			}
			const key = field as 'value' | 'referenceDiameter';
			const next = { ...draft };
			if (base[key] == null) delete next[key];
			else next[key] = base[key];
			update(next);
		},
		setBy: []
	};
}

/** The scenario fields' names in the base case's ws.fieldChange: which changes set each. */
export function entryChangeFields(field: string): readonly string[] {
	return field === 'value' ? ['value', 'coefficient'] : ['coefficient'];
}
