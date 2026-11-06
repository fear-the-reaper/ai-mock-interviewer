<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Interviews (docs/design/prototype/Interviews.dc.html): the pill filter row, the table and
	// Recent sessions. A tag pill on a row filters the page by that tag; `?tag=` opens it filtered.
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ApiError } from '../../lib/api';
	import { requireAuth } from '../../lib/guard';
	import { library, type InterviewRow } from '../../lib/library';
	import { ownFirst } from '../../lib/starters';
	import { fmtScore } from '../../lib/report';
	import { personaLead } from '../../lib/room';
	import {
		ALL,
		applyFilter,
		filterFromQuery,
		filterOptions,
		filterTag,
		tagFilter,
		toggleTag
	} from '../../lib/filters';
	import {
		splitTemplate,
		tagLabel,
		TEMPLATE_LEDE,
		TEMPLATE_TAG,
		TEMPLATE_TITLE
	} from '../../lib/tags';
	import PageHead from '../../lib/components/PageHead.svelte';
	import FilterBar from '../../lib/components/FilterBar.svelte';
	import InterviewHistory from '../../lib/components/InterviewHistory.svelte';

	let interviews: InterviewRow[] = $state([]);
	let loading = $state(true);
	let loadError = $state('');
	let search = $state('');
	let filter = $state(filterFromQuery(page.url.searchParams));

	const options = $derived(filterOptions(interviews, { yours: true }));
	const shown = $derived(
		applyFilter(interviews, filter, search, (i) => `${i.title} ${i.interviewer_persona}`)
	);
	// The IMG Residency Template (AMI-64) is one group at the top, in type order; its four
	// interviews don't appear again in the list below.
	const groups = $derived(splitTemplate(shown));
	const selectedTag = $derived(filterTag(filter));

	const count = (i: InterviewRow) => i.question_count ?? i.question_ids.length;
	const best = (i: InterviewRow) =>
		typeof i.best_score === 'number' ? fmtScore(i.best_score) : '–';

	onMount(async () => {
		if (!(await requireAuth('/interviews'))) return;
		try {
			interviews = ownFirst(await library.listInterviews());
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>{pageTitle('Interviews')}</title></svelte:head>

{#snippet row(i: InterviewRow, inGroup: boolean)}
	<div class="row pill-row" role="row" data-testid="interview-row">
		<span class="cell main" role="cell">
			<span class="name">
				<a
					class="stretch title"
					href={resolve('/interviews/[id]', { id: String(i.id) })}
					data-testid="interview-link">{i.title}</a
				>
				{#if i.shared}<span class="starter" data-testid="starter-badge">Starter</span>{/if}
			</span>
			<span class="meta">
				{#each i.tags.filter((t) => !(inGroup && t === TEMPLATE_TAG)) as t (t)}
					<button
						type="button"
						class="pill sm"
						aria-pressed={filter === tagFilter(t)}
						aria-label={filter === tagFilter(t)
							? `Stop filtering by ${tagLabel(t)}`
							: `Show interviews tagged ${tagLabel(t)}`}
						onclick={() => (filter = toggleTag(filter, t))}
						data-testid="row-tag">{tagLabel(t)}</button
					>
				{/each}
				{#if i.interviewer_persona}<span class="persona">{personaLead(i.interviewer_persona)}</span
					>{/if}
			</span>
			<span class="mobile-nums"
				>{count(i)} questions · {i.attempts ?? 0}
				{(i.attempts ?? 0) === 1 ? 'attempt' : 'attempts'} · best {best(i)}</span
			>
		</span>
		<span class="cell n" role="cell">{count(i)}</span>
		<span class="cell n" role="cell">{i.attempts ?? 0}</span>
		<span class="cell n score" class:none={best(i) === '–'} role="cell">{best(i)}</span>
		<svg
			class="chev"
			width="16"
			height="16"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			stroke-linecap="round"
			stroke-linejoin="round"
			aria-hidden="true"><path d="m9 18 6-6-6-6"></path></svg
		>
	</div>
{/snippet}

<div class="page">
	<PageHead
		title="Interviews"
		lede="Pick your questions, an interviewer persona and a rubric, then practise."
	>
		<a class="btn primary" href={resolve('/interviews/new')} data-testid="new-interview">
			<svg
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2.5"
				stroke-linecap="round"
				aria-hidden="true"><path d="M5 12h14M12 5v14"></path></svg
			>New interview</a
		>
	</PageHead>

	<FilterBar
		{options}
		bind:selected={filter}
		bind:search
		label="Filter interviews"
		placeholder="Search interviews"
	/>

	<div class="table" role="table" aria-label="Interviews">
		<div class="row head" role="row">
			<span role="columnheader">Interview</span>
			<span role="columnheader" class="n">Questions</span>
			<span role="columnheader" class="n">Attempts</span>
			<span role="columnheader" class="n">Best score</span>
			<span></span>
		</div>
		{#if loading}
			<p class="note pad">Loading…</p>
		{:else if loadError}
			<p class="error pad">{loadError}</p>
		{:else if interviews.length === 0}
			<p class="note pad">
				No interviews yet. <a href={resolve('/interviews/new')}>Build your first one.</a>
			</p>
		{:else if shown.length === 0}
			<p class="note pad" data-testid="filter-empty">
				{selectedTag && !search
					? `No interviews here are tagged ${tagLabel(selectedTag)}.`
					: 'No interviews match.'}
			</p>
		{:else}
			{#if groups.template.length}
				<div
					class="group"
					role="rowgroup"
					aria-labelledby="template-h"
					data-testid="template-group"
				>
					<a
						class="group-head group-link"
						href={resolve('/templates/img-residency')}
						data-testid="template-link"
					>
						<span class="group-text">
							<h2 id="template-h">{TEMPLATE_TITLE}</h2>
							<p>{TEMPLATE_LEDE}</p>
						</span>
						<span class="view"
							>View template<svg
								width="16"
								height="16"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								stroke-linecap="round"
								stroke-linejoin="round"
								aria-hidden="true"><path d="m9 18 6-6-6-6"></path></svg
							></span
						>
					</a>
					{#each groups.template as i (i.id)}{@render row(i, true)}{/each}
				</div>
				{#if groups.rest.length}
					<div class="group-head rest"><h2>Other interviews</h2></div>
				{/if}
			{/if}
			{#each groups.rest as i (i.id)}{@render row(i, false)}{/each}
		{/if}
	</div>

	{#if filter !== ALL || search}
		<span class="sr-only" role="status">{shown.length} interviews shown</span>
	{/if}

	<InterviewHistory />
</div>

<style>
	.table {
		display: flex;
		flex-direction: column;
	}
	.row {
		position: relative;
		display: grid;
		grid-template-columns: minmax(0, 1fr) 24px;
		gap: 16px;
		align-items: center;
		padding: 14px 12px;
		border-bottom: 1px solid var(--line);
	}
	@media (hover: hover) and (pointer: fine) {
		.row:not(.head):hover {
			background: var(--hover);
		}
	}
	.row.head {
		padding: 0 12px 8px;
		font-size: 12px;
		color: var(--ter);
	}
	.row.head .n,
	.cell.n {
		display: none;
	}
	.n {
		text-align: center;
		font-size: 14px;
		font-variant-numeric: tabular-nums;
		color: var(--sec);
	}
	.score {
		font-weight: 600;
		color: var(--ink);
	}
	.score.none {
		color: var(--ter);
		font-weight: 400;
	}
	.main {
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: 0;
	}
	.name {
		display: flex;
		align-items: center;
		gap: 8px;
		min-width: 0;
		font-size: 14px;
		font-weight: 500;
	}
	.title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.meta {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.persona {
		flex: 1 1 120px;
		min-width: 0;
		padding-left: 4px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 12px;
		color: var(--ter);
	}
	.mobile-nums {
		font-size: 12px;
		color: var(--sec);
		font-variant-numeric: tabular-nums;
	}
	.chev {
		color: var(--ter);
	}
	.pad {
		padding: 20px 12px;
	}
	/* the IMG Residency Template (AMI-64): a heading and a line above its four rows */
	.group-head {
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 20px 12px 10px;
		border-bottom: 1px solid var(--line);
	}
	.group-head h2 {
		font-size: 14px;
		font-weight: 600;
	}
	.group-head p {
		font-size: 13px;
		color: var(--sec);
	}
	/* the template's heading opens its page (AMI-66) */
	.group-link {
		flex-direction: row;
		align-items: center;
		justify-content: space-between;
		gap: 16px;
		color: var(--ink);
		text-decoration: none;
	}
	.group-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.view {
		flex: none;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 13px;
		color: var(--sec);
	}
	@media (hover: hover) and (pointer: fine) {
		.group-link:hover {
			background: var(--hover);
		}
		.group-link:hover .view {
			color: var(--ink);
		}
	}
	@media (max-width: 520px) {
		.view {
			font-size: 0;
		}
		.view svg {
			color: var(--ter);
		}
	}
	.group-head.rest h2 {
		font-size: 13px;
		font-weight: 500;
		color: var(--sec);
	}
	@media (min-width: 720px) {
		.row {
			grid-template-columns: minmax(0, 1fr) 88px 88px 88px 24px;
		}
		.row.head .n,
		.cell.n {
			display: block;
		}
		.mobile-nums {
			display: none;
		}
	}
</style>
