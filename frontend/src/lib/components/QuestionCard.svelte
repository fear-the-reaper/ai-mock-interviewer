<script lang="ts">
	// One row of "Question by question": the score and a one-line note; open it for the answer,
	// the follow-up asked, what it covered and missed, each criterion's reason and score, a
	// stronger answer and what to avoid. Empty parts are left out (older reports).
	import { fmtDuration, fmtScore } from '../report';
	import type { QuestionResult } from '../types';

	let {
		q,
		criteria = [],
		note = '',
		open = $bindable(false)
	}: {
		q: QuestionResult;
		/** The rubric's criteria, so scores read "Technical depth" rather than an id. */
		criteria?: { id: string; name: string }[];
		/** The one-line verdict (analyze-v4 question_notes). */
		note?: string;
		open?: boolean;
	} = $props();

	const nameOf = (id: string) =>
		criteria.find((c) => c.id === id)?.name ??
		id.replace(/_/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase());
	const r = $derived(q.result);
	const answerMeta = $derived(
		q.metrics
			? [
					`Your answer · ${fmtDuration(q.metrics.answer_seconds)}`,
					`${Math.round(q.metrics.words_per_minute)} words a minute`
				].join(' · ')
			: 'Your answer'
	);
	const flag = $derived(
		q.status === 'ungraded'
			? 'Grading failed because of a system error. This question is not counted in the averages.'
			: q.status === 'no_answer'
				? 'No answer was given. Scored 1 on every criterion.'
				: ''
	);
</script>

<div class="qrow" data-testid="question-card">
	<button type="button" class="qhead" aria-expanded={open} onclick={() => (open = !open)}>
		<span class="n">{q.position}</span>
		<span class="what">
			<span class="text">{q.asked_text}</span>
			{#if note}<span class="note-line">{note}</span>{:else if flag}<span class="note-line"
					>{q.status === 'ungraded' ? 'Not graded' : 'No answer'}</span
				>{/if}
		</span>
		<span class="score" class:none={q.score === null}>{fmtScore(q.score)}</span>
		<svg
			class="chev"
			class:open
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
	</button>

	{#if open}
		<div class="body">
			{#if flag}
				<p class="flag" data-testid={q.status === 'ungraded' ? 'ungraded-flag' : 'no-answer-flag'}>
					{flag}
				</p>
			{/if}
			{#if r?.transcript || q.followups.length}
				<div class="block">
					<span class="cap" data-testid="metrics">{answerMeta}</span>
					{#if r?.transcript}<p class="transcript">{r.transcript}</p>{/if}
					{#each q.followups as f (f)}<span class="followup">Follow-up asked: “{f}”</span>{/each}
				</div>
			{:else if q.metrics}
				<span class="cap" data-testid="metrics">{answerMeta}</span>
			{/if}

			{#if r && (r.covered_points.length || r.missed_points.length)}
				<div class="cols">
					{#if r.covered_points.length}
						<div class="col">
							<span class="h">You covered</span>
							<ul class="marks">
								{#each r.covered_points as p (p)}<li>
										<span class="up" aria-hidden="true">✓</span><span>{p}</span>
									</li>{/each}
							</ul>
						</div>
					{/if}
					{#if r.missed_points.length}
						<div class="col">
							<span class="h">You missed</span>
							<ul class="marks">
								{#each r.missed_points as p (p)}<li>
										<span class="down" aria-hidden="true">–</span><span>{p}</span>
									</li>{/each}
							</ul>
						</div>
					{/if}
				</div>
			{/if}

			{#if r?.criteria.length}
				<div class="block">
					<span class="h">Scored on</span>
					{#each r.criteria as c (c.id)}
						<div class="crit">
							<span class="cname">{nameOf(c.id)}</span>
							<span>{c.reason}</span>
							<span class="cscore">{c.score}</span>
						</div>
					{/each}
				</div>
			{/if}

			{#if r && (r.should_have_said.length || r.avoid_saying.length)}
				<div class="cols">
					{#if r.should_have_said.length}
						<div class="col">
							<span class="h">A stronger answer would say</span>
							<ul>
								{#each r.should_have_said as p (p)}<li>{p}</li>{/each}
							</ul>
						</div>
					{/if}
					{#if r.avoid_saying.length}
						<div class="col">
							<span class="h">Avoid</span>
							<ul>
								{#each r.avoid_saying as p (p)}<li>{p}</li>{/each}
							</ul>
						</div>
					{/if}
				</div>
			{/if}
		</div>
	{/if}
</div>

<style>
	.qrow {
		display: flex;
		flex-direction: column;
		border-top: 1px solid var(--line);
	}
	.qhead {
		display: grid;
		grid-template-columns: 24px minmax(0, 1fr) 40px 20px;
		gap: 12px;
		align-items: start;
		padding: 20px 8px;
		border: 0;
		background: transparent;
		color: var(--ink);
		text-align: left;
	}
	@media (hover: hover) and (pointer: fine) {
		.qhead:hover {
			background: var(--hover);
		}
	}
	.n {
		padding-top: 1px;
		font-size: 14px;
		font-variant-numeric: tabular-nums;
		color: var(--ter);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	.text {
		font-size: 15px;
		font-weight: 500;
		line-height: 1.45;
	}
	.note-line {
		font-size: 13px;
		line-height: 1.5;
		color: var(--sec);
	}
	.score {
		font-size: 16px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
		text-align: right;
	}
	.score.none {
		color: var(--ter);
		font-weight: 400;
	}
	.chev {
		margin-top: 3px;
		color: var(--ter);
		transition: transform 200ms var(--ease-out);
	}
	.chev.open {
		transform: rotate(180deg);
	}
	.body {
		display: flex;
		flex-direction: column;
		gap: 28px;
		padding: 4px 8px 36px 44px;
	}
	.block {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.cap {
		font-size: 12px;
		font-weight: 600;
		color: var(--ter);
	}
	.transcript {
		font-size: 14px;
		line-height: 1.7;
	}
	.followup {
		font-size: 12px;
		color: var(--sec);
	}
	.flag {
		font-size: 14px;
		color: var(--sec);
	}
	.cols {
		display: grid;
		gap: 24px;
	}
	.col {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.h {
		font-size: 13px;
		font-weight: 600;
	}
	ul {
		margin: 0;
		padding-left: 18px;
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 14px;
		line-height: 1.55;
	}
	.marks {
		padding: 0;
		list-style: none;
		gap: 8px;
		line-height: 1.5;
	}
	.marks li {
		display: flex;
		gap: 8px;
	}
	.up {
		color: var(--up);
		font-weight: 600;
	}
	.down {
		color: var(--danger);
		font-weight: 600;
	}
	.crit {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 32px;
		gap: 2px 16px;
		font-size: 14px;
		line-height: 1.5;
	}
	.cname {
		grid-column: 1 / -1;
		color: var(--sec);
	}
	.cscore {
		grid-column: 2;
		grid-row: 1;
		text-align: right;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
	}
	@media (min-width: 640px) {
		.qhead {
			grid-template-columns: 32px minmax(0, 1fr) 56px 20px;
		}
		.body {
			padding-left: 52px;
		}
		.cols {
			grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
			gap: 32px;
		}
		.crit {
			grid-template-columns: 180px minmax(0, 1fr) 32px;
			gap: 16px;
		}
		.cname {
			grid-column: auto;
		}
		.cscore {
			grid-column: auto;
			grid-row: auto;
		}
	}
</style>
