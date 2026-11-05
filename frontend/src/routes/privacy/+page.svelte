<script lang="ts">
	import { pageTitle } from '../../lib/brand';
	// Privacy notice (AMI-61). Public: no sign-in. Every fact comes from PRODUCT.md ("Accounts and
	// data") or the code; change it only when they change. A draft for the owner's lawyer to review.
	import { resolve } from '$app/paths';
	import LegalDoc from '../../lib/components/LegalDoc.svelte';
</script>

<svelte:head><title>{pageTitle('Privacy notice')}</title></svelte:head>

<LegalDoc
	title="Privacy notice"
	effective="2026-11-03"
	summary="AMI keeps your account, interview transcripts, scores and reports so you can practise and see your progress. It never saves recordings of your voice or your camera, and it has no analytics or advertising trackers."
	other="terms"
>
	<section>
		<h2>Who we are</h2>
		<p>
			AMI (say “Amy”) is an AI mock interview tool made by Shahmat Industries (<a
				href="https://shahmat.dev">shahmat.dev</a
			>). We decide how your data in AMI is used. For any question or request about your data, email
			<a href="mailto:hello@shahmat.dev">hello@shahmat.dev</a>.
		</p>
	</section>

	<section>
		<h2>What we collect</h2>
		<ul>
			<li>
				<strong>Your account:</strong> your first and last name, date of birth, country and email address.
				Your password is handled by our sign-in provider, Supabase, and never reaches our own server.
			</li>
			<li>
				<strong>Your interviews:</strong> for each session, the interview and scoring rubric as they were
				when you took it, the transcript of what you and the interviewer said, your scores and your report.
			</li>
			<li>
				<strong>Server logs:</strong> each interview writes a detailed log on our server so we can fix
				problems. It includes what you said. Our server also records the IP address of each request.
			</li>
			<li>
				<strong>Your browser’s diagnostic log:</strong> technical events from your visit, such as the
				connection, microphone and camera set-up, errors, the pages you open, your browser and your IP
				address. It includes the interviewer’s lines as shown on screen but never what you said, and passwords,
				sign-in tokens and email addresses are removed before it is sent. It is saved next to the interview’s
				server log.
			</li>
		</ul>
	</section>

	<section>
		<h2>What we don’t collect</h2>
		<ul>
			<li>
				<strong>Recordings of your voice.</strong> Your answer audio is processed in memory to run and
				grade the interview, then discarded. It is never saved.
			</li>
			<li>
				<strong>Camera video.</strong> Your camera preview stays on your device and is never sent.
			</li>
			<li>
				<strong>Analytics or advertising trackers.</strong> AMI has none. Your browser stores only your
				sign-in session, from Supabase, so you stay signed in.
			</li>
		</ul>
	</section>

	<section>
		<h2>Why we use it</h2>
		<ul>
			<li>to run your interviews and grade your answers;</li>
			<li>to show your reports and your progress across sessions;</li>
			<li>to keep your account working and secure;</li>
			<li>to find and fix problems.</li>
		</ul>
	</section>

	<section>
		<h2>Who processes it</h2>
		<ul>
			<li>
				<strong>Google Cloud.</strong> Google’s Gemini models on Vertex AI receive your answer audio and
				transcripts to run and grade the interview. Our server, and its interview logs, run on a Google
				Cloud machine in the United States. During an interview your browser also contacts Google’s public
				STUN server to set up the audio connection.
			</li>
			<li>
				<strong>Supabase</strong> holds our database (your account, sessions, transcripts, scores and
				reports) and handles sign-in. The database is hosted in Australia (Sydney).
			</li>
			<li>
				<strong>Cloudflare</strong> hosts this website and carries the connection between your browser
				and our server.
			</li>
			<li>
				<strong>Google Fonts</strong> serves the website’s typeface, so Google’s font servers see your
				IP address when a page loads.
			</li>
		</ul>
		<p>
			Your data is stored and processed in the United States (our server and Google’s AI models) and
			in Australia (our database), and it passes through Cloudflare’s global network.
		</p>
	</section>

	<section>
		<h2>How long we keep it</h2>
		<p>
			We keep your data while your account exists. To delete your account and your data, email
			<a href="mailto:hello@shahmat.dev">hello@shahmat.dev</a> from the address on your account. We delete
			it within 30 days, including the interview logs on our server.
		</p>
	</section>

	<section>
		<h2>Your rights</h2>
		<p>
			You can ask for a copy of your data, ask us to correct it, or ask us to delete it, by emailing
			<a href="mailto:hello@shahmat.dev">hello@shahmat.dev</a>. If you are in the UK or the EU, you
			can also complain to your data protection authority.
		</p>
	</section>

	<section>
		<h2>Age</h2>
		<p>AMI is for people aged 13 or older. You can’t create an account if you are younger.</p>
	</section>

	<section>
		<h2>Changes to this notice</h2>
		<p>
			When this notice changes, the effective date above changes too. We announce significant
			changes in the app or by email. The <a href={resolve('/terms')}>Terms of use</a> cover how you may
			use AMI.
		</p>
	</section>
</LegalDoc>
