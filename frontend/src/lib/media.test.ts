import { describe, test, expect } from 'vitest';
import { CAMERA_CONSTRAINTS, LocalCamera, listInputs, type MediaDeps } from './media';

const dev = (kind: MediaDeviceKind, deviceId: string, label = '') =>
	({ kind, deviceId, label, groupId: '' }) as MediaDeviceInfo;

describe('media', () => {
	test('listInputs groups mics, cameras and speakers and names unlabeled devices', async () => {
		// jsdom has no setSinkId; pretend this browser can route audio to a speaker
		(HTMLMediaElement.prototype as unknown as Record<string, unknown>).setSinkId = async () => {};
		const deps: MediaDeps = {
			getUserMedia: async () => ({}) as MediaStream,
			enumerateDevices: async () => [
				dev('audioinput', 'm1', 'Headset'),
				dev('audioinput', 'm2'),
				dev('videoinput', 'c1'),
				dev('audiooutput', 'o1', 'Speakers'),
				dev('audioinput', '')
			]
		};
		expect(await listInputs(deps)).toEqual({
			mics: [
				{ id: 'm1', label: 'Headset' },
				{ id: 'm2', label: 'Microphone 2' }
			],
			cameras: [{ id: 'c1', label: 'Camera 1' }],
			speakers: [{ id: 'o1', label: 'Speakers' }]
		});
		delete (HTMLMediaElement.prototype as unknown as Record<string, unknown>).setSinkId;
		expect((await listInputs(deps)).speakers).toEqual([]);
	});

	test('camera is video-only, local, and its tracks stop on close or reopen', async () => {
		const asked: MediaStreamConstraints[] = [];
		let stopped = 0;
		const deps: MediaDeps = {
			enumerateDevices: async () => [],
			getUserMedia: async (c) => {
				asked.push(c);
				return { getTracks: () => [{ stop: () => void stopped++ }] } as unknown as MediaStream;
			}
		};
		const cam = new LocalCamera(deps);
		await cam.open();
		await cam.open('c2');
		expect(stopped).toBe(1);
		expect(asked[0].audio).toBe(false);
		expect((asked[1].video as MediaTrackConstraints).deviceId).toEqual({ exact: 'c2' });
		expect(cam.isOn).toBe(true);
		cam.close();
		expect(stopped).toBe(2);
		expect(cam.isOn).toBe(false);
		expect(CAMERA_CONSTRAINTS().audio).toBe(false);
	});
});
