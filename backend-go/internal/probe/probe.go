// Package probe is the load-test probe (tests/load/server.py's Probe, for the Go server): once
// a second one JSON line with the scheduling lag (ten samples a second of a 100 ms sleep: the
// Go analogue of the event-loop lag the harness judges), process CPU across all threads, RSS
// and swap, host CPU steal and swap-in/out pages, the cgroup's memory, and the open fake Live
// sessions. Lines go to OUT/probe.jsonl and are served at GET /probe?since=&until= on a
// 127.0.0.1-only port, the shape client.py reads.
package probe

import (
	"context"
	"encoding/json"
	"math"
	"net/http"
	"os"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

// clkTck is sysconf(_SC_CLK_TCK); 100 on every Linux this runs on.
const clkTck = 100

// Row is one probe line (the keys client.py reads, plus Go's GC).
type Row struct {
	TS          float64   `json:"ts"`
	LagMS       []float64 `json:"lag_ms"`
	CPUPct      float64   `json:"cpu_pct"`
	RSSMB       float64   `json:"rss_mb"`
	SwapMB      float64   `json:"swap_mb"`
	Threads     int       `json:"threads"`
	Goroutines  int       `json:"goroutines"`
	Sessions    int       `json:"sessions"`
	HostBusyPct float64   `json:"host_busy_pct"`
	StealPct    float64   `json:"steal_pct"`
	Pswpin      int64     `json:"pswpin"`
	Pswpout     int64     `json:"pswpout"`
	CgMemMB     *float64  `json:"cg_mem_mb"`
	CgSwapMB    *float64  `json:"cg_swap_mb"`
	MemAvailMB  *float64  `json:"mem_avail_mb"`
	GCPauseMS   float64   `json:"gc_pause_ms"`
	GCCount     int64     `json:"gc_count"`
}

// Probe samples and serves.
type Probe struct {
	path     string
	sessions func() int
	goros    func() int
	log      *logx.Logger

	mu    sync.Mutex
	lines []Row
}

// New probe writing to path.
func New(path string, sessions, goroutines func() int) *Probe {
	return &Probe{path: path, sessions: sessions, goros: goroutines, log: logx.New("load")}
}

func read(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return string(b)
}

// ProcCPUSeconds is utime + stime of this process (all threads), from /proc/self/stat.
func ProcCPUSeconds() float64 { return pidCPU("self") }

func pidCPU(pid string) float64 {
	s := read("/proc/" + pid + "/stat")
	i := strings.LastIndexByte(s, ')')
	if i < 0 {
		return 0
	}
	f := strings.Fields(s[i+1:])
	if len(f) < 13 {
		return 0
	}
	u, _ := strconv.ParseInt(f[11], 10, 64)
	st, _ := strconv.ParseInt(f[12], 10, 64)
	return float64(u+st) / clkTck
}

func status() map[string]int {
	out := map[string]int{}
	for _, line := range strings.Split(read("/proc/self/status"), "\n") {
		k, rest, ok := strings.Cut(line, ":")
		if !ok || (k != "VmRSS" && k != "VmSwap" && k != "Threads") {
			continue
		}
		if f := strings.Fields(rest); len(f) > 0 {
			out[k], _ = strconv.Atoi(f[0]) // a malformed /proc field reads as 0
		}
	}
	return out
}

func hostCPU() []int64 {
	lines := strings.SplitN(read("/proc/stat"), "\n", 2)
	f := strings.Fields(lines[0])
	out := make([]int64, 8)
	for i := 0; i < 8 && i+1 < len(f); i++ {
		out[i], _ = strconv.ParseInt(f[i+1], 10, 64) // a malformed /proc field reads as 0
	}
	return out // user nice system idle iowait irq softirq steal
}

func vmstat() map[string]int64 {
	out := map[string]int64{}
	for _, line := range strings.Split(read("/proc/vmstat"), "\n") {
		k, v, ok := strings.Cut(line, " ")
		if ok && (k == "pswpin" || k == "pswpout") {
			out[k], _ = strconv.ParseInt(v, 10, 64) // a malformed /proc field reads as 0
		}
	}
	return out
}

func cgroupMB(name string) *float64 {
	raw := strings.TrimSpace(read("/sys/fs/cgroup/" + name))
	n, err := strconv.ParseInt(raw, 10, 64)
	if err != nil {
		return nil
	}
	v := math.Round(float64(n)/(1<<20)*10) / 10
	return &v
}

func memAvailMB() *float64 {
	for _, line := range strings.Split(read("/proc/meminfo"), "\n") {
		if strings.HasPrefix(line, "MemAvailable:") {
			if f := strings.Fields(line); len(f) > 1 {
				kb, _ := strconv.ParseFloat(f[1], 64)
				v := math.Round(kb/1024*10) / 10
				return &v
			}
		}
	}
	return nil
}

func r1(v float64) float64 { return math.Round(v*10) / 10 }

// counters is one reading of the cumulative counters a row is the difference of.
type counters struct {
	cpu     float64
	wall    time.Time
	host    []int64
	vm      map[string]int64
	gcPause time.Duration
	gcNum   int64
}

func read0() counters {
	var gc debug.GCStats
	debug.ReadGCStats(&gc)
	return counters{cpu: ProcCPUSeconds(), wall: time.Now(), host: hostCPU(), vm: vmstat(),
		gcPause: gc.PauseTotal, gcNum: gc.NumGC}
}

// row is the line for the interval between two readings, with that second's lag samples.
func (p *Probe) row(prev, cur counters, lags []float64) Row {
	dt := cur.wall.Sub(prev.wall).Seconds()
	if dt <= 0 {
		dt = 1
	}
	var dh [8]int64
	var total int64
	for i := range dh {
		dh[i] = cur.host[i] - prev.host[i]
		total += dh[i]
	}
	if total == 0 {
		total = 1
	}
	st := status()
	return Row{
		TS:          math.Round(float64(cur.wall.UnixMilli())) / 1000,
		LagMS:       lags,
		CPUPct:      r1((cur.cpu - prev.cpu) / dt * 100),
		RSSMB:       r1(float64(st["VmRSS"]) / 1024),
		SwapMB:      r1(float64(st["VmSwap"]) / 1024),
		Threads:     st["Threads"],
		Goroutines:  p.goros(),
		Sessions:    p.sessions(),
		HostBusyPct: r1(float64(total-dh[3]-dh[4]) / float64(total) * 100),
		StealPct:    r1(float64(dh[7]) / float64(total) * 100),
		Pswpin:      cur.vm["pswpin"] - prev.vm["pswpin"],
		Pswpout:     cur.vm["pswpout"] - prev.vm["pswpout"],
		CgMemMB:     cgroupMB("memory.current"),
		CgSwapMB:    cgroupMB("memory.swap.current"),
		MemAvailMB:  memAvailMB(),
		GCPauseMS:   r1(float64(cur.gcPause-prev.gcPause) / float64(time.Millisecond)),
		GCCount:     cur.gcNum - prev.gcNum,
	}
}

// add keeps a row for the handler.
func (p *Probe) add(r Row) {
	p.mu.Lock()
	p.lines = append(p.lines, r)
	p.mu.Unlock()
}

// Run samples until ctx is cancelled (call in a goroutine).
func (p *Probe) Run(ctx context.Context) {
	fh, err := os.OpenFile(p.path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		p.log.Errorf("probe file: %v", err)
		return
	}
	defer func() {
		if err := fh.Close(); err != nil {
			p.log.Warnf("probe file close: %v", err)
		}
	}()
	writeFailed := false
	prev := read0()
	var lags []float64
	timer := time.NewTimer(time.Hour)
	defer timer.Stop()
	for {
		t := time.Now()
		timer.Reset(100 * time.Millisecond)
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
		}
		lags = append(lags, r1(float64(time.Since(t)-100*time.Millisecond)/float64(time.Millisecond)))
		if len(lags) < 10 {
			continue
		}
		cur := read0()
		row := p.row(prev, cur, lags)
		b, err := json.Marshal(row)
		if err == nil {
			_, err = fh.Write(append(b, '\n'))
		}
		if err != nil && !writeFailed {
			writeFailed = true // the lines stay served from memory
			p.log.Warnf("probe file write: %v", err)
		}
		p.add(row)
		maxLag := 0.0
		for _, l := range lags {
			maxLag = math.Max(maxLag, l)
		}
		p.log.Infof("probe sessions=%d lag max=%.0fms cpu=%.0f%% rss=%.0fMB steal=%.0f%% swapin=%d",
			row.Sessions, maxLag, row.CPUPct, row.RSSMB, row.StealPct, row.Pswpin)
		prev, lags = cur, nil
	}
}

// Handler serves GET /probe?since=<epoch>&until=<epoch>.
func (p *Probe) Handler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		since, err := strconv.ParseFloat(r.URL.Query().Get("since"), 64)
		if err != nil {
			since = 0
		}
		until, err := strconv.ParseFloat(r.URL.Query().Get("until"), 64)
		if err != nil {
			until = 1e12
		}
		p.mu.Lock()
		rows := make([]Row, 0, len(p.lines))
		for _, row := range p.lines {
			if since <= row.TS && row.TS <= until {
				rows = append(rows, row)
			}
		}
		p.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Connection", "close")
		if err := json.NewEncoder(w).Encode(rows); err != nil {
			p.log.Warnf("probe: %v", err)
		}
	})
}
