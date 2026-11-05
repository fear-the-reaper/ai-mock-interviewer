<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../lib/supabase';
	import {
		ensureProfile,
		hasErrors,
		INVITE_ONLY_MESSAGE,
		isSignupDisabled,
		signupMetadata,
		validateSignup,
		type FieldErrors,
		type ProfileValues
	} from '../../lib/account';
	import ProfileFields from '../../lib/components/ProfileFields.svelte';
	import Spinner from '../../lib/components/Spinner.svelte';
	import PageHead from '../../lib/components/PageHead.svelte';
	import LegalLinks from '../../lib/components/LegalLinks.svelte';

	let mode: 'in' | 'up' = $state(page.url.searchParams.get('mode') === 'signup' ? 'up' : 'in');
	let profile: ProfileValues = $state({
		first_name: '',
		last_name: '',
		date_of_birth: '',
		country: ''
	});
	let email = $state('');
	let password = $state('');
	let errors: FieldErrors = $state({});
	let formError = $state('');
	let unconfirmed = $state(false);
	let busy = $state(false);

	const next = $derived(page.url.searchParams.get('next') ?? '/');
	const safeNext = $derived(next.startsWith('/') && !next.startsWith('//') ? next : '/');
	const resendHref = $derived(
		resolve('/signup/check-email') + '?email=' + encodeURIComponent(email.trim())
	);
	const forgotHref = $derived(
		resolve('/forgot-password') + (email.trim() ? '?email=' + encodeURIComponent(email.trim()) : '')
	);

	function switchMode(m: 'in' | 'up') {
		mode = m;
		errors = {};
		formError = '';
		unconfirmed = false;
	}

	async function afterSignIn() {
		const status = await ensureProfile(supabase());
		const target =
			status === 'missing'
				? resolve('/profile/complete') + '?next=' + encodeURIComponent(safeNext)
				: safeNext;
		// `target` is a same-origin path (resolve()d or validated above).
		// eslint-disable-next-line svelte/no-navigation-without-resolve
		await goto(target);
	}

	async function signIn() {
		errors = {};
		formError = '';
		unconfirmed = false;
		if (!email.trim()) errors.email = 'Enter your email address.';
		if (!password) errors.password = 'Enter your password.';
		if (hasErrors(errors)) return;
		busy = true;
		try {
			const res = await supabase().auth.signInWithPassword({ email: email.trim(), password });
			if (res.error) {
				if (/not confirmed/i.test(res.error.message)) {
					unconfirmed = true;
					formError = 'Confirm your email first. We can send the link again.';
				} else if (/invalid login/i.test(res.error.message)) {
					formError = 'Wrong email or password.';
				} else {
					formError = res.error.message;
				}
				return;
			}
			await afterSignIn();
		} finally {
			busy = false;
		}
	}

	async function signUp() {
		formError = '';
		errors = validateSignup({ ...profile, email, password });
		if (hasErrors(errors)) return;
		busy = true;
		try {
			const res = await supabase().auth.signUp({
				email: email.trim(),
				password,
				options: {
					data: signupMetadata(profile),
					emailRedirectTo: `${location.origin}${resolve('/auth/confirmed')}`
				}
			});
			if (res.error) {
				const m = res.error.message;
				if (isSignupDisabled(res.error)) formError = INVITE_ONLY_MESSAGE;
				else if (/registered|exists/i.test(m))
					errors = { email: 'An account with this email already exists.' };
				else if (/password/i.test(m)) errors = { password: m };
				else if (/email/i.test(m)) errors = { email: m };
				else formError = m;
				return;
			}
			if (res.data.session) {
				await afterSignIn(); // email confirmation is off: signed in already
				return;
			}
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			await goto(resolve('/signup/check-email') + '?email=' + encodeURIComponent(email.trim()));
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>{pageTitle(mode === 'in' ? 'Sign in' : 'Create account')}</title></svelte:head>

<PageHead
	title={mode === 'in' ? 'Sign in' : 'Create your account'}
	lede={mode === 'in'
		? 'Welcome back. Your interviews, reports and progress are where you left them.'
		: 'Your interviewer greets you by your first name; the rest stays private to your account.'}
/>

<section class="auth">
	<div class="tabs" role="tablist" aria-label="Account">
		<button
			type="button"
			role="tab"
			aria-selected={mode === 'in'}
			data-testid="tab-sign-in"
			onclick={() => switchMode('in')}>Sign in</button
		>
		<button
			type="button"
			role="tab"
			aria-selected={mode === 'up'}
			data-testid="tab-sign-up"
			onclick={() => switchMode('up')}>Create account</button
		>
	</div>

	<form
		novalidate
		onsubmit={(e) => {
			e.preventDefault();
			void (mode === 'in' ? signIn() : signUp());
		}}
	>
		{#if mode === 'up'}
			<ProfileFields bind:values={profile} {errors} />
		{/if}
		<label>
			<span>Email</span>
			<input
				type="email"
				autocomplete="email"
				bind:value={email}
				aria-invalid={!!errors.email}
				aria-describedby={errors.email ? 'err-email' : undefined}
				data-testid="email"
			/>
			{#if errors.email}<span class="field-error" id="err-email">{errors.email}</span>{/if}
		</label>
		<div class="field">
			<div class="field-head">
				<label for="password">Password</label>
				{#if mode === 'in'}
					<!-- `forgotHref` is resolve()d above; it carries the typed email along. -->
					<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
					<a class="forgot" href={forgotHref} data-testid="forgot-password">Forgot password?</a>
				{/if}
			</div>
			<input
				id="password"
				type="password"
				autocomplete={mode === 'in' ? 'current-password' : 'new-password'}
				bind:value={password}
				aria-invalid={!!errors.password}
				aria-describedby={errors.password ? 'err-password' : 'hint-password'}
				data-testid="password"
			/>
			{#if errors.password}
				<span class="field-error" id="err-password">{errors.password}</span>
			{:else if mode === 'up'}
				<span class="hint" id="hint-password">At least 8 characters.</span>
			{/if}
		</div>

		{#if formError}
			<p class="error" data-testid="auth-error" role="alert">
				{formError}
				{#if unconfirmed}
					<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
					<a href={resendHref}>Resend the link</a>
				{/if}
			</p>
		{/if}

		<button
			class="btn primary submit"
			type="submit"
			disabled={busy}
			aria-busy={busy}
			data-testid={mode === 'in' ? 'sign-in' : 'sign-up'}
		>
			{#if busy}<Spinner />{/if}
			{mode === 'in'
				? busy
					? 'Signing in…'
					: 'Sign in'
				: busy
					? 'Creating account…'
					: 'Create account'}
		</button>
	</form>
	{#if mode === 'up'}
		<LegalLinks agree="By creating an account" />
	{:else}
		<LegalLinks />
	{/if}
</section>

<style>
	.auth {
		display: flex;
		flex-direction: column;
		gap: 24px;
		margin-top: 28px;
	}
	.tabs {
		display: flex;
		gap: 20px;
		border-bottom: 1px solid var(--line);
	}
	.tabs button {
		height: 36px;
		padding: 0;
		border: 0;
		border-bottom: 2px solid transparent;
		margin-bottom: -1px;
		background: none;
		color: var(--sec);
		font-size: 14px;
		font-weight: 500;
	}
	.tabs button[aria-selected='true'] {
		color: var(--ink);
		border-bottom-color: var(--ink);
	}
	@media (hover: hover) and (pointer: fine) {
		.tabs button:hover {
			color: var(--ink);
		}
	}
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	label,
	.field {
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 13px;
		font-weight: 500;
	}
	.field-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 12px;
	}
	.forgot {
		font-weight: 400;
		color: var(--sec);
	}
	.field-error,
	.hint {
		font-weight: 400;
	}
	.submit {
		height: 40px;
		margin-top: 6px;
	}
	.error {
		margin: 0;
	}
</style>
