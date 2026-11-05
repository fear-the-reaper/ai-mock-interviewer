<script lang="ts">
	// One row of round filter pills with counts, the search box on the right, top-aligned with
	// the first row of pills (extra pills wrap underneath on the left).
	import type { FilterId, FilterOption } from '../filters';

	let {
		options,
		selected = $bindable(),
		search = $bindable(''),
		label,
		placeholder
	}: {
		options: FilterOption[];
		selected: FilterId;
		search?: string;
		/** e.g. "Filter interviews" */
		label: string;
		placeholder: string;
	} = $props();
</script>

<div class="bar">
	<div class="pills" role="group" aria-label={label} data-testid="filter-row">
		{#each options as o (o.id)}
			<button
				type="button"
				class="pill"
				aria-pressed={o.id === selected}
				onclick={() => (selected = o.id)}
				data-testid="filter-pill"
				data-filter={o.id}>{o.label} <span class="count">{o.count}</span></button
			>
		{/each}
	</div>
	<label class="search">
		<svg
			width="14"
			height="14"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			stroke-linecap="round"
			aria-hidden="true"
			><circle cx="11" cy="11" r="7"></circle><path d="m20 20-3.5-3.5"></path></svg
		>
		<input
			type="search"
			aria-label={placeholder}
			{placeholder}
			bind:value={search}
			data-testid="search"
		/>
	</label>
</div>

<style>
	.bar {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		justify-content: space-between;
		gap: 12px 24px;
	}
	.pills {
		flex: 1 1 400px;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
		min-width: 0;
	}
	.search {
		flex: 0 0 240px;
		display: flex;
		align-items: center;
		gap: 8px;
		height: 28px;
		padding: 0 10px;
		border: 1px solid var(--field);
		border-radius: 8px;
		color: var(--ter);
	}
	.search:focus-within {
		border-color: var(--accent);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
	}
	.search input {
		flex: 1 1 auto;
		width: 100%;
		min-width: 0;
		height: 26px;
		padding: 0;
		border: 0;
		outline: 0;
		background: transparent;
		color: var(--ink);
		font-size: 13px;
	}
	.search input::-webkit-search-cancel-button {
		display: none;
	}
	@media (max-width: 640px) {
		/* many tags (the starter library has 30+): one row that scrolls sideways, so the list
		   below stays near the top of a phone screen (AMI-63) */
		.pills {
			flex: 1 1 100%;
			flex-wrap: nowrap;
			overflow-x: auto;
			scrollbar-width: none;
			overscroll-behavior-x: contain;
		}
		.pills::-webkit-scrollbar {
			display: none;
		}
		.pills :global(.pill) {
			flex: none;
		}
		.search {
			flex: 1 1 100%;
			order: -1;
			height: 36px;
		}
		.search input {
			height: 34px;
		}
	}
</style>
