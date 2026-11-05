<script lang="ts">
	import { APP_NAME } from '../brand';
	// Before you start (docs/design/redesign.md): check the mic, camera and speaker. The camera
	// preview sits where the self-view will be in the room. Nothing connects until Start.
	import { resolve } from '$app/paths';
	import Icon from './Icon.svelte';
	import SelfView from './SelfView.svelte';
	import type { DeviceOption } from '../media';

	let {
		title,
		personaName,
		questionCount,
		userName = '',
		cameraStream,
		micLevel,
		mics,
		cameras,
		speakers,
		micId = $bindable(''),
		cameraId = $bindable(''),
		speakerId = $bindable(''),
		micOn,
		cameraOn,
		micReady,
		error,
		joining,
		backHref,
		onMicChange,
		onCameraChange,
		onSpeakerChange,
		onTestSound,
		onToggleMic,
		onToggleCamera,
		onJoin
	}: {
		title: string;
		personaName: string | null;
		questionCount: number;
		userName?: string;
		cameraStream: MediaStream | null;
		micLevel: number;
		mics: DeviceOption[];
		cameras: DeviceOption[];
		speakers: DeviceOption[];
		micId?: string;
		cameraId?: string;
		speakerId?: string;
		micOn: boolean;
		cameraOn: boolean;
		micReady: boolean;
		error: string | null;
		joining: boolean;
		/** Where Back goes: the interview's page. */
		backHref: string;
		onMicChange: (id: string) => void;
		onCameraChange: (id: string) => void;
		onSpeakerChange: (id: string) => void;
		onTestSound: () => void;
		onToggleMic: () => void;
		onToggleCamera: () => void;
		onJoin: () => void;
	} = $props();

	const who = $derived(personaName ?? 'Your interviewer');
	const expect = $derived(
		questionCount > 0
			? `${who} will ask ${questionCount} question${questionCount === 1 ? '' : 's'}. It takes about ${questionCount * 4 + 4} minutes, and you get spoken feedback at the end.`
			: `${who} is ready. You get spoken feedback at the end.`
	);
	// five bars; speech RMS sits around 0.02–0.3
	const level = $derived(micOn ? Math.min(1, micLevel * 6) : 0);
	const lit = $derived(Math.round(level * 5));
	const initial = $derived(userName.trim().charAt(0).toUpperCase());
</script>

<div class="prejoin" data-testid="prejoin">
	<header class="head">
		<a class="logo" href={resolve('/interviews')}>
			<span class="mark" aria-hidden="true">A</span>
			<span class="product">{APP_NAME}</span>
		</a>
		{#if userName}<span class="who">{userName}</span>{/if}
	</header>

	<main class="body">
		<section class="left" data-testid="prejoin-text">
			<div class="intro">
				<span class="kicker" data-testid="room-title">{title}</span>
				<h1>Check your mic and camera</h1>
				<p class="expect">{expect}</p>
			</div>

			<div class="devices">
				<label for="pj-mic">Microphone</label>
				<select
					id="pj-mic"
					bind:value={micId}
					onchange={() => onMicChange(micId)}
					disabled={!mics.length}
					data-testid="mic-select"
				>
					{#each mics as m (m.id)}<option value={m.id}>{m.label}</option>{:else}<option value=""
							>No microphone found</option
						>{/each}
				</select>
				<span
					class="meter"
					class:off={!micOn}
					role="meter"
					aria-label="Microphone level"
					aria-valuemin="0"
					aria-valuemax="5"
					aria-valuenow={lit}
					data-testid="mic-meter"
					style:--lv={level.toFixed(3)}
					><span></span><span></span><span></span><span></span><span></span></span
				>

				<label for="pj-cam">Camera</label>
				<select
					id="pj-cam"
					bind:value={cameraId}
					onchange={() => onCameraChange(cameraId)}
					disabled={!cameras.length}
					data-testid="camera-select"
				>
					{#each cameras as c (c.id)}<option value={c.id}>{c.label}</option>{:else}<option value=""
							>No camera found</option
						>{/each}
				</select>
				<span></span>

				<label for="pj-spk">Speaker</label>
				<select
					id="pj-spk"
					bind:value={speakerId}
					onchange={() => onSpeakerChange(speakerId)}
					disabled={!speakers.length}
					data-testid="speaker-select"
				>
					{#each speakers as s (s.id)}<option value={s.id}>{s.label}</option>{:else}<option value=""
							>System default</option
						>{/each}
				</select>
				<button type="button" class="btn link" onclick={onTestSound} data-testid="test-sound"
					>Play a test sound</button
				>
			</div>

			<p class="note" data-testid="headphones-note">
				<Icon name="headphones" size={18} />
				Use headphones so {personaName ? `${personaName}’s` : 'the interviewer’s'} voice doesn’t come
				back through your microphone.
			</p>
			{#if error}<p class="error" role="alert">{error}</p>{/if}

			<div class="actions">
				<button
					type="button"
					class="btn primary start"
					data-testid="start-button"
					disabled={!micReady || joining}
					aria-busy={joining}
					onclick={onJoin}>{joining ? 'Starting…' : 'Start interview'}</button
				>
				<!-- `backHref` is a resolve()d route from the room. -->
				<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -->
				<a class="btn ghost back" href={backHref} data-testid="back-link">Back</a>
			</div>
		</section>

		<aside class="right">
			<div class="preview">
				<SelfView
					stream={cameraStream}
					{initial}
					{micOn}
					offNote={cameraOn
						? 'Starting camera…'
						: `Your camera is off. ${who} can’t see you either way.`}
				/>
			</div>
			<div class="controls">
				<button
					type="button"
					class="ctl"
					class:off={!micOn}
					aria-pressed={!micOn}
					aria-label={micOn ? 'Turn off microphone' : 'Turn on microphone'}
					onclick={onToggleMic}><Icon name={micOn ? 'mic' : 'mic-off'} /></button
				>
				<button
					type="button"
					class="ctl"
					class:off={!cameraOn}
					aria-pressed={!cameraOn}
					aria-label={cameraOn ? 'Turn off camera' : 'Turn on camera'}
					onclick={onToggleCamera}><Icon name={cameraOn ? 'camera' : 'camera-off'} /></button
				>
			</div>
			<p class="private">Your camera stays on your screen. Nothing is recorded or sent.</p>
		</aside>
	</main>
</div>

<style>
	.prejoin {
		position: fixed;
		inset: 0;
		display: flex;
		flex-direction: column;
		overflow-y: auto;
		background: var(--bg);
		color: var(--ink);
	}
	.head {
		flex: 0 0 64px;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 16px;
		padding: 0 20px;
		border-bottom: 1px solid var(--line);
	}
	.logo {
		display: flex;
		align-items: center;
		gap: 10px;
		color: var(--ink);
		text-decoration: none;
	}
	.mark {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 22px;
		height: 22px;
		border-radius: 6px;
		background: var(--ink);
		color: var(--bg);
		font-size: 13px;
		font-weight: 600;
	}
	.product {
		font-size: 14px;
		font-weight: 600;
	}
	.who {
		font-size: 14px;
		color: var(--sec);
	}
	.body {
		flex: 1 1 auto;
		display: flex;
		flex-direction: column;
		gap: 32px;
		padding: 32px 20px 40px;
	}
	.left {
		display: flex;
		flex-direction: column;
		gap: 32px;
		max-width: 620px;
	}
	.intro {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.kicker {
		font-size: 14px;
		font-weight: 500;
		color: var(--sec);
	}
	h1 {
		font-size: 28px;
		line-height: 1.25;
		font-weight: 500;
		letter-spacing: -0.015em;
	}
	.expect {
		max-width: 540px;
		font-size: 16px;
		line-height: 1.55;
		color: var(--sec);
	}
	.devices {
		display: grid;
		grid-template-columns: 96px minmax(0, 300px) auto;
		gap: 14px 16px;
		align-items: center;
		font-size: 14px;
	}
	.devices label {
		color: var(--sec);
	}
	.devices select {
		width: 100%;
		min-width: 0;
		padding: 0 10px;
	}
	.meter {
		display: flex;
		align-items: center;
		gap: 3px;
		height: 18px;
		transition: opacity 180ms ease;
	}
	.meter.off {
		opacity: 0.25;
	}
	.meter span {
		display: block;
		width: 4px;
		border-radius: 2px;
		background: var(--accent);
		transform-origin: center;
		transition: transform 80ms linear;
	}
	.meter span:nth-child(1) {
		height: 8px;
		transform: scaleY(calc(0.3 + 0.7 * var(--lv)));
	}
	.meter span:nth-child(2) {
		height: 14px;
		transform: scaleY(calc(0.25 + 0.75 * var(--lv)));
	}
	.meter span:nth-child(3) {
		height: 18px;
		transform: scaleY(calc(0.2 + 0.8 * var(--lv)));
	}
	.meter span:nth-child(4) {
		height: 12px;
		transform: scaleY(calc(0.25 + 0.75 * var(--lv)));
	}
	.meter span:nth-child(5) {
		height: 7px;
		transform: scaleY(calc(0.3 + 0.7 * var(--lv)));
	}
	.devices .btn.link {
		height: 32px;
		font-size: 14px;
		justify-self: start;
	}
	.note {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 14px;
		color: var(--sec);
	}
	.note :global(svg) {
		flex: none;
	}
	.actions {
		display: flex;
		align-items: center;
		gap: 12px;
	}
	.actions .btn {
		height: 44px;
		font-size: 15px;
	}
	.start {
		padding: 0 22px;
	}
	.back {
		padding: 0 14px;
	}
	.right {
		display: flex;
		flex-direction: column;
		gap: 14px;
		width: 100%;
		max-width: 480px;
	}
	.preview {
		width: 100%;
		aspect-ratio: 4 / 3;
	}
	.controls {
		display: flex;
		justify-content: center;
		gap: 10px;
	}
	.ctl {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 44px;
		height: 44px;
		border: 0;
		border-radius: 50%;
		background: var(--pill);
		color: var(--ink);
		transition: filter 120ms ease;
	}
	.ctl.off {
		background: #e5484d;
		color: #ffffff;
	}
	@media (hover: hover) and (pointer: fine) {
		.ctl:hover {
			filter: brightness(1.08);
		}
	}
	.private {
		text-align: center;
		font-size: 13px;
		color: var(--ter);
	}
	@media (max-width: 520px) {
		.devices {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 8px 12px;
		}
		.devices label {
			grid-column: 1 / -1;
			margin-top: 6px;
		}
		.devices > span:empty {
			display: none;
		}
	}
	@media (min-width: 1000px) and (min-height: 600px) {
		.prejoin {
			overflow: hidden;
		}
		.head {
			padding: 0 32px;
		}
		/* past 1440 px the grid stops growing and centres, so the two columns stay together
		   (BUGS.md #16); up to 1440 nothing changes */
		.body {
			display: grid;
			grid-template-columns: minmax(0, 1fr) 480px;
			gap: 72px;
			align-items: center;
			width: 100%;
			max-width: 1440px;
			margin: 0 auto;
			padding: 0 64px 0 96px;
		}
		.left {
			gap: 36px;
		}
		h1 {
			font-size: 34px;
		}
		.preview {
			width: 480px;
			height: 360px;
		}
	}
</style>
