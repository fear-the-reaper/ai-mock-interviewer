<script lang="ts">
	// Maya's voice bars: always running. Only their amplitude and colour change between states,
	// so moving from speaking to listening to thinking never restarts them.
	//   speaking  → full height in accent, scaled by her voice level
	//   listening → low and grey
	//   thinking  → low, light grey, pulsing left to right
	let {
		state,
		level = 0,
		count = 14
	}: {
		state: 'speaking' | 'listening' | 'thinking' | 'joining';
		level?: number;
		count?: number;
	} = $props();

	const SHAPE = [0.45, 0.7, 0.55, 0.9, 0.65, 1, 0.75, 0.95, 0.6, 0.85, 0.5, 0.7, 0.4, 0.55];
	const bars = $derived(
		Array.from({ length: count }, (_, i) => ({
			s: SHAPE[i % SHAPE.length],
			// the wave's delay never changes; the thinking pulse has its own
			delay: `${(-((i * 37) % 9) / 10).toFixed(1)}s, ${(i * 0.07).toFixed(2)}s`
		}))
	);
	const amp = $derived(state === 'speaking' ? 0.55 + 0.45 * Math.max(0, Math.min(1, level)) : 0);
</script>

<span
	class="wave"
	data-state={state}
	style:--amp={amp.toFixed(3)}
	aria-hidden="true"
	data-testid="voice-bars"
>
	{#each bars as b, i (i)}<span style:--s={b.s} style:animation-delay={b.delay}></span>{/each}
</span>

<style>
	.wave {
		--h: var(--bars-h, 28px);
		display: flex;
		align-items: center;
		gap: 3px;
		height: var(--h);
		color: #5c5f66;
		transition: color 300ms ease;
	}
	.wave[data-state='speaking'] {
		color: #5b93ff;
	}
	.wave[data-state='thinking'] {
		color: #a3a6ad;
	}
	.wave span {
		display: block;
		width: 3px;
		height: var(--h);
		border-radius: 2px;
		background: currentColor;
		/* low (0.14) unless speaking; the second animation only shows while thinking */
		--top: max(0.14, calc(var(--s) * var(--amp)));
		/* only the second name changes with the state, so the wave itself never restarts */
		animation-name: wv, none;
		animation-duration: 0.8s, 1.4s;
		animation-timing-function: ease-in-out, ease-in-out;
		animation-iteration-count: infinite, infinite;
		animation-direction: alternate, normal;
	}
	.wave[data-state='thinking'] span {
		animation-name: wv, th;
	}
	@keyframes wv {
		from {
			transform: scaleY(0.1);
		}
		to {
			transform: scaleY(var(--top));
		}
	}
	@keyframes th {
		0%,
		100% {
			opacity: 0.2;
		}
		50% {
			opacity: 1;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.wave span {
			animation: none !important;
			transform: scaleY(var(--top));
			transition: transform 200ms linear !important;
		}
	}
</style>
