<script lang="ts">
	// "Privacy notice · Terms" (AMI-61): under the sign-in, set-password and forgot-password forms
	// and in the app's sidebar. `agree` turns it into the agreement line.
	import { resolve } from '$app/paths';

	let { agree = '' }: { agree?: string } = $props();
</script>

{#if agree}
	<p class="legal-links agree" data-testid="agreement">
		{agree} you agree to the <a href={resolve('/terms')}>Terms</a> and
		<a href={resolve('/privacy')}>Privacy notice</a>.
	</p>
{:else}
	<p class="legal-links row" data-testid="legal-links">
		<a href={resolve('/privacy')}>Privacy notice</a>
		<span aria-hidden="true">·</span>
		<a href={resolve('/terms')}>Terms</a>
	</p>
{/if}

<style>
	.legal-links {
		font-size: 12px;
		line-height: 1.5;
		color: var(--ter);
	}
	.row {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 6px;
	}
	.legal-links a {
		color: var(--sec);
	}
</style>
