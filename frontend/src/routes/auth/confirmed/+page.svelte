<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	// Landing page of the confirmation email. supabase-js reads the tokens from the URL on start;
	// we wait for the session, create the profile row from the sign-up metadata, then go home.
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../../lib/supabase';
	import { ensureProfile } from '../../../lib/account';
	import Spinner from '../../../lib/components/Spinner.svelte';
	import PageHead from '../../../lib/components/PageHead.svelte';

	let error = $state('');

	function urlError(): string {
		const hash = new URLSearchParams(page.url.hash.replace(/^#/, ''));
		const q = page.url.searchParams;
		return hash.get('error_description') ?? q.get('error_description') ?? '';
	}

	async function waitForSession(ms: number) {
		const client = supabase();
		const first = await client.auth.getSession();
		if (first.data.session) return first.data.session;
		return new Promise((done) => {
			const t = setTimeout(() => {
				sub.data.subscription.unsubscribe();
				done(null);
			}, ms);
			const sub = client.auth.onAuthStateChange((_e, s) => {
				if (!s) return;
				clearTimeout(t);
				sub.data.subscription.unsubscribe();
				done(s);
			});
		});
	}

	onMount(async () => {
		const fromUrl = urlError();
		if (fromUrl) {
			error = fromUrl.replace(/\+/g, ' ');
			return;
		}
		const session = await waitForSession(8000);
		if (!session) {
			error = 'This link has expired or was already used. Sign in, or ask for a new link.';
			return;
		}
		const status = await ensureProfile(supabase());
		await goto(status === 'missing' ? resolve('/profile/complete') : resolve('/'));
	});
</script>

<svelte:head><title>{pageTitle('Confirming your email')}</title></svelte:head>

<section class="confirm" data-testid="auth-confirmed">
	{#if error}
		<PageHead title="We couldn’t confirm that link" />
		<p class="error" role="alert" data-testid="confirm-error">{error}</p>
		<a href={resolve('/login')}>Go to sign in</a>
	{:else}
		<PageHead title="Email confirmed" />
		<p role="status"><Spinner label="Signing you in" /> Signing you in…</p>
	{/if}
</section>

<style>
	.confirm {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	.confirm p {
		font-size: 15px;
	}
</style>
