// Pre-v3 link: one attempt is now a session (docs/wave10-product.md §2). Kept for one release.
import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

export const load: PageLoad = ({ params, url }) => {
	redirect(307, `/sessions/${params.id}/report${url.search}`);
};
