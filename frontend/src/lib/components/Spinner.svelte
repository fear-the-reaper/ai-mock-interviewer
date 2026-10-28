<script lang="ts">
	// Inline busy indicator for submit buttons (docs/wave10-product.md §1: every submit shows one).
	let { label = 'Working' }: { label?: string } = $props();
</script>

<span class="spinner" role="status" aria-label={label}></span>

<style>
	.spinner {
		display: inline-block;
		width: 1em;
		height: 1em;
		border: 2px solid currentColor;
		border-right-color: transparent;
		border-radius: 50%;
		vertical-align: -0.15em;
		animation: spin 0.8s linear infinite;
	}
	@keyframes spin {
		to {
			transform: rotate(1turn);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.spinner {
			animation: none;
			border-right-color: currentColor;
			opacity: 0.6;
		}
	}
</style>
