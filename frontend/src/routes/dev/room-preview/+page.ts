// Dev-only visual fixture for the interview room. Never linked; 404 in production builds.
import { dev } from '$app/env';
import { error } from '@sveltejs/kit';
import type { PageLoad } from './$types';

export const load: PageLoad = () => {
	if (!dev) error(404, 'Not found');
};
