package rtc

import (
	"encoding/binary"
	"sync"
	"time"

	"github.com/hraban/opus"
	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

const (
	// OutRate is the interviewer audio from Live: 24 kHz mono s16.
	OutRate = 24000
	// FrameMS is the outbound frame: 20 ms.
	FrameMS = 20
	// OutSamples is 480 samples per 20 ms frame at 24 kHz.
	OutSamples = OutRate * FrameMS / 1000
	// OutFrameBytes is 960 bytes per frame.
	OutFrameBytes = OutSamples * 2
	// PlaybackTail is the network and jitter buffer after the last frame leaves the server.
	PlaybackTail = 150 * time.Millisecond
	// OpusBitrate per channel, as aiortc's 96 kbps stereo (the interviewer is mono).
	OpusBitrate = 48000
)

type outItem struct {
	pcm    []byte
	turn   int
	marker bool
}

// OutTrack is the outbound audio: it takes 24 kHz PCM from the bridge and sends one 20 ms Opus
// frame every 20 ms in real time, silence when there is nothing to play (the RTP clock keeps
// running, as aiortc's LiveOutTrack). A turn marker (EndTurn) reached when the buffer runs dry
// fires PlaybackDone(turn) after PlaybackTail; Flush (the candidate interrupted) drops buffered
// audio and pending markers. backend/app/rtc.py LiveOutTrack, ported.
type OutTrack struct {
	call   *call.Call
	log    *logx.Logger
	sample *webrtc.TrackLocalStaticSample
	sleep  func(time.Duration)

	mu         sync.Mutex
	queue      []outItem // call.audio_out
	buf        []byte    // the frame buffer
	markers    []int     // turn per marker reached, in order
	playing    bool
	generation int
	started    bool

	FramesSent      int
	AudioFramesSent int
	TurnsPlayed     int

	stop     chan struct{}
	stopOnce sync.Once
}

func newOutTrack(c *call.Call, sample *webrtc.TrackLocalStaticSample) *OutTrack {
	return &OutTrack{
		call: c, log: c.Log("rtc"), sample: sample, sleep: time.Sleep, stop: make(chan struct{}),
	}
}

// Put queues approved interviewer audio (copied: the caller may reuse its buffer).
func (t *OutTrack) Put(pcm []byte) {
	if len(pcm) == 0 {
		return
	}
	t.mu.Lock()
	t.queue = append(t.queue, outItem{pcm: append([]byte(nil), pcm...)})
	t.mu.Unlock()
}

// EndTurn queues the end-of-turn marker for a spoken turn.
func (t *OutTrack) EndTurn(turn int) {
	t.mu.Lock()
	t.queue = append(t.queue, outItem{turn: turn, marker: true})
	t.mu.Unlock()
}

// Flush drops audio not played yet and pending markers (Call.flush_audio + LiveOutTrack.flush).
func (t *OutTrack) Flush() {
	t.mu.Lock()
	dropped := len(t.buf)
	for _, it := range t.queue {
		dropped += len(it.pcm)
	}
	t.queue = t.queue[:0]
	t.buf = t.buf[:0]
	t.playing = false
	t.markers = t.markers[:0]
	t.generation++
	t.mu.Unlock()
	t.log.Infof("flush: dropped %.1fs of unplayed interviewer audio", float64(dropped)/(OutRate*2))
}

// pull fills frame with the next 20 ms; it reports whether the frame has audio, and returns the
// markers reached (to fire) with the generation they belong to.
func (t *OutTrack) pull(frame []byte) (audio bool, fire []int, gen int, first bool) {
	t.mu.Lock()
	defer t.mu.Unlock()
	for len(t.buf) < OutFrameBytes && len(t.queue) > 0 {
		it := t.queue[0]
		t.queue[0] = outItem{}
		t.queue = t.queue[1:]
		if it.marker {
			t.markers = append(t.markers, it.turn)
			continue
		}
		t.buf = append(t.buf, it.pcm...)
	}
	if len(t.buf) >= OutFrameBytes {
		copy(frame, t.buf[:OutFrameBytes])
		t.buf = t.buf[OutFrameBytes:]
		t.playing = true
		t.AudioFramesSent++
		return true, nil, t.generation, t.AudioFramesSent == 1
	}
	clear(frame) // silence keeps the track's clock running
	if t.playing && len(t.buf) == 0 {
		t.playing = false
	}
	if len(t.markers) > 0 {
		fire = append(fire, t.markers...)
		t.markers = t.markers[:0]
	}
	return false, fire, t.generation, false
}

func (t *OutTrack) playbackDone(gen, turn int) {
	t.sleep(PlaybackTail)
	t.mu.Lock()
	if gen != t.generation {
		t.mu.Unlock()
		return // flushed meanwhile: the candidate interrupted, no playback_done
	}
	t.TurnsPlayed++
	t.mu.Unlock()
	t.log.Infof("playback_done turn=%d (server-side, turn audio fully sent + %dms)", turn,
		PlaybackTail.Milliseconds())
	t.call.Put(call.PlaybackDone{Turn: turn, HasTurn: true})
}

// start begins the 20 ms frame clock (on the first `connected`); idempotent.
func (t *OutTrack) start() {
	t.mu.Lock()
	if t.started {
		t.mu.Unlock()
		return
	}
	t.started = true
	t.mu.Unlock()
	go t.run()
}

func (t *OutTrack) close() { t.stopOnce.Do(func() { close(t.stop) }) }

// Counts returns frames sent, frames with audio and turns played.
func (t *OutTrack) Counts() (int, int, int) {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.FramesSent, t.AudioFramesSent, t.TurnsPlayed
}

func (t *OutTrack) run() {
	enc, err := opus.NewEncoder(OutRate, 1, opus.AppVoIP)
	if err != nil {
		t.log.Errorf("interview=%s opus encoder: %v", t.call.ID, err)
		return
	}
	if err := enc.SetBitrate(OpusBitrate); err != nil {
		t.log.Warnf("interview=%s opus bitrate %d: %v (libopus default kept)", t.call.ID, OpusBitrate, err)
	}
	writeFailed := false
	frame := make([]byte, OutFrameBytes)
	pcm := make([]int16, OutSamples)
	packet := make([]byte, 1500)
	timer := time.NewTimer(time.Hour)
	defer timer.Stop()
	t0 := time.Now()
	var pts int64
	// Once a second (50 frames): how many carried audio and the latest a frame left against
	// its due time, so a starved server shows in the interview log (no line per frame).
	var secAudio int
	var secLate time.Duration
	for {
		due := t0.Add(time.Duration(pts) * time.Second / OutRate)
		if d := time.Until(due); d > 0 {
			timer.Reset(d)
			select {
			case <-timer.C:
			case <-t.stop:
				return
			}
		} else {
			select {
			case <-t.stop:
				return
			default:
			}
		}
		secLate = max(secLate, time.Since(due))
		audio, fire, gen, first := t.pull(frame)
		if first {
			ms := t.call.Conn.SinceOffer()
			t.call.Conn.Update(func(c *call.ConnInfo) { c.FirstAudioOutMS = ms })
			t.log.Infof("interview=%s first interviewer audio frame sent (%sms after the offer)",
				t.call.ID, call.MsOrDash(ms))
		}
		for _, turn := range fire {
			go t.playbackDone(gen, turn)
		}
		if audio {
			secAudio++
		}
		for i := range pcm {
			pcm[i] = int16(binary.LittleEndian.Uint16(frame[2*i:]))
		}
		n, err := enc.Encode(pcm, packet)
		if err != nil {
			t.log.Warnf("interview=%s opus encode: %v", t.call.ID, err)
		} else {
			err = t.sample.WriteSample(media.Sample{Data: packet[:n], Duration: FrameMS * time.Millisecond})
			if err != nil && !writeFailed { // once: it repeats every frame while the transport is down
				writeFailed = true
				t.log.Warnf("interview=%s outbound RTP write failed: %v", t.call.ID, err)
			}
		}
		pts += OutSamples
		t.mu.Lock()
		t.FramesSent++
		sent := t.FramesSent
		queued := len(t.buf)
		for _, it := range t.queue {
			queued += len(it.pcm)
		}
		t.mu.Unlock()
		if sent%50 == 0 {
			t.log.Debugf("interview=%s sent to the browser: 50 frames (%d with audio), latest frame %dms late, "+
				"%.1fs queued", t.call.ID, secAudio, secLate.Milliseconds(), float64(queued)/(OutRate*2))
			secAudio, secLate = 0, 0
		}
	}
}
