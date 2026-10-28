<script lang="ts">
	// Stroke icons for the room's controls (24px grid, 2px stroke).
	export type IconName = 'mic' | 'mic-off' | 'camera' | 'camera-off' | 'headphones';
	let { name, size = 20 }: { name: IconName; size?: number } = $props();
</script>

<svg
	width={size}
	height={size}
	viewBox="0 0 24 24"
	fill="none"
	stroke="currentColor"
	stroke-width="2"
	stroke-linecap="round"
	stroke-linejoin="round"
	aria-hidden="true"
>
	{#if name === 'mic'}
		<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"></path>
		<path d="M19 10v2a7 7 0 0 1-14 0v-2"></path>
		<line x1="12" x2="12" y1="19" y2="22"></line>
	{:else if name === 'mic-off'}
		<line x1="2" x2="22" y1="2" y2="22"></line>
		<path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"></path>
		<path d="M5 10v2a7 7 0 0 0 12 5"></path>
		<path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"></path>
		<path d="M9 9v3a3 3 0 0 0 5.12 2.12"></path>
		<line x1="12" x2="12" y1="19" y2="22"></line>
	{:else if name === 'camera'}
		<path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5"></path>
		<rect x="2" y="6" width="14" height="12" rx="2"></rect>
	{:else if name === 'camera-off'}
		<path d="M10.66 6H14a2 2 0 0 1 2 2v2.5l5.248-3.062A.5.5 0 0 1 22 7.87v8.196"></path>
		<path d="M16 16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h2"></path>
		<path d="m2 2 20 20"></path>
	{:else}
		<path
			d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a9 9 0 0 1 18 0v7a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"
		></path>
	{/if}
</svg>
