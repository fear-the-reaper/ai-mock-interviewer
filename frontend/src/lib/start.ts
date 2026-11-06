// Starting a session of an interview (the interview page's Start session, and Start on the IMG
// Residency Template page, AMI-66): one code path. It saves the full name first when the
// server asked for it, starts the session and opens Before you start.
import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { ApiError } from './api';
import { library as defaultLibrary, sessionBlocker } from './library';
import { saveFullName } from './profile';

export const NAME_NEEDED = 'Add your full name to start. The interviewer greets you by it.';

/** started: on the way to the room; profile: sent to Complete your profile; otherwise what the
 *  page shows (ask for the full name, or an error). */
export type StartOutcome =
	| { kind: 'started' }
	| { kind: 'profile' }
	| { kind: 'need_name'; message: string }
	| { kind: 'error'; message: string };

export async function startInterview(
	interviewId: number,
	opts: {
		/** The full name to save first, when the page asked for it. */
		fullName?: string | null;
		/** Where Complete your profile returns to. */
		returnTo: string;
		library?: Pick<typeof defaultLibrary, 'startSession'>;
	}
): Promise<StartOutcome> {
	const lib = opts.library ?? defaultLibrary;
	try {
		if (opts.fullName != null) await saveFullName(opts.fullName);
		const s = await lib.startSession(interviewId);
		await goto(resolve('/sessions/[id]/room', { id: s.id }));
		return { kind: 'started' };
	} catch (e) {
		const blocker = sessionBlocker(e);
		if (blocker === 'profile_required') {
			const target = resolve('/profile/complete') + '?next=' + encodeURIComponent(opts.returnTo);
			// `target` is resolve()d; only a query string is appended.
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			await goto(target);
			return { kind: 'profile' };
		}
		if (blocker === 'name_required') return { kind: 'need_name', message: NAME_NEEDED };
		return {
			kind: 'error',
			message: e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e)
		};
	}
}
