<script lang="ts">
	// The interview room, "question first" (docs/design/redesign.md): the current question is the
	// largest thing on screen, Maya's line and voice bars under it, your self-view on the right
	// with the mic and camera buttons under it. Always dark. Before you start comes first; nothing
	// connects until Start. Audio goes over WebRTC; the camera is local preview only. Everything
	// external comes through `services`, so the dev preview and tests drive this exact component.
	import { onDestroy, onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { CLOSE_BUSY, type ServerEvent } from '../ws';
	import { playTestSound, useSpeaker, type DeviceOption } from '../media';
	import { DEFAULT_META, type SessionMeta } from '../sessions';
	import { session } from '../auth';
	import { clientLog, clip, type LogLine, type Level } from '../clientlog';
	import {
		connectFailed,
		displayLine,
		fmtElapsed,
		initialRoom,
		listening,
		micLines,
		personaInitial,
		personaName,
		reduceRoom,
		requestEnd,
		setLogSink,
		socketClosed,
		stateWord,
		trackSilence,
		withLog,
		type RoomState,
		type SilenceTracker
	} from '../room';
	import { realServices, type RoomServices, type SocketLike } from './services';
	import PreJoin from './PreJoin.svelte';
	import SelfView from './SelfView.svelte';
	import VoiceBars from './VoiceBars.svelte';
	import Icon from './Icon.svelte';

	let {
		sessionId,
		debug = false,
		reportPath,
		services = realServices(),
		autoJoin = false
	}: {
		sessionId: string;
		debug?: boolean;
		reportPath: string;
		services?: RoomServices;
		/** Dev preview only: join without the Start click. */
		autoJoin?: boolean;
	} = $props();

	let room: RoomState = $state(initialRoom());
	let meta: SessionMeta = $state(DEFAULT_META);
	let remote: HTMLAudioElement | undefined = $state();

	let mics: DeviceOption[] = $state([]);
	let cameras: DeviceOption[] = $state([]);
	let speakers: DeviceOption[] = $state([]);
	let micId = $state('');
	let cameraId = $state('');
	let speakerId = $state('');
	let micReady = $state(false);
	let micOn = $state(true);
	let cameraOn = $state(true);
	let cameraStream: MediaStream | null = $state(null);
	let mediaError: string | null = $state(null);
	let joining = $state(false);
	let confirming = $state(false);

	let micLevel = $state(0);
	let voiceLevel = $state(0);
	let now = $state(Date.now());

	let sock: SocketLike | null = null;
	// Created once per mounted room; the page remounts the room ({#key}) for another session.
	const svc = untrack(() => services);
	const rtc = svc.createRtc((line) => log(line));
	const camera = svc.createCamera();
	let raf = 0;
	let clock: ReturnType<typeof setInterval> | null = null;
	let ticker: ReturnType<typeof setInterval> | null = null;
	const silence: SilenceTracker = { since: null };

	// Every room line also goes to the page's client log (AMI-56), which is shipped to the backend
	// beside this session's interview log; the ?debug=1 panel shows that same log.
	setLogSink((line, level) => clientLog.line(line, level));
	untrack(() => clientLog.setSession(sessionId));
	const log = (line: string, level?: Level) => {
		room = withLog(room, line, level);
	};
	/** The user's actions and the room's transitions: client log only, the room state is untouched. */
	const note = (msg: string) => clientLog.log('room', 'info', msg);
	const showLog = untrack(() => debug);
	let logLines: LogLine[] = $state(showLog ? clientLog.recent() : []);
	const stopPanel = showLog ? clientLog.subscribe(() => (logLines = clientLog.recent())) : null;
	const fmtLine = (l: LogLine) =>
		`${l.t.slice(11, 23)} ${l.level.toUpperCase().padEnd(5)} [${l.area}] ${l.msg}`;
	const persona = $derived(personaName(meta.persona));
	const who = $derived(persona ?? 'Interviewer');
	const inCall = $derived(room.phase === 'connecting' || room.phase === 'live');
	const elapsed = $derived(room.joinedAt ? fmtElapsed(now - room.joinedAt) : '0:00');
	const userName = $derived.by(() => {
		const m = ($session?.user?.user_metadata ?? {}) as Record<string, unknown>;
		const full = [m.first_name, m.last_name].filter((x) => typeof x === 'string' && x).join(' ');
		return full || (typeof m.full_name === 'string' ? m.full_name : '');
	});
	const backHref = $derived(
		meta.interviewId !== null
			? resolve('/interviews/[id]', { id: String(meta.interviewId) })
			: resolve('/interviews')
	);

	let lastPhase: string = 'idle';
	$effect(() => {
		const phase = room.phase;
		if (phase === lastPhase) return;
		note(`phase ${lastPhase}→${phase}${room.status ? ` (${room.status})` : ''}`);
		lastPhase = phase;
	});

	// The question line and the state word swap with a 170ms fade: out, swap, in.
	const SWAP_MS = 170;
	const targetLine = $derived(displayLine(room));
	const targetWord = $derived(stateWord(room));
	let shownLine = $state('');
	let shownWord: ReturnType<typeof stateWord> = $state('joining');
	let lineOut = $state(false);
	let wordOut = $state(false);
	let lineTimer: ReturnType<typeof setTimeout> | null = null;
	let wordTimer: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		const next = targetLine;
		if (next === untrack(() => shownLine)) return;
		if (next) note(`line shown: "${clip(next)}"`);
		if (!untrack(() => shownLine)) {
			shownLine = next; // the first line just appears
			return;
		}
		lineOut = true;
		if (lineTimer) clearTimeout(lineTimer);
		lineTimer = setTimeout(() => {
			shownLine = next;
			lineOut = false;
		}, SWAP_MS);
	});
	$effect(() => {
		const next = targetWord;
		if (next === untrack(() => shownWord)) return;
		wordOut = true;
		if (wordTimer) clearTimeout(wordTimer);
		wordTimer = setTimeout(() => {
			shownWord = next;
			wordOut = false;
		}, SWAP_MS);
	});

	$effect(() => {
		void useSpeaker(remote, speakerId);
	});

	onMount(() => {
		void svc.loadMeta(sessionId).then((m) => (meta = m));
		void prepareMedia().then(() => {
			if (autoJoin) void join();
		});
		clock = setInterval(() => (now = Date.now()), 1000);
		const frame = () => {
			// Speech RMS sits around 0.02–0.25: normalise, then rise fast and fall slowly so the
			// bars follow syllables without flicker.
			micLevel = micOn ? rtc.micLevel() : 0;
			if (room.phase !== 'idle') {
				const target = room.interviewer === 'saying' ? Math.min(1, rtc.remoteLevel() * 4) : 0;
				const next = voiceLevel + (target - voiceLevel) * (target > voiceLevel ? 0.5 : 0.12);
				if (Math.abs(next - voiceLevel) > 0.004 || (target === 0 && voiceLevel !== 0))
					voiceLevel = next < 0.004 ? 0 : next;
			}
			raf = requestAnimationFrame(frame);
		};
		if (typeof requestAnimationFrame === 'function') raf = requestAnimationFrame(frame);
	});

	async function prepareMedia() {
		try {
			await rtc.openMic(micId || undefined);
			micReady = true;
			mediaError = null;
		} catch (e) {
			micReady = false;
			mediaError =
				'Microphone blocked or unavailable. Allow microphone access in your browser, then reload.';
			log('[mic] ' + String(e));
		}
		if (cameraOn) await openCamera();
		try {
			({ mics, cameras, speakers } = await svc.listInputs());
			micId ||= mics[0]?.id ?? '';
			cameraId ||= cameras[0]?.id ?? '';
			speakerId ||= speakers[0]?.id ?? '';
		} catch {
			/* device list is optional */
		}
	}

	async function openCamera() {
		try {
			cameraStream = await camera.open(cameraId || undefined);
			cameraOn = true;
		} catch (e) {
			cameraStream = null;
			cameraOn = false;
			log('[camera] unavailable: ' + String(e));
		}
	}

	function toggleCamera() {
		void rtc.resumeAudio();
		note(`camera ${cameraOn ? 'off' : 'on'} (clicked)`);
		if (cameraOn) {
			camera.close();
			cameraStream = null;
			cameraOn = false;
		} else {
			void openCamera();
		}
	}

	function toggleMic() {
		void rtc.resumeAudio();
		micOn = !micOn;
		note(`microphone ${micOn ? 'on' : 'off'} (clicked)`);
		rtc.setMicEnabled(micOn);
	}

	async function changeMic(id: string) {
		void rtc.resumeAudio();
		note('microphone changed');
		try {
			await rtc.openMic(id);
			micReady = true;
		} catch (e) {
			mediaError = 'That microphone could not be opened.';
			log('[mic] ' + String(e));
		}
	}

	async function changeCamera() {
		note('camera changed');
		if (cameraOn) await openCamera();
	}

	async function join() {
		// The Join click is the user gesture that lets the AudioContext run; without it every
		// analyser (mic meter, the orb's voice level) reads silence.
		note(`start clicked (microphone ${micOn ? 'on' : 'off'}, camera ${cameraOn ? 'on' : 'off'})`);
		void rtc.resumeAudio();
		joining = true;
		room = {
			...initialRoom(),
			phase: 'connecting',
			joinedAt: Date.now(),
			log: room.log
		};
		// asked for now, used when the socket opens: the peer is built with the backend's list
		const ice = svc.iceServers(log);
		let opened = false;
		try {
			const token = await svc.accessToken();
			const url = svc.wsUrl();
			if (!token) log('[ws] no session token: connecting without auth (dev route only)');
			sock = svc.createSocket({
				url,
				sessionId,
				token,
				log,
				handlers: {
					onOpen: () => {
						opened = true;
						void ice
							.then((servers) => rtc.offer((s) => sock?.send(s), remote ?? null, servers))
							.catch((e) => fail(String(e)));
						ticker = setInterval(tick, 1000);
					},
					onEvent: handle,
					onUnknown: (raw) => log('[event] ' + JSON.stringify(raw)),
					onClose: (code) => {
						// 4429 (busy) is the server's answer after it accepted the socket
						room =
							opened || code === CLOSE_BUSY ? socketClosed(room, code) : connectFailed(room, code);
						teardownCall();
					},
					onError: () => {}
				}
			});
		} catch (e) {
			fail(e instanceof Error ? e.message : String(e));
		} finally {
			joining = false;
		}
	}

	function handle(e: ServerEvent) {
		if (e.event === 'answer') void rtc.handleAnswer(e.sdp);
		if (e.event === 'ice') void rtc.handleIce(e.candidate);
		room = reduceRoom(room, e);
		if (e.event === 'ended') {
			teardownCall();
			if (e.status === 'COMPLETE') {
				// reportPath is a resolve()d route from the page.
				// eslint-disable-next-line svelte/no-navigation-without-resolve
				void goto(reportPath);
			}
		}
	}

	async function tick() {
		if (room.phase !== 'live') return;
		const sample = await rtc.sample();
		for (const line of micLines(sample)) log(line);
		const warn = trackSilence(silence, sample.rms, Date.now());
		if (warn) log(warn);
	}

	/** The busy state's Try again (AMI-58): the same session, the mic already open, a new socket. */
	function retry() {
		note('try again clicked (interviewer was busy)');
		rtc.hangUp();
		void join();
	}

	function leave() {
		confirming = false;
		note('end interview confirmed');
		const { state, send } = requestEnd(room);
		if (!send) return;
		room = state;
		if (!sock?.end())
			room = withLog({ ...room, ending: false }, '[ws] end not sent: socket closed');
	}

	function fail(message: string) {
		room = withLog(
			{ ...room, phase: 'idle', error: message, joinedAt: null },
			'[error] ' + message
		);
		teardownCall();
	}

	function teardownCall() {
		if (ticker) clearInterval(ticker);
		ticker = null;
		sock?.close();
		sock = null;
	}

	function changeSpeaker(id: string) {
		note('speaker changed');
		void useSpeaker(remote, id);
	}

	function testSound() {
		note('test sound played');
		void rtc.resumeAudio();
		void playTestSound(speakerId);
	}

	onDestroy(() => {
		note('room closed');
		void clientLog.flush(); // this session's last lines, still filed under it
		clientLog.setSession(null);
		setLogSink(null);
		stopPanel?.();
		if (lineTimer) clearTimeout(lineTimer);
		if (wordTimer) clearTimeout(wordTimer);
		teardownCall();
		rtc.close();
		camera.close();
		if (clock) clearInterval(clock);
		if (raf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(raf);
	});
</script>

{#snippet controls()}
	<div class="controls" data-testid="control-bar">
		<button
			type="button"
			class="ctl"
			class:off={!micOn}
			aria-pressed={!micOn}
			aria-label={micOn ? 'Turn off microphone' : 'Turn on microphone'}
			data-testid="toggle-mic"
			onclick={toggleMic}><Icon name={micOn ? 'mic' : 'mic-off'} /></button
		>
		<button
			type="button"
			class="ctl"
			class:off={!cameraOn}
			aria-pressed={!cameraOn}
			aria-label={cameraOn ? 'Turn off camera' : 'Turn on camera'}
			data-testid="toggle-camera"
			onclick={toggleCamera}><Icon name={cameraOn ? 'camera' : 'camera-off'} /></button
		>
	</div>
{/snippet}

{#if room.phase === 'idle'}
	<PreJoin
		title={meta.title}
		personaName={persona}
		questionCount={meta.questionCount}
		{userName}
		{cameraStream}
		{micLevel}
		{mics}
		{cameras}
		{speakers}
		bind:micId
		bind:cameraId
		bind:speakerId
		{micOn}
		{cameraOn}
		{micReady}
		error={room.error ?? mediaError}
		{joining}
		{backHref}
		onMicChange={changeMic}
		onCameraChange={changeCamera}
		onSpeakerChange={changeSpeaker}
		onTestSound={testSound}
		onToggleMic={toggleMic}
		onToggleCamera={toggleCamera}
		onJoin={join}
	/>
{:else}
	<div class="room" data-testid="room" data-phase={room.phase}>
		<header class="top">
			<h1 class="title" data-testid="room-title">{meta.title}</h1>
			{#if inCall}
				<div class="right">
					<time class="timer" data-testid="elapsed">{elapsed}</time>
					<div class="end-wrap">
						<button
							type="button"
							class="end"
							data-testid="end-button"
							disabled={room.ending}
							aria-busy={room.ending}
							aria-expanded={confirming}
							onclick={() => {
								confirming = !confirming;
								note(
									confirming
										? 'end interview clicked: asking to confirm'
										: 'end interview: closed the question'
								);
							}}
							><span class="wide">{room.ending ? 'Ending…' : 'End interview'}</span><span
								class="narrow">{room.ending ? 'Ending…' : 'End'}</span
							></button
						>
						{#if confirming && !room.ending}
							<div
								class="confirm"
								role="alertdialog"
								aria-labelledby="end-q"
								data-testid="leave-confirm"
							>
								<p id="end-q">End the interview? Answers graded so far are kept.</p>
								<div class="confirm-actions">
									<button
										type="button"
										class="keep"
										onclick={() => {
											confirming = false;
											note('end interview: kept going');
										}}>Keep going</button
									>
									<button
										type="button"
										class="really"
										data-testid="leave-confirm-button"
										onclick={leave}>End interview</button
									>
								</div>
							</div>
						{/if}
					</div>
				</div>
			{/if}
		</header>

		{#if room.phase === 'ended' && room.closeReason === 'name_required'}
			<section class="message" data-testid="name-required-screen">
				<h2>Your name is required</h2>
				<p>
					The interviewer greets you by the name on your account, and yours isn’t set yet. Add it,
					then start a new interview.
				</p>
				<a class="cta" href={resolve('/profile/complete')} data-testid="set-name-link"
					>Add your name</a
				>
			</section>
		{:else if room.phase === 'ended' && room.closeReason === 'busy'}
			<section class="message" data-testid="busy-screen">
				<h2>{persona ?? 'Your interviewer'} is in another interview right now.</h2>
				<p>Try again in a few minutes. Nothing has started yet, so you won’t lose anything.</p>
				<div class="message-actions">
					<button
						type="button"
						class="cta"
						disabled={joining}
						onclick={retry}
						data-testid="busy-retry">{joining ? 'Joining…' : 'Try again'}</button
					>
					<a class="back" href={resolve('/interviews')} data-testid="busy-back"
						>Back to interviews</a
					>
				</div>
			</section>
		{:else if room.phase === 'ended' && room.closeReason === 'unreachable'}
			<section class="message" data-testid="unreachable-screen">
				<h2>Couldn’t connect to the interview server</h2>
				<p>
					Check your internet connection and try again. The interview didn’t start, so nothing was
					recorded.
				</p>
				<div class="message-actions">
					<button type="button" class="cta" onclick={() => location.reload()}>Try again</button>
					<a class="back" href={resolve('/interviews')}>Back to interviews</a>
				</div>
			</section>
		{:else if room.phase === 'ended' && room.status === 'CANCELLED'}
			<section class="message" data-testid="cancelled-screen">
				<h2>We didn’t hear from you</h2>
				<p>
					The interview ended after two minutes of silence. Everything that was graded is kept, and
					you can start another one whenever you’re ready.
				</p>
				<a class="cta" href={resolve('/interviews')}>Back to interviews</a>
			</section>
		{:else if room.phase === 'ended' && room.status !== 'COMPLETE'}
			<section class="message" data-testid="ended-screen">
				<h2>{room.status === 'FAILED' ? 'Something went wrong' : 'Interview ended'}</h2>
				<p>
					{room.status === 'FAILED'
						? 'A system error stopped the interview. Graded answers are kept.'
						: 'The interview was ended before the last question. Graded answers are kept.'}
				</p>
				<a class="cta" href={resolve('/interviews')}>Back to interviews</a>
			</section>
		{:else}
			<main class="stage">
				<section class="ask" aria-live="polite" data-testid="question-card">
					<p
						class="question fade"
						class:out={lineOut}
						class:waiting={!shownLine}
						data-testid="question"
					>
						{shownLine || (room.phase === 'connecting' ? 'Connecting…' : `${who} is joining…`)}
					</p>

					<div class="who-line">
						<div class="maya" data-testid="interviewer" data-state={targetWord}>
							<span class="avatar" aria-hidden="true">{personaInitial(who)}</span>
							<span class="label">
								<span class="name" data-testid="persona-name">{who}</span>
								<span class="dot" aria-hidden="true"></span>
								<span class="word fade" class:out={wordOut} data-testid="interviewer-state"
									>{shownWord}</span
								>
							</span>
							<VoiceBars state={targetWord} level={voiceLevel} />
						</div>
						{#if room.secondsLeft !== null}
							<span class="hint warn on" role="alert" data-testid="inactivity-banner"
								>Are you still there? The interview ends in {room.secondsLeft}s.</span
							>
						{:else}
							<span class="hint fade" class:on={listening(room)} data-testid="listening-hint"
								>{who} replies when you stop speaking.</span
							>
						{/if}
					</div>
				</section>

				<aside class="you">
					<div class="self">
						<SelfView
							stream={cameraOn ? cameraStream : null}
							initial={userName.charAt(0).toUpperCase()}
							{micOn}
							level={Math.min(1, micLevel * 6)}
							showLevel={listening(room)}
						/>
					</div>
					{@render controls()}
				</aside>
			</main>
		{/if}
	</div>
{/if}

<audio bind:this={remote} autoplay></audio>

{#if debug}
	<details class="debug">
		<summary>Debug</summary>
		{#if room.logFile}<p class="small">Log file: {room.logFile}</p>{/if}
		<pre data-testid="log">{logLines.map(fmtLine).join('\n')}</pre>
	</details>
{/if}

<style>
	/* The room is always dark (docs/design/redesign.md › Tokens). */
	.room {
		position: fixed;
		inset: 0;
		display: flex;
		flex-direction: column;
		overflow: hidden;
		background: #0f1012;
		color: #edeef0;
		font-family: var(--font);
		color-scheme: dark;
		--focus: #5b93ff;
	}
	.room :global(:focus-visible) {
		outline-color: #5b93ff;
	}

	/* ---- header: title; the timer and End interview ---- */
	.top {
		flex: 0 0 56px;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 0 12px 0 20px;
		border-bottom: 1px solid #1f2023;
	}
	.title {
		min-width: 0;
		font-size: 14px;
		font-weight: 500;
		letter-spacing: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.right {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.timer {
		font-size: 14px;
		font-variant-numeric: tabular-nums;
		color: #a3a6ad;
	}
	.end-wrap {
		position: relative;
	}
	.end {
		height: 40px;
		padding: 0 10px;
		border: 0;
		border-radius: 8px;
		background: transparent;
		color: #f87171;
		font-size: 14px;
		font-weight: 500;
		white-space: nowrap;
	}
	.end .wide {
		display: none;
	}
	@media (hover: hover) and (pointer: fine) {
		.end:hover:not(:disabled) {
			background: rgba(229, 72, 77, 0.12);
		}
	}
	.end:disabled {
		cursor: default;
		opacity: 0.7;
	}
	/* the End question floats under the button: a solid sheet with a hairline, no shadow */
	.confirm {
		position: absolute;
		top: calc(100% + 8px);
		right: 0;
		z-index: 10;
		width: min(320px, calc(100vw - 24px));
		padding: 14px;
		border: 1px solid #2c2e33;
		border-radius: 10px;
		background: #17181b;
	}
	.confirm p {
		font-size: 14px;
		line-height: 1.5;
	}
	.confirm-actions {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 12px;
	}
	.confirm-actions button {
		height: 34px;
		padding: 0 12px;
		border: 0;
		border-radius: 8px;
		font-size: 13px;
		font-weight: 500;
	}
	.keep {
		background: #1f2023;
		color: #edeef0;
	}
	.really {
		background: #e5484d;
		color: #ffffff;
	}

	/* ---- phones and portrait tablets: the question at the top, controls and you at the bottom ---- */
	.stage {
		flex: 1 1 auto;
		min-height: 0;
		display: flex;
		flex-direction: column;
		justify-content: space-between;
		gap: 16px;
	}
	.ask {
		min-height: 0;
		display: flex;
		flex-direction: column;
		gap: 28px;
		padding: 32px 20px 0;
		overflow: hidden;
	}
	.question {
		font-size: clamp(20px, 2.6dvh + 4px, 26px);
		line-height: 1.3;
		font-weight: 500;
		letter-spacing: -0.01em;
		text-wrap: pretty;
	}
	.question.waiting {
		color: #8b8f97;
	}
	.fade {
		transition:
			opacity 180ms ease,
			transform 240ms cubic-bezier(0.23, 1, 0.32, 1);
	}
	.fade.out {
		opacity: 0;
		transform: translateY(-4px);
	}
	@media (prefers-reduced-motion: reduce) {
		.fade {
			transition: opacity 120ms ease !important;
		}
		.fade.out {
			transform: none;
		}
	}
	.who-line {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.maya {
		display: flex;
		align-items: center;
		gap: 12px;
		--bars-h: 22px;
	}
	.avatar {
		display: flex;
		align-items: center;
		justify-content: center;
		flex: none;
		width: 32px;
		height: 32px;
		border-radius: 50%;
		background: #1b2a45;
		color: #a8c5ff;
		font-size: 14px;
		font-weight: 600;
	}
	.label {
		display: flex;
		align-items: center;
		gap: 7px;
		font-size: 15px;
	}
	.name {
		font-weight: 500;
	}
	.dot {
		width: 4px;
		height: 4px;
		border-radius: 50%;
		background: #8b8f97;
	}
	.word {
		display: inline-block;
		min-width: 64px;
		color: #a3a6ad;
	}
	.hint {
		padding-left: 44px;
		font-size: 13px;
		color: #8b8f97;
		opacity: 0;
	}
	.hint.on {
		opacity: 1;
	}
	.hint.warn {
		color: #fbbf24;
	}
	.you {
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		gap: 16px;
		padding: 0 20px 28px;
	}
	.self {
		order: 2;
		flex: none;
		width: 120px;
		height: 160px;
		--tile-radius: 12px;
		--avatar: 44px;
	}
	.controls {
		order: 1;
		display: flex;
		gap: 12px;
	}
	.ctl {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 52px;
		height: 52px;
		border: 0;
		border-radius: 50%;
		background: #1f2023;
		color: #edeef0;
		-webkit-tap-highlight-color: transparent;
		transition: background-color 120ms ease;
	}
	@media (hover: hover) and (pointer: fine) {
		.ctl:hover {
			background: #2a2c30;
		}
	}
	.ctl.off {
		background: #e5484d;
		color: #ffffff;
	}
	.ctl :global(svg) {
		width: 22px;
		height: 22px;
	}

	/* ---- before the call and after it: one message ---- */
	.message {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 14px;
		max-width: 560px;
		padding: 48px 20px;
	}
	.message h2 {
		font-size: 26px;
		font-weight: 500;
		letter-spacing: -0.015em;
	}
	.message p {
		font-size: 16px;
		line-height: 1.55;
		color: #a3a6ad;
	}
	.message-actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 16px;
		margin-top: 6px;
	}
	.message-actions .cta {
		margin-top: 0;
		border: 0;
		cursor: pointer;
	}
	.back {
		font-size: 14px;
		color: #a3a6ad;
	}
	.cta {
		display: inline-flex;
		align-items: center;
		height: 40px;
		margin-top: 6px;
		padding: 0 16px;
		border-radius: 8px;
		background: #5b93ff;
		color: #0b0c0d;
		font-size: 14px;
		font-weight: 600;
		text-decoration: none;
	}

	.debug {
		position: fixed;
		top: 64px;
		right: 14px;
		z-index: 30;
		width: min(560px, calc(100vw - 28px));
		padding: 8px 12px;
		border: 1px solid #2c2e33;
		border-radius: 8px;
		background: #17181b;
		color: #edeef0;
	}
	.debug pre {
		max-height: 45vh;
		overflow: auto;
		font-size: 12px;
	}
	.small {
		font-size: 12px;
	}

	/* ---- short landscape screens: side by side, compact ---- */
	@media (orientation: landscape) and (max-height: 540px) {
		.top {
			flex-basis: 44px;
		}
		.end {
			height: 34px;
		}
		.stage {
			display: grid;
			grid-template-columns: minmax(0, 1fr) 200px;
			align-items: center;
			gap: 32px;
			padding: 0 24px 0 32px;
		}
		.ask {
			gap: 16px;
			padding: 0;
		}
		.question {
			font-size: clamp(16px, 4.6dvh, 22px);
		}
		.you {
			flex-direction: column;
			align-items: stretch;
			gap: 10px;
			padding: 0;
		}
		.self {
			order: 0;
			width: 200px;
			height: 150px;
			--avatar: 52px;
		}
		.controls {
			order: 1;
			justify-content: center;
		}
		.ctl {
			width: 40px;
			height: 40px;
		}
	}

	/* ---- desktop: the question on the left, you on the right ---- */
	@media (min-width: 900px) and (min-height: 541px) {
		.top {
			flex-basis: 64px;
			padding: 0 32px;
			gap: 16px;
		}
		.right {
			gap: 16px;
		}
		.end {
			height: 34px;
			padding: 0 12px;
		}
		.end .wide {
			display: inline;
		}
		.end .narrow {
			display: none;
		}
		/* past 1440 px the grid stops growing and centres, so the question and you stay together
		   (BUGS.md #16); up to 1440 nothing changes */
		.stage {
			display: grid;
			grid-template-columns: minmax(0, 1fr) 360px;
			align-items: center;
			gap: 72px;
			width: 100%;
			max-width: 1440px;
			margin: 0 auto;
			padding: 0 64px 0 96px;
		}
		.ask {
			gap: 40px;
			max-width: 760px;
			padding: 0;
		}
		.question {
			font-size: 34px;
			letter-spacing: -0.015em;
		}
		.who-line {
			gap: 10px;
		}
		.maya {
			gap: 14px;
			--bars-h: 28px;
		}
		.avatar {
			width: 36px;
			height: 36px;
			font-size: 15px;
		}
		.label {
			gap: 8px;
		}
		.word {
			min-width: 72px;
		}
		.hint {
			padding-left: 50px;
		}
		.you {
			flex-direction: column;
			align-items: stretch;
			gap: 14px;
			padding: 0;
		}
		.self {
			order: 0;
			width: 360px;
			height: 270px;
			--tile-radius: 14px;
			--avatar: 72px;
		}
		.controls {
			justify-content: center;
			gap: 10px;
		}
		.ctl {
			width: 44px;
			height: 44px;
		}
		.ctl :global(svg) {
			width: 20px;
			height: 20px;
		}
		.message {
			padding: 0 96px;
			margin: auto max(0px, calc((100% - 1440px) / 2));
		}
	}
	@media (min-width: 900px) and (max-width: 1180px) and (min-height: 541px) {
		.stage {
			grid-template-columns: minmax(0, 1fr) 280px;
			gap: 40px;
			padding: 0 40px 0 56px;
		}
		.self {
			width: 280px;
			height: 210px;
		}
		.question {
			font-size: 30px;
		}
	}
</style>
