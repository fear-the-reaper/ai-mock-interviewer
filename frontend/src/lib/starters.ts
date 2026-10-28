// Starter content (AMI-34): rows with `shared: true` are read-only items every user sees.

type Shareable = { id: string | number; shared?: boolean };

/** The starter row to preselect: the first shared row, only when the user has none of their own. */
export function starterPick<T extends Shareable>(rows: T[]): T['id'] | '' {
	if (rows.some((r) => !r.shared)) return '';
	return rows.find((r) => r.shared)?.id ?? '';
}

/** The user's own rows first (API order kept), then starters. */
export function ownFirst<T extends { shared?: boolean }>(rows: T[]): T[] {
	return [...rows.filter((r) => !r.shared), ...rows.filter((r) => r.shared)];
}
