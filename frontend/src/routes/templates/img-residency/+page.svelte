<script lang="ts">
	import { pageTitle } from '../../../lib/brand';
	// The IMG Residency Template (AMI-66): the four starter interviews of a residency interview
	// day on one page, in type order, each with its questions, the user's record, Start (the
	// interview page's own start code) and the questions they could ask. Sections, not cards.
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { ApiError } from '../../../lib/api';
	import { requireAuth } from '../../../lib/guard';
	import {
		library,
		type InterviewDetail,
		type InterviewRow,
		type QuestionRow
	} from '../../../lib/library';
	import { clientLog } from '../../../lib/clientlog';
	import { fmtScore } from '../../../lib/report';
	import { personaLead } from '../../../lib/room';
	import { nameProblem } from '../../../lib/profile';
	import { startInterview } from '../../../lib/start';
	import {
		interviewType,
		splitTemplate,
		tagLabel,
		TEMPLATE_INTRO,
		TEMPLATE_LEDE,
		TEMPLATE_PATH,
		TEMPLATE_TAG,
		TEMPLATE_TITLE,
		type InterviewType
	} from '../../../lib/tags';
	import PageHead from '../../../lib/components/PageHead.svelte';
	import AskQuestions from '../../../lib/components/AskQuestions.svelte';
	import Spinner from '../../../lib/components/Spinner.svelte';

	type Step = { row: InterviewRow; questions: QuestionRow[]; type: InterviewType | null };

	let steps: Step[] = $state([]);
	let loading = $state(true);
	let loadError = $state('');
	let startingId: number | null = $state(null);
	let issueFor: number | null = $state(null);
	let startError = $state('');
	let needName = $state(false);
	let fullName = $state('');

	const nameError = $derived(needName ? nameProblem(fullName) : null);
	const practised = $derived(steps.filter((s) => (s.row.attempts ?? 0) > 0).length);

	/** The questions in the order they are asked. */
	function ordered(d: InterviewDetail): QuestionRow[] {
		const at = new Map(d.question_ids.map((id, i) => [id, i]));
		return [...d.questions].sort((a, b) => (at.get(a.id) ?? 0) - (at.get(b.id) ?? 0));
	}

	function record(r: InterviewRow): string {
		const n = r.attempts ?? 0;
		if (!n) return 'Not practised yet';
		const best = typeof r.best_score === 'number' ? ` · best ${fmtScore(r.best_score)}` : '';
		return `Practised ${n} ${n === 1 ? 'time' : 'times'}${best}`;
	}

	onMount(async () => {
		if (!(await requireAuth(TEMPLATE_PATH))) return;
		try {
			const { template } = splitTemplate(await library.listInterviews(TEMPLATE_TAG));
			const details = await Promise.all(template.map((r) => library.getInterview(r.id)));
			steps = template.map((row, i) => ({
				row,
				questions: ordered(details[i]),
				type: interviewType(row.tags)
			}));
			clientLog.log(
				'page',
				'info',
				`template: ${steps.length} interviews, ${steps.filter((s) => (s.row.attempts ?? 0) > 0).length} practised`
			);
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
			clientLog.log('page', 'error', `template page could not load: ${loadError}`);
		} finally {
			loading = false;
		}
	});

	/** Start, exactly as the interview page's Start session (start.ts). */
	async function start(id: number) {
		startError = '';
		issueFor = id;
		startingId = id;
		try {
			const out = await startInterview(id, {
				fullName: needName ? fullName : null,
				returnTo: TEMPLATE_PATH
			});
			if (out.kind === 'started') needName = false;
			else if (out.kind === 'need_name') {
				needName = true;
				startError = out.message;
			} else if (out.kind === 'error') startError = out.message;
		} finally {
			startingId = null;
		}
	}
</script>

<svelte:head><title>{pageTitle(TEMPLATE_TITLE)}</title></svelte:head>

<div class="page narrow" data-testid="template-page">
	<nav class="crumb" aria-label="Breadcrumb">
		<a href={resolve('/interviews')}>Interviews</a>
		<span class="sep" aria-hidden="true">/</span>
		<span class="here">{TEMPLATE_TITLE}</span>
	</nav>

	<div class="head">
		<PageHead title={TEMPLATE_TITLE} lede={TEMPLATE_LEDE} />
		<p class="intro">{TEMPLATE_INTRO}</p>
		{#if steps.length}
			<p class="progress" data-testid="template-progress">
				{practised} of {steps.length} practised
			</p>
		{/if}
	</div>

	{#if loading}
		<p class="note">Loading…</p>
	{:else if loadError}
		<p class="error" role="alert" data-testid="template-error">{loadError}</p>
	{:else if steps.length === 0}
		<p class="note" data-testid="template-empty">The template isn’t available yet.</p>
	{:else}
		<ol class="steps">
			{#each steps as s, i (s.row.id)}
				<li class="step" data-testid="template-step" aria-labelledby={`step-${s.row.id}`}>
					<div class="step-head">
						<div class="what">
							<span class="kicker" data-testid="step-label"
								>{i + 1} · {s.type ? tagLabel(s.type) : 'Interview'}</span
							>
							<h2 id={`step-${s.row.id}`}>{s.row.title}</h2>
							{#if s.row.interviewer_persona}
								<p class="who" data-testid="step-persona">
									{personaLead(s.row.interviewer_persona)}
								</p>
							{/if}
							<p class="record" data-testid="step-record">{record(s.row)}</p>
						</div>
						<div class="actions">
							<a
								class="btn"
								href={resolve('/interviews/[id]', { id: String(s.row.id) })}
								data-testid="step-open">Open</a
							>
							<button
								type="button"
								class="btn primary"
								disabled={startingId !== null || (needName && issueFor === s.row.id && !!nameError)}
								aria-busy={startingId === s.row.id}
								onclick={() => start(s.row.id)}
								data-testid="step-start"
								>{#if startingId === s.row.id}<Spinner />{/if}{startingId === s.row.id
									? 'Preparing your interviewer…'
									: 'Start'}</button
							>
						</div>
					</div>

					{#if issueFor === s.row.id && (needName || startError)}
						<div class="issue">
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
							{#if startError}<p class="error" role="alert" data-testid="step-error">
									{startError}
								</p>{/if}
						</div>
					{/if}

					<ol class="qs" data-testid="step-questions">
						{#each s.questions as q (q.id)}<li>{q.question}</li>{/each}
					</ol>

					{#if s.type}<div class="ask-wrap"><AskQuestions type={s.type} /></div>{/if}
				</li>
			{/each}
		</ol>
	{/if}
</div>

<style>
	.crumb {
		margin-bottom: 20px;
		font-size: 13px;
		color: var(--sec);
	}
	.crumb a {
		color: var(--sec);
		text-decoration: none;
	}
	@media (hover: hover) and (pointer: fine) {
		.crumb a:hover {
			color: var(--ink);
		}
	}
	.sep {
		margin: 0 4px;
		color: var(--ter);
	}
	.here {
		color: var(--ink);
	}
	.head {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding-bottom: 8px;
	}
	.intro {
		max-width: 620px;
		font-size: 14px;
		line-height: 1.55;
		color: var(--sec);
	}
	.progress {
		font-size: 13px;
		font-weight: 500;
		color: var(--ink);
		font-variant-numeric: tabular-nums;
	}
	.steps {
		margin: 24px 0 0;
		padding: 0;
		list-style: none;
	}
	.step {
		display: flex;
		flex-direction: column;
		gap: 16px;
		padding: 28px 0;
		border-top: 1px solid var(--line);
	}
	.step-head {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		justify-content: space-between;
		gap: 16px;
	}
	.what {
		flex: 1 1 320px;
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.kicker {
		font-size: 12px;
		font-weight: 500;
		color: var(--sec);
		font-variant-numeric: tabular-nums;
	}
	h2 {
		font-size: 17px;
		line-height: 1.35;
		font-weight: 600;
	}
	.who {
		font-size: 13px;
		color: var(--sec);
	}
	.record {
		margin-top: 4px;
		font-size: 13px;
		color: var(--ter);
		font-variant-numeric: tabular-nums;
	}
	.actions {
		display: flex;
		gap: 8px;
	}
	.actions .btn {
		height: 34px;
	}
	.issue {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.issue label {
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 360px;
		font-size: 13px;
		font-weight: 500;
	}
	.qs {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin: 0;
		padding-left: 22px;
		font-size: 14px;
		line-height: 1.5;
	}
	.qs li::marker {
		color: var(--ter);
		font-variant-numeric: tabular-nums;
	}
	/* the next step's divider closes the list */
	.ask-wrap :global(.ask) {
		border-bottom: 0;
	}
</style>
