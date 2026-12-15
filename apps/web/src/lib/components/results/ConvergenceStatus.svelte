<!--
	Status of a solve: converged or not, the solver's message (with names and display units),
	iterations, compute time and the calculation-method version. A converged solve is one quiet
	line, so the results start near the top; one that did not converge is a red card. When the
	solve did not converge,
	the convergence report: where the iteration diverged, the elements whose laws gave a value that
	is not a finite number (the NOT_CONVERGED flag's nonFiniteLawAt, CLAUDE.md D7), or, with every
	law finite, whose energy balance was not (nonFiniteBalanceAt); where a Newton step's matrix was
	singular, the elements whose weight was lost in rounding (singularStepAt; method 1.6.2), each
	under words of its own, with a hint under a valve listed there to close it by its status
	(proposal loose-ends.md SB-1); then the other elements its message names (e.g. an assigned-flow node
	that no reservoir or reference node reaches, and what closes it off, or the reservoir that fixes
	the head an energy balance overflows from), with the components the convergence report names
	as the cause, which the message names too (oscillatingComponents; proposals/solver-limits.md §3
	D1), each once: components and pipe connections (by their piping, "Tank → Pump"), each a link;
	then where the largest continuity and energy errors are.
-->
<script lang="ts">
	import type { Component, SolveResponse } from '$lib/api/types';
	import Icon from '$lib/components/ui/Icon.svelte';
	import { useWorkspace } from '$lib/state/workspace.svelte';
	import {
		namedElements,
		nonFiniteBalanceIds,
		nonFiniteLawIds,
		readableText,
		singularStepIds
	} from '$lib/utils/flag-text';
	import { componentById, connectionById } from '$lib/utils/graph';
	import {
		CHECK_STATUS_LABELS,
		CONTROL_STATUS_LABELS,
		ISOLATION_STATUS_LABELS,
		portLabel
	} from '$lib/utils/labels';
	import { connectionName, Formatter, type ElementRef } from '$lib/utils/results';

	let { response }: { response: SolveResponse } = $props();
	const ws = useWorkspace();
	const id = $props.id();

	const solved = $derived(response.solvedState);
	const report = $derived(solved.convergence);
	const converged = $derived(response.success && solved.converged);
	const f = $derived(new Formatter(ws.units));

	/** A residual location or an element the message names: "T1:run_inlet" (a port), a connection
	 * or a component. */
	function locate(elementId: string | null): { label: string; element: ElementRef | null } | null {
		if (!elementId) return null;
		const [componentId = '', portId] = elementId.split(':');
		if (portId !== undefined) {
			const component = componentById(ws.project, componentId);
			return {
				label: `${portLabel(portId)} of ${component?.name ?? componentId}`,
				element: component ? { kind: 'component', id: componentId } : null
			};
		}
		if (connectionById(ws.project, elementId)) {
			return {
				label: connectionName(ws.project, elementId),
				element: { kind: 'connection', id: elementId }
			};
		}
		const component = componentById(ws.project, elementId);
		return component
			? { label: component.name, element: { kind: 'component', id: elementId } }
			: { label: elementId, element: null };
	}

	/** The solver's converged message when it only repeats the iteration counts shown above. */
	const repeatsCounts = $derived(
		/^converged: \d+ Newton iterations in \d+ outer iteration\(s\)\.?$/.test(report.message)
	);

	/** The message with names and display units. */
	const message = $derived(readableText(report.message, ws.project, ws.units));
	const notConverged = $derived(
		converged ? undefined : solved.flags.find((f) => f.code === 'NOT_CONVERGED')
	);
	/** Where the iteration diverged: the elements whose laws gave a value that is not a finite
	 * number, in link order (the NOT_CONVERGED flag's details; the message names them too). */
	const nonFinite = $derived(nonFiniteLawIds(notConverged));
	/** Where it diverged with every law finite: the elements whose energy balance was not. */
	const balances = $derived(nonFiniteBalanceIds(notConverged));
	/** Where the Newton step's matrix was singular: the elements whose weight was lost. */
	const lostWeights = $derived(singularStepIds(notConverged));
	/** The status that closes `valve`, as the Build panel names it. */
	function closedStatus(valve: Extract<Component, { type: 'valve' }>): string {
		switch (valve.valveType) {
			case 'check':
			case 'stop_check':
				return CHECK_STATUS_LABELS.locked_closed;
			case 'prv':
			case 'psv':
			case 'fcv':
				return CONTROL_STATUS_LABELS.failed_closed;
			default:
				return ISOLATION_STATUS_LABELS.isolated;
		}
	}
	/** The valves among them, each with its closed status: a valve given a loss so large that
	 * rounding loses it, to close it, leaves the network beyond it without a head in the Newton
	 * step, where its closed status solves it exactly (proposal loose-ends.md SB-1, option 2). */
	const closableValves = $derived(
		lostWeights.flatMap((elementId) => {
			const component = componentById(ws.project, elementId);
			return component?.type === 'valve'
				? [{ id: elementId, name: component.name, status: closedStatus(component) }]
				: [];
		})
	);
	/** The elements listed under words of their own above the message's other names. */
	const listed = $derived([...nonFinite, ...balances, ...lostWeights]);
	/** The other components and pipe connections the message names, as links, each once: the ids it
	 * quotes, then the convergence report's oscillatingComponents. Those are the controls and
	 * branches the message names as the cause, at every exit: statuses that oscillate or still
	 * change at the outer limit, active controls whose fallbacks the status rules return from (a
	 * solve still converging among them), controls over-controlled or alone feeding assigned flows
	 * they cannot pass. The message names each of them, in lists it does not always quote
	 * ("(control valves: V)"), and only some of them switched state, so they are listed with its
	 * other names under no cause of their own (proposals/solver-limits.md §3 D1). */
	const named = $derived(
		converged
			? []
			: [
					...new Set([
						...namedElements(report.message, ws.project).map((e) => e.id),
						...report.oscillatingComponents
					])
				].filter((elementId) => !listed.includes(elementId))
	);

	const time = $derived(
		response.computeTime < 0.01 ? '< 0.01 s' : `${response.computeTime.toFixed(2)} s`
	);
</script>

{#snippet link(where: { label: string; element: ElementRef | null })}
	{#if where.element}
		{@const target = where.element}
		<button
			type="button"
			class="inline-flex min-h-11 items-center rounded px-1 text-left text-blue-800 underline underline-offset-2 hover:bg-white/60"
			onclick={() => ws.inspect(target)}>{where.label}</button
		>
	{:else}
		<span class="inline-flex min-h-11 items-center px-1">{where.label}</span>
	{/if}
{/snippet}

{#snippet residual(label: string, value: string, elementId: string | null)}
	{@const where = locate(elementId)}
	<li>
		<span class="block pt-1">{label}: {value}{where ? ', at' : ''}</span>
		{#if where}
			<span class="block">{@render link(where)}</span>
		{/if}
	</li>
{/snippet}

<section
	class={['space-y-1', converged ? 'px-1' : 'rounded-lg border border-red-300 bg-red-50 p-3']}
	aria-labelledby="{id}-title"
>
	<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
		<h3 id="{id}-title" class="flex items-center gap-2 self-center font-semibold">
			{#if converged}
				<Icon name="check" class="size-5 text-green-700" /> Converged
			{:else}
				<Icon name="alert" class="size-5 text-red-700" /> Did not converge
			{/if}
		</h3>
		<p class="text-sm text-slate-600">
			{report.innerIterations} iterations ({report.outerIterations} outer) · {time} · method
			{solved.methodVersion}
		</p>
	</div>
	{#if !converged || !repeatsCounts}
		<p class={converged ? 'text-xs text-slate-600' : 'text-sm text-slate-800'}>{message}</p>
	{/if}
	{#if !converged}
		<p class="text-sm font-medium text-red-900">
			The values below are from the last iteration. They are not a solution of the network: do not
			use them. Check the inputs near the places listed here, then solve again.
		</p>
		<ul class="list-disc space-y-1 pl-5 text-sm text-red-950">
			{#if nonFinite.length}
				<li>
					<span class="block pt-1"
						>Not a finite number in the {nonFinite.length === 1 ? 'law' : 'laws'} of:</span
					>
					<ul class="space-y-0">
						{#each nonFinite as elementId (elementId)}
							<li>{@render link(locate(elementId) ?? { label: elementId, element: null })}</li>
						{/each}
					</ul>
				</li>
			{/if}
			{#if balances.length}
				<li>
					<span class="block pt-1"
						>Not a finite number in the energy {balances.length === 1 ? 'balance' : 'balances'} of:</span
					>
					<ul class="space-y-0">
						{#each balances as elementId (elementId)}
							<li>{@render link(locate(elementId) ?? { label: elementId, element: null })}</li>
						{/each}
					</ul>
				</li>
			{/if}
			{#if lostWeights.length}
				<li>
					<span class="block pt-1">Lost in rounding in the Newton step:</span>
					<ul class="space-y-0">
						{#each lostWeights as elementId (elementId)}
							<li>{@render link(locate(elementId) ?? { label: elementId, element: null })}</li>
						{/each}
					</ul>
					{#each closableValves as valve (valve.id)}
						<p class="pt-1">
							If “{valve.name}” is meant to be closed, set its status to “{valve.status}” rather
							than giving it a very small Cv or Kv: a closed valve is solved exactly, where a loss
							this large is lost in rounding.
						</p>
					{/each}
				</li>
			{/if}
			{#if named.length}
				<li>
					<span class="block pt-1"
						>{listed.length ? 'Also named in the message:' : 'Named in the message:'}</span
					>
					<ul class="space-y-0">
						{#each named as elementId (elementId)}
							<li>{@render link(locate(elementId) ?? { label: elementId, element: null })}</li>
						{/each}
					</ul>
				</li>
			{/if}
			{@render residual(
				'Largest continuity error',
				f.value(report.maxContinuityResidual.value, 'flow'),
				report.maxContinuityResidual.elementId
			)}
			{@render residual(
				'Largest energy error',
				f.value(report.maxEnergyResidual.value, 'head'),
				report.maxEnergyResidual.elementId
			)}
		</ul>
	{/if}
</section>
