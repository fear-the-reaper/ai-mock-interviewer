<script lang="ts">
	// First name, last name, date of birth and country with inline errors (sign-up and
	// Complete your profile share it).
	import { countryOptions } from '../countries';
	import { latestBirthDate, type FieldErrors, type ProfileValues } from '../account';

	let { values = $bindable(), errors = {} }: { values: ProfileValues; errors?: FieldErrors } =
		$props();

	const countries = countryOptions();
	const maxDob = latestBirthDate();
</script>

<div class="names">
	<label>
		<span>First name</span>
		<input
			type="text"
			autocomplete="given-name"
			maxlength="60"
			bind:value={values.first_name}
			aria-invalid={!!errors.first_name}
			aria-describedby={errors.first_name ? 'err-first' : undefined}
			data-testid="first-name"
		/>
		{#if errors.first_name}<span class="field-error" id="err-first">{errors.first_name}</span>{/if}
	</label>
	<label>
		<span>Last name</span>
		<input
			type="text"
			autocomplete="family-name"
			maxlength="60"
			bind:value={values.last_name}
			aria-invalid={!!errors.last_name}
			aria-describedby={errors.last_name ? 'err-last' : undefined}
			data-testid="last-name"
		/>
		{#if errors.last_name}<span class="field-error" id="err-last">{errors.last_name}</span>{/if}
	</label>
</div>
<label>
	<span>Date of birth</span>
	<input
		type="date"
		autocomplete="bday"
		min="1900-01-01"
		max={maxDob}
		bind:value={values.date_of_birth}
		aria-invalid={!!errors.date_of_birth}
		aria-describedby={errors.date_of_birth ? 'err-dob' : undefined}
		data-testid="date-of-birth"
	/>
	{#if errors.date_of_birth}<span class="field-error" id="err-dob">{errors.date_of_birth}</span
		>{/if}
</label>
<label>
	<span>Country</span>
	<select
		autocomplete="country"
		bind:value={values.country}
		aria-invalid={!!errors.country}
		aria-describedby={errors.country ? 'err-country' : undefined}
		data-testid="country"
	>
		<option value="" disabled>Choose your country</option>
		{#each countries as c (c.code)}<option value={c.code}>{c.name}</option>{/each}
	</select>
	{#if errors.country}<span class="field-error" id="err-country">{errors.country}</span>{/if}
</label>

<style>
	.names {
		display: grid;
		gap: 14px;
	}
	label {
		display: flex;
		flex-direction: column;
		gap: 6px;
		font-size: 13px;
		font-weight: 500;
	}
	.field-error {
		font-weight: 400;
	}
	@media (min-width: 380px) {
		.names {
			grid-template-columns: 1fr 1fr;
		}
	}
</style>
