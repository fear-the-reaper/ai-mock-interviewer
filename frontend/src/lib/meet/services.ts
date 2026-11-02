// What the meeting room talks to, injectable so the dev preview and tests can drive the real
// room component with fakes (no socket, no Live, no microphone).
import { PUBLIC_API_URL, PUBLIC_WS_URL } from '$app/env/public';
import { api } from '../api';
import { callSocketUrl, isLoopback } from '../endpoints';
import { loadIceServers } from '../ice';
import { accessToken } from '../supabase';
import { CallSocket, type CallSocketOptions } from '../ws';
import { RtcSession } from '../rtc';
import { LocalCamera, listInputs, type DeviceLists } from '../media';
import { loadSessionMeta, type SessionMeta } from '../sessions';

export type RtcLike = Pick<
	RtcSession,
	| 'openMic'
	| 'setMicEnabled'
	| 'micLevel'
	| 'remoteLevel'
	| 'resumeAudio'
	| 'offer'
	| 'handleAnswer'
	| 'handleIce'
	| 'sample'
	| 'hangUp'
	| 'close'
>;
export type SocketLike = Pick<CallSocket, 'send' | 'end' | 'close'>;
export type CameraLike = { open(deviceId?: string): Promise<MediaStream>; close(): void };

export interface RoomServices {
	createRtc(log: (line: string) => void): RtcLike;
	createSocket(opts: CallSocketOptions): SocketLike;
	createCamera(): CameraLike;
	listInputs(): Promise<DeviceLists>;
	loadMeta(sessionId: string): Promise<SessionMeta>;
	accessToken(): Promise<string | null>;
	wsUrl(): string;
	/** The peer's ICE servers (GET /api/rtc/config, or the fallback); never rejects. */
	iceServers(log: (line: string) => void): Promise<RTCIceServer[]>;
}

export const realServices = (): RoomServices => ({
	createRtc: (log) => new RtcSession(undefined, log),
	createSocket: (opts) => new CallSocket(opts),
	createCamera: () => new LocalCamera(),
	listInputs: () => listInputs(),
	loadMeta: (id) => loadSessionMeta(id),
	accessToken: () => accessToken(),
	wsUrl: () => callSocketUrl(PUBLIC_WS_URL, typeof location === 'undefined' ? undefined : location),
	iceServers: (log) =>
		loadIceServers(() => api.get('/rtc/config'), { local: isLoopback(PUBLIC_API_URL), log })
});
