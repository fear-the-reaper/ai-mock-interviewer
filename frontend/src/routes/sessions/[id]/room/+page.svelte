<script lang="ts">
	import { pageTitle } from '../../../../lib/brand';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import MeetingRoom from '../../../../lib/meet/MeetingRoom.svelte';

	const sessionId = $derived(page.params.id ?? '');
	const debug = $derived(page.url.searchParams.get('debug') === '1');
</script>

<svelte:head><title>{pageTitle('Interview room')}</title></svelte:head>

{#key sessionId}
	<MeetingRoom
		{sessionId}
		{debug}
		reportPath={resolve('/sessions/[id]/report', { id: sessionId })}
	/>
{/key}
