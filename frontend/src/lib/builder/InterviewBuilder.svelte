<script lang="ts">
	// Edit interview (docs/design/prototype/Editor.dc.html): the title, rubric and tags, the
	// interviewer persona, then the questions in the order they are asked. Questions come from the
	// library ("Add from library") or are written here ("Add a new question", saved to the library
	// too); a chosen question is edited in place (own) or copied first (starter). Starter
	// interviews are read-only with "Duplicate to edit".
	import { tagLabel } from '../tags';
	import { onMount, tick, untrack } from 'svelte';
	import { resolve } from '$app/paths';
	import { ApiError, errorText } from '../api';
	import {
		library as defaultLibrary,
		type InterviewInput,
		type QuestionInput,
		type QuestionRow
	} from '../library';
	import { EXAMPLE_PERSONAS, LIMITS, move, validateInterview } from '../builder';
	import { tagCounts } from '../filters';
	import { ownFirst } from '../starters';
	import type { JsonRow, Rubric } from '../types';
	import Spinner from '../components/Spinner.svelte';
	import TagInput from './TagInput.svelte';
	import QuestionForm from './QuestionForm.svelte';
	import type { Snippet } from 'svelte';

	let {
		initial = null,
		submitLabel = 'Save',
		library = defaultLibrary,
		readonly = false,
		onSave,
		notice = '',
		parent = null,
		actions,
		footer
	}: {
		initial?: InterviewInput | null;
		submitLabel?: string;
		library?: typeof defaultLibrary;
		/** A starter interview: shown, not editable. */
		readonly?: boolean;
		onSave: (i: InterviewInput) => Promise<void>;
		/** A level between Interviews and this one in the breadcrumb (the template, AMI-66). */
		parent?: { label: string; href: string } | null;
		/** One line under the header (the starter notice). */
		notice?: string;
		/** Extra header actions left of Save (Start session). */
		actions?: Snippet<[{ dirty: boolean; save: () => Promise<boolean> }]>;
		/** Below the questions (Delete interview, the start-name prompt). */
		footer?: Snippet;
	} = $props();

	const seed = untrack(() => ({
		title: initial?.title ?? '',
		interviewer_persona: initial?.interviewer_persona ?? '',
		question_ids: [...(initial?.question_ids ?? [])],
		rubric_id: initial?.rubric_id ?? '',
		tags: [...(initial?.tags ?? [])]
	}));
	let draft: InterviewInput = $state(structuredClone(seed));
	let saved = $state(JSON.stringify(seed));
	const dirty = $derived(JSON.stringify(draft) !== saved);

	let questions: QuestionRow[] = $state([]);
	let rubrics: JsonRow<Rubric>[] = $state([]);
	let loading = $state(true);
	let loadError = $state('');
	let errors: ReturnType<typeof validateInterview> = $state({});
	let formError = $state('');
	let busy = $state(false);
	let libOpen = $state(false);
	let libSearch = $state('');

	const byId = $derived(new Map(questions.map((q) => [q.id, q])));
	const chosen = $derived(
		draft.question_ids.map((id) => byId.get(id)).filter((q): q is QuestionRow => !!q)
	);
	const notChosen = $derived(questions.filter((q) => !draft.question_ids.includes(q.id)));
	const libRows = $derived.by(() => {
		const q = libSearch.trim().toLowerCase();
		return q
			? notChosen.filter(
					(x) =>
						x.question.toLowerCase().includes(q) ||
						x.tags.some((t) => t.includes(q) || tagLabel(t).toLowerCase().includes(q))
				)
			: notChosen;
	});
	const full = $derived(draft.question_ids.length >= LIMITS.maxQuestions);
	const left = $derived(LIMITS.persona - draft.interviewer_persona.length);
	const knownTags = $derived(tagCounts(questions).map((t) => t.tag));

	// Inline question writing: a new question is saved to the library and appended here; a chosen
	// question is edited in place (own) or copied first (starter).
	const blank: QuestionInput = { question: '', key_points: [], tags: [] };
	let adding = $state(false);
	let addRound = $state(0);
	let addNotice = $state('');
	let editingId: number | null = $state(null);
	let rowError: Record<number, string> = $state({});

	onMount(async () => {
		try {
			const [q, r] = await Promise.all([library.listQuestions(), library.listRubrics()]);
			questions = ownFirst(q);
			rubrics = ownFirst(r);
			if (!draft.rubric_id) {
				const starter = rubrics.find((x) => x.shared);
				const own = rubrics.find((x) => !x.shared);
				draft.rubric_id = (own ?? starter)?.id ?? '';
				if (!initial) saved = JSON.stringify(draft); // the default rubric isn't an edit
			}
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loading = false;
		}
	});

	const add = (id: number) => {
		if (draft.question_ids.length < LIMITS.maxQuestions)
			draft.question_ids = [...draft.question_ids, id];
	};
	const remove = (id: number) => (draft.question_ids = draft.question_ids.filter((x) => x !== id));

	function openAdd() {
		addNotice = '';
		editingId = null;
		adding = true;
	}

	async function createAndAppend(q: QuestionInput) {
		const row = await library.createQuestion(q);
		questions = [row, ...questions];
		draft.question_ids = [...draft.question_ids, row.id];
		addNotice = `Added as question ${draft.question_ids.length}.`;
		// a fresh form for the next one, unless the interview is now full
		if (draft.question_ids.length >= LIMITS.maxQuestions) adding = false;
		else addRound += 1;
	}

	async function saveEdit(id: number, q: QuestionInput) {
		const row = await library.updateQuestion(id, q);
		questions = questions.map((x) => (x.id === id ? row : x));
		editingId = null;
	}

	async function duplicateStarter(q: QuestionRow) {
		rowError = { ...rowError, [q.id]: '' };
		try {
			const row = await library.createQuestion({
				question: q.question,
				key_points: [...q.key_points],
				tags: [...q.tags]
			});
			questions = [row, ...questions];
			draft.question_ids = draft.question_ids.map((x) => (x === q.id ? row.id : x));
			adding = false;
			editingId = row.id;
		} catch (e) {
			rowError = { ...rowError, [q.id]: errorText(e) };
		}
	}

	/** Saves when valid; true on success (Start session saves first). */
	async function save(): Promise<boolean> {
		formError = '';
		errors = validateInterview(draft);
		if (Object.keys(errors).length) return false;
		busy = true;
		try {
			const clean = {
				...draft,
				title: draft.title.trim(),
				interviewer_persona: draft.interviewer_persona.trim()
			};
			await onSave(clean);
			saved = JSON.stringify(draft);
			return true;
		} catch (e) {
			formError = e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e);
			return false;
		} finally {
			busy = false;
		}
	}

	// ---- reorder: drag the handle, or focus it and press ↑ / ↓ ----
	let dragFrom: number | null = $state(null);
	let dragOver: number | null = $state(null);
	let list: HTMLOListElement | undefined = $state();
	async function moveTo(from: number, to: number) {
		if (to < 0 || to >= draft.question_ids.length || from === to) return;
		draft.question_ids = move(draft.question_ids, from, to);
		await tick();
		list?.querySelectorAll<HTMLButtonElement>('.handle')[to]?.focus();
	}
	function onHandleKey(e: KeyboardEvent, i: number) {
		if (e.key === 'ArrowUp') {
			e.preventDefault();
			void moveTo(i, i - 1);
		} else if (e.key === 'ArrowDown') {
			e.preventDefault();
			void moveTo(i, i + 1);
		}
	}
	const questionsHref = (tag: string) => `${resolve('/questions')}?tag=${encodeURIComponent(tag)}`;
</script>

{#if loading}
	<p class="note">Loading your questions and rubrics…</p>
{:else if loadError}
	<p class="error">{loadError}</p>
{:else}
	<!-- A div, not a form: the inline question forms below are forms of their own. -->
	<div class="builder" data-testid="interview-builder">
		<div class="crumbs">
			<nav class="crumb" aria-label="Breadcrumb">
				<a href={resolve('/interviews')}>Interviews</a>
				<span class="sep" aria-hidden="true">/</span>
				{#if parent}
					<!-- `parent.href` is a resolve()d route from the page -->
					<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
					<a href={parent.href} data-testid="crumb-parent">{parent.label}</a>
					<span class="sep" aria-hidden="true">/</span>
				{/if}
				<span class="here"
					>{draft.title.trim() || (initial ? 'Untitled interview' : 'New interview')}</span
				>
			</nav>
			<div class="head-actions">
				{@render actions?.({ dirty, save })}
				{#if !readonly}
					<button
						type="button"
						class="btn primary"
						disabled={busy}
						aria-busy={busy}
						onclick={save}
						data-testid="save-interview"
						>{#if busy}<Spinner />{/if}{busy ? 'Saving…' : submitLabel}</button
					>
				{/if}
			</div>
		</div>

		{#if notice}<p class="notice" data-testid="builder-notice">{notice}</p>{/if}
		{#if formError}<p class="error" role="alert" data-testid="form-error">{formError}</p>{/if}

		<div class="titles">
			<label class="sr-only" for="iv-title">Title</label>
			<input
				id="iv-title"
				class="title-input"
				type="text"
				maxlength={LIMITS.title}
				bind:value={draft.title}
				placeholder="Untitled interview"
				{readonly}
				aria-invalid={!!errors.title}
				data-testid="interview-title"
			/>
			{#if errors.title}<span class="field-error">{errors.title}</span>{/if}
			<div class="props">
				<label class="rubric"
					>Rubric
					<select
						bind:value={draft.rubric_id}
						disabled={readonly}
						aria-invalid={!!errors.rubric_id}
						data-testid="rubric-select"
					>
						<option value="" disabled>Choose a rubric</option>
						{#each rubrics as r (r.id)}
							<option value={r.id}>{r.data.title}{r.shared ? ' · Starter' : ''}</option>
						{/each}
					</select></label
				>
				{#if readonly}
					{#if draft.tags.length}
						<span class="ro-tags"
							>Tags {#each draft.tags as t (t)}<span class="pill sm">{tagLabel(t)}</span
								>{/each}</span
						>
					{/if}
				{:else}
					<TagInput bind:tags={draft.tags} known={knownTags} testid="interview-tags" inline />
				{/if}
			</div>
			{#if errors.rubric_id}<span class="field-error">{errors.rubric_id}</span>{/if}
		</div>

		<section class="persona" data-testid="persona-field">
			<div class="sec-head">
				<h2>Interviewer persona</h2>
				{#if !readonly}<span class="hint" class:low={left < 60}>{left} characters left</span>{/if}
			</div>
			<p class="note">
				Who is interviewing: name, role, company, tone. It shapes how the interviewer speaks and
				evaluates.
			</p>
			<label class="sr-only" for="persona">Interviewer persona</label>
			<textarea
				id="persona"
				rows="3"
				maxlength={LIMITS.persona}
				bind:value={draft.interviewer_persona}
				{readonly}
				aria-invalid={!!errors.interviewer_persona}
				placeholder="Maya, a warm but direct hiring manager at a mid-size software company…"
				data-testid="persona"></textarea>
			{#if errors.interviewer_persona}<span class="field-error">{errors.interviewer_persona}</span
				>{/if}
			{#if !readonly && !draft.interviewer_persona.trim()}
				<div class="examples" aria-label="Example personas">
					<span class="hint">Start from an example</span>
					{#each EXAMPLE_PERSONAS as ex (ex.label)}
						<button
							type="button"
							class="pill sm"
							title={ex.text}
							data-testid="persona-example"
							onclick={() => (draft.interviewer_persona = ex.text)}>{ex.label}</button
						>
					{/each}
				</div>
			{/if}
		</section>

		<section class="questions">
			<div class="sec-head">
				<div class="qtitle">
					<h2>Questions</h2>
					<span class="hint" data-testid="question-count"
						>{draft.question_ids.length} of {LIMITS.maxQuestions} · asked in this order after the introduction</span
					>
				</div>
				{#if !readonly}
					<button
						type="button"
						class="btn sm"
						aria-expanded={libOpen}
						onclick={() => (libOpen = !libOpen)}
						data-testid="toggle-library">Add from library</button
					>
				{/if}
			</div>

			{#if libOpen && !readonly}
				<div class="library" data-testid="library">
					<div class="lib-head">
						<span class="hint" data-testid="library-count"
							>Your library, not yet in this interview · {libRows.length}{libSearch.trim()
								? ` of ${notChosen.length}`
								: ''}</span
						>
						{#if notChosen.length > 8}
							<input
								type="search"
								class="lib-search"
								placeholder="Search your library"
								aria-label="Search your library"
								bind:value={libSearch}
								data-testid="library-search"
							/>
						{/if}
					</div>
					{#if questions.length === 0}
						<p class="lib-empty" data-testid="library-empty">
							Your library is empty. Write a new question below.
						</p>
					{:else if notChosen.length === 0}
						<p class="lib-empty" data-testid="library-all-added">
							All your questions are already in this interview. Write a new one below.
						</p>
					{:else if libRows.length === 0}
						<p class="lib-empty" data-testid="library-no-match">No questions match.</p>
					{:else}
						<!-- the whole library (AMI-63, ~250 starters) scrolls inside the panel, so the rest
						     of the editor stays in reach -->
						<div class="lib-list" data-testid="library-list">
							{#each libRows as q (q.id)}
								<button
									type="button"
									class="lib-row pill-row"
									disabled={full}
									onclick={() => add(q.id)}
									data-testid="library-question"
								>
									<span class="lib-text"
										>{q.question}{#if q.shared}<span class="starter">Starter</span>{/if}</span
									>
									<span class="lib-meta">
										{#each q.tags as t (t)}<span class="pill sm">{tagLabel(t)}</span>{/each}
										<span class="lib-add" data-testid="add-question">Add</span>
									</span>
								</button>
							{/each}
						</div>
					{/if}
				</div>
			{/if}

			{#if chosen.length}
				<ol class="chosen" bind:this={list} data-testid="chosen-questions">
					{#each chosen as q, i (q.id)}
						<li
							class="qrow"
							class:pill-row={editingId !== q.id}
							class:editing={editingId === q.id}
							class:over={dragOver === i && dragFrom !== null && dragFrom !== i}
							data-testid="chosen-question"
							ondragover={(e) => {
								if (dragFrom === null) return;
								e.preventDefault();
								dragOver = i;
							}}
							ondrop={(e) => {
								e.preventDefault();
								if (dragFrom !== null) void moveTo(dragFrom, i);
								dragFrom = dragOver = null;
							}}
						>
							{#if readonly}
								<span class="handle-space"></span>
							{:else}
								<button
									type="button"
									class="handle"
									draggable="true"
									aria-label={`Reorder question ${i + 1}: drag, or press the up and down arrow keys`}
									ondragstart={(e) => {
										dragFrom = i;
										e.dataTransfer?.setData('text/plain', String(i));
									}}
									ondragend={() => (dragFrom = dragOver = null)}
									onkeydown={(e) => onHandleKey(e, i)}
									data-testid="reorder"
									><svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"
										><circle cx="9" cy="6" r="1.5"></circle><circle cx="15" cy="6" r="1.5"
										></circle><circle cx="9" cy="12" r="1.5"></circle><circle
											cx="15"
											cy="12"
											r="1.5"
										></circle><circle cx="9" cy="18" r="1.5"></circle><circle
											cx="15"
											cy="18"
											r="1.5"
										></circle></svg
									></button
								>
							{/if}
							<span class="n">{i + 1}</span>
							{#if editingId === q.id}
								<div class="edit" data-testid="edit-question-form">
									<p class="hint">
										Edits change this question in your library, for every interview that uses it.
									</p>
									<QuestionForm
										initial={q}
										{knownTags}
										label="Edit question"
										autofocus
										onSave={(v) => saveEdit(q.id, v)}
										onCancel={() => (editingId = null)}
									/>
								</div>
							{:else}
								<span class="qbody">
									<span class="qtext">{q.question}</span>
									{#if q.tags.length || q.shared}
										<span class="qtags">
											{#if q.shared}<span class="starter">Starter</span>{/if}
											{#each q.tags as t (t)}
												<!-- the Questions page, filtered by this tag (a resolve()d path plus a query) -->
												<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
												<a class="pill sm" href={questionsHref(t)}>{tagLabel(t)}</a>
											{/each}
										</span>
									{/if}
									{#if rowError[q.id]}<span class="field-error" role="alert">{rowError[q.id]}</span
										>{/if}
								</span>
								{#if !readonly}
									<span class="acts">
										{#if q.shared}
											<button
												type="button"
												class="btn sm ghost"
												onclick={() => duplicateStarter(q)}
												data-testid="duplicate-chosen">Duplicate to edit</button
											>
										{:else}
											<button
												type="button"
												class="btn icon"
												aria-label={`Edit question ${i + 1}`}
												onclick={() => {
													adding = false;
													editingId = q.id;
												}}
												data-testid="edit-chosen"
												><svg
													width="15"
													height="15"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													stroke-linecap="round"
													stroke-linejoin="round"
													aria-hidden="true"
													><path d="M12 20h9"></path><path
														d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"
													></path></svg
												></button
											>
										{/if}
										<button
											type="button"
											class="btn icon"
											aria-label={`Remove question ${i + 1} from this interview`}
											onclick={() => remove(q.id)}
											data-testid="remove-chosen"
											><svg
												width="15"
												height="15"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2"
												stroke-linecap="round"
												aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"></path></svg
											></button
										>
									</span>
								{/if}
							{/if}
						</li>
					{/each}
				</ol>
			{:else}
				<p class="none">No questions yet. Add some from your library or write a new one.</p>
			{/if}
			{#if errors.question_ids}<span class="field-error">{errors.question_ids}</span>{/if}

			{#if !readonly}
				{#if adding}
					<div class="composer" data-testid="new-question-form">
						{#key addRound}
							<QuestionForm
								initial={blank}
								{knownTags}
								submitLabel="Add question"
								note="Saved to your question library too"
								autofocus
								onSave={createAndAppend}
								onCancel={() => (adding = false)}
							/>
						{/key}
					</div>
				{:else}
					<div class="add-row">
						<button
							type="button"
							class="btn link"
							disabled={full}
							onclick={openAdd}
							data-testid="add-new-question"
							><svg
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2.5"
								stroke-linecap="round"
								aria-hidden="true"><path d="M5 12h14M12 5v14"></path></svg
							>Add a new question</button
						>
						{#if full}<span class="hint"
								>This interview has the maximum of {LIMITS.maxQuestions} questions.</span
							>{/if}
					</div>
				{/if}
				{#if addNotice}<p class="hint" role="status" data-testid="add-notice">{addNotice}</p>{/if}
			{/if}
		</section>

		{@render footer?.()}
	</div>
{/if}

<style>
	.builder {
		display: flex;
		flex-direction: column;
		gap: 32px;
	}
	.crumbs {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.crumb {
		min-width: 0;
		font-size: 13px;
		color: var(--sec);
	}
	.crumb a {
		color: var(--sec);
		text-decoration: none;
	}
	.crumb a:hover {
		color: var(--ink);
	}
	.sep {
		margin: 0 4px;
		color: var(--ter);
	}
	.here {
		color: var(--ink);
	}
	.head-actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	.head-actions :global(.btn) {
		height: 32px;
	}
	.notice {
		margin-top: -16px;
		padding: 12px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
		font-size: 13px;
		color: var(--sec);
	}
	.titles {
		display: flex;
		flex-direction: column;
		gap: 10px;
		margin-top: -8px;
	}
	.props {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px 20px;
		font-size: 13px;
		color: var(--sec);
	}
	.rubric {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.rubric select {
		height: 28px;
		max-width: 240px;
		padding: 0 6px;
		border-radius: 6px;
		font-size: 13px;
	}
	.ro-tags {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.persona,
	.questions {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.questions {
		gap: 6px;
	}
	.sec-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 12px;
	}
	.questions .sec-head {
		padding-bottom: 6px;
	}
	.qtitle {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
	}
	.low {
		color: var(--danger);
	}
	textarea {
		width: 100%;
	}
	textarea[readonly] {
		border-color: var(--line);
		resize: none;
	}
	.examples {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
	}
	.library {
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 8px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
	}
	.lib-head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		padding: 4px 12px;
	}
	.lib-search {
		height: 28px;
		width: 220px;
		font-size: 13px;
	}
	.lib-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: min(420px, 55dvh);
		overflow-y: auto;
		overscroll-behavior: contain;
	}
	.lib-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 8px 12px;
		border: 0;
		border-radius: 6px;
		background: transparent;
		color: var(--ink);
		font-size: 13px;
		text-align: left;
	}
	@media (hover: hover) and (pointer: fine) {
		.lib-row:hover:not(:disabled) {
			background: var(--hover);
		}
	}
	.lib-row:disabled {
		cursor: default;
		opacity: 0.55;
	}
	.lib-text {
		min-width: 0;
	}
	.lib-text .starter {
		margin-left: 8px;
	}
	.lib-meta {
		display: flex;
		align-items: center;
		gap: 10px;
		white-space: nowrap;
	}
	.lib-add {
		font-size: 12px;
		font-weight: 500;
		color: var(--accent-text);
	}
	.lib-empty {
		padding: 8px 12px;
		font-size: 13px;
		color: var(--sec);
	}
	.chosen {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.qrow {
		display: grid;
		grid-template-columns: 16px 24px minmax(0, 1fr) auto;
		gap: 12px;
		align-items: start;
		padding: 12px;
		border-bottom: 1px solid var(--line);
	}
	.qrow.editing {
		grid-template-columns: 16px 24px minmax(0, 1fr);
	}
	.qrow.over {
		background: var(--pill-on);
	}
	@media (hover: hover) and (pointer: fine) {
		.qrow:not(.editing):hover {
			background: var(--hover);
		}
	}
	.handle,
	.handle-space {
		width: 16px;
		height: 16px;
		margin-top: 2px;
		padding: 0;
		border: 0;
		background: none;
		color: var(--ter);
		fill: currentColor;
		cursor: grab;
	}
	.handle svg {
		display: block;
		fill: currentColor;
	}
	.n {
		padding-top: 1px;
		font-size: 13px;
		font-variant-numeric: tabular-nums;
		color: var(--ter);
	}
	.qbody {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.qtext {
		font-size: 14px;
		line-height: 1.45;
	}
	.qtags {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
	}
	.acts {
		display: flex;
		gap: 2px;
		opacity: 0;
		transition: opacity 120ms ease;
	}
	.qrow:hover .acts,
	.qrow:focus-within .acts {
		opacity: 1;
	}
	@media (hover: none) {
		.acts {
			opacity: 1;
		}
	}
	.edit {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.none {
		padding: 12px 0;
		font-size: 13px;
		color: var(--sec);
		border-bottom: 1px solid var(--line);
	}
	.add-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px;
		margin-top: 4px;
	}
	.add-row .btn.link {
		height: 32px;
		padding: 0 10px;
		gap: 8px;
		border-radius: 6px;
	}
	.composer {
		padding: 16px 0 4px 52px;
		border-bottom: 1px solid var(--line);
	}
	@media (max-width: 640px) {
		.composer {
			padding-left: 0;
		}
		.qrow {
			grid-template-columns: 16px 16px minmax(0, 1fr) auto;
			gap: 10px;
			padding: 12px 4px;
		}
		.titles :global(.title-input) {
			font-size: 22px;
		}
		.lib-row {
			flex-direction: column;
			align-items: flex-start;
		}
	}
</style>
