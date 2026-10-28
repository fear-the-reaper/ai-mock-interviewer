import { describe, test, expect, vi } from 'vitest';
import type { Session, SupabaseClient } from '@supabase/supabase-js';

vi.mock('./supabase', () => ({ supabase: () => ({}) }));
import { currentFullName, fullNameOf, nameProblem, saveFullName } from './profile';

const sess = (meta: Record<string, unknown>) =>
	({ user: { user_metadata: meta } }) as unknown as Session;

describe('profile', () => {
	test('fullNameOf reads and trims user_metadata.full_name', () => {
		expect(fullNameOf(sess({ full_name: '  Hussain Khan ' }))).toBe('Hussain Khan');
		expect(fullNameOf(sess({}))).toBe('');
		expect(fullNameOf(sess({ full_name: 42 }))).toBe('');
		expect(fullNameOf(null)).toBe('');
	});

	test('nameProblem rejects empty and over-long names', () => {
		expect(nameProblem('  ')).toMatch(/full name/);
		expect(nameProblem('x'.repeat(61))).toMatch(/60/);
		expect(nameProblem('x'.repeat(60))).toBeNull();
		expect(nameProblem('Hussain')).toBeNull();
	});

	test('currentFullName reads the session; saveFullName updates metadata then refreshes the JWT', async () => {
		const calls: string[] = [];
		const client = {
			auth: {
				getSession: async () => ({ data: { session: sess({ full_name: 'A B' }) } }),
				updateUser: async (u: unknown) => {
					calls.push('update ' + JSON.stringify(u));
					return { error: null };
				},
				refreshSession: async () => {
					calls.push('refresh');
					return { error: null };
				}
			}
		} as unknown as SupabaseClient;
		expect(await currentFullName(client)).toBe('A B');
		await saveFullName('  Hussain Khan ', client);
		expect(calls).toEqual(['update {"data":{"full_name":"Hussain Khan"}}', 'refresh']);
	});

	test('saveFullName surfaces an update error and skips the refresh', async () => {
		const refresh = vi.fn();
		const client = {
			auth: { updateUser: async () => ({ error: { message: 'nope' } }), refreshSession: refresh }
		} as unknown as SupabaseClient;
		await expect(saveFullName('X', client)).rejects.toThrow('nope');
		expect(refresh).not.toHaveBeenCalled();
	});
});
