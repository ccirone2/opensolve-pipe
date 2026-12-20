/**
 * The Build form's disclosure says what it holds (docs/ui-guide.md, "Disclose without hiding"):
 * a reservoir's surface pressure is a core field, in sight, and with the ports the only thing
 * left to disclose, the disclosure is the Ports dropdown, not More. A type with other fields to
 * disclose keeps More, the ports inside it.
 */
import { render, screen, within } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import WorkspaceView from '$lib/components/workspace/Workspace.svelte';
import { TEST_LIBRARY } from '$lib/testing/library';
import { testWorkspace } from '$lib/testing/workspace';
import { gravityBranchExample } from '$lib/utils/examples';

function showing(id: string) {
	const project = gravityBranchExample();
	const ws = testWorkspace(project, {
		library: { getLibrary: () => Promise.resolve(TEST_LIBRARY) }
	});
	ws.nav.jumpTo(id);
	render(WorkspaceView, { workspace: ws });
	return { ws, project };
}

/** The Build form's one disclosure: the `<details>` its summary heads. */
function disclosure(): HTMLDetailsElement {
	const details = document.querySelector<HTMLDetailsElement>('section[aria-label="Build"] details');
	if (!details) throw new Error('no disclosure in the Build form');
	return details;
}

describe('FieldSections', () => {
	it('shows a reservoir’s surface pressure outside any disclosure, under Operation', async () => {
		showing('R1');
		const pressure = await screen.findByRole('textbox', { name: /^Surface pressure/ });
		expect(pressure.closest('details')).toBeNull();
		const operation = screen.getByRole('region', { name: 'Operation' });
		expect(within(operation).getByRole('textbox', { name: /^Liquid level/ })).toBeTruthy();
		expect(within(operation).getByRole('textbox', { name: /^Surface pressure/ })).toBe(pressure);
	});

	it('names a disclosure holding only the ports "Ports", with the ports’ own status', async () => {
		showing('R1');
		await screen.findByRole('textbox', { name: /^Surface pressure/ });
		const details = disclosure();
		const summary = details.querySelector('summary')!;
		expect(summary.textContent?.replace(/\s+/g, ' ').trim()).toBe('Ports: 1 port');
		expect(summary.textContent).not.toMatch(/More/);
		// The list's heading is for screen readers only, so the region keeps its name.
		const ports = within(details).getByRole('region', { name: 'Ports' });
		expect(ports.querySelector('h3')!.parentElement!.className).toMatch(/\bsr-only\b/);
		expect(within(ports).getAllByRole('listitem')).toHaveLength(1);
	});

	it('warns in the Ports summary, and opens it, when a port is not connected', async () => {
		const project = gravityBranchExample();
		project.connections = project.connections.filter(
			(c) => !('fromComponentId' in c) || (c.fromComponentId !== 'R1' && c.toComponentId !== 'R1')
		);
		const ws = testWorkspace(project, {
			library: { getLibrary: () => Promise.resolve(TEST_LIBRARY) }
		});
		ws.nav.jumpTo('R1');
		render(WorkspaceView, { workspace: ws });
		await screen.findByRole('textbox', { name: /^Surface pressure/ });
		const details = disclosure();
		const status = details.querySelector('summary span span')!;
		expect(status.textContent).toBe(': 1 port, 1 not connected');
		expect(status.className).toMatch(/text-amber-800/);
		expect(details.open).toBe(true);
	});

	it('keeps More, with the ports inside it, where other fields are disclosed too', async () => {
		showing('T1');
		await screen.findByRole('region', { name: 'Ports' });
		const summary = disclosure().querySelector('summary')!;
		expect(summary.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'More: Loss model (default), ports (3), about this model'
		);
		const ports = screen.getByRole('region', { name: 'Ports' });
		expect(ports.querySelector('h3')!.parentElement!.className).not.toMatch(/\bsr-only\b/);
	});
});
