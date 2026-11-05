<script lang="ts">
	// The report (docs/design/prototype/Report.dc.html), top to bottom: the score, verdict and
	// what you talked about; progress across your sessions (AMI-45); areas to improve; what went
	// well and say more of · say less of; scores; how you sounded; question by question; practise
	// next. Parts that need analyze-v4 or the
	// read-time fields (AMI-43) are left out when a report doesn't have them; no empty headings.
	import AskQuestions from './AskQuestions.svelte';
	import type { InterviewType } from '../tags';
	import { resolve } from '$app/paths';
	import ScoreBar from './ScoreBar.svelte';
	import QuestionCard from './QuestionCard.svelte';
	import TrackingSection from '../progress/TrackingSection.svelte';
	import { hasTracking } from '../tracking';
	import { personaLead } from '../room';
	import {
		criterionBars,
		deliveryView,
		fmtScore,
		improvementsView,
		practiseWhy,
		sortByPosition,
		statusCopy
	} from '../report';
	import {
		deltasFor,
		deltaWord,
		fmtDelta,
		interviewSummary,
		progressText,
		scoredPoints
	} from '../progress';
	import type { InterviewRow, Report } from '../types';
	import type { ProgressPoint } from '../library';

	let {
		interview,
		report,
		progress = [],
		againHref = null,
		persona = '',
		askType = null
	}: {
		interview: InterviewRow;
		report: Report;
		progress?: ProgressPoint[];
		/** The interview's page, to take it again (null when the interview was deleted). */
		againHref?: string | null;
		/** The interviewer persona from the session snapshot. */
		persona?: string;
		/** The interview's type (AMI-64), for "Questions you could ask the …"; null hides it. */
		askType?: InterviewType | null;
	} = $props();

	const sessionId = $derived(report.session_id ?? report.interview_id);
	const title = $derived(interview.bank_snapshot.title);
	const questions = $derived(sortByPosition(report.questions));
	const names = $derived(
		interview.rubric_snapshot.criteria.map((c) => ({ id: c.id, name: c.name }))
	);
	const bars = $derived(criterionBars(interview.rubric_snapshot, report.criteria));
	const improvements = $derived(improvementsView(report));
	const delivery = $derived(deliveryView(report));
	const notice = $derived(statusCopy[interview.status]);
	// the backend's deltas (AMI-41); for older reports, worked out from the progress series
	const deltas = $derived(
		deltasFor(report, scoredPoints(progress), sessionId, interview.rubric_snapshot)
	);
	const lastDelta = $derived(deltas?.overall?.vs_previous ?? null);
	const criterionNotes = $derived(report.analysis.criterion_notes ?? {});
	const questionNotes = $derived(report.analysis.question_notes ?? {});
	const practise = $derived(report.practise_next ?? []);
	const talked = $derived(interviewSummary(report));
	const strengths = $derived(report.analysis.strengths);
	const sayMore = $derived(report.analysis.say_more);
	const sayLess = $derived(report.analysis.avoid_saying);
	const attempt = $derived.by(() => {
		const i = progress.findIndex((p) => p.session_id === sessionId);
		return i >= 0 ? i + 1 : null;
	});
	const meta = $derived.by(() => {
		const end = interview.ended_at ?? interview.started_at;
		const day = new Date(end).toLocaleString(undefined, {
			day: 'numeric',
			month: 'short',
			year: 'numeric'
		});
		const mins = interview.ended_at
			? Math.max(
					1,
					Math.round((+new Date(interview.ended_at) - +new Date(interview.started_at)) / 60000)
				)
			: null;
		const who = personaLead(persona);
		return [
			day,
			mins ? `${mins} minute${mins === 1 ? '' : 's'}` : '',
			`${questions.length} question${questions.length === 1 ? '' : 's'}`,
			who ? `with ${who}` : ''
		]
			.filter(Boolean)
			.join(' · ');
	});
	const weightLabel = (share: number, i: number) =>
		`${Math.round(share * 100)}%${i === 0 ? ' of the score' : ''}`;
	let openQ: Record<number, boolean> = $state({});
	const isOpen = (pos: number, i: number) => openQ[pos] ?? i === 0;
</script>

<div class="page report" data-testid="report">
	<header class="head">
		<div class="crumbs">
			<nav class="crumb" aria-label="Breadcrumb">
				{#if againHref}
					<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
					<a href={againHref}>{title}</a>
				{:else}
					<a href={resolve('/analysis')}>Analysis</a>
				{/if}
				<span class="sep" aria-hidden="true">/</span>
				<span class="here">{attempt ? `Attempt ${attempt}` : 'Report'}</span>
			</nav>
			{#if againHref}
				<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
				<a class="btn primary" href={againHref} data-testid="take-again">Take it again</a>
			{/if}
		</div>
		<div class="title-row">
			<div class="title">
				<h1>{title}</h1>
				<p class="meta">{meta}</p>
			</div>
			<div class="score-block">
				<p class="overall" data-testid="overall-score">
					<span class="big">{fmtScore(report.overall_score)}</span> <span class="of">/ 5</span>
				</p>
				{#if typeof lastDelta === 'number'}
					<span class="delta" data-direction={deltaWord(lastDelta)}
						>{fmtDelta(lastDelta)} since last attempt</span
					>
				{/if}
			</div>
		</div>
		{#if report.analysis.summary?.trim()}
			<p class="verdict" data-testid="summary">{report.analysis.summary.trim()}</p>
		{/if}
		{#if talked}
			<div class="talked" data-testid="interview-summary">
				<span class="cap">What you talked about</span>
				<p>{talked}</p>
			</div>
		{/if}
		{#if notice}<p class="banner" data-testid="cancelled-banner">{notice}</p>{/if}
	</header>

	{#if hasTracking(report.tracking)}
		<TrackingSection tracking={report.tracking} summary={progressText(report)?.summary ?? ''} />
	{/if}

	{#if improvements.length}
		<section class="part" data-testid="improvements">
			<div class="sec-head">
				<h2>Areas to improve</h2>
				<p class="sub">
					Ordered by how much each would raise your score. Each comes from what you actually said.
				</p>
			</div>
			<ol class="areas">
				{#each improvements as m (m.n)}
					<li class="area">
						<span class="n">{m.n}</span>
						<div class="area-body">
							<div class="area-head">
								<div class="area-title">
									<h3>{m.title}</h3>
									{#if m.seen}<span class="seen">{m.seen}</span>{/if}
									{#if m.status}<span class="status" data-status={m.status}>{m.statusLabel}</span
										>{/if}
								</div>
								{#if m.why}<p class="why">{m.why}</p>{/if}
							</div>
							{#if m.quote}
								<div class="quote">
									<span class="cap">You said</span>
									<p class="said">“{m.quote}”</p>
								</div>
							{/if}
							{#if m.steps.length}
								<div class="steps">
									<span class="h">How to improve</span>
									{#if m.steps.length === 1 && !m.why}
										<p>{m.steps[0]}</p>
									{:else}
										<ul>
											{#each m.steps as s (s)}<li>{s}</li>{/each}
										</ul>
									{/if}
								</div>
							{/if}
							{#if m.better}
								<div class="quote">
									<span class="cap">A stronger version</span>
									<p>“{m.better}”</p>
								</div>
							{/if}
						</div>
					</li>
				{/each}
			</ol>
		</section>
	{/if}

	{#if strengths.length || sayMore.length || sayLess.length}
		<section
			class="part two"
			class:single={!strengths.length || !(sayMore.length || sayLess.length)}
		>
			{#if strengths.length}
				<div class="col">
					<h2 class="h16">What went well</h2>
					<ul class="list">
						{#each strengths as s (s)}<li>{s}</li>{/each}
					</ul>
				</div>
			{/if}
			{#if sayMore.length || sayLess.length}
				<div class="col">
					<h2 class="h16">Say more of · say less of</h2>
					<ul class="list">
						{#each sayMore as s (s)}<li><span class="lead">More:</span> {s}</li>{/each}
						{#each sayLess as s (s)}<li><span class="lead">Less:</span> {s}</li>{/each}
					</ul>
				</div>
			{/if}
		</section>
	{/if}

	{#if bars.length}
		<section class="part ruled" data-testid="scores">
			<h2>Scores</h2>
			<div class="bars">
				{#each bars as b, i (b.id)}
					<ScoreBar
						name={b.name}
						score={b.score}
						weight={weightLabel(b.share, i)}
						delta={deltas?.criteria?.[b.id]?.vs_previous ?? null}
						note={criterionNotes[b.id] ?? ''}
					/>
				{/each}
			</div>
		</section>
	{/if}

	{#if delivery.length}
		<section class="part ruled" data-testid="delivery">
			<div class="sec-head">
				<h2>How you sounded</h2>
				<p class="sub">Measured from your answers, not judged by the model.</p>
			</div>
			<div class="delivery">
				{#each delivery as d (d.label)}
					<div class="measure">
						<span class="label">{d.label}</span>
						<span class="value">{d.value}</span>
						{#if d.note}<span class="dnote" data-tone={d.tone}>{d.note}</span>{/if}
					</div>
				{/each}
			</div>
		</section>
	{/if}

	{#if questions.length}
		<section class="part ruled tight" data-testid="question-list">
			<div class="sec-head pad">
				<h2>Question by question</h2>
				<p class="sub">
					Open a question to see your answer, what it covered, what it missed and how to answer it
					better.
				</p>
			</div>
			<div>
				{#each questions as q, i (q.position)}
					<QuestionCard
						{q}
						criteria={names}
						note={questionNotes[q.question_id] ?? ''}
						bind:open={() => isOpen(q.position, i), (v) => (openQ = { ...openQ, [q.position]: v })}
					/>
				{/each}
			</div>
		</section>
	{/if}

	{#if practise.length}
		<section class="part ruled" data-testid="practise-next">
			<div class="sec-head">
				<h2>Practise next</h2>
				<p class="sub">Questions from your library that target the areas above.</p>
			</div>
			<div class="practise">
				{#each practise as p (p.question_id)}
					<div class="prow">
						<span class="ptext">
							<span class="pq">{p.text}</span>
							{#if practiseWhy(p.tags, p.targets)}<span class="pwhy"
									>{practiseWhy(p.tags, p.targets)}</span
								>{/if}
						</span>
						{#if againHref}
							<!-- the interview's editor, where Add from library lists it -->
							<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
							<a class="btn" href={againHref}>Add to an interview</a>
						{/if}
					</div>
				{/each}
			</div>
		</section>
	{/if}

	{#if askType}
		<!-- AskQuestions draws its own rules -->
		<section class="part" data-testid="report-ask">
			<AskQuestions type={askType} />
		</section>
	{/if}
</div>

<style>
	.head {
		display: flex;
		flex-direction: column;
		gap: 22px;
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
	.crumbs .btn {
		height: 32px;
	}
	.title-row {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		justify-content: space-between;
		gap: 24px;
	}
	.title {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	h1 {
		font-size: 28px;
	}
	.meta {
		font-size: 14px;
		color: var(--sec);
	}
	.score-block {
		display: flex;
		align-items: baseline;
		gap: 10px;
	}
	.overall {
		display: flex;
		align-items: baseline;
		gap: 10px;
	}
	.big {
		font-size: 52px;
		line-height: 1;
		font-weight: 600;
		letter-spacing: -0.02em;
		font-variant-numeric: tabular-nums;
	}
	.of {
		font-size: 16px;
		color: var(--sec);
	}
	.delta {
		font-size: 13px;
		font-weight: 600;
		color: var(--flat);
	}
	.delta[data-direction='up'] {
		color: var(--up);
	}
	.delta[data-direction='down'] {
		color: var(--danger);
	}
	.verdict {
		font-size: 16px;
		line-height: 1.65;
	}
	.talked {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding-left: 16px;
		border-left: 2px solid var(--line);
	}
	.talked p {
		font-size: 14px;
		line-height: 1.65;
		color: var(--sec);
	}
	.banner {
		padding: 10px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
		font-size: 14px;
		color: var(--warn);
	}

	.part {
		display: flex;
		flex-direction: column;
		gap: 20px;
	}
	.part.ruled {
		padding-top: 32px;
		border-top: 1px solid var(--line);
	}
	.part.tight {
		gap: 8px;
	}
	.sec-head {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.sec-head.pad {
		padding-bottom: 12px;
	}
	h2 {
		font-size: 18px;
	}
	.h16 {
		font-size: 16px;
	}
	.sub {
		font-size: 14px;
		color: var(--sec);
	}

	.areas {
		margin: 0;
		padding: 0;
		list-style: none;
		display: flex;
		flex-direction: column;
	}
	.area {
		display: grid;
		grid-template-columns: 32px minmax(0, 1fr);
		gap: 16px;
		padding: 28px 0;
		border-top: 1px solid var(--line);
	}
	.area .n {
		padding-top: 1px;
		font-size: 15px;
		font-variant-numeric: tabular-nums;
		color: var(--ter);
	}
	.area-body {
		display: flex;
		flex-direction: column;
		gap: 16px;
		min-width: 0;
	}
	.area-head {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.area-title {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px 10px;
	}
	.area-title h3 {
		font-size: 16px;
	}
	.seen {
		font-size: 12px;
		color: var(--sec);
	}
	.status {
		font-size: 12px;
		font-weight: 500;
		color: var(--sec);
	}
	.status[data-status='repeated'] {
		color: var(--warn);
	}
	.status[data-status='improving'] {
		color: var(--up);
	}
	.why,
	.steps p {
		font-size: 14px;
		line-height: 1.6;
		color: var(--sec);
	}
	.steps p {
		color: var(--ink);
	}
	.quote {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding-left: 14px;
	}
	.cap {
		font-size: 12px;
		font-weight: 600;
		color: var(--ter);
	}
	.quote p {
		font-size: 14px;
		line-height: 1.6;
	}
	.said {
		font-style: italic;
	}
	.steps {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.h {
		font-size: 13px;
		font-weight: 600;
	}
	.steps ul,
	.list {
		margin: 0;
		padding-left: 18px;
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 14px;
		line-height: 1.6;
	}

	.two {
		display: grid;
		gap: 32px 40px;
		padding-top: 32px;
		border-top: 1px solid var(--line);
	}
	.col {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.list {
		gap: 10px;
	}
	.lead {
		font-weight: 500;
	}

	.bars {
		display: flex;
		flex-direction: column;
		gap: 22px;
	}

	.delivery {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 24px;
	}
	.measure {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.label {
		font-size: 12px;
		color: var(--sec);
	}
	.value {
		font-size: 22px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.dnote {
		font-size: 12px;
		line-height: 1.45;
		color: var(--sec);
	}
	.dnote[data-tone='good'] {
		color: var(--up);
	}
	.dnote[data-tone='watch'] {
		color: var(--warn);
	}

	.practise {
		display: flex;
		flex-direction: column;
	}
	.prow {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		gap: 16px;
		align-items: center;
		padding: 16px 0;
		border-top: 1px solid var(--line);
	}
	.ptext {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.pq {
		font-size: 14px;
		font-weight: 500;
	}
	.pwhy {
		font-size: 12px;
		color: var(--sec);
	}
	.prow .btn {
		height: 30px;
	}

	@media (min-width: 640px) {
		.two {
			grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
		}
		.two.single {
			grid-template-columns: minmax(0, 1fr);
		}
		.delivery {
			grid-template-columns: repeat(5, minmax(0, 1fr));
		}
	}
	@media (max-width: 520px) {
		.big {
			font-size: 44px;
		}
		.prow {
			grid-template-columns: minmax(0, 1fr);
			gap: 10px;
		}
		.prow .btn {
			justify-self: start;
		}
	}
</style>
