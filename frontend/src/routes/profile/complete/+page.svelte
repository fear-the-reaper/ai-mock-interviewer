<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	// One-time page for accounts created before full sign-up existed (docs/wave10-product.md §1).
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { supabase } from '../../../lib/supabase';
	import { requireAuth } from '../../../lib/guard';
	import {
		hasErrors,
		saveProfile,
		splitFullName,
		validateProfile,
		type FieldErrors,
		type ProfileValues
	} from '../../../lib/account';
	import ProfileFields from '../../../lib/components/ProfileFields.svelte';
	import Spinner from '../../../lib/components/Spinner.svelte';
	import PageHead from '../../../lib/components/PageHead.svelte';

	let values: ProfileValues = $state({
		first_name: '',
		last_name: '',
		date_of_birth: '',
		country: ''
	});
	let errors: FieldErrors = $state({});
	let formError = $state('');
	let busy = $state(false);
	let ready = $state(false);

	const next = $derived(page.url.searchParams.get('next') ?? '/');

	onMount(async () => {
		if (!(await requireAuth('/profile/complete'))) return;
		const { data } = await supabase().auth.getUser();
		const meta = (data.user?.user_metadata ?? {}) as Record<string, unknown>;
		const split = splitFullName(meta.full_name);
		values = {
			first_name: String(meta.first_name ?? split.first_name),
			last_name: String(meta.last_name ?? split.last_name),
			date_of_birth: String(meta.date_of_birth ?? ''),
			country: String(meta.country ?? '')
		};
		ready = true;
	});

	async function save() {
		formError = '';
		errors = validateProfile(values);
		if (hasErrors(errors)) return;
		busy = true;
		try {
			await saveProfile(supabase(), values);
			const target = next.startsWith('/') && !next.startsWith('//') ? next : resolve('/');
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			await goto(target);
		} catch (e) {
			formError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>{pageTitle('Complete your profile')}</title></svelte:head>

<PageHead
	title="Complete your profile"
	lede="Your interviewer greets you by your first name. We ask for this once."
/>

<section class="complete" data-testid="profile-complete">
	{#if ready}
		<form
			novalidate
			onsubmit={(e) => {
				e.preventDefault();
				void save();
			}}
		>
			<ProfileFields bind:values {errors} />
			{#if formError}<p class="error" role="alert" data-testid="form-error">{formError}</p>{/if}
			<button
				class="btn primary submit"
				type="submit"
				disabled={busy}
				aria-busy={busy}
				data-testid="save-profile"
			>
				{#if busy}<Spinner />{/if}
				{busy ? 'Saving…' : 'Save and continue'}
			</button>
		</form>
	{/if}
</section>

<style>
	.complete {
		margin-top: 24px;
	}
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.submit {
		height: 40px;
		margin-top: 6px;
	}
	.error {
		margin: 0;
	}
</style>
