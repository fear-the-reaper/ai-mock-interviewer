import { describe, test, expect } from 'vitest';
import {
	initialRoom,
	micLines,
	reduceRoom,
	socketClosed,
	trackSilence,
	withLog,
	LOG_LIMIT,
	type RoomState
} from './room';
import type { ServerEvent } from './ws';

const run = (events: Parameters<typeof reduceRoom>[1][], from: RoomState = initialRoom()) =>
	events.reduce(reduceRoom, from);

describe('reduceRoom', () => {
	test('answer marks the room live; progress, state and say update the view and the log', () => {
		const s = run([
			{ event: 'answer', sdp: 'v=0' },
			{ event: 'progress', position: 1, total: 5 },
			{ event: 'state', state: 'thinking' },
			{ event: 'say', text: 'Tell me about yourself.', kind: 'greeting', redelivered: false },
			{ event: 'state', state: 'saying' }
		]);
		expect(s.phase).toBe('live');
		expect(s.position).toBe(1);
		expect(s.total).toBe(5);
		expect(s.interviewer).toBe('saying');
		expect(s.say).toBe('Tell me about yourself.');
		expect(s.sayKind).toBe('greeting');
		expect(s.log).toContain('[state] -→thinking');
		expect(s.log).toContain('[state] thinking→saying');
		expect(s.log).toContain('[say] greeting: "Tell me about yourself."');
	});

	test('inactivity banner shows the rounded countdown and clears when the interviewer speaks', () => {
		let s = run([{ event: 'inactivity_warning', seconds_left: 59.6 }]);
		expect(s.secondsLeft).toBe(60);
		s = reduceRoom(s, { event: 'state', state: 'saying' });
		expect(s.secondsLeft).toBeNull();
	});

	test('ended COMPLETE / CANCELLED set phase and status; a dropped socket before ended is ABORTED', () => {
		expect(run([{ event: 'ended', status: 'COMPLETE' }])).toMatchObject({
			phase: 'ended',
			status: 'COMPLETE'
		});
		expect(run([{ event: 'ended', status: 'CANCELLED' }])).toMatchObject({
			phase: 'ended',
			status: 'CANCELLED'
		});
		const dropped = socketClosed({ ...initialRoom(), phase: 'live' }, 1006);
		expect(dropped).toMatchObject({ phase: 'ended', status: 'ABORTED' });
		const already = run([{ event: 'ended', status: 'COMPLETE' }]);
		expect(socketClosed(already, 1000).status).toBe('COMPLETE');
	});

	test('timings and log_file are kept and summarised in the log', () => {
		const s = run([
			{ event: 'log_file', path: 'logs/interviews/x.log' },
			{
				event: 'timings',
				summary: {
					decisions: 4,
					brain_wait_ms: { avg: 5000, median: 4800, p90: 7000, max: 9000, n: 4 }
				}
			}
		]);
		expect(s.logFile).toBe('logs/interviews/x.log');
		expect(s.timings?.decisions).toBe(4);
		expect(s.log.at(-1)).toContain('you waited (Check ∥ Flow): avg=5000ms median=4800ms');
	});

	test('the log is capped', () => {
		let s = initialRoom();
		for (let i = 0; i < LOG_LIMIT + 10; i++) s = withLog(s, 'line ' + i);
		expect(s.log).toHaveLength(LOG_LIMIT);
		expect(s.log[0]).toBe('line 10');
	});
});

describe('mic lines and silence', () => {
	test('micLines match the backend wording', () => {
		expect(micLines({ rms: 0.0123, frames: 50, bytes: 4050 })).toEqual([
			'[audio] received user audio: 50 frames, rms=0.012',
			'[audio] sending user audio: 50 frames, 4050 bytes'
		]);
	});

	test('trackSilence warns after five quiet seconds and resets on sound', () => {
		const t = { since: null as number | null };
		expect(trackSilence(t, 0.0, 1000)).toBeNull();
		expect(trackSilence(t, 0.0, 4000)).toBeNull();
		expect(trackSilence(t, 0.0, 6000)).toMatch(/\[mic\] silent/);
		expect(trackSilence(t, 0.0, 8000)).toBeNull();
		expect(trackSilence(t, 0.05, 9000)).toBeNull();
		expect(t.since).toBeNull();
	});
});

describe('requestEnd', () => {
	test('the first End sends one frame; repeated clicks send nothing until ended resets it', async () => {
		const { requestEnd } = await import('./room');
		let s = run([{ event: 'answer', sdp: 'v=0' }]);
		let sent = 0;
		for (let i = 0; i < 22; i++) {
			const r = requestEnd(s);
			s = r.state;
			if (r.send) sent++;
		}
		expect(sent).toBe(1);
		expect(s.ending).toBe(true);
		expect(s.log.filter((l) => l === '[sent] end')).toHaveLength(1);
		s = reduceRoom(s, { event: 'ended', status: 'ABORTED' });
		expect(s.ending).toBe(false);
		expect(requestEnd(s).send).toBe(false);
	});

	test('End is ignored before the socket is connecting', async () => {
		const { requestEnd } = await import('./room');
		expect(requestEnd(initialRoom()).send).toBe(false);
	});
});

describe('question line ("question first")', () => {
	const say = (text: string, kind: string) =>
		({ event: 'say', text, kind, redelivered: false }) as ServerEvent;

	test('questions, follow-ups and clarifications take the line; a follow-up replaces it', async () => {
		const { displayLine } = await import('./room');
		let s = run([
			{ event: 'answer', sdp: 'v=0' },
			say('Tell me about a challenge.', 'question'),
			{ event: 'state', state: 'saying' }
		]);
		expect(displayLine(s)).toBe('Tell me about a challenge.');
		s = run([say('What would you do differently?', 'follow_up')], s);
		expect(displayLine(s)).toBe('What would you do differently?');
		expect(s.lineKind).toBe('follow_up');
		s = run([say('I meant the migration itself.', 'clarify')], s);
		expect(displayLine(s)).toBe('I meant the migration itself.');
	});

	test('nudges and empty lines never replace the question', async () => {
		const { displayLine } = await import('./room');
		let s = run([say('Tell me about a challenge.', 'question')]);
		s = run([say('Take your time.', 'nudge'), say('', 'empty')], s);
		expect(displayLine(s)).toBe('Tell me about a challenge.');
		expect(s.say).toBe(''); // the raw last line still updates
	});

	test('the opening holds the line through listening and thinking until a question replaces it', async () => {
		const { displayLine } = await import('./room');
		const opening =
			"Hi Sam, I'm Maya. Four questions today. Tell me about a challenge you faced recently.";
		let s = run([
			{ event: 'answer', sdp: 'v=0' },
			say(opening, 'opening'),
			{ event: 'state', state: 'saying' }
		]);
		expect(displayLine(s)).toBe(opening);
		// BUGS.md #17: no shift to question 1 alone when Maya stops speaking
		s = run([{ event: 'state', state: 'listening' }], s);
		expect(displayLine(s)).toBe(opening);
		s = run([{ event: 'state', state: 'thinking' }], s);
		expect(displayLine(s)).toBe(opening);
		// a re-delivered opening with the same text changes nothing
		const before = s.line;
		s = run([{ event: 'say', text: opening, kind: 'opening', redelivered: true }], s);
		expect(s.line).toBe(before);
		// an opening never replaces a question already on screen, re-delivered or not
		s = run([say('Next: a disagreement.', 'question'), say('Welcome back.', 'greeting')], s);
		expect(displayLine(s)).toBe('Next: a disagreement.');
		s = run([{ event: 'say', text: opening, kind: 'opening', redelivered: true }], s);
		expect(displayLine(s)).toBe('Next: a disagreement.');
	});

	test('BUGS.md #13 and #17, session 754f8470: the opening holds through thinking, then never returns', async () => {
		const { displayLine } = await import('./room');
		const q1 = 'Tell me about a challenge you faced recently and how you handled it.';
		const opening = `Hi Hussain, welcome. I'm Maya, the hiring manager here. Today we will go through a general interview with four questions covering behavioural and general topics. I'll share some quick feedback with you at the end. Let's begin. ${q1}`;
		const followUp =
			'What specific results did you see from attending those events, and what would you do differently next time?';
		const q2 =
			'Networking and putting yourself out there often means navigating tough professional dynamics. Can you describe a time you worked with a difficult teammate or had a disagreement, and how that played out?';
		const followUp2 =
			'How did you two communicate during that debate, and how was your working relationship after the vote?';
		const shown: string[] = [];
		let s = initialRoom();
		const step = (e: ServerEvent) => {
			s = reduceRoom(s, e);
			shown.push(displayLine(s));
		};
		step({ event: 'answer', sdp: 'v=0' });
		step({ event: 'state', state: 'thinking' }); // 07:22:53.476
		step(say(opening, 'opening')); // 07:22:53.479
		step({ event: 'state', state: 'saying' }); // 07:22:54.446
		expect(displayLine(s)).toBe(opening);
		step({ event: 'state', state: 'listening' }); // 07:23:13.669
		expect(displayLine(s)).toBe(opening);
		// a thinking ↔ listening flicker on the first answer
		step({ event: 'state', state: 'thinking' });
		step({ event: 'state', state: 'listening' });
		step({ event: 'state', state: 'thinking' }); // 07:23:35.606
		expect(displayLine(s)).toBe(opening);
		step(say(followUp, 'follow_up')); // 07:23:38.653
		step({ event: 'state', state: 'saying' });
		step({ event: 'state', state: 'listening' });
		step({ event: 'state', state: 'thinking' });
		expect(displayLine(s)).toBe(followUp);
		step(say(q2, 'question'));
		step({ event: 'state', state: 'saying' });
		step({ event: 'state', state: 'listening' });
		step({ event: 'state', state: 'thinking' });
		step(say(followUp2, 'follow_up')); // 07:25:00.193
		const before = s.line;
		step({ event: 'say', text: followUp2, kind: 'follow_up', redelivered: true }); // 07:25:03.947
		expect(s.line).toBe(before); // identical text: nothing to fade
		step({ event: 'state', state: 'saying' });
		// the opening shows from the moment it is said until the follow-up replaces it, unbroken,
		// and never comes back; question 1 is never shown on its own
		const introAt = shown.flatMap((t, i) => (t === opening ? [i] : []));
		expect(introAt).toEqual([2, 3, 4, 5, 6, 7]);
		expect(shown).not.toContain(q1);
	});

	test('closing and feedback take the line; the analysis wait says so', async () => {
		const { displayLine, preparingFeedback } = await import('./room');
		let s = run([say('Tell me about a challenge.', 'question')]);
		s = run([say('Thanks, that was the last question.', 'closing')], s);
		expect(displayLine(s)).toBe('Thanks, that was the last question.');
		s = run(
			[
				{ event: 'stage', stage: 'feedback' },
				{ event: 'state', state: 'thinking' }
			],
			s
		);
		expect(preparingFeedback(s)).toBe(true);
		expect(displayLine(s)).toBe('Preparing your feedback…');
		s = run(
			[say('Your overall score is 3.4 out of 5.', 'feedback'), { event: 'state', state: 'saying' }],
			s
		);
		expect(displayLine(s)).toBe('Your overall score is 3.4 out of 5.');
	});

	test('the state word and the listening hint', async () => {
		const { stateWord, listening, requestEnd } = await import('./room');
		let s = run([{ event: 'answer', sdp: 'v=0' }]);
		expect(stateWord(s)).toBe('joining');
		s = run([{ event: 'state', state: 'saying' }], s);
		expect(stateWord(s)).toBe('speaking');
		expect(listening(s)).toBe(false);
		s = run([{ event: 'state', state: 'listening' }], s);
		expect(stateWord(s)).toBe('listening');
		expect(listening(s)).toBe(true);
		expect(listening(reduceRoom(s, { event: 'stage', stage: 'feedback' }))).toBe(false);
		expect(listening(requestEnd(s).state)).toBe(false);
		s = run([{ event: 'state', state: 'thinking' }], s);
		expect(stateWord(s)).toBe('thinking');
	});
});

describe('socketClosed 4422', () => {
	test('a name-required close ends the room with that reason; other codes do not set it', async () => {
		const { CLOSE_NAME_REQUIRED } = await import('./room');
		const live = run([{ event: 'answer', sdp: 'v=0' }]);
		const named = socketClosed(live, CLOSE_NAME_REQUIRED);
		expect(named.phase).toBe('ended');
		expect(named.closeReason).toBe('name_required');
		expect(named.log.at(-1)).toMatch(/name required/);
		const other = socketClosed(live, 1006);
		expect(other.closeReason).toBeNull();
		expect(other.status).toBe('ABORTED');
	});
});

describe('meeting room helpers', () => {
	test('elapsed timer format', async () => {
		const { fmtElapsed } = await import('./room');
		expect(fmtElapsed(0)).toBe('0:00');
		expect(fmtElapsed(65_400)).toBe('1:05');
		expect(fmtElapsed(3_729_000)).toBe('1:02:09');
		expect(fmtElapsed(-5)).toBe('0:00');
	});

	test('persona name only when the persona opens with a name', async () => {
		const { personaName, personaInitial, personaLead } = await import('./room');
		const maya = 'Maya, a warm but direct hiring manager at a mid-size software company.';
		expect(personaName(maya)).toBe('Maya');
		expect(personaInitial('Maya')).toBe('M');
		expect(personaLead(maya)).toBe(
			'Maya, a warm but direct hiring manager at a mid-size software company'
		);
		expect(personaName('Dr. Ana Ruiz — a calm researcher')).toBe('Dr. Ana Ruiz');
		expect(personaName('Prof Ana Ruiz, a calm researcher')).toBe('Prof Ana Ruiz');
		expect(personaName('Ms. Lee: recruiter')).toBe('Ms. Lee');
		expect(personaName('Dr. a calm researcher')).toBeNull(); // a title with no name after it
		expect(personaInitial('Interviewer')).toBe('I');
		expect(personaName('Ana Ruiz, staff engineer')).toBe('Ana Ruiz');
		expect(personaName('A warm but direct hiring manager.')).toBeNull();
		expect(personaName('a calm interviewer')).toBeNull();
		expect(personaName('')).toBeNull();
		expect(personaName(null)).toBeNull();
	});

	test('BUGS.md #18: the residency starters keep their title (docs/content/residency-starters.md)', async () => {
		const { personaName, personaInitial, personaLead } = await import('./room');
		const RESIDENCY: [persona: string, name: string, initial: string][] = [
			[
				'Dr. Daniel Reyes, associate program director of a university-affiliated residency program. Warm and attentive; asks for real patient stories and follows up when an answer stays general.',
				'Dr. Daniel Reyes',
				'D'
			],
			[
				'Dr. Helen Okafor, a faculty interviewer who runs scenario stations. Calm and neutral; sets out a scenario, then probes the reasoning behind each step without signalling a right answer.',
				'Dr. Helen Okafor',
				'H'
			],
			[
				'Dr. Mark Ellison, program director of a busy residency program. Direct and probing; asks about the hard parts of an application and follows up until the answer is specific.',
				'Dr. Mark Ellison',
				'M'
			],
			[
				'Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly but thorough; wants specifics about US experience and readiness.',
				'Dr. Anita Kapoor',
				'A'
			],
			[
				'Dr. Sarah Lindqvist, internal medicine program director at a teaching hospital. Thoughtful and curious; likes complex patients and asks how candidates think.',
				'Dr. Sarah Lindqvist',
				'S'
			],
			[
				'Dr. James Whitfield, family medicine program director at a community program serving rural and underserved patients. Relaxed and personable; cares about relationships and continuity.',
				'Dr. James Whitfield',
				'J'
			],
			[
				"Dr. Rebecca Moreno, pediatrics program director at a children's hospital. Warm and family-focused; asks how candidates talk to children and parents.",
				'Dr. Rebecca Moreno',
				'R'
			],
			[
				'Dr. Michael Tran, psychiatry program director at an academic medical center. Calm and reflective; interested in how candidates relate to patients and look after themselves.',
				'Dr. Michael Tran',
				'M'
			]
		];
		for (const [persona, name, initial] of RESIDENCY) {
			expect(personaName(persona)).toBe(name);
			expect(personaInitial(name)).toBe(initial);
			// the one-line mention (interviews list, report meta) is the first sentence, not "Dr"
			const lead = personaLead(persona);
			expect(lead.startsWith(`${name}, `)).toBe(true);
			expect(lead.endsWith('.')).toBe(false);
			expect(persona.startsWith(lead)).toBe(true);
		}
		expect(personaLead(RESIDENCY[0][0])).toBe(
			'Dr. Daniel Reyes, associate program director of a university-affiliated residency program'
		);
	});
});

describe('busy (AMI-58)', () => {
	test('close 4429 is the busy state: ended on the client, not failed, logged at info', async () => {
		const { setLogSink } = await import('./room');
		const sunk: [string, string | undefined][] = [];
		setLogSink((line, level) => sunk.push([line, level]));
		const live = { ...initialRoom(), phase: 'live' as const, ending: true };
		const s = socketClosed(live, 4429);
		setLogSink(null);
		expect(s.phase).toBe('ended');
		expect(s.closeReason).toBe('busy');
		expect(s.status).toBeNull(); // nothing marks the session ABORTED or FAILED
		expect(s.ending).toBe(false);
		expect(s.log.at(-1)).toBe('[ws] closed (4429): interviewer busy');
		expect(sunk).toEqual([['[ws] closed (4429): interviewer busy', 'info']]);
		// other early closes are unchanged
		expect(socketClosed(live, 1006)).toMatchObject({ status: 'ABORTED', closeReason: null });
		expect(socketClosed(live, 4422).closeReason).toBe('name_required');
	});
});
