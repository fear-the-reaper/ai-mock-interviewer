package probe

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

func init() { logx.Setup(logx.Warn, nil) }

func newProbe(t *testing.T) *Probe {
	t.Helper()
	return New(filepath.Join(t.TempDir(), "probe.jsonl"), func() int { return 2 }, func() int { return 7 })
}

func TestRowIsTheDifferenceOfTwoReadings(t *testing.T) {
	p := newProbe(t)
	prev := counters{cpu: 1.0, wall: time.Unix(100, 0), host: []int64{10, 0, 10, 70, 0, 0, 0, 10},
		vm: map[string]int64{"pswpin": 5}, gcPause: time.Millisecond, gcNum: 3}
	cur := counters{cpu: 1.5, wall: time.Unix(101, 0), host: []int64{20, 0, 20, 140, 0, 0, 0, 20},
		vm: map[string]int64{"pswpin": 9}, gcPause: 3 * time.Millisecond, gcNum: 5}
	r := p.row(prev, cur, []float64{0.5, 1.2})
	tests := []struct {
		name      string
		got, want any
	}{
		{"cpu % of one core", r.CPUPct, 50.0},
		{"host busy", r.HostBusyPct, 30.0},
		{"steal", r.StealPct, 10.0},
		{"swap-in pages", r.Pswpin, int64(4)},
		{"sessions", r.Sessions, 2},
		{"goroutines", r.Goroutines, 7},
		{"gc pause", r.GCPauseMS, 2.0},
		{"gc count", r.GCCount, int64(2)},
		{"ts", r.TS, 101.0},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if tt.got != tt.want {
				t.Fatalf("%v, want %v", tt.got, tt.want)
			}
		})
	}
	if r.RSSMB <= 0 || r.Threads <= 0 {
		t.Fatalf("this process's status: rss %v threads %d", r.RSSMB, r.Threads)
	}
}

// The handler answers client.py's GET /probe?since=&until= with the rows in the window.
func TestHandlerServesTheWindow(t *testing.T) {
	p := newProbe(t)
	for _, ts := range []float64{10, 20, 30} {
		p.add(Row{TS: ts, LagMS: []float64{1}})
	}
	tests := []struct {
		query string
		want  []float64
	}{
		{"?since=15&until=30", []float64{20, 30}},
		{"", []float64{10, 20, 30}},
		{"?since=x&until=y", []float64{10, 20, 30}},
		{"?since=31", nil},
	}
	for _, tt := range tests {
		t.Run(tt.query, func(t *testing.T) {
			rec := httptest.NewRecorder()
			p.Handler().ServeHTTP(rec, httptest.NewRequestWithContext(context.Background(), http.MethodGet, "/probe"+tt.query, nil))
			var rows []map[string]any
			if err := json.Unmarshal(rec.Body.Bytes(), &rows); err != nil {
				t.Fatal(err)
			}
			if len(rows) != len(tt.want) {
				t.Fatalf("rows %v, want ts %v", rows, tt.want)
			}
			for i, r := range rows {
				if r["ts"] != tt.want[i] || r["lag_ms"] == nil || r["cpu_pct"] == nil || r["rss_mb"] == nil {
					t.Fatalf("row %d: %v", i, r)
				}
			}
		})
	}
}

func TestRunWritesALineASecondAndStops(t *testing.T) {
	p := newProbe(t)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); p.Run(ctx) }()
	time.Sleep(1150 * time.Millisecond)
	cancel()
	<-done
	b, err := os.ReadFile(p.path)
	if err != nil || strings.Count(string(b), "\n") != 1 || !strings.Contains(string(b), `"lag_ms":[`) {
		t.Fatalf("probe file %q %v", b, err)
	}
}

func TestProcCPUSecondsCounts(t *testing.T) {
	if ProcCPUSeconds() < 0 || pidCPU("nonexistent") != 0 {
		t.Fatal("cpu seconds")
	}
}
