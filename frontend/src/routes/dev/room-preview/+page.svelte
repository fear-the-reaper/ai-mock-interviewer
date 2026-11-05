<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	// Dev-only: /dev/room-preview?state=prejoin|opening|speaking|listening|thinking|followup|
	//   feedback|cancelled|busy[&persona=<text>][&debug=1]. The real room with fake services; no
	//   network, no microphone. `persona` replaces Maya's (e.g. "Dr. Helen Okafor, …").
	import { page } from '$app/state';
	import MeetingRoom from '../../../lib/meet/MeetingRoom.svelte';
	import { previewServices, type PreviewState } from '../../../lib/meet/preview';

	const STATES: PreviewState[] = [
		'prejoin',
		'opening',
		'speaking',
		'listening',
		'thinking',
		'followup',
		'feedback',
		'cancelled',
		'busy'
	];
	const q = page.url.searchParams;
	const state: PreviewState = STATES.includes(q.get('state') as PreviewState)
		? (q.get('state') as PreviewState)
		: 'listening';
</script>

<svelte:head><title>{pageTitle(`Room preview · ${state}`)}</title></svelte:head>

<MeetingRoom
	sessionId="preview"
	reportPath="/"
	services={previewServices(state, q.get('persona')?.trim() || undefined)}
	autoJoin={state !== 'prejoin'}
	debug={q.get('debug') === '1'}
/>
