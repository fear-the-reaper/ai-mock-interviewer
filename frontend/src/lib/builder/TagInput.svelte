<script lang="ts">
	// Tags are categories: chips plus an input that autocompletes from tags already in use.
	import { addTag, LIMITS, suggestTags, tagProblem } from '../builder';

	let {
		tags = $bindable([]),
		known = [],
		label = 'Tags',
		testid = 'tag-input',
		inline = false
	}: {
		tags?: string[];
		known?: string[];
		label?: string;
		testid?: string;
		/** The label sits beside the box (Editor header, composer) instead of above it. */
		inline?: boolean;
	} = $props();

	let text = $state('');
	let open = $state(false);
	let active = $state(-1);
	const uid = `tags-${Math.random().toString(36).slice(2, 8)}`;
	const suggestions = $derived(open ? suggestTags(known, text, tags) : []);
	const problem = $derived(tagProblem(text, tags));

	function add(raw: string) {
		if (tagProblem(raw, tags)) return; // keep the text so the message stays next to it
		tags = addTag(tags, raw);
		text = '';
		active = -1;
	}
	function remove(t: string) {
		tags = tags.filter((x) => x !== t);
	}
	function onKey(e: KeyboardEvent) {
		if (e.key === 'Enter' || e.key === ',') {
			e.preventDefault();
			if (active >= 0 && suggestions[active]) add(suggestions[active]);
			else if (text.trim()) add(text);
		} else if (e.key === 'Backspace' && !text && tags.length) {
			tags = tags.slice(0, -1);
		} else if (e.key === 'ArrowDown' && suggestions.length) {
			e.preventDefault();
			active = (active + 1) % suggestions.length;
		} else if (e.key === 'ArrowUp' && suggestions.length) {
			e.preventDefault();
			active = (active - 1 + suggestions.length) % suggestions.length;
		} else if (e.key === 'Escape' && suggestions.length) {
			e.preventDefault(); // closes the suggestions only, not the form around it
			open = false;
		}
	}
</script>

<div class="field" class:inline>
	<label for={uid}>{label}</label>
	<div class="box">
		{#each tags as t (t)}
			<span class="tok" data-testid="tag-chip"
				>{t}<button type="button" aria-label={`Remove tag ${t}`} onclick={() => remove(t)}>✕</button
				></span
			>
		{/each}
		<input
			id={uid}
			type="text"
			role="combobox"
			aria-expanded={suggestions.length > 0}
			aria-controls={`${uid}-list`}
			aria-autocomplete="list"
			aria-activedescendant={active >= 0 ? `${uid}-opt-${active}` : undefined}
			maxlength={LIMITS.tag}
			placeholder={tags.length >= LIMITS.tags ? 'Tag limit reached' : 'Add a tag'}
			disabled={tags.length >= LIMITS.tags}
			bind:value={text}
			onfocus={() => (open = true)}
			onblur={() => setTimeout(() => (open = false), 120)}
			onkeydown={onKey}
			data-testid={testid}
		/>
		{#if suggestions.length}
			<ul class="list" id={`${uid}-list`} role="listbox" data-testid="tag-suggestions">
				{#each suggestions as s, i (s)}
					<li
						id={`${uid}-opt-${i}`}
						role="option"
						aria-selected={i === active}
						onmousedown={(e) => {
							e.preventDefault();
							add(s);
						}}
					>
						{s}
					</li>
				{/each}
			</ul>
		{/if}
	</div>
	{#if problem}
		<span class="field-error" role="alert" data-testid="tag-error">{problem}</span>
	{/if}
</div>

<style>
	.field {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	.field.inline {
		flex-direction: row;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	label {
		font-size: 13px;
		font-weight: 500;
	}
	.inline label {
		font-weight: 400;
		color: var(--sec);
	}
	.box {
		position: relative;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
		min-height: 32px;
		width: 100%;
		max-width: 320px;
		padding: 3px 6px;
		border: 1px solid var(--field);
		border-radius: 6px;
		background: var(--bg);
	}
	.box:focus-within {
		border-color: var(--accent);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
	}
	input {
		flex: 1 1 64px;
		min-width: 0;
		height: 22px !important;
		padding: 0 2px !important;
		border: 0 !important;
		outline: 0 !important;
		background: transparent !important;
		font-size: 13px !important;
	}
	.field-error {
		flex-basis: 100%;
	}
	/* the suggestions float over the form: a solid sheet with a hairline, no shadow */
	.list {
		position: absolute;
		z-index: 5;
		top: calc(100% + 4px);
		left: -1px;
		right: -1px;
		margin: 0;
		padding: 4px;
		list-style: none;
		border: 1px solid var(--field);
		border-radius: 8px;
		background: var(--bg);
	}
	.list li {
		padding: 6px 8px;
		border-radius: 6px;
		font-size: 13px;
		cursor: pointer;
	}
	.list li[aria-selected='true'],
	.list li:hover {
		background: var(--hover);
	}
</style>
