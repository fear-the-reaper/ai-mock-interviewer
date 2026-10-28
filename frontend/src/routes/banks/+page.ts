// Question banks became the question library plus interviews (docs/wave10-product.md §2).
import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

export const load: PageLoad = () => {
	redirect(307, '/questions');
};
