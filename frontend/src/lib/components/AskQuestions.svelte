<script lang="ts">
	// "Questions you could ask the …" (AMI-64): ideas for the end of an interview of this type,
	// from GET /api/ask-questions?who=<type>. Collapsed by default, plain text. It shows nothing
	// while loading, when the call fails or when there are none; the client log says which.
	import { library, type AskQuestion } from '../library';
	import { clientLog } from '../clientlog';
	import { ASK_WHO, type InterviewType } from '../tags';

	let {
		type,
		load = (who: string) => library.listAskQuestions(who)
	}: {
		type: InterviewType;
		/** For tests; the library call by default. */
		load?: (who: string) => Promise<AskQuestion[]>;
	} = $props();

	let items: AskQuestion[] = $state([]);

	$effect(() => {
		const who = type;
		let current = true;
		items = [];
		load(who)
			.then((rows) => {
				if (!current) return;
				items = Array.isArray(rows) ? rows.filter((r) => r && typeof r.text === 'string') : [];
				clientLog.log(
					'page',
					'info',
					items.length
						? `questions to ask (${who}): ${items.length}`
						: `questions to ask (${who}): none, the list is hidden`
				);
			})
			.catch((e: unknown) => {
				if (!current) return;
				items = [];
				clientLog.log(
					'page',
					'warn',
					`questions to ask (${who}) unavailable, hidden: ${String(e)}`
				);
			});
		return () => {
			current = false;
		};
	});
</script>

{#if items.length}
	<details class="ask" data-testid="ask-questions">
		<summary>
			<span class="what">
				<span class="title">Questions you could ask the {ASK_WHO[type]}</span>
				<span class="count">{items.length}</span>
			</span>
			<svg
				class="chev"
				width="16"
				height="16"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				stroke-linecap="round"
				stroke-linejoin="round"
				aria-hidden="true"><path d="m6 9 6 6 6-6"></path></svg
			>
		</summary>
		<p class="hint">For the end, when you’re asked if you have any questions.</p>
		<ul>
			{#each items as q (q.id)}<li data-testid="ask-question">{q.text}</li>{/each}
		</ul>
	</details>
{/if}

<style>
	.ask {
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
	}
	summary {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 14px 0;
		list-style: none;
		cursor: pointer;
	}
	summary::-webkit-details-marker {
		display: none;
	}
	.what {
		display: flex;
		align-items: baseline;
		gap: 8px;
		min-width: 0;
	}
	.title {
		font-size: 15px;
		font-weight: 600;
	}
	.count {
		font-size: 13px;
		color: var(--ter);
		font-variant-numeric: tabular-nums;
	}
	.chev {
		flex: none;
		color: var(--ter);
		transition: transform 160ms cubic-bezier(0.23, 1, 0.32, 1);
	}
	.ask[open] .chev {
		transform: rotate(180deg);
	}
	.hint {
		font-size: 13px;
		color: var(--sec);
	}
	ul {
		display: flex;
		flex-direction: column;
		gap: 8px;
		margin: 12px 0 16px;
		padding-left: 20px;
		font-size: 14px;
		line-height: 1.55;
	}
</style>
