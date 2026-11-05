<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Terms of use (AMI-61). Public: no sign-in. Short and plain; the governing law stays visibly
	// open until the owner confirms it. A draft for the owner's lawyer to review.
	import { resolve } from '$app/paths';
	import LegalDoc from '../../lib/components/LegalDoc.svelte';
</script>

<svelte:head><title>{pageTitle('Terms of use')}</title></svelte:head>

<LegalDoc
	title="Terms of use"
	effective="2026-11-03"
	summary="AMI is an AI practice tool in beta. Use it to practise, don’t treat it as advice, and use it fairly."
	other="privacy"
>
	<section>
		<h2>What AMI is</h2>
		<p>
			AMI (say “Amy”) is an AI mock interview tool made by Shahmat Industries (<a
				href="https://shahmat.dev">shahmat.dev</a
			>). It is for practice. It is not admissions, career, legal or medical advice, and it doesn’t
			guarantee any interview result, offer or Match outcome. Its scores and feedback are produced
			by AI and can be wrong.
		</p>
	</section>

	<section>
		<h2>The interviewers are fictional</h2>
		<p>
			The AI interviewers, their names and their programs are fictional characters, not real people
			or institutions.
		</p>
	</section>

	<section>
		<h2>A beta service</h2>
		<p>
			AMI is in beta. Features may change and the service may sometimes be unavailable. It runs a
			limited number of interviews at a time, so you may be asked to try again in a few minutes.
		</p>
	</section>

	<section>
		<h2>Your account</h2>
		<p>
			Accounts are by invitation for now. An account is for one person, and you must be 13 or older.
			Keep your password to yourself.
		</p>
	</section>

	<section>
		<h2>Acceptable use</h2>
		<ul>
			<li>Don’t abuse the service or the people behind it.</li>
			<li>Don’t scrape AMI or access it with automated tools.</li>
			<li>Don’t try to break, overload or get around its security.</li>
			<li>Only add content, such as your own questions, that you have the right to use.</li>
		</ul>
	</section>

	<section>
		<h2>Your content</h2>
		<p>
			What you say and write in AMI stays yours. You let us store and process it to provide the
			service to you, as the <a href={resolve('/privacy')}>Privacy notice</a> describes.
		</p>
	</section>

	<section>
		<h2>Suspension</h2>
		<p>We can suspend or close an account that breaks these terms.</p>
	</section>

	<section>
		<h2>Liability</h2>
		<p>
			As far as the law allows, AMI is provided as it is, without warranties, and Shahmat Industries
			is not liable for losses that come from using it. Nothing in these terms limits a right you
			have that the law doesn’t allow us to limit.
		</p>
	</section>

	<section>
		<h2>Governing law</h2>
		<p class="tbc" data-testid="governing-law">[to be confirmed by the owner]</p>
	</section>

	<section>
		<h2>Contact</h2>
		<p>
			Questions about these terms: <a href="mailto:hello@shahmat.dev">hello@shahmat.dev</a>.
		</p>
	</section>
</LegalDoc>
