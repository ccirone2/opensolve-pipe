<!--
	Nominal pipe size (stored in m: NPS in inches × 0.0254). With library sizes it is a list of
	NPS designations; without them (library unavailable) the NPS is typed in inches.
-->
<script lang="ts">
	import type { UnitPreferences } from '$lib/api/types';
	import type { FieldChange } from '$lib/components/ui/field-mode';
	import NumberField from '$lib/components/ui/NumberField.svelte';
	import SelectField from '$lib/components/ui/SelectField.svelte';
	import { npsLabel, sameSize } from '$lib/utils/labels';
	import { schemaBounds } from '$lib/utils/schema-bounds';

	interface Props {
		label: string;
		value: number | null | undefined;
		sizes: readonly { nominalSize: number; nps: string }[];
		units: UnitPreferences;
		hint?: string;
		/** Static explanation: shown while the field has focus (and with the pane's help on). */
		help?: string;
		onchange: (nominalSize: number) => boolean | void;
		/** Part of a scenario value (a pipe's size and material): editable in a scenario. */
		change?: FieldChange | null;
		/** Ids of other elements that describe the input, e.g. its group's change note. */
		describedby?: string;
	}

	let {
		label,
		value,
		sizes,
		units,
		hint,
		help,
		onchange,
		change = null,
		describedby
	}: Props = $props();

	const current = $derived(
		value == null ? undefined : sizes.find((s) => sameSize(s.nominalSize, value))
	);
	const options = $derived([
		...(value != null && !current
			? [{ value: String(value), label: `${npsLabel(value)} (not in the library list)` }]
			: []),
		...sizes.map((s) => ({ value: String(s.nominalSize), label: `NPS ${s.nps}` }))
	]);
	const selected = $derived(current ? String(current.nominalSize) : String(value ?? ''));
	/**
	 * Why the size is typed: the size list needs the pipe library. A field with help of its own (a
	 * port's size, repeated under every port) says it in its help, not as a note under each.
	 */
	const TYPED_NOTE =
		'Nominal pipe size designation in inches (the size list needs the pipe library).';
	// NPS is a designation in inches whatever the display units.
	const inches = $derived({ ...units, diameter: 'in' as const });
</script>

{#if sizes.length}
	<SelectField
		{label}
		value={selected}
		{options}
		{hint}
		{help}
		{change}
		changeNote={false}
		{describedby}
		onchange={(v) => {
			const size = Number(v);
			if (Number.isFinite(size) && size > 0) onchange(size);
		}}
	/>
{:else}
	<NumberField
		label="{label} (NPS)"
		{value}
		category="diameter"
		units={inches}
		ownUnitOnly
		bounds={schemaBounds('PipeDefinition', 'nominalSize')}
		hint={hint ?? (help ? undefined : TYPED_NOTE)}
		help={help && !hint ? `${help} ${TYPED_NOTE}` : help}
		{change}
		changeNote={false}
		{describedby}
		onchange={(v) => v !== null && onchange(v)}
	/>
{/if}
