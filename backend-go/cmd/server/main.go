// Command server runs the Go backend: /health and, with DEV_ROOM=1, the dev room (/dev, /ws/dev)
// on the fake Live (LIVE_MODE=fake, the default) or Vertex Live (owner only).
package main

import (
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"strconv"

	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/app"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/config"
	"github.com/fear-the-reaper/ai-mock-interview/backend-go/internal/logx"
)

func main() {
	set := config.Load()
	logx.Setup(logx.ParseLevel(set.LogLevel), nil)
	srv, err := app.Build(set, app.Options{Voice: os.Getenv("LIVE_FAKE_VOICE")})
	if err != nil {
		fmt.Fprintln(os.Stderr, "server:", err)
		os.Exit(1)
	}
	addr := net.JoinHostPort(set.Host, strconv.Itoa(set.Port))
	// TLS_CERT_FILE / TLS_KEY_FILE: the dev page needs https for the microphone off localhost
	// (make dev-certs writes backend/dev-certs/{cert,key}.pem).
	cert, key := os.Getenv("TLS_CERT_FILE"), os.Getenv("TLS_KEY_FILE")
	var err2 error
	if cert != "" && key != "" {
		logx.New("app").Infof("listening on https://%s", addr)
		err2 = http.ListenAndServeTLS(addr, cert, key, srv.Handler())
	} else {
		logx.New("app").Infof("listening on http://%s", addr)
		err2 = http.ListenAndServe(addr, srv.Handler())
	}
	if err := err2; err != nil && !errors.Is(err, http.ErrServerClosed) {
		fmt.Fprintln(os.Stderr, "server:", err)
		os.Exit(1)
	}
}
