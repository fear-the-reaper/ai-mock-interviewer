<script lang="ts">
	import { APP_NAME } from '../lib/brand';
	// Home: signed in, the app opens on Interviews; signed out, on sign-in. An invite or reset
	// link that lands here (the Site URL, as the default invite email does) goes on to
	// /reset-password with its parameters, so the user sets a password first (AMI-54).
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { authReady, session } from '../lib/auth';
	import { forwardedAuthLink } from '../lib/recovery';

	const link = forwardedAuthLink(page.url);

	$effect(() => {
		if (link !== null) {
			// a resolve()d path plus the link's own query and hash
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			void goto(resolve('/reset-password') + link, { replace: true });
			return;
		}
		if (!$authReady) return;
		void goto($session ? resolve('/interviews') : resolve('/login'), { replace: true });
	});
</script>

<svelte:head><title>{APP_NAME}</title></svelte:head>
