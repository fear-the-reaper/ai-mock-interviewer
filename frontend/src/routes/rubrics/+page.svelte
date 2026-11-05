<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Rubrics (docs/design/prototype/Rubrics.dc.html): the list on the left, the editor on the
	// right. Weights are whole numbers 1–5 set with − and +; the share of the score updates live,
	// and "How the score is worked out" works an example from the current weights (display only;
	// the backend does the scoring). Starter rubrics are read-only with Duplicate to edit.
	import { onMount } from 'svelte';
	import { ApiError, errorText } from '../../lib/api';
	import { requireAuth } from '../../lib/guard';
	import { library, rubricInUse, type InterviewRow } from '../../lib/library';
	import { blankCriterion, withIds } from '../../lib/builder';
	import { ownFirst } from '../../lib/starters';
	import { parseJsonFile, validateRubric } from '../../lib/validate';
	import { shares, stepWeight, usedByLine, workedExample } from '../../lib/rubrics';
	import type { JsonRow, Rubric } from '../../lib/types';
	import PageHead from '../../lib/components/PageHead.svelte';
	import Spinner from '../../lib/components/Spinner.svelte';

	const NEW = 'new';

	let rubrics: JsonRow<Rubric>[] = $state([]);
	let interviews: InterviewRow[] = $state([]);
	let loading = $state(true);
	let loadError = $state('');
	let selId: string | null = $state(null);
	/** An unsaved rubric (New rubric, Duplicate to edit, a JSON file), listed as the last row. */
	let pending: Rubric | null = $state(null);
	let draft: Rubric = $state({ title: '', criteria: [] });
	let baseline = $state('');
	let problems: string[] = $state([]);
	let notice = $state('');
	let busy = $state('');

	const selected = $derived(rubrics.find((r) => r.id === selId) ?? null);
	const locked = $derived(!!selected?.shared);
	const dirty = $derived(selId === NEW || JSON.stringify(draft) !== baseline);
	const pcts = $derived(shares(draft.criteria));
	const example = $derived(workedExample(draft.criteria));
	const usedBy = (id: string) => interviews.filter((i) => i.rubric_id === id);
	const usedLine = $derived(
		selId === NEW
			? 'Not used by any interview yet'
			: usedByLine(usedBy(selId ?? '').map((i) => i.title))
	);
	const meta = (r: Rubric, id: string) => {
		const n = usedBy(id).length;
		return `${r.criteria.length} criteria · ${n} ${n === 1 ? 'interview' : 'interviews'}`;
	};

	function show(id: string | null, data: Rubric) {
		selId = id;
		draft = structuredClone($state.snapshot(data));
		baseline = JSON.stringify(draft);
		problems = [];
	}

	function pick(id: string) {
		if (id === selId) return;
		if (dirty && !locked && !confirm('Discard your unsaved changes to this rubric?')) return;
		if (selId === NEW && id !== NEW) pending = null;
		if (id === NEW && pending) show(NEW, pending);
		else {
			const r = rubrics.find((x) => x.id === id);
			if (r) show(r.id, r.data);
		}
		notice = '';
	}

	function startNew(from?: Rubric) {
		if (
			dirty &&
			!locked &&
			selId !== null &&
			!confirm('Discard your unsaved changes to this rubric?')
		)
			return;
		pending = from
			? { title: from.title, criteria: from.criteria.map((c) => ({ ...c })) }
			: { title: 'Untitled rubric', criteria: [blankCriterion()] };
		show(NEW, pending);
		notice = '';
	}

	onMount(async () => {
		if (!(await requireAuth('/rubrics'))) return;
		try {
			const [r, i] = await Promise.all([
				library.listRubrics(),
				library.listInterviews().catch(() => [])
			]);
			rubrics = ownFirst(r);
			interviews = i;
			if (rubrics[0]) show(rubrics[0].id, rubrics[0].data);
		} catch (e) {
			loadError = e instanceof ApiError ? e.detail : String(e);
		} finally {
			loading = false;
		}
	});

	async function save() {
		const r = withIds(draft);
		problems = validateRubric(r);
		if (problems.length) return;
		busy = 'save';
		try {
			if (selId === NEW) {
				const row = await library.createRubric(r);
				rubrics = [...rubrics.filter((x) => !x.shared), row, ...rubrics.filter((x) => x.shared)];
				pending = null;
				show(row.id, row.data);
			} else if (selId) {
				const row = await library.updateRubric(selId, r);
				rubrics = rubrics.map((x) => (x.id === row.id ? row : x));
				show(row.id, row.data);
			}
			notice = 'Rubric saved.';
		} catch (e) {
			problems = [errorText(e)];
		} finally {
			busy = '';
		}
	}

	function discard() {
		if (selId === NEW) {
			pending = null;
			const first = rubrics[0];
			if (first) show(first.id, first.data);
			else selId = null;
			return;
		}
		draft = JSON.parse(baseline);
		problems = [];
	}

	async function remove() {
		if (!selected || !confirm(`Delete rubric "${selected.data.title}"? This cannot be undone.`))
			return;
		busy = 'delete';
		problems = [];
		try {
			await library.deleteRubric(selected.id);
			rubrics = rubrics.filter((r) => r.id !== selected.id);
			const first = rubrics[0];
			if (first) show(first.id, first.data);
			else selId = null;
			notice = 'Rubric deleted.';
		} catch (e) {
			const used = rubricInUse(e);
			problems = [
				used
					? `Used by ${used.length === 1 ? 'an interview' : `${used.length} interviews`}. Switch ${used.length === 1 ? 'it' : 'them'} to another rubric first.`
					: errorText(e)
			];
		} finally {
			busy = '';
		}
	}

	async function onFile(ev: Event) {
		const input = ev.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		problems = [];
		if (!file) return;
		const { value, error } = parseJsonFile(await file.text());
		input.value = '';
		if (error) {
			problems = [error];
			return;
		}
		const found = validateRubric(value);
		if (found.length) {
			problems = found;
			return;
		}
		startNew(value as Rubric);
	}
</script>

<svelte:head><title>{pageTitle('Rubrics')}</title></svelte:head>

<div class="page wide">
	<PageHead title="Rubrics" lede="What every answer is scored on. Each interview uses one rubric.">
		<label class="btn import">
			Import JSON
			<input
				type="file"
				accept=".json,application/json"
				onchange={onFile}
				data-testid="upload-input"
			/>
		</label>
		<button type="button" class="btn primary" onclick={() => startNew()} data-testid="new-rubric"
			><svg
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2.5"
				stroke-linecap="round"
				aria-hidden="true"><path d="M5 12h14M12 5v14"></path></svg
			>New rubric</button
		>
	</PageHead>

	{#if loading}
		<p class="note">Loading…</p>
	{:else if loadError}
		<p class="error">{loadError}</p>
	{:else}
		<div class="split">
			<nav class="list" aria-label="Your rubrics">
				{#each rubrics as r (r.id)}
					<button
						type="button"
						class="rrow"
						aria-current={r.id === selId}
						onclick={() => pick(r.id)}
						data-testid="item-row"
					>
						<span class="rname"
							>{r.data.title}{#if r.shared}<span class="starter" data-testid="starter-badge"
									>Starter</span
								>{/if}</span
						>
						<span class="rmeta">{meta(r.data, r.id)}</span>
					</button>
				{/each}
				{#if pending}
					<button
						type="button"
						class="rrow"
						aria-current={selId === NEW}
						onclick={() => pick(NEW)}
						data-testid="item-row"
					>
						<span class="rname"
							>{(selId === NEW ? draft.title : pending.title) || 'Untitled rubric'}</span
						>
						<span class="rmeta">Not saved yet</span>
					</button>
				{/if}
				{#if rubrics.length === 0 && !pending}<p class="note">No rubrics yet.</p>{/if}
			</nav>

			{#if selId !== null}
				<div class="editor" data-testid="rubric-editor">
					<div class="ehead">
						{#if locked}
							<h2 class="locked-title">{draft.title}</h2>
						{:else}
							<label class="sr-only" for="rname">Rubric name</label>
							<input
								id="rname"
								class="title-input"
								bind:value={draft.title}
								maxlength="120"
								placeholder="Untitled rubric"
								data-testid="rubric-title"
							/>
						{/if}
						<p class="used">{usedLine}</p>
					</div>

					{#if locked}
						<div class="locked">
							<span>Starter rubrics can’t be changed. Duplicate it to make your own copy.</span>
							<button
								type="button"
								class="btn sm"
								onclick={() => startNew({ ...draft, title: `${draft.title} (copy)` })}
								data-testid="duplicate">Duplicate to edit</button
							>
						</div>
					{/if}

					<section class="criteria">
						<div class="crow head">
							<span>Criterion and what a 5 looks like</span>
							<span class="c">Weight</span>
							<span>Share of score</span>
							<span></span>
						</div>
						{#each draft.criteria as k, i (i)}
							<div class="crow crit" data-testid="criterion">
								<div class="what">
									{#if locked}
										<span class="cname">{k.name}</span>
										<span class="cdesc">{k.description}</span>
									{:else}
										<input
											class="cname-input"
											aria-label={`Criterion ${i + 1} name`}
											placeholder="Criterion name"
											maxlength="60"
											bind:value={k.name}
											data-testid="criterion-name"
										/>
										<textarea
											rows="2"
											aria-label={`What a 5 looks like for ${k.name || `criterion ${i + 1}`}`}
											placeholder="What a 5 looks like, in one or two sentences"
											bind:value={k.description}
											data-testid="criterion-description"></textarea>
									{/if}
								</div>
								<div class="weight">
									{#if !locked}
										<button
											type="button"
											class="step"
											aria-label={`Lower weight of ${k.name || 'criterion'}`}
											disabled={k.weight <= 1}
											onclick={() => (k.weight = stepWeight(k.weight, -1))}
											data-testid="weight-down">−</button
										>
									{/if}
									<span class="wv" data-testid="criterion-weight">{k.weight}</span>
									{#if !locked}
										<button
											type="button"
											class="step"
											aria-label={`Raise weight of ${k.name || 'criterion'}`}
											disabled={k.weight >= 5}
											onclick={() => (k.weight = stepWeight(k.weight, 1))}
											data-testid="weight-up">+</button
										>
									{/if}
								</div>
								<div class="share">
									<span class="pct" data-testid="criterion-share">{pcts[i]}%</span>
									<span class="track"><span style:width={`${pcts[i]}%`}></span></span>
								</div>
								<div>
									{#if !locked && draft.criteria.length > 1}
										<button
											type="button"
											class="btn icon rm"
											aria-label={`Remove ${k.name || 'criterion'}`}
											onclick={() => (draft.criteria = draft.criteria.filter((_, j) => j !== i))}
											>✕</button
										>
									{/if}
								</div>
							</div>
						{/each}
						{#if !locked}
							<button
								type="button"
								class="btn link add"
								onclick={() => (draft.criteria = [...draft.criteria, blankCriterion()])}
								><svg
									width="14"
									height="14"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2.5"
									stroke-linecap="round"
									aria-hidden="true"><path d="M5 12h14M12 5v14"></path></svg
								>Add criterion</button
							>
						{/if}
					</section>

					<section class="how" data-testid="how-scored">
						<h3>How the score is worked out</h3>
						<p>
							Every answer is scored 1 to 5 on each criterion. The overall score is the weighted
							average, so a criterion with weight 3 counts three times as much as one with weight 1.
						</p>
						{#if draft.criteria.length}
							<p>
								Example: {example.text} gives <span class="ex">{example.score}</span> overall.
							</p>
						{/if}
					</section>

					{#if problems.length}
						<ul class="problems" role="alert" data-testid="rubric-errors">
							{#each problems as p (p)}<li>{p}</li>{/each}
						</ul>
					{/if}
					{#if notice}<p class="notice" role="status">{notice}</p>{/if}

					{#if !locked}
						<div class="bottom">
							<button
								type="button"
								class="btn primary"
								disabled={!!busy}
								aria-busy={busy === 'save'}
								onclick={save}
								data-testid="save-rubric"
								>{#if busy === 'save'}<Spinner />{/if}Save rubric</button
							>
							<button type="button" class="btn ghost" disabled={!dirty} onclick={discard}
								>Discard changes</button
							>
							<span class="grow"></span>
							{#if selId !== NEW}
								<button
									type="button"
									class="btn danger"
									disabled={!!busy}
									onclick={remove}
									data-testid="delete-button">Delete rubric</button
								>
							{/if}
						</div>
					{/if}
				</div>
			{:else if problems.length}
				<ul class="problems" role="alert" data-testid="rubric-errors">
					{#each problems as p (p)}<li>{p}</li>{/each}
				</ul>
			{/if}
		</div>
	{/if}
</div>

<style>
	.import {
		position: relative;
		overflow: hidden;
		cursor: pointer;
	}
	.import input {
		position: absolute;
		inset: 0;
		opacity: 0;
		cursor: pointer;
	}
	.split {
		display: flex;
		flex-wrap: wrap;
		gap: 32px 48px;
		align-items: flex-start;
	}
	.list {
		flex: 1 1 240px;
		max-width: 100%;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.rrow {
		display: flex;
		flex-direction: column;
		gap: 4px;
		padding: 10px 12px;
		border: 0;
		border-radius: 8px;
		background: transparent;
		color: var(--ink);
		text-align: left;
	}
	.rrow[aria-current='true'] {
		background: var(--hover);
	}
	@media (hover: hover) and (pointer: fine) {
		.rrow:hover {
			background: var(--hover);
		}
	}
	.rname {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 14px;
		font-weight: 500;
	}
	.rname .starter {
		background: var(--line);
	}
	.rmeta {
		font-size: 12px;
		color: var(--sec);
	}
	.editor {
		flex: 999 1 520px;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 28px;
	}
	.ehead {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.locked-title {
		font-size: 26px;
		font-weight: 600;
		letter-spacing: -0.01em;
	}
	.used {
		font-size: 13px;
		color: var(--sec);
	}
	.locked {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 12px 0;
		border-top: 1px solid var(--line);
		border-bottom: 1px solid var(--line);
		font-size: 13px;
		color: var(--sec);
	}
	.locked .btn {
		height: 30px;
		font-size: 13px;
	}
	.criteria {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.crow {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 112px 132px 28px;
		gap: 16px;
		align-items: start;
	}
	.crow.head {
		align-items: end;
		padding-bottom: 8px;
		border-bottom: 1px solid var(--line);
		font-size: 12px;
		font-weight: 600;
		color: var(--ter);
	}
	.c {
		text-align: center;
	}
	.crit {
		padding: 16px 0;
		border-bottom: 1px solid var(--line);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	.cname {
		font-size: 14px;
		font-weight: 600;
	}
	.cdesc {
		font-size: 13px;
		line-height: 1.55;
		color: var(--sec);
	}
	.cname-input {
		height: auto;
		padding: 0;
		border: 0;
		border-radius: 2px;
		background: transparent;
		font-size: 14px;
		font-weight: 600;
	}
	.cname-input:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.what textarea {
		width: 100%;
		padding: 8px 10px;
		border-radius: 6px;
		font-size: 13px;
	}
	.weight {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 4px;
	}
	.step {
		width: 28px;
		height: 28px;
		border: 1px solid var(--field);
		border-radius: 6px;
		background: transparent;
		color: var(--ink);
		font-size: 15px;
		line-height: 1;
	}
	@media (hover: hover) and (pointer: fine) {
		.step:hover:not(:disabled) {
			background: var(--hover);
		}
	}
	.step:disabled {
		cursor: default;
		opacity: 0.4;
	}
	.wv {
		min-width: 28px;
		text-align: center;
		font-size: 14px;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
	}
	.share {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding-top: 6px;
	}
	.pct {
		font-size: 13px;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
	}
	.track {
		display: block;
		height: 4px;
		border-radius: 2px;
		background: var(--track);
		overflow: hidden;
	}
	.track span {
		display: block;
		height: 100%;
		background: var(--ink);
		transition: width 200ms var(--ease-out);
	}
	.rm {
		opacity: 0;
		transition: opacity 120ms ease;
	}
	.crit:hover .rm,
	.crit:focus-within .rm {
		opacity: 1;
	}
	@media (hover: none) {
		.rm {
			opacity: 1;
		}
	}
	.add {
		align-self: flex-start;
		height: 32px;
		margin-top: 8px;
		gap: 6px;
	}
	.how {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-left: 16px;
		border-left: 2px solid var(--line);
	}
	.how h3 {
		font-size: 13px;
	}
	.how p {
		font-size: 13px;
		line-height: 1.6;
		color: var(--sec);
	}
	.ex {
		font-weight: 500;
		font-variant-numeric: tabular-nums;
		color: var(--ink);
	}
	.problems {
		margin: 0;
		padding: 0;
		list-style: none;
		color: var(--danger);
		font-size: 13px;
	}
	.notice {
		font-size: 13px;
		color: var(--sec);
	}
	.bottom {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	.grow {
		flex: 1 1 auto;
	}
	@media (min-width: 900px) {
		.list {
			flex: 0 0 240px;
		}
	}
	@media (max-width: 640px) {
		.crow {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 10px 12px;
		}
		.crow.head span:nth-child(n + 2) {
			display: none;
		}
		.what {
			grid-column: 1 / -1;
		}
		.weight {
			justify-content: flex-start;
		}
		.share {
			flex-direction: row;
			align-items: center;
			padding-top: 0;
		}
		.track {
			width: 80px;
		}
	}
</style>
