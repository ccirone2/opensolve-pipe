<!--
	A pump curve in the project's pump library (PRD §3.4): name, head points (at least 3), and
	optional efficiency and NPSHr curves (at least 2 points each), and the manufacturer's data the
	opt-in design checks read (allowable operating region, minimum flows, motor rating; D19). With no curve yet (`curve`
	undefined), the curve `curveId` is created once 3 complete head points are entered, and the
	pump is set to use it.
-->
<script lang="ts">
	import { untrack } from 'svelte';
	import type { Project, Pump, PumpCurve } from '$lib/api/types';
	import Icon from '$lib/components/ui/Icon.svelte';
	import NumberField from '$lib/components/ui/NumberField.svelte';
	import TextField from '$lib/components/ui/TextField.svelte';
	import { setPumpCurve, updateComponent } from '$lib/utils/edit';
	import { withOptional } from '$lib/utils/piping';
	import { schemaBounds, stringLimits } from '$lib/utils/schema-bounds';
	import { intersectBounds, pairBounds, schemaOrderedFields } from '$lib/utils/model-rules';
	import { useWorkspace } from '$lib/state/workspace.svelte';
	import PointsTable, { type Point } from '../PointsTable.svelte';

	interface Props {
		pump: Pump;
		/** The curve to edit; undefined to create curve `curveId`. */
		curve: PumpCurve | undefined;
		curveId: string;
		/** Called after a new curve was created. */
		oncreated?: () => void;
	}

	let { pump, curve, curveId, oncreated }: Props = $props();
	const ws = useWorkspace();
	let newName = $derived(`Pump curve ${curveId}`);
	let showEfficiency = $state(false);
	let showNpshr = $state(false);

	/** An allowable region with one end entered: kept here until the other is (the API needs both). */
	let regionDraft = $state<{ flowMin: number | null; flowMax: number | null }>({
		flowMin: null,
		flowMax: null
	});
	const region = $derived(
		curve?.allowableOperatingRegion || regionDraft.flowMin !== null || regionDraft.flowMax !== null
			? {
					flowMin: curve?.allowableOperatingRegion?.flowMin ?? regionDraft.flowMin,
					flowMax: curve?.allowableOperatingRegion?.flowMax ?? regionDraft.flowMax
				}
			: null
	);
	const regionError = $derived(
		region && (region.flowMin === null || region.flowMax === null)
			? 'Enter both ends of the allowable operating region.'
			: null
	);
	const regionErrorAt = (end: 'flowMin' | 'flowMax') =>
		regionError && region?.[end] === null ? regionError : null;
	/**
	 * An end's bounds: its own and the other end's, as stored or drafted (x-ordered-fields, read
	 * from the API's schema): an end out of order is refused by the field, which says why.
	 */
	const regionBounds = (end: 'flowMin' | 'flowMax') =>
		intersectBounds(
			schemaBounds('AllowableOperatingRegion', end),
			pairBounds(schemaOrderedFields('AllowableOperatingRegion'), region ?? {}, end)
		);
	/**
	 * The manufacturer data section starts open when the curve has some; then it is the user's
	 * (it never closes under them as they clear a value). The editor is keyed by pump and curve.
	 */
	let manufacturerOpen = $state(
		untrack(
			() =>
				!!(
					curve?.manufacturer ||
					curve?.model ||
					curve?.allowableOperatingRegion ||
					curve?.minimumContinuousStableFlow ||
					curve?.minimumThermalFlow ||
					curve?.motorRatedPower
				)
		)
	);

	function setRegion(end: 'flowMin' | 'flowMax', value: number | null): boolean {
		const next = {
			flowMin: region?.flowMin ?? null,
			flowMax: region?.flowMax ?? null,
			[end]: value
		};
		// Both ends: the fields' bounds (x-ordered-fields) have refused an end out of order.
		if (next.flowMin !== null && next.flowMax !== null) {
			regionDraft = { flowMin: null, flowMax: null };
			return save('change allowable operating region', (c) => ({
				...c,
				allowableOperatingRegion: { flowMin: next.flowMin!, flowMax: next.flowMax! }
			}));
		}
		regionDraft = next;
		if (curve?.allowableOperatingRegion)
			save('remove allowable operating region', (c) =>
				withOptional(c, 'allowableOperatingRegion', null)
			);
		return true;
	}

	type ManufacturerField = 'minimumContinuousStableFlow' | 'minimumThermalFlow' | 'motorRatedPower';
	function setManufacturer(field: ManufacturerField, value: number | null, label: string) {
		return save(label, (c) => withOptional(c, field, value));
	}

	const flowAxis = {
		label: 'Flow',
		category: 'flow' as const,
		bounds: schemaBounds('FlowHeadPoint', 'flow')
	};
	const nameLimits = stringLimits('PumpCurve', 'name');

	function save(label: string, change: (curve: PumpCurve) => PumpCurve): boolean {
		if (!curve) return false;
		const current = curve;
		return ws.edit((p) => setPumpCurve(p, change(structuredClone(current))), label);
	}

	function create(points: Point[]): boolean {
		const created: PumpCurve = {
			id: curveId,
			name: newName,
			points: points.map((p) => ({ flow: p.x, head: p.y }))
		};
		const ok = ws.edit(
			(p: Project) =>
				updateComponent(setPumpCurve(p, created), pump.id, (c) => ({ ...c, curveId }) as Pump),
			'add pump curve'
		);
		if (ok) oncreated?.();
		return ok;
	}
</script>

<div class={curve ? 'space-y-3' : 'space-y-3 rounded-lg border border-amber-300 bg-amber-50 p-3'}>
	{#if !curve}
		<p class="flex items-start gap-2 text-sm text-amber-900">
			<Icon name="alert" class="mt-0.5 size-4 shrink-0" />
			<span>
				This pump needs a curve. Enter at least 3 points of head against flow from the pump's data
				sheet (at rated speed); the curve is saved to the project's pump library as “{curveId}”.
			</span>
		</p>
		<TextField
			label="Curve name"
			value={newName}
			required
			maxlength={nameLimits.maxLength}
			onchange={(v) => {
				if (v) newName = v;
			}}
		/>
	{/if}
	<!-- One table, the new curve's and then the saved curve's: it stays mounted when its third
		point saves the curve, so the focus, a cell's "Converted from" note and the paste note stay
		with it (usability-entry.md §10 item 5). -->
	<PointsTable
		caption={curve ? 'Head curve (at rated speed)' : 'Head curve'}
		rows={curve ? curve.points.map((p) => ({ x: p.flow, y: p.head })) : []}
		x={flowAxis}
		y={{ label: 'Head', category: 'head', bounds: schemaBounds('FlowHeadPoint', 'head') }}
		units={ws.units}
		minRows={3}
		onchange={(rows) =>
			curve
				? save('edit pump curve', (c) => ({
						...c,
						points: rows.map((r) => ({ flow: r.x, head: r.y }))
					}))
				: create(rows)}
	/>
	{#if curve}
		<!-- The curve's name after its points: what identifies it comes last (build-density.md §5). -->
		<TextField
			label="Curve name"
			value={curve.name}
			required
			maxlength={nameLimits.maxLength}
			onchange={(v) => !!v && save('rename pump curve', (c) => ({ ...c, name: v }))}
		/>

		{#if curve.efficiencyCurve || showEfficiency}
			<div>
				<PointsTable
					caption="Efficiency curve (optional)"
					rows={(curve.efficiencyCurve ?? []).map((p) => ({ x: p.flow, y: p.efficiency }))}
					x={flowAxis}
					y={{
						label: 'Efficiency',
						category: 'fraction',
						bounds: schemaBounds('FlowEfficiencyPoint', 'efficiency')
					}}
					units={ws.units}
					minRows={2}
					onchange={(rows) =>
						save('edit efficiency curve', (c) => ({
							...c,
							efficiencyCurve: rows.map((r) => ({ flow: r.x, efficiency: r.y }))
						}))}
				/>
				{#if !ws.inScenario}<button
						type="button"
						class="btn btn-quiet mt-1 text-red-800"
						onclick={() => {
							showEfficiency = false;
							if (curve?.efficiencyCurve)
								save('remove efficiency curve', (c) => withOptional(c, 'efficiencyCurve', null));
						}}
					>
						<Icon name="trash" class="size-4" /> Remove efficiency curve
					</button>{/if}
			</div>
		{:else if !ws.inScenario}
			<button type="button" class="btn" onclick={() => (showEfficiency = true)}>
				<Icon name="plus" class="size-4" /> Add efficiency curve
			</button>
		{/if}

		{#if curve.npshrCurve || showNpshr}
			<div>
				<PointsTable
					caption="NPSH required (optional)"
					rows={(curve.npshrCurve ?? []).map((p) => ({ x: p.flow, y: p.npshr }))}
					x={flowAxis}
					y={{ label: 'NPSHr', category: 'head', bounds: schemaBounds('FlowNpshrPoint', 'npshr') }}
					units={ws.units}
					minRows={2}
					onchange={(rows) =>
						save('edit NPSHr curve', (c) => ({
							...c,
							npshrCurve: rows.map((r) => ({ flow: r.x, npshr: r.y }))
						}))}
				/>
				{#if !ws.inScenario}<button
						type="button"
						class="btn btn-quiet mt-1 text-red-800"
						onclick={() => {
							showNpshr = false;
							if (curve?.npshrCurve)
								save('remove NPSHr curve', (c) => withOptional(c, 'npshrCurve', null));
						}}
					>
						<Icon name="trash" class="size-4" /> Remove NPSHr curve
					</button>{/if}
			</div>
		{:else if !ws.inScenario}
			<button type="button" class="btn" onclick={() => (showNpshr = true)}>
				<Icon name="plus" class="size-4" /> Add NPSHr curve
			</button>
		{/if}
		<details class="group" bind:open={manufacturerOpen}>
			<summary class="flex min-h-ctl cursor-pointer items-center gap-2 text-sm font-medium">
				<span
					class="text-slate-500 transition-transform group-open:rotate-90 motion-reduce:transition-none"
					aria-hidden="true">▸</span
				>
				Manufacturer data (optional)<span class="font-normal text-slate-600"
					>: manufacturer, model, operating region, minimum flows, motor power</span
				>
			</summary>
			<div class="fields fields-pairs mb-2">
				<TextField
					label="Manufacturer"
					value={curve.manufacturer}
					maxlength={stringLimits('PumpCurve', 'manufacturer').maxLength}
					onchange={(v) => save('change pump manufacturer', (c) => ({ ...c, manufacturer: v }))}
				/>
				<TextField
					label="Model"
					value={curve.model}
					maxlength={stringLimits('PumpCurve', 'model').maxLength}
					onchange={(v) => save('change pump model', (c) => ({ ...c, model: v }))}
				/>
			</div>
			<p class="hint mb-2">
				From the pump's datasheet, at rated speed. Read only by the opt-in pump operating region
				check (Settings → Design checks); the solve does not use them.
			</p>
			<div class="grid gap-3 sm:grid-cols-2">
				<!-- Each end is given the other as stored or drafted (`partner`): a refusal against it
					goes when it changes, and the field, its focus and its "Converted from" note stay.
					Each was drawn again, keyed on the other end, which dropped the note
					(loose-ends.md §4 WEB-1) and, keyed without `?? null`, the focus
					(proposals/open-defects.md F4). -->
				<NumberField
					label="Allowable operating region, lowest flow"
					value={region?.flowMin}
					category="flow"
					units={ws.units}
					optional
					placeholder="Not given"
					bounds={regionBounds('flowMin')}
					partner={region?.flowMax}
					error={regionErrorAt('flowMin')}
					onchange={(v) => setRegion('flowMin', v)}
				/>
				<NumberField
					label="Allowable operating region, highest flow"
					value={region?.flowMax}
					category="flow"
					units={ws.units}
					optional
					placeholder="Not given"
					bounds={regionBounds('flowMax')}
					partner={region?.flowMin}
					error={regionErrorAt('flowMax')}
					onchange={(v) => setRegion('flowMax', v)}
				/>
				<NumberField
					label="Minimum continuous stable flow"
					value={curve.minimumContinuousStableFlow}
					category="flow"
					units={ws.units}
					optional
					placeholder="Not given"
					bounds={schemaBounds('PumpCurve', 'minimumContinuousStableFlow')}
					onchange={(v) =>
						setManufacturer('minimumContinuousStableFlow', v, 'change minimum stable flow')}
				/>
				<NumberField
					label="Minimum thermal flow"
					value={curve.minimumThermalFlow}
					category="flow"
					units={ws.units}
					optional
					placeholder="Not given"
					bounds={schemaBounds('PumpCurve', 'minimumThermalFlow')}
					onchange={(v) => setManufacturer('minimumThermalFlow', v, 'change minimum thermal flow')}
				/>
				<NumberField
					label="Motor rated power"
					value={curve.motorRatedPower}
					category="power"
					units={ws.units}
					optional
					placeholder="Not given"
					bounds={schemaBounds('PumpCurve', 'motorRatedPower')}
					onchange={(v) => setManufacturer('motorRatedPower', v, 'change motor rated power')}
				/>
			</div>
		</details>
		<p class="hint">
			Curves are fitted with a monotone piecewise cubic through the points. The NPSHr curve gives
			the NPSH margin and its ratio in the results.
		</p>
	{/if}
</div>
