<script lang="ts">
	// A legal page (AMI-61): plain text in the app's type and palette, one reading column, like
	// Linear's legal pages. No cards. The title, the effective date and a one-line summary, then
	// the sections; each page links to the other at the end.
	import type { Snippet } from 'svelte';
	import { resolve } from '$app/paths';

	let {
		title,
		effective,
		summary,
		other,
		children
	}: {
		title: string;
		effective: string;
		summary: string;
		other: 'privacy' | 'terms';
		children: Snippet;
	} = $props();
</script>

<article class="legal" data-testid="legal-page">
	<header>
		<h1>{title}</h1>
		<p class="effective" data-testid="effective">Effective {effective}</p>
		<p class="summary">{summary}</p>
	</header>
	{@render children()}
	<footer>
		{#if other === 'privacy'}
			<a href={resolve('/privacy')}>Privacy notice</a>
		{:else}
			<a href={resolve('/terms')}>Terms of use</a>
		{/if}
		<span aria-hidden="true">·</span>
		<a href="mailto:hello@shahmat.dev">hello@shahmat.dev</a>
	</footer>
</article>

<style>
	.legal {
		display: flex;
		flex-direction: column;
		gap: 28px;
		font-size: 15px;
		line-height: 1.65;
	}
	header {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-bottom: 24px;
		border-bottom: 1px solid var(--line);
	}
	h1 {
		font-size: 28px;
		line-height: 1.25;
		font-weight: 600;
		letter-spacing: -0.015em;
	}
	.effective {
		font-size: 13px;
		color: var(--ter);
	}
	.summary {
		margin-top: 8px;
		font-size: 16px;
		color: var(--sec);
	}
	.legal :global(section) {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}
	.legal :global(h2) {
		font-size: 17px;
		line-height: 1.35;
		font-weight: 600;
	}
	.legal :global(ul) {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin: 0;
		padding-left: 20px;
	}
	.legal :global(a) {
		color: var(--accent-text);
	}
	.legal :global(.tbc) {
		font-weight: 600;
	}
	footer {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		padding-top: 24px;
		border-top: 1px solid var(--line);
		font-size: 14px;
		color: var(--ter);
	}
</style>
