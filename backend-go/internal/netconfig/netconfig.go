// Package netconfig parses ICE_SERVERS exactly as backend/app/netconfig.py does: a JSON list of
// {urls, username?, credential?}; empty means Google STUN in production and none locally.
// Errors name the field and the reason, never a value (a value may be a TURN credential).
package netconfig

import (
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"

	"github.com/pion/webrtc/v4"
)

// GoogleSTUN is the production default.
const GoogleSTUN = "stun:stun.l.google.com:19302"

var iceURL = regexp.MustCompile(
	`^(?P<scheme>stun|turns?):(?P<host>[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(:(?P<port>\d{1,5}))?` +
		`(\?transport=(?P<transport>udp|tcp))?$`)

// IceServer is one RTCIceServer, as the browser and the WebRTC stack both take it.
type IceServer struct {
	URLs       []string `json:"urls"`
	Username   *string  `json:"username,omitempty"`
	Credential *string  `json:"credential,omitempty"`
}

// ParseIceServers validates ICE_SERVERS.
func ParseIceServers(raw string, production bool) ([]IceServer, error) {
	text := strings.TrimSpace(raw)
	if text == "" {
		if production {
			return []IceServer{{URLs: []string{GoogleSTUN}}}, nil
		}
		return nil, nil
	}
	var data any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return nil, errors.New("ICE_SERVERS is not valid JSON (a list of {urls, ...})")
	}
	list, ok := data.([]any)
	if !ok {
		return nil, errors.New("ICE_SERVERS must be a JSON list of {urls, username?, credential?}")
	}
	out := make([]IceServer, 0, len(list))
	for i, item := range list {
		s, why := parseOne(item)
		if why != "" {
			return nil, fmt.Errorf("ICE_SERVERS[%d]: %s", i, why)
		}
		out = append(out, s)
	}
	return out, nil
}

func parseOne(item any) (IceServer, string) {
	obj, ok := item.(map[string]any)
	if !ok {
		return IceServer{}, "server: must be an object {urls, username?, credential?}"
	}
	for k := range obj {
		if k != "urls" && k != "username" && k != "credential" {
			return IceServer{}, k + ": extra inputs are not permitted"
		}
	}
	var urls []string
	switch v := obj["urls"].(type) {
	case string:
		urls = []string{v}
	case []any:
		for _, u := range v {
			s, ok := u.(string)
			if !ok {
				return IceServer{}, "urls: each url must look like stun:host:port or turn:host:port"
			}
			urls = append(urls, s)
		}
	}
	if len(urls) == 0 {
		return IceServer{}, "urls: urls must be a URL or a non-empty list of URLs"
	}
	turn := false
	for _, u := range urls {
		m := iceURL.FindStringSubmatch(u)
		if m == nil {
			return IceServer{}, "urls: each url must look like stun:host:port or turn:host:port"
		}
		scheme, transport := m[iceURL.SubexpIndex("scheme")], m[iceURL.SubexpIndex("transport")]
		if scheme == "stun" && transport != "" {
			return IceServer{}, "urls: a stun: url takes no ?transport="
		}
		if strings.HasPrefix(scheme, "turn") {
			turn = true
		}
	}
	s := IceServer{URLs: urls}
	for _, key := range []string{"username", "credential"} {
		raw, present := obj[key]
		if !present || raw == nil {
			continue
		}
		v, ok := raw.(string)
		if !ok {
			return IceServer{}, key + ": input should be a valid string"
		}
		if key == "username" {
			s.Username = &v
		} else {
			s.Credential = &v
		}
	}
	if turn && (s.Username == nil || *s.Username == "" || s.Credential == nil || *s.Credential == "") {
		return IceServer{}, "server: a turn: server needs username and credential"
	}
	return s, ""
}

// Hosts gives each server's scheme:host[:port] for logs, marking those with credentials (never
// the credentials themselves).
func Hosts(servers []IceServer) []string {
	var out []string
	for _, s := range servers {
		for _, u := range s.URLs {
			m := iceURL.FindStringSubmatch(u)
			if m == nil {
				continue
			}
			h := m[iceURL.SubexpIndex("scheme")] + ":" + m[iceURL.SubexpIndex("host")]
			if p := m[iceURL.SubexpIndex("port")]; p != "" {
				h += ":" + p
			}
			if s.Username != nil || s.Credential != nil {
				h += " (with credentials)"
			}
			out = append(out, h)
		}
	}
	return out
}

// Pion converts the list for webrtc.Configuration.
func Pion(servers []IceServer) []webrtc.ICEServer {
	out := make([]webrtc.ICEServer, 0, len(servers))
	for _, s := range servers {
		is := webrtc.ICEServer{URLs: append([]string(nil), s.URLs...)}
		if s.Username != nil {
			is.Username = *s.Username
		}
		if s.Credential != nil {
			is.Credential = *s.Credential
		}
		out = append(out, is)
	}
	return out
}
