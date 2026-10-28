// The interview's page is its editor now (docs/design/redesign.md › Edit interview).
import { redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';

export const load: PageLoad = ({ params }) => {
	redirect(307, `/interviews/${params.id}`);
};
