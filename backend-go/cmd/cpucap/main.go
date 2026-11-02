// Command cpucap runs a command under a CPU bandwidth limit with the semantics of cgroup v2
// cpu.max (what `docker run --cpus` sets): once the process has used -quota of CPU in the
// current -period, summed over all its threads (user + system, /proc/<pid>/task/*/schedstat),
// it is stopped (SIGSTOP) until the next period starts (SIGCONT). It is the e2-micro estimate's
// stand-in where neither Docker nor a delegated cpu controller is available (RESULTS.md).
//
//	cpucap -quota 25ms -period 100ms -pidfile pid.txt -- bin/loadserver --out ...
//
// It writes the child's pid to -pidfile (the CPU accounting reads that process, not cpucap),
// forwards SIGINT/SIGTERM, and prints the throttle statistics when the child exits.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// cpuNS is the CPU time of every live thread of pid, in ns.
func cpuNS(pid int) int64 {
	dir := fmt.Sprintf("/proc/%d/task", pid)
	tasks, err := os.ReadDir(dir)
	if err != nil {
		return -1
	}
	var sum int64
	for _, t := range tasks {
		b, err := os.ReadFile(filepath.Join(dir, t.Name(), "schedstat"))
		if err != nil {
			continue
		}
		f := strings.Fields(string(b))
		if len(f) == 0 {
			continue
		}
		n, _ := strconv.ParseInt(f[0], 10, 64)
		sum += n
	}
	return sum
}

func main() { os.Exit(run()) }

// signalChild sends sig to the child; ESRCH (it has exited) is expected near the end.
func signalChild(pid int, sig syscall.Signal) {
	if err := syscall.Kill(pid, sig); err != nil && !errors.Is(err, syscall.ESRCH) {
		fmt.Fprintf(os.Stderr, "cpucap: signal %v to %d: %v\n", sig, pid, err)
	}
}

// run starts the child, enforces the quota until it exits, and returns its exit code.
func run() int {
	quota := flag.Duration("quota", 25*time.Millisecond, "CPU time allowed per period (all threads)")
	period := flag.Duration("period", 100*time.Millisecond, "the period, as cpu.max's")
	poll := flag.Duration("poll", time.Millisecond, "how often the CPU time is read")
	pidfile := flag.String("pidfile", "", "write the child's pid here")
	flag.Parse()
	args := flag.Args()
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: cpucap [-quota 25ms] [-period 100ms] [-pidfile f] -- cmd args...")
		return 2
	}
	// The child's lifetime is the signals forwarded below, not a context: Background.
	cmd := exec.CommandContext(context.Background(), args[0], args[1:]...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	if err := cmd.Start(); err != nil {
		fmt.Fprintln(os.Stderr, "cpucap:", err)
		return 1
	}
	pid := cmd.Process.Pid
	if *pidfile != "" {
		if err := os.WriteFile(*pidfile, []byte(strconv.Itoa(pid)+"\n"), 0o644); err != nil {
			fmt.Fprintln(os.Stderr, "cpucap: pidfile:", err)
			signalChild(pid, syscall.SIGKILL)
			_ = cmd.Wait() // reaped; its exit status is moot
			return 1
		}
	}
	sigs := make(chan os.Signal, 2)
	signal.Notify(sigs, syscall.SIGINT, syscall.SIGTERM)
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	var periods, throttled int64
	var stoppedFor time.Duration
	start := time.Now()
	periodStart := start
	base := cpuNS(pid)
	stopped := false
	var stoppedAt time.Time
	tick := time.NewTicker(*poll)
	defer tick.Stop()
	for {
		select {
		case err := <-done:
			if stopped {
				stoppedFor += time.Since(stoppedAt)
			}
			fmt.Fprintf(os.Stderr, "cpucap: quota %v per %v; %d periods, %d throttled (%.0f%%), stopped %.1fs of %.1fs\n",
				*quota, *period, periods, throttled, 100*float64(throttled)/float64(max(1, periods)),
				stoppedFor.Seconds(), time.Since(start).Seconds())
			var ee *exec.ExitError
			if errors.As(err, &ee) {
				return ee.ExitCode()
			}
			return 0
		case s := <-sigs:
			signalChild(pid, syscall.SIGCONT)
			if err := cmd.Process.Signal(s); err != nil && !errors.Is(err, os.ErrProcessDone) {
				fmt.Fprintln(os.Stderr, "cpucap: forward signal:", err)
			}
		case now := <-tick.C:
			if now.Sub(periodStart) >= *period {
				periods++
				if stopped {
					signalChild(pid, syscall.SIGCONT)
					stoppedFor += now.Sub(stoppedAt)
					stopped = false
				}
				periodStart = now
				base = cpuNS(pid)
				continue
			}
			if stopped {
				continue
			}
			if used := cpuNS(pid) - base; used >= quota.Nanoseconds() {
				signalChild(pid, syscall.SIGSTOP)
				stopped, stoppedAt = true, now
				throttled++
			}
		}
	}
}
