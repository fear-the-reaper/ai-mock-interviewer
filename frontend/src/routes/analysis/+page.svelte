<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Analysis (was History): opens the latest report, which carries the progress across attempts.
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { requireAuth } from '../../lib/guard';
	import { library } from '../../lib/library';
	import { errorText } from '../../lib/api';
	import PageHead from '../../lib/components/PageHead.svelte';

	let phase: 'loading' | 'empty' | 'error' = $state('loading');
	let error = $state('');

	onMount(async () => {
		if (!(await requireAuth('/analysis'))) return;
		try {
			const rows = await library.listSessions({ limit: 20 });
			const latest = rows.find((r) => r.status === 'COMPLETE');
			if (latest) {
				await goto(resolve('/sessions/[id]/report', { id: latest.id }), { replaceState: true });
				return;
			}
			phase = 'empty';
		} catch (e) {
			error = errorText(e);
			phase = 'error';
		}
	});
</script>

<svelte:head><title>{pageTitle('Analysis')}</title></svelte:head>

<div class="page">
	<PageHead title="Analysis" lede="Your latest report and how your scores move across attempts." />
	{#if phase === 'loading'}
		<p class="note">Opening your latest report…</p>
	{:else if phase === 'empty'}
		<p class="note" data-testid="analysis-empty">
			No reports yet. Finish an interview and its report opens here.
			<a href={resolve('/interviews')}>Pick an interview</a>
		</p>
	{:else}
		<p class="error" role="alert">Couldn’t load your sessions: {error}</p>
	{/if}
</div>
