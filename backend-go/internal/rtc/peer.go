// Package rtc is the WebRTC audio transport (AMI-23), on pion: one peer connection per
// interview, made on the client's `offer` and closed with the session (backend/app/rtc.py).
//
//   - inbound: the browser's Opus track → 16 kHz mono s16 PCM → call.ToLive, with the same
//     once-a-second accounting as the Python pump;
//   - outbound: 24 kHz PCM from the bridge → 20 ms Opus frames sent in real time (OutTrack),
//     with server-side PlaybackDone(turn).
package rtc

import (
	"encoding/binary"
	"errors"
	"fmt"
	"strings"
	"sync"

	"github.com/hraban/opus"
	"github.com/pion/interceptor"
	"github.com/pion/rtp"
	"github.com/pion/sdp/v3"
	"github.com/pion/webrtc/v4"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/netconfig"
)

// InRate is the mic audio Live takes: 16 kHz mono s16.
const InRate = 16000

// Peer is one RTCPeerConnection.
type Peer struct {
	call    *call.Call
	log     *logx.Logger
	wsLog   *logx.Logger
	pc      *webrtc.PeerConnection
	sender  *webrtc.RTPSender
	sample  *webrtc.TrackLocalStaticSample
	Out     *OutTrack
	servers []netconfig.IceServer

	micWG     sync.WaitGroup
	closeOnce sync.Once
}

// opusCodec is the one codec offered back: Opus, 48 kHz RTP clock (RFC 7587 signals /2).
var opusCodec = webrtc.RTPCodecCapability{
	MimeType: webrtc.MimeTypeOpus, ClockRate: 48000, Channels: 2,
	SDPFmtpLine: "minptime=10;useinbandfec=1",
}

func newAPI(log *logx.Logger) (*webrtc.API, error) {
	m := &webrtc.MediaEngine{}
	if err := m.RegisterCodec(webrtc.RTPCodecParameters{RTPCodecCapability: opusCodec, PayloadType: 111},
		webrtc.RTPCodecTypeAudio); err != nil {
		return nil, err
	}
	if err := m.RegisterHeaderExtension(webrtc.RTPHeaderExtensionCapability{URI: sdp.SDESMidURI},
		webrtc.RTPCodecTypeAudio); err != nil {
		return nil, err
	}
	// RTCP sender/receiver reports only: no NACK, TWCC or stats interceptors for an audio-only
	// 1:1 call (aiortc retransmits no audio either).
	ir := &interceptor.Registry{}
	if err := webrtc.ConfigureRTCPReports(ir); err != nil {
		return nil, err
	}
	se := webrtc.SettingEngine{LoggerFactory: pionLogs{log: log}}
	return webrtc.NewAPI(webrtc.WithMediaEngine(m), webrtc.WithInterceptorRegistry(ir),
		webrtc.WithSettingEngine(se)), nil
}

// NewPeer makes the peer connection and switches the call's audio to it (AMI-23: as soon as the
// client has offered, so audio approved while ICE negotiates queues on the track).
func NewPeer(c *call.Call, servers []netconfig.IceServer) (*Peer, error) {
	p := &Peer{call: c, log: c.Log("rtc"), wsLog: c.Log("ws"), servers: servers}
	api, err := newAPI(c.Log("pion"))
	if err != nil {
		return nil, err
	}
	pc, err := api.NewPeerConnection(webrtc.Configuration{ICEServers: netconfig.Pion(servers)})
	if err != nil {
		return nil, err
	}
	p.pc = pc
	p.sample, err = webrtc.NewTrackLocalStaticSample(opusCodec, "audio", "ami-interviewer")
	if err != nil {
		if cerr := pc.Close(); cerr != nil {
			p.log.Debugf("interview=%s peer close after a track error: %v", c.ID, cerr)
		}
		return nil, err
	}
	p.Out = newOutTrack(c, p.sample)
	c.SetSink(p.Out)
	p.watch()
	return p, nil
}

func (p *Peer) watch() {
	c, pc, log := p.call, p.pc, p.log
	pc.OnTrack(func(track *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		if track.Kind() != webrtc.RTPCodecTypeAudio {
			return
		}
		log.Infof("interview=%s inbound audio track %s", c.ID, track.ID())
		p.micWG.Add(1)
		go func() {
			defer p.micWG.Done()
			p.pumpMic(track)
		}()
	})
	// AMI-56: every state change, with ms since the offer.
	pc.OnConnectionStateChange(func(s webrtc.PeerConnectionState) {
		since := c.Conn.SinceOffer()
		if s == webrtc.PeerConnectionStateConnected {
			c.Conn.Update(func(ci *call.ConnInfo) {
				if ci.ConnectedMS < 0 {
					ci.ConnectedMS = since
				}
			})
		}
		lvl := logx.Info
		if s == webrtc.PeerConnectionStateFailed {
			lvl = logx.Warn
		}
		log.Log(lvl, "interview=%s peer connection %s (%sms after the offer)", c.ID, s, call.MsOrDash(since))
		if s == webrtc.PeerConnectionStateConnected {
			p.logSelectedPair()
			p.Out.start()
		}
	})
	pc.OnICEGatheringStateChange(func(s webrtc.ICEGatheringState) {
		log.Infof("interview=%s ICE gathering %s (%sms after the offer)", c.ID, s, call.MsOrDash(c.Conn.SinceOffer()))
	})
	pc.OnICEConnectionStateChange(func(s webrtc.ICEConnectionState) {
		since := c.Conn.SinceOffer()
		if s == webrtc.ICEConnectionStateConnected || s == webrtc.ICEConnectionStateCompleted {
			c.Conn.Update(func(ci *call.ConnInfo) {
				if ci.IceConnectedMS < 0 {
					ci.IceConnectedMS = since
				}
			})
		}
		lvl := logx.Info
		if s == webrtc.ICEConnectionStateFailed {
			lvl = logx.Warn
		}
		log.Log(lvl, "interview=%s ICE connection %s (%sms after the offer)", c.ID, s, call.MsOrDash(since))
	})
	pc.OnSignalingStateChange(func(s webrtc.SignalingState) {
		log.Infof("interview=%s signaling %s", c.ID, s)
	})
}

// logSelectedPair logs the nominated pair as types and protocols only (no addresses).
func (p *Peer) logSelectedPair() {
	var pair *webrtc.ICECandidatePair
	if p.sender != nil && p.sender.Transport() != nil {
		// An error means no pair is selected yet; nil is logged as "unknown" below.
		pair, _ = p.sender.Transport().ICETransport().GetSelectedCandidatePair()
	}
	if pair == nil || pair.Local == nil || pair.Remote == nil {
		p.log.Infof("interview=%s selected ICE pair: unknown", p.call.ID)
		return
	}
	text := fmt.Sprintf("%s/%s → %s/%s", pair.Local.Typ, pair.Local.Protocol, pair.Remote.Typ, pair.Remote.Protocol)
	p.call.Conn.Update(func(ci *call.ConnInfo) { ci.SelectedPair = text })
	p.log.Infof("interview=%s selected ICE pair %s (local → remote)", p.call.ID, text)
}

// Answer applies the browser's offer and returns the answer SDP with every local candidate
// (gathering completes first, as aiortc does; the server sends no trickled candidates).
func (p *Peer) Answer(offerSDP string) (string, error) {
	c := p.call
	offerMS := c.Conn.MarkOffer()
	remote := call.CandidateTypes(offerSDP)
	c.Conn.Update(func(ci *call.ConnInfo) { ci.RemoteCandidates = remote })
	n := 0
	for _, v := range remote {
		n += v
	}
	p.log.Infof("interview=%s offer received %d bytes, %d audio section(s), %d candidate(s) "+
		"(%dms after the WebSocket connect)", c.ID, len(offerSDP), strings.Count(offerSDP, "m=audio"), n, offerMS)
	if err := p.pc.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeOffer, SDP: offerSDP}); err != nil {
		return "", err
	}
	sender, err := p.pc.AddTrack(p.sample)
	if err != nil {
		return "", err
	}
	p.sender = sender
	if t := sender.Transport(); t != nil {
		t.OnStateChange(func(s webrtc.DTLSTransportState) {
			p.log.Infof("interview=%s DTLS %s (%sms after the offer)", c.ID, s, call.MsOrDash(c.Conn.SinceOffer()))
		})
	}
	go func() { // RTCP from the browser: read so the interceptors process it
		buf := make([]byte, 1500)
		for {
			if _, _, err := sender.Read(buf); err != nil {
				return
			}
		}
	}()
	answer, err := p.pc.CreateAnswer(nil)
	if err != nil {
		return "", err
	}
	gathered := webrtc.GatheringCompletePromise(p.pc)
	if err := p.pc.SetLocalDescription(answer); err != nil {
		return "", err
	}
	<-gathered
	answerMS := c.Conn.SinceOffer()
	c.Conn.Update(func(ci *call.ConnInfo) { ci.AnswerMS = answerMS })
	p.log.Infof("interview=%s answered offer in %sms; audio transport=rtc", c.ID, call.MsOrDash(answerMS))
	local := p.pc.LocalDescription()
	if local == nil {
		return "", errors.New("no local description")
	}
	types := call.CandidateTypes(local.SDP)
	c.Conn.Update(func(ci *call.ConnInfo) { ci.LocalCandidates = types })
	hosts := netconfig.Hosts(p.servers)
	hostText := strings.Join(hosts, ", ")
	if hostText == "" {
		hostText = "none"
	}
	p.log.Infof("interview=%s local ICE candidates %s (ice servers: %s); offer carried %s", c.ID,
		call.FmtTypes(types), hostText, call.FmtTypes(remote))
	if len(hosts) > 0 && types["srflx"] == 0 && types["relay"] == 0 {
		p.log.Warnf("interview=%s no server-reflexive or relay candidate: STUN/TURN unreachable? "+
			"Browsers outside this network cannot connect over WebRTC", c.ID)
	}
	return local.SDP, nil
}

// AddICE adds a trickled browser candidate ({candidate, sdpMid, sdpMLineIndex}).
func (p *Peer) AddICE(cand map[string]any) error {
	text, _ := cand["candidate"].(string)
	if text == "" {
		return nil // end-of-candidates
	}
	init := webrtc.ICECandidateInit{Candidate: text}
	if mid, ok := cand["sdpMid"].(string); ok {
		init.SDPMid = &mid
	}
	if idx, ok := cand["sdpMLineIndex"].(float64); ok {
		i := uint16(idx)
		init.SDPMLineIndex = &i
	}
	typ, proto := "?", "?"
	fields := strings.Fields(strings.TrimPrefix(text, "candidate:"))
	if len(fields) >= 3 {
		proto = strings.ToLower(fields[2])
	}
	for i := 0; i < len(fields)-1; i++ {
		if fields[i] == "typ" {
			typ = fields[i+1]
		}
	}
	// The type only: candidate addresses are the candidate's network details.
	p.call.Conn.Update(func(ci *call.ConnInfo) { ci.RemoteCandidates[typ]++ })
	p.log.Infof("interview=%s remote ICE candidate typ=%s protocol=%s (%sms after the offer)", p.call.ID,
		typ, proto, call.MsOrDash(p.call.Conn.SinceOffer()))
	return p.pc.AddICECandidate(init)
}

// pumpMic: inbound track → 16 kHz mono s16 → call.ToLive. libopus decodes straight to 16 kHz
// (its own band-limited decimation), so there is no separate resampler.
func (p *Peer) pumpMic(track *webrtc.TrackRemote) {
	c := p.call
	dec, err := opus.NewDecoder(InRate, 1)
	if err != nil {
		p.log.Errorf("interview=%s opus decoder: %v", c.ID, err)
		return
	}
	buf := make([]byte, 1500)
	pcm := make([]int16, InRate*120/1000) // up to a 120 ms Opus frame
	var pkt rtp.Packet
	frames, dropped := 0, 0
	for {
		n, _, err := track.Read(buf)
		if err != nil {
			p.log.Infof("interview=%s inbound track ended after %d frames", c.ID, frames)
			return
		}
		if err := pkt.Unmarshal(buf[:n]); err != nil || len(pkt.Payload) == 0 {
			continue
		}
		frames++
		if frames == 1 { // AMI-56
			ms := c.Conn.SinceOffer()
			c.Conn.Update(func(ci *call.ConnInfo) { ci.FirstAudioInMS = ms })
			p.log.Infof("interview=%s first mic audio frame received (%sms after the offer, %d Hz)", c.ID,
				call.MsOrDash(ms), track.Codec().ClockRate)
		}
		ns, err := dec.Decode(pkt.Payload, pcm)
		if err != nil || ns == 0 {
			p.log.Debugf("interview=%s opus decode: %v", c.ID, err)
			continue
		}
		data := make([]byte, ns*2)
		for i := 0; i < ns; i++ {
			binary.LittleEndian.PutUint16(data[2*i:], uint16(pcm[i]))
		}
		// AMI-59: no line per 20 ms frame; the per-second line gives frames, bytes and states.
		if line := c.MicReceived(len(data)); line != "" {
			p.wsLog.Infof("interview=%s %s", c.ID, line)
		}
		select {
		case c.ToLive <- call.MicChunk{PCM: data}:
		default:
			dropped++
			if dropped == 1 || dropped%500 == 0 {
				p.log.Warnf("interview=%s mic queue to Live full: %d chunks dropped", c.ID, dropped)
			}
		}
	}
}

// Close stops the outbound clock and closes the peer connection.
func (p *Peer) Close() {
	p.closeOnce.Do(func() {
		p.Out.close()
		if err := p.pc.Close(); err != nil {
			p.log.Debugf("interview=%s peer close: %v", p.call.ID, err)
		}
		p.micWG.Wait()
		sent, audio, turns := p.Out.Counts()
		p.log.Infof("interview=%s peer closed: %d frames sent (%d with audio), %d turns played",
			p.call.ID, sent, audio, turns)
	})
}
