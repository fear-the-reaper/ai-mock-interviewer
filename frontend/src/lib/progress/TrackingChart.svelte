<script lang="ts">
	// The overall score over every session, oldest first, this session last and highlighted: a
	// larger point, its score above it and its date in bold. One series, so no legend: the section
	// names it. A 2px line on a recessive grid; hover or keyboard focus on a point (the hit target
	// is larger than the point) shows the interview, date and score; a table view lists them all.
	import { fmtScore } from '../report';
	import { linePath, SCORE_MAX, SCORE_MIN, xAt, yAt, type ChartGeom } from '../progress';
	import { labelled, sessionLabel } from '../tracking';
	import type { TrackingSession } from '../types';

	let { sessions }: { sessions: TrackingSession[] } = $props();

	let width = $state(720);
	let hover: number | null = $state(null);
	const g: ChartGeom = $derived({
		width: Math.max(280, width),
		height: 200,
		pad: { top: 28, right: 24, bottom: 30, left: 36 }
	});
	const n = $derived(sessions.length);
	const current = $derived(
		Math.max(
			0,
			sessions.findIndex((s) => s.current)
		)
	);
	const values = $derived(sessions.map((s) => s.overall_score));
	const ticks = Array.from({ length: SCORE_MAX - SCORE_MIN + 1 }, (_, i) => SCORE_MAX - i);
	const show = $derived(labelled(n, g.width - g.pad.left - g.pad.right, current));
	const labels = $derived(sessions.map((s) => sessionLabel(s)));
	const tip = $derived(hover === null ? null : sessions[hover]);
	const tipX = $derived(hover === null ? 0 : xAt(hover, n, g));
	const tipY = $derived(hover === null ? 0 : yAt(sessions[hover]?.overall_score ?? SCORE_MIN, g));
	const aria = (s: TrackingSession, i: number) =>
		`${labels[i]}, ${s.title}${s.current ? ' (this session)' : ''}: ${fmtScore(s.overall_score)}`;
	const summary = $derived(
		`Overall score for each of your ${n} sessions, oldest first: ` +
			sessions
				.map((s, i) => `${fmtScore(s.overall_score)}${i === n - 1 ? ' this session' : ''}`)
				.join(', ') +
			'.'
	);
</script>

<figure class="chart" data-testid="tracking-chart">
	<div class="plot" bind:clientWidth={width}>
		<svg
			viewBox={`0 0 ${g.width} ${g.height}`}
			width="100%"
			height={g.height}
			role="img"
			aria-label={summary}
		>
			{#each ticks as t (t)}
				<line class="grid" x1={g.pad.left} x2={g.width - g.pad.right} y1={yAt(t, g)} y2={yAt(t, g)}
				></line>
				<text class="axis" x={g.pad.left - 12} y={yAt(t, g)} dy="0.32em" text-anchor="end">{t}</text
				>
			{/each}
			{#if tip}
				<line class="cross" x1={tipX} x2={tipX} y1={g.pad.top - 8} y2={g.height - g.pad.bottom}
				></line>
			{/if}
			<path class="line" d={linePath(values, g)}></path>
			{#each sessions as s, i (s.session_id)}
				{#if typeof s.overall_score === 'number'}
					<circle
						class="pt"
						cx={xAt(i, n, g)}
						cy={yAt(s.overall_score, g)}
						r={s.current ? 6 : 4.5}
						data-testid={s.current ? 'current-point' : 'point'}
					></circle>
				{/if}
				{#if show[i]}
					<text
						class="date"
						class:cur={s.current}
						x={xAt(i, n, g)}
						y={g.height - 6}
						text-anchor="middle">{labels[i]}</text
					>
				{/if}
			{/each}
			{#if typeof sessions[current]?.overall_score === 'number'}
				<text
					class="value"
					x={xAt(current, n, g)}
					y={yAt(sessions[current].overall_score ?? SCORE_MIN, g) - 14}
					text-anchor="middle">{fmtScore(sessions[current].overall_score)}</text
				>
			{/if}
			{#each sessions as s, i (s.session_id)}
				{#if typeof s.overall_score === 'number'}
					<circle
						class="hit"
						role="button"
						tabindex="0"
						aria-label={aria(s, i)}
						cx={xAt(i, n, g)}
						cy={yAt(s.overall_score, g)}
						r="18"
						onmouseenter={() => (hover = i)}
						onmouseleave={() => (hover = null)}
						onfocus={() => (hover = i)}
						onblur={() => (hover = null)}
						onkeydown={(e) => {
							if (e.key === 'Escape') hover = null;
						}}
						data-testid="chart-hit"
					></circle>
				{/if}
			{/each}
		</svg>
		{#if tip}
			<div
				class="tip"
				role="status"
				style:left={`clamp(84px, ${tipX}px, calc(100% - 84px))`}
				style:top={`${tipY}px`}
				data-testid="chart-tooltip"
			>
				<span class="tdate">{labels[hover ?? 0]}</span>
				<span class="ttitle">{tip.title}{tip.current ? ' (this session)' : ''}</span>
				<span class="tscore">{fmtScore(tip.overall_score)}</span>
			</div>
		{/if}
	</div>
	<details class="table">
		<summary>Show as table</summary>
		<table data-testid="tracking-table">
			<thead><tr><th>Date</th><th>Interview</th><th class="num">Score</th></tr></thead>
			<tbody>
				{#each sessions as s, i (s.session_id)}
					<tr class:cur={s.current}>
						<td>{labels[i]}</td>
						<td>{s.title}{s.current ? ' (this session)' : ''}</td>
						<td class="num">{fmtScore(s.overall_score)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</details>
</figure>

<style>
	.chart {
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.plot {
		position: relative;
	}
	svg {
		display: block;
		overflow: visible;
	}
	.grid {
		stroke: var(--line);
		stroke-width: 1;
	}
	.axis,
	.date {
		fill: var(--ter);
		font-size: 11px;
		font-variant-numeric: tabular-nums;
	}
	.date.cur {
		fill: var(--ink);
		font-weight: 600;
	}
	.line {
		fill: none;
		stroke: var(--accent);
		stroke-width: 2;
		stroke-linejoin: round;
		stroke-linecap: round;
	}
	.pt {
		fill: var(--accent);
		stroke: var(--bg);
		stroke-width: 2;
	}
	.value {
		fill: var(--ink);
		font-size: 12px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.cross {
		stroke: var(--ter);
		stroke-width: 1;
		stroke-dasharray: 3 3;
	}
	.hit {
		fill: transparent;
		cursor: pointer;
		outline: none;
	}
	.hit:focus-visible {
		stroke: var(--accent);
		stroke-width: 2;
	}
	/* the tooltip floats over the chart: a solid ink sheet, no shadow */
	.tip {
		position: absolute;
		transform: translate(-50%, calc(-100% - 14px));
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 8px 10px;
		border-radius: 8px;
		background: var(--ink);
		color: var(--bg);
		white-space: nowrap;
		pointer-events: none;
	}
	.tdate {
		font-size: 12px;
		opacity: 0.75;
	}
	.ttitle {
		font-size: 13px;
		font-weight: 500;
	}
	.tscore {
		font-size: 13px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.table summary {
		width: fit-content;
		font-size: 13px;
		color: var(--sec);
		cursor: pointer;
	}
	table {
		margin-top: 8px;
		border-collapse: collapse;
		font-size: 13px;
	}
	th,
	td {
		padding: 6px 24px 6px 0;
		text-align: left;
		border-bottom: 1px solid var(--line);
	}
	th {
		font-weight: 500;
		color: var(--ter);
	}
	.num {
		text-align: right;
		font-variant-numeric: tabular-nums;
	}
	tr.cur td {
		font-weight: 600;
	}
</style>
