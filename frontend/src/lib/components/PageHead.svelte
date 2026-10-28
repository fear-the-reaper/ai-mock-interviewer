<script lang="ts">
	// A page header (Linear): a 22px title and one line saying what the page is for on the left,
	// the page's actions on the right.
	import type { Snippet } from 'svelte';

	let {
		title,
		lede = '',
		children
	}: { title: string; lede?: string; children?: Snippet } = $props();
</script>

<header class="pagehead">
	<div class="what">
		<h1>{title}</h1>
		{#if lede}<p class="lede">{lede}</p>{/if}
	</div>
	{#if children}<div class="actions">{@render children()}</div>{/if}
</header>

<style>
	.pagehead {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		justify-content: space-between;
		gap: 16px;
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	h1 {
		overflow-wrap: anywhere;
	}
	.lede {
		font-size: 14px;
		color: var(--sec);
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
</style>
