<script lang="ts">
	// One criterion in Scores: its weight share, the change since the last attempt, the score, a
	// thin bar (score out of 5) and a one-line note when the analysis wrote one.
	import { fmtScore } from '../report';
	import { deltaWord, fmtDelta } from '../progress';

	let {
		name,
		score,
		weight,
		delta = null,
		note = ''
	}: {
		name: string;
		score: number | null;
		/** "40% of the score" or "20%". */
		weight: string;
		delta?: number | null;
		note?: string;
	} = $props();
	const pct = $derived(score === null ? 0 : Math.max(0, Math.min(100, (score / 5) * 100)));
	const dir = $derived(deltaWord(delta));
</script>

<div class="crit" data-testid="score-bar">
	<div class="line">
		<span class="name">{name} <span class="weight">{weight}</span></span>
		<span class="delta" data-direction={dir}
			>{typeof delta === 'number' ? fmtDelta(delta) : ''}</span
		>
		<span class="value">{fmtScore(score)}</span>
	</div>
	<div
		class="track"
		role="progressbar"
		aria-label={name}
		aria-valuemin="0"
		aria-valuemax="5"
		aria-valuenow={score ?? undefined}
	>
		<div class="fill" style:width="{pct}%"></div>
	</div>
	{#if note}<span class="note">{note}</span>{/if}
</div>

<style>
	.crit {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.line {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 64px 48px;
		gap: 12px;
		align-items: baseline;
	}
	.name {
		font-size: 14px;
		font-weight: 500;
	}
	.weight {
		font-size: 12px;
		font-weight: 400;
		color: var(--ter);
	}
	.delta {
		text-align: right;
		font-size: 12px;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
		color: var(--flat);
	}
	.delta[data-direction='up'] {
		color: var(--up);
	}
	.delta[data-direction='down'] {
		color: var(--danger);
	}
	.value {
		text-align: right;
		font-size: 15px;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
	}
	.track {
		height: 4px;
		border-radius: 2px;
		background: var(--track);
	}
	.fill {
		height: 4px;
		border-radius: 2px;
		background: var(--ink);
	}
	.note {
		font-size: 13px;
		line-height: 1.55;
		color: var(--sec);
	}
</style>
