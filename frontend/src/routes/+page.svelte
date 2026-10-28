<script lang="ts">
	// Home: signed in, the app opens on Interviews; signed out, on sign-in.
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { authReady, session } from '../lib/auth';

	$effect(() => {
		if (!$authReady) return;
		void goto($session ? resolve('/interviews') : resolve('/login'), { replaceState: true });
	});
</script>

<svelte:head><title>Mock Interviewer</title></svelte:head>
