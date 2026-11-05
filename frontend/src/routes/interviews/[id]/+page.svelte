<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	// An interview's page is its editor (docs/design/prototype/Editor.dc.html) with Start session.
	// Starter interviews are read-only: Duplicate to edit, or start one as it is.
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ApiError } from '../../../lib/api';
	import { requireAuth } from '../../../lib/guard';
	import {
		library,
		sessionBlocker,
		type InterviewDetail,
		type InterviewInput
	} from '../../../lib/library';
	import { nameProblem, saveFullName } from '../../../lib/profile';
	import InterviewBuilder from '../../../lib/builder/InterviewBuilder.svelte';
	import Spinner from '../../../lib/components/Spinner.svelte';
	import AskQuestions from '../../../lib/components/AskQuestions.svelte';
	import { interviewType } from '../../../lib/tags';

	const id = $derived(page.params.id ?? '');
	let interview = $state<InterviewDetail | null>(null);
	let loadError = $state('');
	let starting = $state(false);
	let startError = $state('');
	let needName = $state(false);
	let fullName = $state('');
	let busy = $state('');

	const nameError = $derived(needName ? nameProblem(fullName) : null);

	onMount(async () => {
		if (!(await requireAuth(`/interviews/${id}`))) return;
		try {
			interview = await library.getInterview(id);
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
		}
	});

	async function save(i: InterviewInput) {
		if (!interview) return;
		const row = await library.updateInterview(interview.id, i);
		interview = { ...interview, ...row };
	}

	/** Saves unsaved edits first, then opens Before you start. */
	async function start(dirty: boolean, saveFirst: () => Promise<boolean>) {
		if (!interview) return;
		startError = '';
		if (dirty && !interview.shared && !(await saveFirst())) return;
		starting = true;
		try {
			if (needName) {
				await saveFullName(fullName);
				needName = false;
			}
			const s = await library.startSession(interview.id);
			await goto(resolve('/sessions/[id]/room', { id: s.id }));
		} catch (e) {
			const blocker = sessionBlocker(e);
			if (blocker === 'profile_required') {
				const target =
					resolve('/profile/complete') + '?next=' + encodeURIComponent(`/interviews/${id}`);
				// eslint-disable-next-line svelte/no-navigation-without-resolve
				await goto(target);
			} else if (blocker === 'name_required') {
				needName = true;
				startError = 'Add your full name to start. The interviewer greets you by it.';
			} else {
				startError = e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e);
			}
		} finally {
			starting = false;
		}
	}

	async function duplicate() {
		if (!interview) return;
		busy = 'duplicate';
		try {
			const copy = await library.createInterview({
				title: `${interview.title} (copy)`.slice(0, 120),
				interviewer_persona: interview.interviewer_persona,
				question_ids: [...interview.question_ids],
				rubric_id: interview.rubric_id,
				tags: [...interview.tags]
			});
			await goto(resolve('/interviews/[id]', { id: String(copy.id) }));
		} catch (e) {
			startError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			busy = '';
		}
	}

	async function remove() {
		if (!interview || !confirm('Delete this interview? Your past attempts and reports are kept.'))
			return;
		busy = 'delete';
		try {
			await library.deleteInterview(interview.id);
			await goto(resolve('/interviews'));
		} catch (e) {
			startError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			busy = '';
		}
	}
</script>

<svelte:head><title>{pageTitle(interview?.title ?? 'Interview')}</title></svelte:head>

<div class="page narrow">
	{#if loadError}
		<p class="error">{loadError}</p>
	{:else if !interview}
		<p class="note">Loading…</p>
	{:else}
		<div data-testid="interview-page">
			{#key interview.id}
				<InterviewBuilder
					initial={interview}
					readonly={interview.shared}
					notice={interview.shared
						? 'Starter interviews can’t be changed. Duplicate it to make your own copy, or start it as it is.'
						: ''}
					onSave={save}
				>
					{#snippet actions({ dirty, save: saveFirst })}
						{#if interview?.shared}
							<span data-testid="starter-badge" class="starter">Starter</span>
							<button
								type="button"
								class="btn"
								onclick={duplicate}
								disabled={!!busy}
								data-testid="duplicate"
								>{#if busy === 'duplicate'}<Spinner />{/if}Duplicate to edit</button
							>
						{/if}
						<button
							type="button"
							class="btn"
							class:primary={interview?.shared}
							disabled={starting || !!nameError}
							aria-busy={starting}
							onclick={() => start(dirty, saveFirst)}
							data-testid="start-session"
							>{#if starting}<Spinner />{/if}{starting
								? 'Preparing your interviewer…'
								: 'Start session'}</button
						>
					{/snippet}
					{#snippet footer()}
						{#if needName || startError}
							<div class="start-issue">
								{#if needName}
									<label>
										<span class="field-label">Your full name</span>
										<input
											type="text"
											autocomplete="name"
											maxlength="60"
											bind:value={fullName}
											data-testid="profile-name"
										/>
									</label>
								{/if}
								{#if startError}<p class="error" role="alert" data-testid="form-error">
										{startError}
									</p>{/if}
							</div>
						{/if}
						{#if !interview?.shared}
							<div class="danger-row">
								<button
									type="button"
									class="btn danger"
									onclick={remove}
									disabled={!!busy}
									data-testid="delete-button"
									>{#if busy === 'delete'}<Spinner />{/if}Delete interview</button
								>
							</div>
						{/if}
					{/snippet}
				</InterviewBuilder>
				<!-- AMI-64: questions the candidate could ask, for an interview with a type tag -->
				{@const askType = interviewType(interview.tags)}
				{#if askType}
					<div class="ask-wrap"><AskQuestions type={askType} /></div>
				{/if}
			{/key}
		</div>
	{/if}
</div>

<style>
	.ask-wrap {
		margin-top: 32px;
	}
	.start-issue {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 16px 0;
		border-top: 1px solid var(--line);
	}
	.start-issue label {
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 320px;
	}
	.danger-row {
		display: flex;
		justify-content: flex-end;
		padding-top: 8px;
	}
</style>
