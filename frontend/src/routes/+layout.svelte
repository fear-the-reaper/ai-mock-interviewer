<script lang="ts">
	import { APP_NAME } from '../lib/brand';
	import '../app.css';
	import { onMount } from 'svelte';
	import type { Snippet } from 'svelte';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { afterNavigate, goto } from '$app/navigation';
	import { session, startAuthListener } from '../lib/auth';
	import { clientLog, startClientLog } from '../lib/clientlog';
	import LegalLinks from '../lib/components/LegalLinks.svelte';
	import { supabase } from '../lib/supabase';
	import { ensureProfile, profileGateTarget } from '../lib/account';

	let { children }: { children: Snippet } = $props();

	// The page's verbose client log (AMI-56) starts first, so auth and API lines are kept from
	// the start; it flushes to POST /api/client-logs every 10 s and on leaving the page.
	onMount(() => {
		const stopLog = startClientLog();
		const stopAuth = startAuthListener();
		return () => {
			stopAuth();
			stopLog();
		};
	});
	afterNavigate(({ from, to }) => {
		if (!from || !to) return; // the first load is logged by startClientLog
		clientLog.setRoute(to.url.pathname);
		clientLog.log('page', 'info', `route ${to.url.pathname}`);
	});

	// The interview room is a full-screen call; the account pages get a header and a centred
	// column; everything else lives in the app shell (Linear: sidebar plus a centred page).
	const FULL_BLEED = new Set(['/sessions/[id]/room', '/dev/room-preview']);
	const ACCOUNT = new Set([
		'/login',
		'/signup/check-email',
		'/auth/confirmed',
		'/profile/complete',
		'/forgot-password',
		'/reset-password',
		'/privacy',
		'/terms'
	]);
	// The legal pages (AMI-61) are public and use the account header with a wider reading column.
	const LEGAL = new Set(['/privacy', '/terms']);
	const bare = $derived(FULL_BLEED.has(page.route.id ?? ''));
	const account = $derived(ACCOUNT.has(page.route.id ?? ''));
	const legal = $derived(LEGAL.has(page.route.id ?? ''));

	// Profile gate (docs/wave10-product.md §1): once per signed-in user, make sure a profile row
	// exists (created from sign-up metadata when possible); otherwise send them to the one-time
	// "Complete your profile" page before anything else.
	let checkedFor: string | null = null;
	$effect(() => {
		const uid = $session?.user?.id ?? null;
		if (!uid || uid === checkedFor) return;
		checkedFor = uid;
		void ensureProfile(supabase()).then((status) => {
			const target = profileGateTarget(status, page.url.pathname);
			// `target` is built from a fixed path and the current pathname.
			// eslint-disable-next-line svelte/no-navigation-without-resolve
			if (target) void goto(target);
		});
	});

	const links = [
		{ href: resolve('/interviews'), label: 'Interviews', icon: 'interviews' },
		{ href: resolve('/questions'), label: 'Questions', icon: 'questions' },
		{ href: resolve('/rubrics'), label: 'Rubrics', icon: 'rubrics' },
		{ href: resolve('/analysis'), label: 'Analysis', icon: 'analysis' }
	] as const;
	/** Reports belong to Analysis; an interview's pages to Interviews. */
	const isCurrent = (href: string) => {
		const path = page.url.pathname;
		if (href === resolve('/analysis'))
			return path.startsWith(href) || path.startsWith('/sessions/');
		if (href === resolve('/interviews'))
			return path === href || path.startsWith(href + '/') || path.startsWith('/templates/');
		return path === href || path.startsWith(href + '/');
	};

	// Phones: the sidebar folds into a top bar; Menu opens it as a sheet.
	let menuOpen = $state(false);
	$effect(() => {
		void page.url.pathname;
		menuOpen = false;
	});

	const userName = $derived.by(() => {
		const meta = ($session?.user?.user_metadata ?? {}) as Record<string, unknown>;
		const full = [meta.first_name, meta.last_name]
			.filter((x) => typeof x === 'string' && x)
			.join(' ');
		return (
			full ||
			(typeof meta.full_name === 'string' ? meta.full_name : '') ||
			$session?.user?.email ||
			''
		);
	});
	const initials = $derived(
		userName
			.split(/[\s@.]+/)
			.filter(Boolean)
			.slice(0, 2)
			.map((w) => w.charAt(0).toUpperCase())
			.join('')
	);
	function signOut() {
		menuOpen = false;
		void supabase().auth.signOut();
	}
</script>

{#snippet logo()}
	<a class="logo" href={resolve('/interviews')}>
		<span class="mark" aria-hidden="true">A</span>
		<span class="product">{APP_NAME}</span>
	</a>
{/snippet}

{#snippet navIcon(name: string)}
	<svg
		width="16"
		height="16"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"
	>
		{#if name === 'interviews'}
			<rect x="3" y="4" width="18" height="16" rx="2"></rect><path d="M7 9h10M7 13h6"></path>
		{:else if name === 'questions'}
			<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
		{:else if name === 'rubrics'}
			<path d="M9 11l3 3L22 4"></path><path
				d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"
			></path>
		{:else}
			<path d="M3 3v18h18"></path><path d="m7 15 4-4 3 3 5-6"></path>
		{/if}
	</svg>
{/snippet}

{#if bare}
	{@render children()}
{:else if account}
	<div class="account-shell">
		<header class="account-head">
			{@render logo()}
			{#if $session}<span class="who">{userName}</span>{/if}
		</header>
		<main class="account-main" class:legal>{@render children()}</main>
	</div>
{:else}
	<div class="shell">
		<header class="topbar">
			{@render logo()}
			<button
				type="button"
				class="btn ghost"
				aria-expanded={menuOpen}
				aria-controls="sidebar"
				onclick={() => (menuOpen = !menuOpen)}>{menuOpen ? 'Close' : 'Menu'}</button
			>
		</header>

		<nav id="sidebar" class="sidebar" class:open={menuOpen} aria-label="Main">
			<div class="brand">{@render logo()}</div>
			{#each links as link (link.href)}
				<a class="nav" href={link.href} aria-current={isCurrent(link.href) ? 'page' : undefined}
					>{@render navIcon(link.icon)}{link.label}</a
				>
			{/each}
			<div class="grow"></div>
			<div class="sidebar-legal"><LegalLinks /></div>
			{#if $session}
				<details class="user">
					<summary>
						<span class="avatar" aria-hidden="true">{initials}</span>
						<span class="name">{userName}</span>
					</summary>
					<div class="menu">
						<button type="button" onclick={signOut}>Sign out</button>
					</div>
				</details>
			{:else}
				<a class="nav" href={resolve('/login')}>Sign in</a>
			{/if}
		</nav>

		<main class="main">{@render children()}</main>
	</div>
{/if}

<style>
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

	/* ---- app shell: a 232 px sidebar, the page beside it (phones: a top bar and a sheet) ---- */
	.shell {
		min-height: 100dvh;
	}
	.topbar {
		position: sticky;
		top: 0;
		z-index: 20;
		display: flex;
		align-items: center;
		justify-content: space-between;
		height: 52px;
		padding: 0 12px 0 16px;
		border-bottom: 1px solid var(--line);
		background: var(--sidebar);
	}
	.sidebar {
		display: none;
		flex-direction: column;
		gap: 2px;
		padding: 14px 10px;
		background: var(--sidebar);
	}
	.sidebar.open {
		position: fixed;
		inset: 52px 0 0;
		z-index: 19;
		display: flex;
	}
	.brand {
		display: none;
		padding: 6px 8px 14px;
	}
	.nav {
		display: flex;
		align-items: center;
		gap: 10px;
		height: 32px;
		padding: 0 8px;
		border-radius: 6px;
		color: var(--sec);
		font-size: 13px;
		font-weight: 500;
		text-decoration: none;
	}
	.nav[aria-current='page'] {
		background: var(--hover);
		color: var(--ink);
	}
	@media (hover: hover) and (pointer: fine) {
		.nav:hover {
			background: var(--hover);
		}
	}
	@media (pointer: coarse) {
		.nav {
			height: 44px;
			font-size: 15px;
		}
	}
	.grow {
		flex: 1 1 auto;
	}
	.user {
		position: relative;
	}
	.user summary {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 8px;
		border-radius: 6px;
		list-style: none;
		cursor: pointer;
	}
	.user summary::-webkit-details-marker {
		display: none;
	}
	@media (hover: hover) and (pointer: fine) {
		.user summary:hover {
			background: var(--hover);
		}
	}
	.avatar {
		display: flex;
		align-items: center;
		justify-content: center;
		flex: none;
		width: 24px;
		height: 24px;
		border-radius: 50%;
		background: var(--hover);
		color: var(--ink);
		font-size: 11px;
		font-weight: 600;
	}
	.user summary:hover .avatar,
	.user[open] .avatar {
		background: var(--pill-hover);
	}
	.name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sec);
		font-size: 13px;
	}
	/* the user menu floats over the sidebar: a solid sheet with a hairline, no shadow */
	.menu {
		position: absolute;
		left: 0;
		right: 0;
		bottom: calc(100% + 4px);
		padding: 4px;
		border: 1px solid var(--field);
		border-radius: 8px;
		background: var(--bg);
	}
	.menu button {
		display: flex;
		align-items: center;
		width: 100%;
		height: 32px;
		padding: 0 8px;
		border: 0;
		border-radius: 6px;
		background: transparent;
		color: var(--ink);
		font-size: 13px;
		text-align: left;
	}
	@media (hover: hover) and (pointer: fine) {
		.menu button:hover {
			background: var(--hover);
		}
	}
	.main {
		min-width: 0;
		padding: 28px 16px 64px;
	}

	@media (min-width: 860px) {
		.shell {
			display: grid;
			grid-template-columns: 232px minmax(0, 1fr);
		}
		.topbar {
			display: none;
		}
		.sidebar,
		.sidebar.open {
			position: sticky;
			inset: auto;
			top: 0;
			z-index: auto;
			display: flex;
			height: 100dvh;
			border-right: 1px solid var(--line);
		}
		.brand {
			display: block;
		}
		.main {
			padding: 40px 40px 96px;
		}
	}

	/* ---- account pages: a header and one centred column ---- */
	.account-shell {
		min-height: 100dvh;
		display: flex;
		flex-direction: column;
	}
	.account-head {
		flex: 0 0 64px;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 16px;
		padding: 0 20px;
		border-bottom: 1px solid var(--line);
	}
	.who {
		color: var(--sec);
		font-size: 14px;
	}
	.account-main {
		flex: 1 1 auto;
		width: 100%;
		max-width: 400px;
		margin: 0 auto;
		padding: 56px 16px 64px;
	}
	.account-main.legal {
		max-width: 680px;
		padding-top: 40px;
	}
	.sidebar-legal {
		padding: 8px;
	}
	@media (min-width: 860px) {
		.account-head {
			padding: 0 32px;
		}
		.account-main {
			padding-top: 12vh;
		}
		.account-main.legal {
			padding-top: 64px;
		}
	}
</style>
