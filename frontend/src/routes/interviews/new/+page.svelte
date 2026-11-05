<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { requireAuth } from '../../../lib/guard';
	import { library, type InterviewInput } from '../../../lib/library';
	import InterviewBuilder from '../../../lib/builder/InterviewBuilder.svelte';

	let ready = $state(false);
	onMount(async () => {
		ready = await requireAuth('/interviews/new');
	});

	async function save(i: InterviewInput) {
		const row = await library.createInterview(i);
		await goto(resolve('/interviews/[id]', { id: String(row.id) }));
	}
</script>

<svelte:head><title>{pageTitle('New interview')}</title></svelte:head>

<div class="page narrow">
	{#if ready}
		<InterviewBuilder submitLabel="Create interview" onSave={save} />
	{/if}
</div>
