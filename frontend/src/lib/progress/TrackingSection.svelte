<script lang="ts">
	// "Progress across your sessions" (AMI-45, docs/design/prototype/Report.dc.html), right after
	// the report's header: the score line over every session, the analysis's paragraph on what
	// changed, then Improved / Not improved yet / New this time with a dot per session. The page
	// renders this only when the report carries `tracking` (see hasTracking).
	import type { Tracking } from '../types';
	import { comparedLine, trackingGroups, type GroupKey } from '../tracking';
	import TrackingChart from './TrackingChart.svelte';

	let { tracking, summary = '' }: { tracking: Tracking; summary?: string } = $props();

	const groups = $derived(trackingGroups(tracking));
	const scored = $derived(
		tracking.timeline.filter((s) => typeof s.overall_score === 'number').length
	);
	const n = $derived(tracking.timeline.length);
	// dots shrink as sessions add up, so the row never grows past its column
	const dot = $derived(n <= 8 ? 10 : n <= 14 ? 8 : 6);
	const gap = $derived(n <= 8 ? 6 : n <= 14 ? 4 : 3);
	const ICON: Record<GroupKey, string> = {
		improved: 'M7 17 17 7M9 7h8v8',
		not_improved: 'M12 8v4m0 4h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z',
		new: 'M12 5v14M5 12h14'
	};
</script>

<section class="tracking" aria-labelledby="tracking-h" data-testid="tracking">
	<div class="head">
		<h2 id="tracking-h">Progress across your sessions</h2>
		<p class="sub" data-testid="tracking-compared">{comparedLine(tracking)}</p>
	</div>

	{#if scored >= 2}
		<TrackingChart sessions={tracking.timeline} />
	{/if}

	{#if summary.trim()}
		<p class="summary" data-testid="progress-text">{summary.trim()}</p>
	{/if}

	{#if groups.length}
		<div class="groups">
			{#each groups as gr (gr.key)}
				<div class="group" data-testid="tracking-group" data-group={gr.key}>
					<h3 data-tone={gr.key}>
						<svg
							width="15"
							height="15"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2.5"
							stroke-linecap="round"
							stroke-linejoin="round"
							aria-hidden="true"><path d={ICON[gr.key]}></path></svg
						>{gr.title} <span class="count">{gr.items.length}</span>
					</h3>
					{#each gr.items as it (it.id)}
						<div class="row" data-testid="tracking-row">
							<span class="what">
								<span class="title">{it.title}</span>
								{#if it.detail}<span class="detail">{it.detail}</span>{/if}
							</span>
							<span
								class="dots"
								role="img"
								aria-label={it.dotsLabel}
								style:--dot={`${dot}px`}
								style:gap={`${gap}px`}
								data-testid="tracking-dots"
								>{#each it.dots as on, i (i)}<span class:on></span>{/each}</span
							>
						</div>
					{/each}
				</div>
			{/each}
			<p class="caption">
				Dots are your sessions, oldest first, with today last. A filled dot means the area came up
				in that session.
			</p>
		</div>
	{/if}
</section>

<style>
	.tracking {
		display: flex;
		flex-direction: column;
		gap: 24px;
	}
	.head {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	h2 {
		font-size: 18px;
	}
	.sub {
		font-size: 14px;
		color: var(--sec);
	}
	.summary {
		font-size: 15px;
		line-height: 1.65;
	}
	.groups {
		display: flex;
		flex-direction: column;
		gap: 28px;
	}
	.group {
		display: flex;
		flex-direction: column;
	}
	h3 {
		display: flex;
		align-items: center;
		gap: 8px;
		margin: 0 0 6px;
		font-size: 14px;
		color: var(--sec);
	}
	h3[data-tone='improved'] {
		color: var(--up);
	}
	h3[data-tone='not_improved'] {
		color: var(--warn);
	}
	.count {
		font-weight: 400;
		color: var(--ter);
	}
	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 10px;
		padding: 14px 0;
		border-top: 1px solid var(--line);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.title {
		font-size: 15px;
		font-weight: 500;
	}
	.detail {
		font-size: 13px;
		line-height: 1.5;
		color: var(--sec);
	}
	.dots {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
	}
	.dots span {
		width: var(--dot);
		height: var(--dot);
		border-radius: 50%;
		border: 1.5px solid var(--ter);
	}
	.dots span.on {
		background: var(--ink);
		border-color: var(--ink);
	}
	.caption {
		font-size: 12px;
		color: var(--ter);
	}
	@media (min-width: 640px) {
		.row {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 24px;
			align-items: center;
		}
		.dots {
			flex-wrap: nowrap;
			justify-content: flex-end;
			min-width: 120px;
		}
	}
</style>
