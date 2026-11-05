<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Questions (docs/design/prototype/Questions.dc.html): the library, filtered by the pill row
	// (All · Starter · tags; `?tag=` opens it filtered), searchable, each row expanding to its key
	// points and actions. New question opens an inline composer; Import JSON takes a file.
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { ApiError, errorText } from '../../lib/api';
	import { requireAuth } from '../../lib/guard';
	import {
		library,
		questionInUse,
		type InterviewRow,
		type QuestionInput,
		type QuestionRow
	} from '../../lib/library';
	import { LIMITS } from '../../lib/builder';
	import {
		applyFilter,
		filterFromQuery,
		filterOptions,
		filterTag,
		tagCounts,
		tagFilter,
		toggleTag
	} from '../../lib/filters';
	import { ownFirst } from '../../lib/starters';
	import { parseJsonFile } from '../../lib/validate';
	import QuestionForm from '../../lib/builder/QuestionForm.svelte';
	import { tagLabel } from '../../lib/tags';
	import PageHead from '../../lib/components/PageHead.svelte';
	import FilterBar from '../../lib/components/FilterBar.svelte';
	import Spinner from '../../lib/components/Spinner.svelte';

	let questions: QuestionRow[] = $state([]);
	let interviews: InterviewRow[] = $state([]);
	let loading = $state(true);
	let loadError = $state('');
	let notice = $state('');
	let rowError: Record<number, string> = $state({});
	let search = $state('');
	let filter = $state(filterFromQuery(page.url.searchParams));
	let composing = $state(false);
	let editing: number | null = $state(null);
	let open: Record<number, boolean> = $state({});
	let menuFor: number | null = $state(null);
	let importing = $state(false);
	let importError = $state('');

	const options = $derived(filterOptions(questions));
	const shown = $derived(applyFilter(questions, filter, search, (q) => q.question));
	const knownTags = $derived(tagCounts(questions).map((t) => t.tag));
	const ownInterviews = $derived(interviews.filter((i) => !i.shared));
	const selectedTag = $derived(filterTag(filter));
	const titleOf = (id: number) => interviews.find((i) => i.id === id)?.title ?? `Interview ${id}`;
	const blank: QuestionInput = { question: '', key_points: [], tags: [] };
	const usedIn = (q: QuestionRow) =>
		typeof q.used_in !== 'number'
			? ''
			: q.used_in === 0
				? 'Not used yet'
				: `In ${q.used_in} interview${q.used_in === 1 ? '' : 's'}`;

	async function load() {
		loading = true;
		loadError = '';
		try {
			const [q, i] = await Promise.all([
				library.listQuestions(),
				library.listInterviews().catch(() => [])
			]);
			questions = ownFirst(q);
			interviews = i;
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loading = false;
		}
	}

	onMount(async () => {
		if (await requireAuth('/questions')) await load();
	});

	async function create(q: QuestionInput) {
		const row = await library.createQuestion(q);
		questions = [row, ...questions];
		composing = false;
		open = { ...open, [row.id]: true };
		notice = 'Question saved.';
	}

	async function update(id: number, q: QuestionInput) {
		const row = await library.updateQuestion(id, q);
		questions = questions.map((x) => (x.id === id ? { ...row, used_in: x.used_in } : x));
		editing = null;
		notice = 'Question saved.';
	}

	async function duplicate(q: QuestionRow) {
		rowError = { ...rowError, [q.id]: '' };
		try {
			const row = await library.createQuestion({
				question: q.question,
				key_points: [...q.key_points],
				tags: [...q.tags]
			});
			questions = [row, ...questions];
			open = { ...open, [row.id]: true };
			editing = row.id;
			notice = 'Copied to your library. Edit your copy below.';
		} catch (e) {
			rowError = { ...rowError, [q.id]: errorText(e) };
		}
	}

	async function remove(q: QuestionRow) {
		rowError = { ...rowError, [q.id]: '' };
		if (!confirm('Delete this question? This cannot be undone.')) return;
		try {
			await library.deleteQuestion(q.id);
			questions = questions.filter((x) => x.id !== q.id);
			notice = 'Question deleted.';
		} catch (e) {
			const inUse = questionInUse(e);
			rowError = {
				...rowError,
				[q.id]: inUse
					? `Used by ${inUse.map(titleOf).join(', ') || 'an interview'}. Remove it from ${inUse.length === 1 ? 'that interview' : 'those interviews'} first.`
					: errorText(e)
			};
		}
	}

	async function addTo(q: QuestionRow, iv: InterviewRow) {
		menuFor = null;
		rowError = { ...rowError, [q.id]: '' };
		if (iv.question_ids.includes(q.id)) return;
		if (iv.question_ids.length >= LIMITS.maxQuestions) {
			rowError = {
				...rowError,
				[q.id]: `${iv.title} already has the maximum of ${LIMITS.maxQuestions} questions.`
			};
			return;
		}
		try {
			const ids = [...iv.question_ids, q.id];
			await library.updateInterview(iv.id, { question_ids: ids });
			interviews = interviews.map((x) =>
				x.id === iv.id ? { ...x, question_ids: ids, question_count: ids.length } : x
			);
			questions = questions.map((x) =>
				x.id === q.id && typeof x.used_in === 'number' ? { ...x, used_in: x.used_in + 1 } : x
			);
			notice = `Added to ${iv.title}.`;
		} catch (e) {
			rowError = { ...rowError, [q.id]: errorText(e) };
		}
	}

	async function onImport(ev: Event) {
		const input = ev.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		importError = '';
		if (!file) return;
		const { value, error } = parseJsonFile(await file.text());
		if (error) {
			importError = error;
			input.value = '';
			return;
		}
		importing = true;
		try {
			const rows = await library.importQuestions(value);
			questions = [...ownFirst(rows), ...questions];
			notice = `Imported ${rows.length} question${rows.length === 1 ? '' : 's'}.`;
		} catch (e) {
			importError = errorText(e);
		} finally {
			importing = false;
			input.value = '';
		}
	}
</script>

<svelte:head><title>{pageTitle('Questions')}</title></svelte:head>

<div class="page">
	<PageHead
		title="Questions"
		lede="Your question library. Write a question once and use it in any interview."
	>
		<label class="btn import">
			{#if importing}<Spinner /> Importing…{:else}Import JSON{/if}
			<input
				type="file"
				accept=".json,application/json"
				onchange={onImport}
				disabled={importing}
				data-testid="import-input"
			/>
		</label>
		<button
			type="button"
			class="btn primary"
			onclick={() => {
				composing = true;
				editing = null;
			}}
			data-testid="new-question"
			><svg
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2.5"
				stroke-linecap="round"
				aria-hidden="true"><path d="M5 12h14M12 5v14"></path></svg
			>New question</button
		>
	</PageHead>

	<FilterBar
		{options}
		bind:selected={filter}
		bind:search
		label="Filter by tag"
		placeholder="Search questions"
	/>

	{#if importError}<p class="error" role="alert" data-testid="import-error">{importError}</p>{/if}
	{#if notice}<p class="notice" role="status">{notice}</p>{/if}

	{#if composing}
		<div class="composer">
			<QuestionForm
				initial={blank}
				{knownTags}
				autofocus
				onSave={create}
				onCancel={() => (composing = false)}
			/>
		</div>
	{/if}

	<div class="list">
		{#if loading}
			<p class="note pad">Loading…</p>
		{:else if loadError}
			<p class="error pad">{loadError}</p>
		{:else if questions.length === 0}
			<p class="note pad">No questions yet. Write one or import a file.</p>
		{:else if shown.length === 0}
			<p class="note pad" data-testid="filter-empty">
				{selectedTag && !search
					? `No questions here are tagged ${tagLabel(selectedTag)}.`
					: 'No questions match.'}
			</p>
		{:else}
			{#each shown as q (q.id)}
				{@const isOpen = !!open[q.id] || editing === q.id}
				<div class="item" data-testid="question-row">
					{#if editing === q.id}
						<div class="editing">
							{#key q.id}
								<QuestionForm
									initial={q}
									{knownTags}
									label="Edit question"
									autofocus
									onSave={(v) => update(q.id, v)}
									onCancel={() => (editing = null)}
								/>
							{/key}
						</div>
					{:else}
						<div class="qhead pill-row">
							<span class="qmain">
								<button
									type="button"
									class="stretch qtext"
									aria-expanded={isOpen}
									onclick={() => (open = { ...open, [q.id]: !open[q.id] })}
									data-testid="question-toggle">{q.question}</button
								>
								{#if q.shared || q.tags.length}
									<span class="qtags">
										{#if q.shared}<span class="starter" data-testid="starter-badge">Starter</span
											>{/if}
										{#each q.tags as t (t)}
											<button
												type="button"
												class="pill sm"
												aria-pressed={filter === tagFilter(t)}
												aria-label={filter === tagFilter(t)
													? `Stop filtering by ${tagLabel(t)}`
													: `Show questions tagged ${tagLabel(t)}`}
												onclick={() => (filter = toggleTag(filter, t))}
												data-testid="row-tag">{tagLabel(t)}</button
											>
										{/each}
									</span>
								{/if}
							</span>
							<span class="used" data-testid="used-in">{usedIn(q)}</span>
							<svg
								class="chev"
								class:open={isOpen}
								width="16"
								height="16"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								stroke-linecap="round"
								stroke-linejoin="round"
								aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg
							>
						</div>
						{#if isOpen}
							<div class="detail">
								{#if q.key_points.length}
									<div class="points">
										<span class="label">Key points a strong answer covers</span>
										<ul>
											{#each q.key_points as p (p)}<li>{p}</li>{/each}
										</ul>
									</div>
								{:else}
									<p class="note">No key points yet.</p>
								{/if}
								<div class="actions">
									{#if !q.shared}
										<button
											type="button"
											class="btn sm"
											onclick={() => {
												composing = false;
												editing = q.id;
											}}
											data-testid="edit">Edit</button
										>
									{/if}
									<button
										type="button"
										class="btn sm"
										onclick={() => duplicate(q)}
										data-testid="duplicate">{q.shared ? 'Duplicate to edit' : 'Duplicate'}</button
									>
									<div class="menu-wrap">
										<button
											type="button"
											class="btn sm"
											aria-expanded={menuFor === q.id}
											aria-haspopup="true"
											onclick={() => (menuFor = menuFor === q.id ? null : q.id)}
											data-testid="add-to-interview">Add to an interview</button
										>
										{#if menuFor === q.id}
											<div class="menu" role="menu">
												{#each ownInterviews as iv (iv.id)}
													<button
														type="button"
														role="menuitem"
														disabled={iv.question_ids.includes(q.id)}
														onclick={() => addTo(q, iv)}
														>{iv.title}{#if iv.question_ids.includes(q.id)}<span class="ter">
																· already in it</span
															>{/if}</button
													>
												{:else}
													<p class="note menu-empty">You have no interviews of your own yet.</p>
												{/each}
											</div>
										{/if}
									</div>
									{#if !q.shared}
										<button
											type="button"
											class="btn sm danger"
											onclick={() => remove(q)}
											data-testid="delete-button">Delete</button
										>
									{/if}
								</div>
								{#if rowError[q.id]}<p class="error" role="alert" data-testid="row-error">
										{rowError[q.id]}
									</p>{/if}
							</div>
						{/if}
					{/if}
				</div>
			{/each}
		{/if}
	</div>
</div>

<style>
	.import {
		position: relative;
		overflow: hidden;
		cursor: pointer;
	}
	.import input {
		position: absolute;
		inset: 0;
		opacity: 0;
		cursor: pointer;
	}
	.notice {
		font-size: 13px;
		color: var(--sec);
	}
	.composer {
		padding: 20px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
	}
	.list {
		display: flex;
		flex-direction: column;
	}
	.pad {
		padding: 20px 12px;
	}
	.item {
		display: flex;
		flex-direction: column;
		border-bottom: 1px solid var(--line);
	}
	.qhead {
		position: relative;
		display: grid;
		grid-template-columns: minmax(0, 1fr) 16px;
		gap: 16px;
		align-items: start;
		padding: 16px 12px;
	}
	@media (hover: hover) and (pointer: fine) {
		.qhead:hover {
			background: var(--hover);
		}
	}
	.qmain {
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: 0;
	}
	.qtext {
		padding: 0;
		border: 0;
		background: transparent;
		color: var(--ink);
		font-size: 14px;
		font-weight: 500;
		line-height: 1.45;
		text-align: left;
	}
	.qtext:focus-visible {
		outline-offset: 4px;
	}
	.qtags {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
	}
	.used {
		display: none;
		padding-top: 2px;
		font-size: 12px;
		color: var(--sec);
		text-align: right;
	}
	.chev {
		margin-top: 2px;
		color: var(--ter);
		transition: transform 200ms var(--ease-out);
	}
	.chev.open {
		transform: rotate(180deg);
	}
	.detail {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 0 12px 20px;
	}
	.points {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.label {
		font-size: 12px;
		font-weight: 600;
		color: var(--ter);
	}
	.points ul {
		margin: 0;
		padding-left: 18px;
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 13px;
		line-height: 1.55;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.menu-wrap {
		position: relative;
	}
	/* the interview list floats: a solid sheet with a hairline, no shadow */
	.menu {
		position: absolute;
		top: calc(100% + 4px);
		left: 0;
		z-index: 5;
		min-width: 240px;
		max-width: min(320px, calc(100vw - 32px));
		padding: 4px;
		border: 1px solid var(--field);
		border-radius: 8px;
		background: var(--bg);
	}
	.menu button {
		display: block;
		width: 100%;
		padding: 7px 8px;
		border: 0;
		border-radius: 6px;
		background: transparent;
		color: var(--ink);
		font-size: 13px;
		text-align: left;
	}
	@media (hover: hover) and (pointer: fine) {
		.menu button:hover:not(:disabled) {
			background: var(--hover);
		}
	}
	.menu button:disabled {
		cursor: default;
		color: var(--sec);
	}
	.menu-empty {
		padding: 7px 8px;
	}
	.editing {
		padding: 16px 12px 20px;
	}
	@media (min-width: 640px) {
		.qhead {
			grid-template-columns: minmax(0, 1fr) 140px 16px;
		}
		.used {
			display: block;
		}
	}
</style>
