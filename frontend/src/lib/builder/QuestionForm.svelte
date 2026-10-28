<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { errorText } from '../api';
	import { cleanQuestion, LIMITS, validateQuestion } from '../builder';
	import type { QuestionInput } from '../library';
	import Spinner from '../components/Spinner.svelte';
	import TagInput from './TagInput.svelte';

	let {
		initial,
		knownTags,
		submitLabel = 'Save question',
		label = 'New question',
		note = '',
		autofocus = false,
		onSave,
		onCancel
	}: {
		initial: QuestionInput;
		knownTags: string[];
		submitLabel?: string;
		/** The question field's label: "New question" or "Edit question". */
		label?: string;
		/** A quiet line beside the buttons, e.g. "Saved to your question library too". */
		note?: string;
		/** Put the cursor in the question field when the form opens (inline add). */
		autofocus?: boolean;
		onSave: (q: QuestionInput) => Promise<void>;
		onCancel: () => void;
	} = $props();

	let questionField: HTMLTextAreaElement | undefined = $state();
	let pointsBox: HTMLDivElement | undefined = $state();
	const uid = `q-${Math.random().toString(36).slice(2, 8)}`;

	/** Enter in a key point adds the next one below it (up to the limit) and moves there. */
	async function nextPoint(e: KeyboardEvent, i: number) {
		if (e.key !== 'Enter') return;
		e.preventDefault();
		if (!draft.key_points[i]?.trim() || draft.key_points.length >= LIMITS.keyPoints) return;
		draft.key_points = [...draft.key_points.slice(0, i + 1), '', ...draft.key_points.slice(i + 1)];
		await tick();
		pointsBox?.querySelectorAll<HTMLInputElement>('input')[i + 1]?.focus();
	}
	$effect(() => {
		if (autofocus) questionField?.focus();
	});

	// Seeded once from `initial`; parents remount the form ({#key}) to load another question.
	let draft: QuestionInput = $state(
		untrack(() => ({
			question: initial.question,
			key_points: initial.key_points.length ? [...initial.key_points] : [''],
			tags: [...initial.tags]
		}))
	);
	let errors: ReturnType<typeof validateQuestion> = $state({});
	let formError = $state('');
	let busy = $state(false);

	async function save() {
		formError = '';
		errors = validateQuestion(draft);
		if (Object.keys(errors).length) return;
		busy = true;
		try {
			await onSave(cleanQuestion(draft));
		} catch (e) {
			formError = errorText(e);
		} finally {
			busy = false;
		}
	}
</script>

<!-- The keydown listener only catches Escape bubbling up from the form's own fields. -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<form
	class="qform"
	novalidate
	data-testid="question-form"
	onsubmit={(e) => {
		e.preventDefault();
		void save();
	}}
	onkeydown={(e) => {
		// Escape closes the form, unless a field used it (the tag suggestions close first).
		if (e.key === 'Escape' && !e.defaultPrevented) {
			e.preventDefault();
			onCancel();
		}
	}}
>
	<div class="field">
		<label class="field-label" for={`${uid}-text`}>{label}</label>
		<textarea
			id={`${uid}-text`}
			bind:this={questionField}
			rows="2"
			maxlength={LIMITS.question}
			placeholder="Write the question as the interviewer would ask it"
			bind:value={draft.question}
			aria-invalid={!!errors.question}
			data-testid="question-text"></textarea>
		{#if errors.question}<span class="field-error">{errors.question}</span>{/if}
	</div>

	<fieldset class="field">
		<legend class="field-label"
			>Key points <span class="private"
				>· what a strong answer covers; private, never shown or hinted to the candidate</span
			></legend
		>
		<div class="points" bind:this={pointsBox}>
			{#each draft.key_points, i (i)}
				<div class="point">
					<input
						type="text"
						maxlength={LIMITS.keyPoint}
						placeholder={i === draft.key_points.length - 1 ? 'Add a key point and press Enter' : ''}
						bind:value={draft.key_points[i]}
						onkeydown={(e) => nextPoint(e, i)}
						aria-label={`Key point ${i + 1}`}
						data-testid="key-point"
					/>
					<button
						type="button"
						class="btn icon"
						aria-label={`Remove key point ${i + 1}`}
						onclick={() => (draft.key_points = draft.key_points.filter((_point, j) => j !== i))}
						>✕</button
					>
				</div>
			{/each}
		</div>
		{#if draft.key_points.length < LIMITS.keyPoints}
			<button
				type="button"
				class="btn ghost sm add"
				onclick={() => (draft.key_points = [...draft.key_points, ''])}>+ Add key point</button
			>
		{/if}
		{#if errors.key_points}<span class="field-error">{errors.key_points}</span>{/if}
	</fieldset>

	<TagInput bind:tags={draft.tags} known={knownTags} inline />
	{#if errors.tags}<span class="field-error">{errors.tags}</span>{/if}

	{#if formError}<p class="error" role="alert">{formError}</p>{/if}
	<div class="actions">
		<button
			type="submit"
			class="btn primary"
			disabled={busy}
			aria-busy={busy}
			data-testid="save-question"
		>
			{#if busy}<Spinner />{/if}
			{busy ? 'Saving…' : submitLabel}
		</button>
		<button type="button" class="btn ghost" onclick={onCancel}>Cancel</button>
		{#if note}<span class="hint">{note}</span>{/if}
	</div>
</form>

<style>
	.qform {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.field {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
	}
	legend {
		padding: 0;
		margin-bottom: 6px;
	}
	.private {
		font-weight: 400;
		color: var(--ter);
	}
	textarea {
		width: 100%;
	}
	.points {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.point {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 28px;
		gap: 6px;
		align-items: center;
	}
	.point input {
		height: 32px;
		border-radius: 6px;
		font-size: 13px;
	}
	.add {
		align-self: flex-start;
		height: 26px;
		padding: 0 8px;
		font-size: 12px;
	}
	.field-error,
	.error {
		margin: 0;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	.actions .btn {
		height: 32px;
	}
</style>
