<script lang="ts">
	// The candidate's own camera, local preview only: never sent, never recorded. Labelled "You",
	// with your mic level while you answer and "Mic off" when muted. Camera off shows your initial.
	let {
		stream,
		initial = '',
		micOn = true,
		level = 0,
		showLevel = false,
		offNote = ''
	}: {
		stream: MediaStream | null;
		initial?: string;
		micOn?: boolean;
		/** Your mic level, 0..1. */
		level?: number;
		/** Show the level bars (Maya is listening). */
		showLevel?: boolean;
		/** A line under the avatar when the camera is off (Before you start). */
		offNote?: string;
	} = $props();
	let video: HTMLVideoElement | undefined = $state();

	$effect(() => {
		if (video) video.srcObject = stream;
	});
	const lv = $derived(Math.max(0, Math.min(1, level)));
</script>

<div class="tile" data-testid="self-view">
	{#if stream}
		<video bind:this={video} autoplay playsinline muted></video>
	{:else}
		<div class="off">
			<span class="avatar" aria-hidden="true">{initial || 'Y'}</span>
			{#if offNote}<span class="off-note">{offNote}</span>{/if}
		</div>
	{/if}
	<span class="label">
		You
		<span class="lvl" class:on={showLevel && micOn} style:--lv={lv.toFixed(3)} aria-hidden="true"
			><span></span><span></span><span></span></span
		>
		{#if !micOn}<span class="mic-off" data-testid="mic-off-label">Mic off</span>{/if}
	</span>
</div>

<style>
	.tile {
		position: relative;
		width: 100%;
		height: 100%;
		overflow: hidden;
		border-radius: var(--tile-radius, 14px);
		background: #1f2023;
		color: #edeef0;
	}
	video {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
		transform: scaleX(-1); /* mirrored, as people expect of their own preview */
	}
	.off {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 12px;
		width: 100%;
		height: 100%;
		padding: 0 16px;
		text-align: center;
	}
	.avatar {
		display: flex;
		align-items: center;
		justify-content: center;
		width: var(--avatar, 72px);
		height: var(--avatar, 72px);
		border-radius: 50%;
		background: #2a2c30;
		font-size: calc(var(--avatar, 72px) * 0.36);
		font-weight: 500;
	}
	.off-note {
		font-size: 14px;
		color: #a3a6ad;
	}
	/* a small dark label so "You" reads on any camera image, light ones included (BUGS.md #16);
	   the level bars open inside it only while Maya listens, so it never carries empty space */
	.label {
		position: absolute;
		left: 10px;
		bottom: 10px;
		display: flex;
		align-items: center;
		padding: 3px 8px;
		border-radius: 4px;
		background: rgba(15, 16, 18, 0.72);
		font-size: 13px;
		font-weight: 500;
		line-height: 18px;
	}
	.lvl {
		display: flex;
		align-items: center;
		gap: 2px;
		width: 0;
		height: 12px;
		margin-left: 0;
		overflow: hidden;
		opacity: 0;
		transition:
			opacity 180ms ease,
			width 180ms cubic-bezier(0.23, 1, 0.32, 1),
			margin-left 180ms cubic-bezier(0.23, 1, 0.32, 1);
	}
	.lvl.on {
		width: 13px;
		margin-left: 8px;
		opacity: 1;
	}
	.lvl span {
		display: block;
		flex: none;
		width: 3px;
		height: 12px;
		border-radius: 2px;
		background: #5b93ff;
		transform-origin: center;
		transition: transform 80ms linear;
	}
	.lvl span:nth-child(1) {
		transform: scaleY(calc(0.3 + 0.3 * var(--lv)));
	}
	.lvl span:nth-child(2) {
		transform: scaleY(calc(0.35 + 0.65 * var(--lv)));
	}
	.lvl span:nth-child(3) {
		transform: scaleY(calc(0.3 + 0.45 * var(--lv)));
	}
	.mic-off {
		margin-left: 8px;
		color: #f87171;
	}
</style>
