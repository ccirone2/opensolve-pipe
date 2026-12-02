<!--
	Summary of a solve, answers first (proposal ui-ux-refinement.md item 8): each pump's operating
	point and NPSH margin ratio, then the extremes a designer checks, each with where it is (a link
	to that element's results and trace) and a link to the table sorted on it: the lowest and highest
	static pressure (Nodes), the highest velocity (Links) and the smallest NPSH margin ratio (Pumps).
	The ratio, NPSHa ÷ NPSHr, stands in for the absolute margin, as in Results per pump (the owner's
	nit 4 and Q3, 2026-11-12: "Ratio everywhere"; docs/proposals/pumps-nits.md item 4): the extreme's
	value and its link move together, since the smallest margin and the smallest ratio can be two
	pumps'. A pump with no ratio that cavitates says so in its line, with its margin, and ranks below
	every ratio, its NPSHa ÷ NPSHr tending to −∞: the extreme names it with those words in place of a
	number, and the sorted table puts it first (review E-0-1, E-1-1); one with NPSHr 0 that does not
	cavitate gives its margin, and ranks above every ratio, or as 1 at a margin of exactly 0
	(npshRatioNote, npshRatioLimit; pumps-nits.md §11, leftover L1). The extreme is the first row of
	the table its link sorts (leftover L2), and so are the pressures and the highest velocity, a
	speed |v| as Links ranks it (the owner, 2026-11-25: "Use absolute value of velocity";
	proposals/open-defects.md S1). The properties and atmospheric pressure the solver used, with
	their sources, are one disclosure below (inputs, not answers). With design checks on (D19), a
	card counts them and lists the checks not met, with a link to the Checks view. Flags come before
	the views, in the Results pane. All values are from the solved state. A running pump at exactly
	zero flow adds the State column's words after its operating point, "(no flow: at its shutoff
	head)" (AT_SHUTOFF_DETAIL).
-->
<script lang="ts">
	import type { SolvedState } from '$lib/api/types';
	import { useWorkspace } from '$lib/state/workspace.svelte';
	import { componentById } from '$lib/utils/graph';
	import { portLabel } from '$lib/utils/labels';
	import { CHECK_TITLES, checkCounts, checkElement, checkText } from '$lib/utils/design-checks';
	import {
		AT_SHUTOFF_DETAIL,
		connectionName,
		fastestLink,
		flagsForElement,
		Formatter,
		highestPressureNode,
		lowestPressureNode,
		npshRatioNote,
		pumpStatusLabel,
		resultsProject,
		runsAtShutoff,
		smallestNpshMarginRatio,
		type ElementRef,
		type ResultsView,
		type SortDirection
	} from '$lib/utils/results';

	interface Props {
		solved: SolvedState;
		/** Show a view sorted by one column (the extremes' "sorted" links). */
		onsort?: (view: ResultsView, key: string, direction: SortDirection) => void;
		/** Show a view (the design checks card's link to the Checks view). */
		onview?: (view: ResultsView) => void;
	}

	let { solved, onsort, onview }: Props = $props();
	const ws = useWorkspace();
	const id = $props.id();
	const f = $derived(new Formatter(ws.displayUnits));

	const fluid = $derived(solved.fluid);
	// Each the first row of the table its link sorts (proposals/open-defects.md S1).
	const lowest = $derived(lowestPressureNode(solved, ws.labelsProject));
	const highest = $derived(highestPressureNode(solved, ws.labelsProject));
	const fastest = $derived(fastestLink(solved, ws.labelsProject));
	const npsh = $derived(smallestNpshMarginRatio(solved, ws.labelsProject));
	const checks = $derived(solved.designChecks ?? []);
	const failed = $derived(checks.filter((c) => c.outcome === 'fail'));
	/** Checks not met listed on the card before "All checks". */
	const SHOWN_FAILED = 3;
	const nameOf = (element: ElementRef) =>
		element.kind === 'connection'
			? connectionName(resultsProject(ws.labelsProject, solved), element.id)
			: (componentById(ws.project, element.id)?.name ?? element.id);
	const pumps = $derived(
		Object.entries(solved.pumpResults).map(([pumpId, result]) => ({
			element: { kind: 'component', id: pumpId } as ElementRef,
			name: componentById(ws.project, pumpId)?.name ?? pumpId,
			result,
			cue: npshRatioNote(result, f),
			/** A running pump at exactly zero flow, at its shutoff head: the State column's words. */
			atShutoff: runsAtShutoff(result.status, result.operatingFlow) ? ` ${AT_SHUTOFF_DETAIL}` : ''
		}))
	);

	const portName = (componentId: string, portId: string) =>
		`${portLabel(portId)} of ${componentById(ws.project, componentId)?.name ?? componentId}`;

	const properties = $derived(
		[
			{
				key: 'temperature',
				label: 'Temperature',
				value: fluid.temperature === null ? null : f.value(fluid.temperature, 'temperature')
			},
			{
				key: 'concentration',
				label: 'Concentration (mass)',
				value: fluid.concentration === null ? null : f.value(fluid.concentration, 'fraction')
			},
			{ key: 'density', label: 'Density', value: f.value(fluid.density, 'density') },
			{
				key: 'dynamicViscosity',
				label: 'Dynamic viscosity',
				value: f.value(fluid.dynamicViscosity, 'viscosity')
			},
			{
				key: 'vaporPressure',
				label: 'Vapor pressure',
				value:
					fluid.vaporPressure === null
						? 'Not available (no NPSH or vapor-pressure checks)'
						: f.value(fluid.vaporPressure, 'pressure', { absolute: true })
			}
		].filter((p) => p.value !== null)
	);
	const sources = $derived(
		properties.flatMap((p) => {
			const source = fluid.sources[p.key];
			return source ? [{ key: p.key, label: p.label, ...source }] : [];
		})
	);
	/** The fluid's line when closed: its temperature (and concentration). */
	const fluidLine = $derived(
		[
			fluid.temperature === null ? null : f.value(fluid.temperature, 'temperature'),
			fluid.concentration === null ? null : f.value(fluid.concentration, 'fraction')
		]
			.filter(Boolean)
			.join(' · ')
	);
</script>

<!-- A name may have no spaces: it wraps anywhere rather than widen the pane (open-defects.md W1.1). -->
{#snippet link(element: ElementRef, label: string)}
	<button
		type="button"
		class="min-h-11 min-w-0 text-left wrap-anywhere text-blue-800 underline underline-offset-2"
		onclick={() => ws.inspect(element)}>{label}</button
	>
{/snippet}

{#snippet sorted(view: ResultsView, key: string, direction: SortDirection, label: string)}
	{#if onsort}
		<button
			type="button"
			class="ml-auto min-h-11 text-right text-xs text-slate-700 underline underline-offset-2 hover:text-slate-900"
			onclick={() => onsort(view, key, direction)}>{label}</button
		>
	{/if}
{/snippet}

{#snippet extreme(label: string)}
	<dt class="text-slate-600">{label}</dt>
{/snippet}

<div class="space-y-4 text-sm">
	{#if pumps.length}
		<section class="card space-y-1 p-3" aria-labelledby="{id}-pumps">
			<h3 id="{id}-pumps" class="font-semibold">Pumps</h3>
			<ul class="space-y-1">
				{#each pumps as pump (pump.element.id)}
					<li class="flex flex-wrap items-center gap-x-2">
						{@render link(pump.element, pump.name)}
						<span class="text-slate-700">
							{#if pump.result.status === 'running'}
								{f.value(pump.result.operatingFlow, 'flow')} at {f.value(
									pump.result.operatingHead,
									'head'
								)}{pump.atShutoff}{#if pump.result.npshMarginRatio !== null && pump.result.npshMarginRatio !== undefined}&nbsp;·
									NPSH margin ratio {f.plain(pump.result.npshMarginRatio)}{:else if pump.cue}&nbsp;·
									{pump.cue}{/if}
							{:else}
								{pumpStatusLabel(pump.result, flagsForElement(solved.flags, pump.element))}
							{/if}
						</span>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	{#if checks.length}
		<section class="card space-y-1 p-3" aria-labelledby="{id}-checks">
			<div class="flex flex-wrap items-center gap-x-2">
				<h3 id="{id}-checks" class="font-semibold">Design checks</h3>
				<span class="text-slate-700">{checkCounts(checks)}</span>
				{#if onview}
					<button
						type="button"
						class="ml-auto min-h-11 text-right text-xs text-slate-700 underline underline-offset-2 hover:text-slate-900"
						onclick={() => onview('checks')}>All checks</button
					>
				{/if}
			</div>
			{#if failed.length}
				<ul class="space-y-1">
					{#each failed.slice(0, SHOWN_FAILED) as result, i (i)}
						{@const element = checkElement(result)}
						<li class="flex flex-wrap items-baseline gap-x-2">
							{#if element}{@render link(element, nameOf(element))}{/if}
							<span class="text-slate-700"
								>{CHECK_TITLES[result.check]}: {checkText(result, ws.displayUnits)}</span
							>
						</li>
					{/each}
				</ul>
				{#if failed.length > SHOWN_FAILED}
					<p class="text-xs text-slate-600">
						and {failed.length - SHOWN_FAILED} more not met
					</p>
				{/if}
			{/if}
		</section>
	{/if}

	{#if lowest || fastest || npsh}
		<section class="card space-y-1 p-3" aria-labelledby="{id}-extremes">
			<h3 id="{id}-extremes" class="font-semibold">Extremes</h3>
			<dl class="space-y-2">
				{#if lowest}
					<div>
						{@render extreme('Lowest static pressure')}
						<dd class="flex flex-wrap items-center gap-x-2">
							<span class="tabular-nums">
								{f.value(lowest.pressure, 'pressure', { gauge: true })}
								({f.value(lowest.absolutePressure, 'pressure', { absolute: true })})
							</span>
							{@render link(
								{ kind: 'component', id: lowest.componentId },
								portName(lowest.componentId, lowest.portId)
							)}
							{@render sorted('nodes', 'pressure', 'ascending', 'Nodes, lowest first')}
						</dd>
					</div>
				{/if}
				{#if highest && highest !== lowest}
					<div>
						{@render extreme('Highest static pressure')}
						<dd class="flex flex-wrap items-center gap-x-2">
							<span class="tabular-nums">
								{f.value(highest.pressure, 'pressure', { gauge: true })}
							</span>
							{@render link(
								{ kind: 'component', id: highest.componentId },
								portName(highest.componentId, highest.portId)
							)}
							{@render sorted('nodes', 'pressure', 'descending', 'Nodes, highest first')}
						</dd>
					</div>
				{/if}
				{#if fastest}
					<div>
						{@render extreme('Highest velocity')}
						<dd class="flex flex-wrap items-center gap-x-2">
							<span class="tabular-nums">{f.value(fastest.velocity, 'velocity')}</span>
							{@render link(
								{ kind: 'connection', id: fastest.id },
								connectionName(resultsProject(ws.labelsProject, solved), fastest.id)
							)}
							{@render sorted('links', 'velocity', 'descending', 'Links, highest first')}
						</dd>
					</div>
				{/if}
				{#if npsh}
					<div>
						{@render extreme('Smallest NPSH margin ratio')}
						<dd class="flex flex-wrap items-center gap-x-2">
							<span class="tabular-nums"
								>{npsh.ratio === null
									? npshRatioNote(solved.pumpResults[npsh.id]!, f)
									: f.plain(npsh.ratio)}</span
							>
							{@render link(
								{ kind: 'component', id: npsh.id },
								componentById(ws.project, npsh.id)?.name ?? npsh.id
							)}
							{#if pumps.length > 1}
								{@render sorted('pumps', 'npshMarginRatio', 'ascending', 'Pumps, smallest first')}
							{/if}
						</dd>
					</div>
				{/if}
			</dl>
		</section>
	{/if}

	<details class="card group p-3">
		<!-- At least 44 px tall, keeping the disclosure marker. -->
		<summary class="flex min-h-11 cursor-pointer list-none items-center gap-2">
			<span
				class="text-slate-500 transition-transform group-open:rotate-90 motion-reduce:transition-none"
				aria-hidden="true">▸</span
			>
			<h3 class="font-semibold">Fluid: {fluid.name}</h3>
			{#if fluidLine}<span class="text-slate-600">{fluidLine}</span>{/if}
		</summary>
		<dl class="mt-2 space-y-1">
			{#each properties as property (property.key)}
				{@const source = fluid.sources[property.key]}
				<div class="grid grid-cols-[minmax(0,9rem)_1fr] gap-x-3">
					<dt class="text-slate-600">{property.label}</dt>
					<dd>
						<span class="tabular-nums">{property.value}</span>
						{#if source}
							<span class="text-xs text-slate-600">
								({source.origin === 'user' ? 'entered' : 'library'})</span
							>
						{/if}
					</dd>
				</div>
			{/each}
			<div class="grid grid-cols-[minmax(0,9rem)_1fr] gap-x-3">
				<dt class="text-slate-600">Atmospheric pressure</dt>
				<dd class="tabular-nums">
					{f.value(solved.atmosphericPressure, 'pressure', { absolute: true })}
				</dd>
			</div>
		</dl>
		{#if sources.length}
			<details class="text-xs text-slate-700">
				<!-- 16 px line + 2 × 14 px padding: a 44 px target, keeping the disclosure marker. -->
				<summary class="cursor-pointer py-3.5 font-medium text-blue-800">
					Sources of the fluid properties
				</summary>
				<dl class="space-y-2 pb-1">
					{#each sources as source (source.key)}
						<div>
							<dt class="font-medium">
								{source.label} ({source.origin === 'user' ? 'entered by the user' : 'library'})
							</dt>
							<dd class="break-words">{source.citation}</dd>
						</div>
					{/each}
				</dl>
			</details>
		{/if}
	</details>
</div>
