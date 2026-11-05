<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Forgot password (AMI-47): ask Supabase for a reset email. The answer always reads the same
	// whether or not an account exists; Resend waits RESEND_COOLDOWN_S after each send, and the
	// project's email rate limit gets a plain message (never Supabase's raw text).
	import { onDestroy } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../lib/supabase';
	import { isEmail } from '../../lib/account';
	import {
		RATE_LIMITED_MESSAGE,
		RESEND_COOLDOWN_S,
		SEND_FAILED_MESSAGE,
		SENT_MESSAGE,
		sendOutcome
	} from '../../lib/recovery';
	import Spinner from '../../lib/components/Spinner.svelte';
	import PageHead from '../../lib/components/PageHead.svelte';
	import LegalLinks from '../../lib/components/LegalLinks.svelte';

	let email = $state(page.url.searchParams.get('email') ?? '');
	let fieldError = $state('');
	let sent = $state(false);
	let error = $state('');
	let busy = $state(false);
	let wait = $state(0);
	let timer: ReturnType<typeof setInterval> | null = null;

	function startCooldown() {
		wait = RESEND_COOLDOWN_S;
		if (timer) clearInterval(timer);
		timer = setInterval(() => {
			wait -= 1;
			if (wait <= 0 && timer) {
				clearInterval(timer);
				timer = null;
			}
		}, 1000);
	}

	async function send() {
		if (busy || wait > 0) return;
		fieldError = '';
		error = '';
		if (!email.trim()) fieldError = 'Enter your email address.';
		else if (!isEmail(email)) fieldError = 'Enter a valid email address.';
		if (fieldError) return;
		busy = true;
		try {
			const res = await supabase().auth.resetPasswordForEmail(email.trim(), {
				redirectTo: `${location.origin}${resolve('/reset-password')}`
			});
			const outcome = sendOutcome(res.error as Parameters<typeof sendOutcome>[0]);
			if (outcome === 'sent') sent = true;
			else error = outcome === 'rate_limited' ? RATE_LIMITED_MESSAGE : SEND_FAILED_MESSAGE;
			if (outcome !== 'failed') startCooldown();
		} catch {
			error = SEND_FAILED_MESSAGE;
		} finally {
			busy = false;
		}
	}

	onDestroy(() => {
		if (timer) clearInterval(timer);
	});
</script>

<svelte:head><title>{pageTitle('Reset your password')}</title></svelte:head>

<PageHead
	title="Reset your password"
	lede="Enter the email you sign in with, and we’ll send you a link to choose a new password."
/>

<section class="forgot" data-testid="forgot-password">
	<form
		novalidate
		onsubmit={(e) => {
			e.preventDefault();
			void send();
		}}
	>
		<label>
			<span>Email</span>
			<input
				type="email"
				autocomplete="email"
				bind:value={email}
				aria-invalid={!!fieldError}
				aria-describedby={fieldError ? 'err-email' : undefined}
				data-testid="email"
			/>
			{#if fieldError}<span class="field-error" id="err-email">{fieldError}</span>{/if}
		</label>

		{#if sent && !error}
			<p class="sent" role="status" data-testid="reset-sent">{SENT_MESSAGE}</p>
		{/if}
		{#if error}<p class="error" role="alert" data-testid="reset-error">{error}</p>{/if}

		<button
			class="btn primary submit"
			type="submit"
			disabled={busy || wait > 0}
			aria-busy={busy}
			data-testid="send-reset"
		>
			{#if busy}<Spinner />{/if}
			{busy
				? 'Sending…'
				: sent
					? wait > 0
						? `Resend (${wait}s)`
						: 'Resend'
					: wait > 0
						? `Send reset link (${wait}s)`
						: 'Send reset link'}
		</button>
	</form>
	<a class="back" href={resolve('/login')} data-testid="back-to-sign-in">Back to sign in</a>
	<LegalLinks />
</section>

<style>
	.forgot {
		display: flex;
		flex-direction: column;
		gap: 24px;
		margin-top: 28px;
	}
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	label {
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 13px;
		font-weight: 500;
	}
	.field-error {
		font-weight: 400;
	}
	.sent {
		padding-left: 12px;
		border-left: 2px solid var(--up);
		font-size: 14px;
		line-height: 1.55;
	}
	.error {
		margin: 0;
	}
	.submit {
		height: 40px;
		margin-top: 6px;
	}
	.back {
		width: fit-content;
		font-size: 14px;
		color: var(--sec);
	}
</style>
