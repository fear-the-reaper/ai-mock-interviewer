<script lang="ts">
	// Recent sessions (Interviews page): date, interview, status and score, newest first, with
	// older pages on request. A row with a report links to it.
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { api, ApiError } from '../api';
	import {
		PAGE_SIZE,
		appendPage,
		hasReport,
		historyPath,
		nextCursor,
		statusLabel
	} from '../history';
	import { fmtScore } from '../report';
	import type { InterviewListRow } from '../types';

	let {
		pageSize = PAGE_SIZE,
		interviewId = undefined,
		heading = 'Recent sessions'
	}: {
		pageSize?: number;
		/** Only this interview's attempts. */
		interviewId?: number;
		heading?: string;
	} = $props();

	let rows: InterviewListRow[] = $state([]);
	let loading = $state(true);
	let loadingMore = $state(false);
	let error = $state('');
	let cursor: string | null = $state(null);

	async function fetchPage(before: string | null) {
		const page = await api.get<InterviewListRow[]>(historyPath(pageSize, before, { interviewId }));
		rows = appendPage(rows, page);
		cursor = nextCursor(page, pageSize);
	}

	async function load() {
		loading = true;
		error = '';
		rows = [];
		try {
			await fetchPage(null);
		} catch (e) {
			error = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loading = false;
		}
	}

	async function more() {
		if (!cursor || loadingMore) return;
		loadingMore = true;
		error = '';
		try {
			await fetchPage(cursor);
		} catch (e) {
			error = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loadingMore = false;
		}
	}

	onMount(load);

	/** "25 Oct, 02:19" */
	const when = (iso: string) => {
		const d = new Date(iso);
		const day = d.toLocaleString(undefined, { day: 'numeric', month: 'short' });
		const time = d.toLocaleString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false });
		return `${day}, ${time}`;
	};
	const score = (r: InterviewListRow) =>
		r.status === 'COMPLETE' && typeof r.overall_score === 'number'
			? fmtScore(r.overall_score)
			: '–';
</script>

<section class="recent" aria-labelledby="recent-h">
	<h2 id="recent-h">{heading}</h2>

	{#if loading}
		<p class="note" data-testid="history-loading">Loading your sessions…</p>
	{:else if error && rows.length === 0}
		<div class="problem" role="alert" data-testid="history-error">
			<p>Couldn’t load your sessions: {error}</p>
			<button type="button" class="btn sm" onclick={load}>Try again</button>
		</div>
	{:else if rows.length === 0}
		<p class="note empty" data-testid="history-empty">
			{interviewId !== undefined
				? 'You haven’t taken this interview yet.'
				: 'No sessions yet. Pick an interview above and start one.'}
		</p>
	{:else}
		<div class="list">
			{#each rows as r (r.id)}
				<div class="row" data-testid="history-row" data-status={r.status}>
					<span class="date">{when(r.started_at)}</span>
					{#if hasReport(r)}
						<a
							class="stretch title"
							href={resolve('/sessions/[id]/report', { id: r.id })}
							data-testid="history-link">{r.title ?? 'Untitled interview'}</a
						>
					{:else}
						<span class="title">{r.title ?? 'Untitled interview'}</span>
					{/if}
					<span class="status" class:failed={r.status === 'FAILED'}>{statusLabel[r.status]}</span>
					<span class="score" class:none={score(r) === '–'} data-testid="history-score"
						>{score(r)}</span
					>
				</div>
			{/each}
		</div>
		{#if error}<p class="error" role="alert">Couldn’t load more: {error}</p>{/if}
		{#if cursor}
			<button
				type="button"
				class="btn sm more"
				onclick={more}
				disabled={loadingMore}
				data-testid="load-more">{loadingMore ? 'Loading…' : 'Show older sessions'}</button
			>
		{/if}
	{/if}
</section>

<style>
	.recent {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding-top: 16px;
	}
	.list {
		display: flex;
		flex-direction: column;
	}
	.row {
		position: relative;
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		grid-template-areas: 'title score' 'meta score';
		gap: 2px 16px;
		align-items: center;
		padding: 10px 12px;
		border-bottom: 1px solid var(--line);
		font-size: 13px;
	}
	@media (hover: hover) and (pointer: fine) {
		.row:hover {
			background: var(--hover);
		}
	}
	.date {
		grid-area: meta;
		color: var(--sec);
	}
	.title {
		grid-area: title;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.status {
		display: none;
		color: var(--sec);
	}
	.status.failed,
	.problem p {
		color: var(--danger);
	}
	.score {
		grid-area: score;
		text-align: right;
		font-size: 14px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.score.none {
		color: var(--ter);
		font-weight: 400;
	}
	.empty {
		padding: 8px 0;
	}
	.problem {
		display: flex;
		align-items: center;
		gap: 12px;
	}
	.more {
		align-self: flex-start;
	}
	@media (min-width: 640px) {
		.row {
			grid-template-columns: 120px minmax(0, 1fr) 96px 64px;
			grid-template-areas: none;
			gap: 16px;
		}
		.date,
		.title,
		.score {
			grid-area: auto;
		}
		.status {
			display: block;
		}
	}
</style>
