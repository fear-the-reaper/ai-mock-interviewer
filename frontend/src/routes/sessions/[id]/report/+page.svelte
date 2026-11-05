<script lang="ts">
	import { pageTitle } from '../../../../lib/brand';
	import { onDestroy, onMount } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { api, ApiError } from '../../../../lib/api';
	import { loadSession, type SessionPage } from '../../../../lib/sessions';
	import { library, type ProgressPoint } from '../../../../lib/library';
	import { requireAuth } from '../../../../lib/guard';
	import { fmtScore, sortByPosition, statusCopy } from '../../../../lib/report';
	import ReportView from '../../../../lib/components/ReportView.svelte';
	import { interviewType } from '../../../../lib/tags';
	import QuestionCard from '../../../../lib/components/QuestionCard.svelte';
	import PageHead from '../../../../lib/components/PageHead.svelte';
	import type { QuestionResult, Report } from '../../../../lib/types';

	const id = $derived(page.params.id ?? '');
	let interview = $state<SessionPage | null>(null);
	let report: Report | null = $state(null);
	let partial: QuestionResult[] = $state([]);
	let progress: ProgressPoint[] = $state([]);
	let phase: 'loading' | 'pending' | 'ready' | 'partial' | 'error' = $state('loading');
	let error = $state('');
	let timer: ReturnType<typeof setTimeout> | null = null;

	async function load() {
		try {
			const session = await loadSession(id);
			interview = session;
			const base = '/sessions';
			try {
				report = await api.get<Report>(`${base}/${id}/report`);
				if (session.interview_id !== null) {
					// Progress is a bonus: a missing interview (deleted) or an error just hides it.
					progress = await library.getProgress(session.interview_id).catch(() => []);
				}
				phase = 'ready';
				return;
			} catch (e) {
				if (!(e instanceof ApiError && e.status === 404)) throw e;
			}
			if (interview.status === 'IN_PROGRESS' || interview.status === 'ANALYZING') {
				phase = 'pending';
				timer = setTimeout(load, 3000);
				return;
			}
			partial = sortByPosition(await api.get<QuestionResult[]>(`${base}/${id}/questions`));
			phase = 'partial';
		} catch (e) {
			error = e instanceof ApiError ? e.detail : String(e);
			phase = 'error';
		}
	}

	onMount(async () => {
		if (await requireAuth(`/sessions/${id}/report`)) await load();
	});
	onDestroy(() => {
		if (timer) clearTimeout(timer);
	});

	const againHref = $derived(
		interview?.interview_id != null
			? resolve('/interviews/[id]', { id: String(interview.interview_id) })
			: null
	);
	const names = $derived(
		interview?.rubric_snapshot.criteria.map((c) => ({ id: c.id, name: c.name })) ?? []
	);
	const partialAverage = $derived.by(() => {
		const g = partial.filter((q) => q.score !== null);
		return g.length ? g.reduce((sum, q) => sum + (q.score ?? 0), 0) / g.length : null;
	});
</script>

<svelte:head><title>{pageTitle('Report')}</title></svelte:head>

{#if phase === 'ready' && interview && report}
	<ReportView
		{interview}
		{report}
		{progress}
		{againHref}
		persona={interview.persona}
		askType={interviewType(interview.tags)}
	/>
{:else}
	<div class="page report">
		{#if phase === 'loading'}
			<p class="note">Loading…</p>
		{:else if phase === 'pending'}
			<PageHead
				title="Putting your feedback together"
				lede="Grading finishes in the background. This page refreshes on its own."
			/>
			<section class="pending" data-testid="report-pending">
				<div class="track" aria-hidden="true"><span></span></div>
			</section>
		{:else if phase === 'error'}
			<p class="error">{error}</p>
		{:else if phase === 'partial' && interview}
			<header class="partial-head">
				<PageHead title={interview.bank_snapshot.title} lede="This interview did not finish.">
					<a class="btn" href={resolve('/interviews')}>Back to interviews</a>
				</PageHead>
				<p class="banner" data-testid="cancelled-banner">
					{statusCopy[interview.status] ?? 'This interview did not complete.'}
				</p>
			</header>
			{#if partial.length === 0}
				<p class="note">No question was graded before it ended.</p>
			{:else}
				<section class="partial">
					<p class="overall">
						<span class="big">{fmtScore(partialAverage)}</span> <span class="of">/ 5</span>
						<span class="note"
							>average of the {partial.filter((q) => q.status === 'graded').length} graded answers</span
						>
					</p>
					<div>
						{#each partial as q, i (q.position)}
							<QuestionCard {q} criteria={names} open={i === 0} />
						{/each}
					</div>
				</section>
			{/if}
		{/if}
	</div>
{/if}

<style>
	.partial-head {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	.banner {
		padding: 10px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
		font-size: 14px;
		color: var(--warn);
	}
	.partial {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	.overall {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 10px;
	}
	.big {
		font-size: 44px;
		line-height: 1;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.of {
		font-size: 16px;
		color: var(--sec);
	}
	.track {
		height: 4px;
		max-width: 26rem;
		border-radius: 2px;
		background: var(--track);
		overflow: hidden;
	}
	.track span {
		display: block;
		width: 30%;
		height: 100%;
		background: var(--accent);
	}
	@media (prefers-reduced-motion: no-preference) {
		.track span {
			animation: sweep 1.6s cubic-bezier(0.77, 0, 0.175, 1) infinite;
		}
	}
	@keyframes sweep {
		from {
			transform: translateX(-100%);
		}
		to {
			transform: translateX(340%);
		}
	}
</style>
