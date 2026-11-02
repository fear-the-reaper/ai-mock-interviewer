package rtc

import (
	"encoding/binary"
	"math"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hraban/opus"
	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/call"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

func init() { logx.Setup(logx.Warn, nil) }

func newCall() *call.Call {
	clock, _ := call.NewClock(60, 120, nil)
	return call.New("i1", "u1", nil, clock)
}

func unboundTrack(t *testing.T, c *call.Call) *OutTrack {
	t.Helper()
	s, err := webrtc.NewTrackLocalStaticSample(opusCodec, "audio", "test")
	if err != nil {
		t.Fatal(err)
	}
	out := newOutTrack(c, s)
	out.sleep = func(time.Duration) {}
	return out
}

func pcm24(seconds float64, v byte) []byte {
	b := make([]byte, int(seconds*OutRate*2))
	for i := range b {
		b[i] = v
	}
	return b
}

// Ported from backend/tests/test_rtc.py.
func TestSilenceThenAudioThenMarkerGivesPlaybackDone(t *testing.T) {
	c := newCall()
	out := unboundTrack(t, c)
	frame := make([]byte, OutFrameBytes)
	if audio, fire, _, _ := out.pull(frame); audio || len(fire) != 0 || frame[0] != 0 {
		t.Fatal("nothing queued: a silent frame")
	}
	out.Put(pcm24(0.04, 7))
	out.EndTurn(3)
	for i := 0; i < 2; i++ {
		if audio, fire, _, first := out.pull(frame); !audio || len(fire) != 0 || frame[0] != 7 || first != (i == 0) {
			t.Fatalf("frame %d: audio=%v fire=%v", i, audio, fire)
		}
	}
	audio, fire, gen, _ := out.pull(frame)
	if audio || len(fire) != 1 || fire[0] != 3 {
		t.Fatalf("the marker fires on the first silent frame: %v %v", audio, fire)
	}
	out.playbackDone(gen, 3)
	select {
	case ev := <-c.Inbox:
		if pd := ev.(call.PlaybackDone); pd.Turn != 3 || !pd.HasTurn {
			t.Fatalf("event %+v", pd)
		}
	default:
		t.Fatal("no PlaybackDone")
	}
}

func TestFlushDropsUnplayedAudioAndCancelsPlaybackDone(t *testing.T) {
	c := newCall()
	out := unboundTrack(t, c)
	frame := make([]byte, OutFrameBytes)
	out.Put(pcm24(1.0, 5))
	out.EndTurn(1)
	out.pull(frame)
	_, _, gen, _ := out.pull(frame)
	out.Flush()
	if audio, fire, _, _ := out.pull(frame); audio || len(fire) != 0 {
		t.Fatal("flushed: silence and no marker")
	}
	out.playbackDone(gen, 1) // a marker task from before the flush
	select {
	case ev := <-c.Inbox:
		t.Fatalf("no playback_done after a flush, got %+v", ev)
	default:
	}
}

func TestOddSizedAudioKeepsTheRemainderAndFiresMarkerOnSilence(t *testing.T) {
	c := newCall()
	out := unboundTrack(t, c)
	frame := make([]byte, OutFrameBytes)
	out.Put(make([]byte, OutFrameBytes+100))
	out.EndTurn(2)
	if audio, _, _, _ := out.pull(frame); !audio {
		t.Fatal("one full frame")
	}
	// 100 bytes left: not a frame. Silence is sent, the marker fires (as aiortc's track).
	if audio, fire, _, _ := out.pull(frame); audio || len(fire) != 1 {
		t.Fatalf("audio=%v fire=%v", audio, fire)
	}
}

func TestRunPacesTwentyMillisecondFrames(t *testing.T) {
	c := newCall()
	out := unboundTrack(t, c)
	out.start()
	time.Sleep(500 * time.Millisecond)
	out.close()
	sent, _, _ := out.Counts()
	if sent < 23 || sent > 28 { // 25 frames in 0.5 s
		t.Fatalf("%d frames in 0.5 s", sent)
	}
}

func sineOpus(t *testing.T, ms int) [][]byte {
	t.Helper()
	enc, err := opus.NewEncoder(48000, 1, opus.AppVoIP)
	if err != nil {
		t.Fatal(err)
	}
	var out [][]byte
	pcm := make([]int16, 960)
	for f := 0; f < ms/20; f++ {
		for i := range pcm {
			n := f*960 + i
			pcm[i] = int16(8000 * math.Sin(2*math.Pi*440*float64(n)/48000))
		}
		buf := make([]byte, 1500)
		n, err := enc.Encode(pcm, buf)
		if err != nil {
			t.Fatal(err)
		}
		out = append(out, buf[:n])
	}
	return out
}

// A real call between a pion "browser" and the server peer on loopback: the offer/answer with
// every candidate, mic Opus → 16 kHz PCM on ToLive, interviewer PCM → paced Opus frames, and
// PlaybackDone(turn) once the turn's audio has been sent.
func TestLoopbackCallBothDirections(t *testing.T) {
	c := newCall()
	server, err := NewPeer(c, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer server.Close()

	browser, err := webrtc.NewPeerConnection(webrtc.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = browser.Close() }() // test teardown
	mic, _ := webrtc.NewTrackLocalStaticSample(webrtc.RTPCodecCapability{MimeType: webrtc.MimeTypeOpus,
		ClockRate: 48000, Channels: 2}, "audio", "mic")
	if _, err := browser.AddTrack(mic); err != nil {
		t.Fatal(err)
	}
	var packets atomic.Int64
	var first sync.Once
	gotTrack := make(chan struct{})
	browser.OnTrack(func(tr *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
		first.Do(func() { close(gotTrack) })
		for {
			if _, _, err := tr.ReadRTP(); err != nil {
				return
			}
			packets.Add(1)
		}
	})
	offer, _ := browser.CreateOffer(nil)
	gathered := webrtc.GatheringCompletePromise(browser)
	_ = browser.SetLocalDescription(offer)
	<-gathered
	answer, err := server.Answer(browser.LocalDescription().SDP)
	if err != nil {
		t.Fatal(err)
	}
	if err := browser.SetRemoteDescription(webrtc.SessionDescription{Type: webrtc.SDPTypeAnswer, SDP: answer}); err != nil {
		t.Fatal(err)
	}
	if c.Transport() != "rtc" {
		t.Fatal("the offer switches the call to the WebRTC transport")
	}

	// mic: 0.4 s of a tone, in real time
	go func() {
		for _, pkt := range sineOpus(t, 400) {
			_ = mic.WriteSample(media.Sample{Data: pkt, Duration: 20 * time.Millisecond})
			time.Sleep(20 * time.Millisecond)
		}
	}()
	var chunks, loud int
	deadline := time.After(5 * time.Second)
	for chunks < 15 {
		select {
		case ch := <-c.ToLive:
			if len(ch.PCM) != 640 {
				t.Fatalf("mic chunk of %d bytes, want 640 (20 ms at 16 kHz)", len(ch.PCM))
			}
			if call.RMS16(ch.PCM) > 0.05 {
				loud++
			}
			chunks++
		case <-deadline:
			t.Fatalf("only %d mic chunks", chunks)
		}
	}
	if loud < 5 {
		t.Fatalf("decoded mic audio is silent (%d loud chunks)", loud)
	}

	// interviewer: 0.5 s of audio then the turn marker
	select {
	case <-gotTrack:
	case <-time.After(5 * time.Second):
		t.Fatal("the browser got no interviewer track")
	}
	tone := make([]byte, OutRate)
	for i := 0; i < OutRate/2; i++ {
		binary.LittleEndian.PutUint16(tone[2*i:], uint16(int16(6000*math.Sin(float64(i)/5))))
	}
	start := time.Now()
	server.Out.Put(tone)
	server.Out.EndTurn(4)
	var pd call.PlaybackDone
	for got := false; !got; {
		select {
		case ev := <-c.Inbox:
			pd, got = ev.(call.PlaybackDone)
		case <-time.After(5 * time.Second):
			t.Fatal("no PlaybackDone")
		}
	}
	took := time.Since(start)
	if pd.Turn != 4 || took < 600*time.Millisecond || took > 1500*time.Millisecond {
		t.Fatalf("PlaybackDone %+v after %v (0.5 s of audio + 150 ms tail)", pd, took)
	}
	if n := packets.Load(); n < 20 {
		t.Fatalf("the browser received %d RTP packets", n)
	}
	_, audioFrames, turns := server.Out.Counts()
	if audioFrames != 25 || turns != 1 {
		t.Fatalf("audio frames %d (want 25), turns %d", audioFrames, turns)
	}
	if ms := c.Conn.Summary("", false).Get("rtc").(call.Msg).Get("first_audio_out_ms"); ms == nil {
		t.Fatal("first_audio_out_ms recorded")
	}
}
