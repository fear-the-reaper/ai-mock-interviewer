package fakelive

import (
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"math/rand"
	"os"
)

// OutRate is Live's audio rate: 24 kHz mono s16.
const OutRate = 24000

// OutBytesPerMS is 48 bytes of Live audio per millisecond.
const OutBytesPerMS = OutRate * 2 / 1000

// Voice is the interviewer's audio: a clip at 24 kHz, pre-encoded once as Live's wire messages
// (serverContent.modelTurn inlineData, base64), one per chunk, played in a loop. Encoding is
// Google's side of the wire, so it is done here, outside the measured path.
type Voice struct {
	Source   string
	Messages [][]byte
	Seconds  float64
}

// NewVoice loads a 16 or 24 kHz mono 16-bit WAV (empty path: synthetic speech-shaped noise).
func NewVoice(path string, chunkMS int) (*Voice, error) {
	var pcm []byte
	source := path
	if path == "" {
		pcm, source = syntheticSpeech(20.0), "synthetic"
	} else {
		data, rate, err := readWAV(path)
		if err != nil {
			return nil, err
		}
		pcm = resampleTo24k(data, rate)
	}
	step := chunkMS * OutBytesPerMS
	v := &Voice{Source: source}
	for i := 0; i+step <= len(pcm); i += step {
		msg := map[string]any{"serverContent": map[string]any{"modelTurn": map[string]any{
			"parts": []any{map[string]any{"inlineData": map[string]any{
				"mimeType": "audio/pcm;rate=24000",
				"data":     base64.StdEncoding.EncodeToString(pcm[i : i+step]),
			}}},
		}}}
		b, err := json.Marshal(msg)
		if err != nil {
			return nil, err
		}
		v.Messages = append(v.Messages, b)
	}
	if len(v.Messages) == 0 {
		return nil, fmt.Errorf("%s: shorter than one %d ms chunk", source, chunkMS)
	}
	v.Seconds = float64(len(v.Messages)*chunkMS) / 1000
	return v, nil
}

// readWAV returns the PCM data and rate of a 16-bit mono WAV.
func readWAV(path string) ([]byte, int, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, 0, err
	}
	defer func() { _ = f.Close() }() // read only: a failed close loses nothing
	var hdr [12]byte
	if _, err := io.ReadFull(f, hdr[:]); err != nil {
		return nil, 0, err
	}
	if string(hdr[0:4]) != "RIFF" || string(hdr[8:12]) != "WAVE" {
		return nil, 0, fmt.Errorf("%s: not a WAV file", path)
	}
	var rate, channels, bits int
	for {
		var ch [8]byte
		if _, err := io.ReadFull(f, ch[:]); err != nil {
			return nil, 0, fmt.Errorf("%s: no data chunk", path)
		}
		size := int(binary.LittleEndian.Uint32(ch[4:]))
		switch string(ch[0:4]) {
		case "fmt ":
			b := make([]byte, size)
			if _, err := io.ReadFull(f, b); err != nil {
				return nil, 0, err
			}
			channels = int(binary.LittleEndian.Uint16(b[2:]))
			rate = int(binary.LittleEndian.Uint32(b[4:]))
			bits = int(binary.LittleEndian.Uint16(b[14:]))
		case "data":
			if channels != 1 || bits != 16 {
				return nil, 0, fmt.Errorf("%s: need 16-bit mono WAV", path)
			}
			b := make([]byte, size)
			n, err := io.ReadFull(f, b)
			if err != nil && !errors.Is(err, io.ErrUnexpectedEOF) {
				return nil, 0, err
			}
			return b[:n/2*2], rate, nil
		default:
			if _, err := f.Seek(int64(size+size%2), io.SeekCurrent); err != nil {
				return nil, 0, err
			}
		}
	}
}

// resampleTo24k converts 16-bit mono PCM to 24 kHz by linear interpolation (once, at start-up:
// the fake's voice content, not the measured path).
func resampleTo24k(pcm []byte, rate int) []byte {
	if rate == OutRate || rate <= 0 {
		return pcm
	}
	n := len(pcm) / 2
	in := make([]float64, n)
	for i := range in {
		in[i] = float64(int16(binary.LittleEndian.Uint16(pcm[2*i:])))
	}
	outN := int(math.Round(float64(n) * OutRate / float64(rate)))
	out := make([]byte, outN*2)
	for i := 0; i < outN; i++ {
		pos := float64(i) * float64(rate) / OutRate
		i0 := int(pos)
		frac := pos - float64(i0)
		i1 := min(i0+1, n-1)
		i0 = min(i0, n-1)
		y := in[i0] + (in[i1]-in[i0])*frac
		binary.LittleEndian.PutUint16(out[2*i:], uint16(int16(math.Max(-32768, math.Min(32767, y)))))
	}
	return out
}

// syntheticSpeech is noise shaped like speech (syllables at ~4 Hz, pauses between phrases), so
// Opus does real work.
func syntheticSpeech(seconds float64) []byte {
	rng := rand.New(rand.NewSource(57))
	n := int(seconds * OutRate)
	out := make([]byte, n*2)
	for i := 0; i < n; i++ {
		t := float64(i) / OutRate
		phrase := 1.0
		if math.Mod(t, 3.0) > 2.4 {
			phrase = 0
		}
		env := phrase * math.Pow(math.Max(0, math.Sin(2*math.Pi*4*t)), 2)
		var v int16
		if env != 0 {
			v = int16(env * rng.NormFloat64() * 6000)
		}
		binary.LittleEndian.PutUint16(out[2*i:], uint16(v))
	}
	return out
}
