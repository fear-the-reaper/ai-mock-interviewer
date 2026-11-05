<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Where the reset email's link lands (AMI-47). The link is read once, as the page is created
	// (before supabase-js clears it), turned into a recovery session, and then removed from the
	// address bar. Nothing here logs the URL, the code or the tokens.
	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../lib/supabase';
	import { ensureProfile, PASSWORD_MIN } from '../../lib/account';
	import {
		EXPIRED_MESSAGE,
		MISMATCH_MESSAGE,
		RECOVERY_KEY,
		establishRecovery,
		linkPurpose,
		passwordProblem,
		readRecoveryLink,
		updateFailure,
		type RecoveryAuth
	} from '../../lib/recovery';
	import Spinner from '../../lib/components/Spinner.svelte';
	import PageHead from '../../lib/components/PageHead.svelte';
	import LegalLinks from '../../lib/components/LegalLinks.svelte';

	/** How long "Password updated" shows before going on to the app. */
	const DONE_MS = 1200;

	const link = readRecoveryLink(page.url);
	// an invitation (invite-only sign-up, AMI-54) sets the account's first password
	const invite = linkPurpose(page.url) === 'invite';
	let phase: 'checking' | 'ready' | 'done' | 'expired' = $state('checking');
	let email = $state('');
	let password = $state('');
	let confirm = $state('');
	let show = $state(false);
	let problem = $state('');
	let busy = $state(false);
	let leave: ReturnType<typeof setTimeout> | null = null;

	const remembered = () => {
		try {
			return sessionStorage.getItem(RECOVERY_KEY);
		} catch {
			return null;
		}
	};
	const remember = (id: string | null) => {
		try {
			if (id) sessionStorage.setItem(RECOVERY_KEY, id);
			else sessionStorage.removeItem(RECOVERY_KEY);
		} catch {
			// private mode: a reload then asks for a new link
		}
	};

	onMount(async () => {
		const auth = supabase().auth;
		const userId = await establishRecovery(auth as unknown as RecoveryAuth, link, remembered());
		// a shallow replace: the address bar loses the link, the page stays as it is
		if (link.kind !== 'none')
			void goto(resolve('/reset-password'), { shallow: true, replace: true, state: {} });
		if (!userId) {
			remember(null);
			phase = 'expired';
			return;
		}
		remember(userId);
		const { data } = await auth.getSession();
		email = data.session?.user.email ?? '';
		phase = 'ready';
	});

	async function save() {
		problem = passwordProblem(password, confirm) ?? '';
		if (problem || busy) return;
		busy = true;
		try {
			const { error } = await supabase().auth.updateUser({ password });
			if (error) {
				const f = updateFailure(error as Parameters<typeof updateFailure>[0]);
				if ('expired' in f) {
					remember(null);
					phase = 'expired';
				} else problem = f.message;
				return;
			}
			remember(null);
			password = '';
			confirm = '';
			phase = 'done';
			const status = await ensureProfile(supabase()).catch(() => 'ok' as const);
			const target =
				status === 'missing'
					? resolve('/profile/complete') + '?next=' + encodeURIComponent(resolve('/interviews'))
					: resolve('/interviews');
			// `target` is resolve()d above; only a query string is appended.
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			leave = setTimeout(() => void goto(target), DONE_MS);
		} catch {
			problem = 'We couldn’t update your password. Try again.';
		} finally {
			busy = false;
		}
	}

	onDestroy(() => {
		if (leave) clearTimeout(leave);
	});
</script>

<svelte:head
	><title>{pageTitle(invite ? 'Set your password' : 'Choose a new password')}</title></svelte:head
>

{#if phase === 'expired'}
	<PageHead title="Link expired" />
	<section class="reset" data-testid="reset-expired">
		<p class="lead" role="alert">
			{EXPIRED_MESSAGE} Ask for a new one, and use the link in the newest email.
		</p>
		<div class="actions">
			<a class="btn primary" href={resolve('/forgot-password')} data-testid="send-new-link"
				>Send a new link</a
			>
			<a class="back" href={resolve('/login')}>Back to sign in</a>
		</div>
	</section>
{:else if phase === 'done'}
	<PageHead title={invite ? 'Password set' : 'Password updated'} />
	<section class="reset" data-testid="reset-done">
		<p class="lead" role="status">
			<Spinner label="Opening your interviews" /> You’re signed in. Taking you to your interviews…
		</p>
	</section>
{:else}
	<PageHead
		title={invite ? 'Set your password' : 'Choose a new password'}
		lede={invite
			? 'Welcome. Choose the password you’ll sign in with.'
			: 'Pick the password you’ll use the next time you sign in.'}
	/>
	<section class="reset" data-testid="reset-password">
		{#if phase === 'checking'}
			<p class="lead" role="status" data-testid="reset-checking">
				<Spinner label="Checking your link" /> Checking your link…
			</p>
		{:else}
			<form
				novalidate
				onsubmit={(e) => {
					e.preventDefault();
					void save();
				}}
			>
				<!-- for password managers: the account this password belongs to -->
				<input type="email" autocomplete="username" value={email} hidden readonly />
				<div class="field">
					<div class="field-head">
						<label for="new-password">New password</label>
						<button
							type="button"
							class="btn link sm show"
							aria-pressed={show}
							aria-controls="new-password confirm-password"
							data-testid="toggle-password"
							onclick={() => (show = !show)}>{show ? 'Hide' : 'Show'}</button
						>
					</div>
					<input
						id="new-password"
						type={show ? 'text' : 'password'}
						autocomplete="new-password"
						bind:value={password}
						aria-invalid={!!problem && problem !== MISMATCH_MESSAGE}
						aria-describedby="hint-new-password"
						data-testid="new-password"
					/>
					<span class="hint" id="hint-new-password">At least {PASSWORD_MIN} characters.</span>
				</div>
				<div class="field">
					<label for="confirm-password">Confirm new password</label>
					<input
						id="confirm-password"
						type={show ? 'text' : 'password'}
						autocomplete="new-password"
						bind:value={confirm}
						aria-invalid={problem === MISMATCH_MESSAGE}
						data-testid="confirm-password"
					/>
				</div>

				{#if problem}<p class="error" role="alert" data-testid="reset-problem">{problem}</p>{/if}

				<button
					class="btn primary submit"
					type="submit"
					disabled={busy}
					aria-busy={busy}
					data-testid="update-password"
				>
					{#if busy}<Spinner />{/if}
					{busy ? 'Updating…' : 'Update password'}
				</button>
				<LegalLinks agree="By continuing" />
			</form>
		{/if}
	</section>
{/if}

<style>
	.reset {
		display: flex;
		flex-direction: column;
		gap: 20px;
		margin-top: 28px;
	}
	.lead {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
		font-size: 15px;
		line-height: 1.6;
	}
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.field {
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 13px;
		font-weight: 500;
	}
	.field-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.show {
		height: auto;
		padding: 0;
		font-size: 13px;
	}
	.hint {
		font-weight: 400;
	}
	.error {
		margin: 0;
	}
	.submit {
		height: 40px;
		margin-top: 6px;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 16px;
	}
	.actions .btn {
		height: 40px;
		padding: 0 16px;
		text-decoration: none;
	}
	.back {
		font-size: 14px;
		color: var(--sec);
	}
</style>
