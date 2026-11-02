package call

import (
	"sort"
	"strings"
	"sync"
	"time"
)

// ConnInfo is the browser's connection for one interview, for the [ws]/[rtc] lines and the
// summary's `client` block (backend/app/call.py ConnInfo). Times are ms: the WebSocket ones
// from the connect attempt, the WebRTC ones from the offer. -1 means "not yet" (None).
type ConnInfo struct {
	mu               sync.Mutex
	UserAgent        string
	Origin           string
	T0               time.Time
	AcceptMS         int
	Pings            int
	offerAt          time.Time
	OfferMS          int
	AnswerMS         int
	IceConnectedMS   int
	ConnectedMS      int
	FirstAudioInMS   int
	FirstAudioOutMS  int
	SelectedPair     string
	LocalCandidates  map[string]int
	RemoteCandidates map[string]int
}

// NewConnInfo starts the connection clock now.
func NewConnInfo() *ConnInfo {
	return &ConnInfo{
		T0: time.Now(), AcceptMS: -1, OfferMS: -1, AnswerMS: -1, IceConnectedMS: -1,
		ConnectedMS: -1, FirstAudioInMS: -1, FirstAudioOutMS: -1,
		LocalCandidates: map[string]int{}, RemoteCandidates: map[string]int{},
	}
}

// SinceConnect in ms.
func (c *ConnInfo) SinceConnect() int { return int(time.Since(c.T0).Milliseconds()) }

// MarkOffer records the offer's arrival; returns ms since the WebSocket connect.
func (c *ConnInfo) MarkOffer() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.offerAt = time.Now()
	c.OfferMS = int(c.offerAt.Sub(c.T0).Milliseconds())
	return c.OfferMS
}

// SinceOffer in ms, or -1 before the offer.
func (c *ConnInfo) SinceOffer() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.offerAt.IsZero() {
		return -1
	}
	return int(time.Since(c.offerAt).Milliseconds())
}

// Update runs f under the lock.
func (c *ConnInfo) Update(f func(c *ConnInfo)) {
	c.mu.Lock()
	defer c.mu.Unlock()
	f(c)
}

// AddPing counts a keep-alive and returns the count.
func (c *ConnInfo) AddPing() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.Pings++
	return c.Pings
}

// PingCount is the keep-alives so far.
func (c *ConnInfo) PingCount() int { c.mu.Lock(); defer c.mu.Unlock(); return c.Pings }

func opt(ms int) any {
	if ms < 0 {
		return nil
	}
	return ms
}

func counts(m map[string]int) Msg {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out := Msg{}
	for _, k := range keys {
		out = append(out, KV{k, m[k]})
	}
	return out
}

// Summary is the summary.json `client` block.
func (c *ConnInfo) Summary(logFile string, present bool) Msg {
	c.mu.Lock()
	defer c.mu.Unlock()
	var lf any
	if logFile != "" {
		lf = logFile
	}
	var pair any
	if c.SelectedPair != "" {
		pair = c.SelectedPair
	}
	return Msg{
		{"user_agent", c.UserAgent},
		{"origin", c.Origin},
		{"log_file", lf},
		{"log_file_present", present},
		{"ws", Msg{{"accept_ms", opt(c.AcceptMS)}, {"auth_ms", nil}, {"pings", c.Pings}}},
		{"rtc", Msg{
			{"offer_ms", opt(c.OfferMS)},
			{"answer_ms", opt(c.AnswerMS)},
			{"ice_connected_ms", opt(c.IceConnectedMS)},
			{"connected_ms", opt(c.ConnectedMS)},
			{"first_audio_in_ms", opt(c.FirstAudioInMS)},
			{"first_audio_out_ms", opt(c.FirstAudioOutMS)},
			{"selected_pair", pair},
			{"local_candidates", counts(c.LocalCandidates)},
			{"remote_candidates", counts(c.RemoteCandidates)},
		}},
	}
}

// CandidateTypes counts the a=candidate lines of an SDP by type (host, srflx, prflx, relay).
func CandidateTypes(sdp string) map[string]int {
	out := map[string]int{}
	for _, line := range strings.Split(sdp, "\n") {
		line = strings.TrimRight(line, "\r")
		if !strings.HasPrefix(line, "a=candidate:") {
			continue
		}
		parts := strings.Fields(line)
		for i := 0; i < len(parts)-1; i++ {
			if parts[i] == "typ" {
				out[parts[i+1]]++
				break
			}
		}
	}
	return out
}

// FmtTypes renders counts as "host=2 srflx=1", or "none".
func FmtTypes(m map[string]int) string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	parts := make([]string, 0, len(keys))
	for _, k := range keys {
		parts = append(parts, k+"="+itoa(m[k]))
	}
	if len(parts) == 0 {
		return "none"
	}
	return strings.Join(parts, " ")
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	neg := n < 0
	if neg {
		n = -n
	}
	var b [20]byte
	i := len(b)
	for n > 0 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	if neg {
		i--
		b[i] = '-'
	}
	return string(b[i:])
}

// MsOrDash renders -1 as "-".
func MsOrDash(ms int) string {
	if ms < 0 {
		return "-"
	}
	return itoa(ms)
}
