<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	import { onDestroy } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../../lib/supabase';
	import Spinner from '../../../lib/components/Spinner.svelte';
	import PageHead from '../../../lib/components/PageHead.svelte';

	const email = $derived(page.url.searchParams.get('email') ?? '');
	const COOLDOWN_S = 60;

	let busy = $state(false);
	let notice = $state('');
	let error = $state('');
	let wait = $state(0);
	let timer: ReturnType<typeof setInterval> | null = null;

	function startCooldown() {
		wait = COOLDOWN_S;
		if (timer) clearInterval(timer);
		timer = setInterval(() => {
			wait -= 1;
			if (wait <= 0 && timer) {
				clearInterval(timer);
				timer = null;
			}
		}, 1000);
	}

	async function resend() {
		if (!email || busy || wait > 0) return;
		busy = true;
		notice = '';
		error = '';
		try {
			const res = await supabase().auth.resend({
				type: 'signup',
				email,
				options: { emailRedirectTo: `${location.origin}${resolve('/auth/confirmed')}` }
			});
			if (res.error) {
				error = /rate|seconds|too many/i.test(res.error.message)
					? 'Please wait a little before asking for another email.'
					: res.error.message;
			} else {
				notice = 'Sent. Check your inbox (and spam folder).';
			}
			startCooldown();
		} finally {
			busy = false;
		}
	}

	onDestroy(() => {
		if (timer) clearInterval(timer);
	});
</script>

<svelte:head><title>{pageTitle('Check your email')}</title></svelte:head>

<PageHead title="Check your email" lede="One link stands between you and your first interview." />

<section class="done" data-testid="check-email">
	<p class="lead">
		{#if email}
			We sent a confirmation link to <strong data-testid="sent-to">{email}</strong>. Open it on this
			device to finish creating your account.
		{:else}
			We sent you a confirmation link. Open it on this device to finish creating your account.
		{/if}
	</p>
	{#if notice}<p class="note" role="status" data-testid="resend-notice">{notice}</p>{/if}
	{#if error}<p class="error" role="alert" data-testid="resend-error">{error}</p>{/if}
	<div class="actions">
		<button
			type="button"
			class="btn primary"
			disabled={!email || busy || wait > 0}
			aria-busy={busy}
			data-testid="resend"
			onclick={resend}
		>
			{#if busy}<Spinner />{/if}
			{busy ? 'Sending…' : wait > 0 ? `Resend email (${wait}s)` : 'Resend email'}
		</button>
		<a href={resolve('/login')} data-testid="back-to-sign-in">Back to sign in</a>
	</div>
</section>

<style>
	.done {
		display: flex;
		flex-direction: column;
		gap: 20px;
		margin-top: 24px;
	}
	.lead {
		font-size: 15px;
		line-height: 1.6;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px;
	}
	.actions a {
		font-size: 14px;
		color: var(--sec);
	}
</style>
