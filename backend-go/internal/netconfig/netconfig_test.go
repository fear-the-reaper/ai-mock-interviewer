package netconfig

import (
	"strings"
	"testing"
)

// Test values are obviously fake and short (CLAUDE.md rule 1).
func TestEmptyMeansGoogleSTUNInProductionAndNoneLocally(t *testing.T) {
	prod, err := ParseIceServers("", true)
	if err != nil || len(prod) != 1 || prod[0].URLs[0] != GoogleSTUN {
		t.Fatalf("production default: %v %v", prod, err)
	}
	local, err := ParseIceServers("  ", false)
	if err != nil || len(local) != 0 {
		t.Fatalf("local default: %v %v", local, err)
	}
}

func TestParsesStunAndTurn(t *testing.T) {
	raw := `[{"urls":"stun:stun.l.google.com:19302"},
	        {"urls":["turn:turn.example.com:3478?transport=udp","turns:turn.example.com:5349"],
	         "username":"u","credential":"fake-cred"}]`
	got, err := ParseIceServers(raw, false)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || len(got[1].URLs) != 2 || *got[1].Username != "u" {
		t.Fatalf("parsed %+v", got)
	}
	hosts := Hosts(got)
	want := []string{"stun:stun.l.google.com:19302", "turn:turn.example.com:3478 (with credentials)",
		"turns:turn.example.com:5349 (with credentials)"}
	if strings.Join(hosts, "|") != strings.Join(want, "|") {
		t.Fatalf("hosts %v", hosts)
	}
	p := Pion(got)
	if p[1].Username != "u" || p[1].Credential != "fake-cred" {
		t.Fatalf("pion %+v", p)
	}
}

func TestErrorsNameTheFieldNeverTheValue(t *testing.T) {
	tests := []struct {
		name, raw, want string
	}{
		{"not JSON", `not json`, "not valid JSON"},
		{"not a list", `{"urls":"stun:x"}`, "must be a JSON list"},
		{"not an object", `["stun:x"]`, "must be an object"},
		{"no urls", `[{"urls":[]}]`, "ICE_SERVERS[0]: urls"},
		{"a url that isn't a string", `[{"urls":[3]}]`, "ICE_SERVERS[0]: urls"},
		{"not stun or turn", `[{"urls":"http://x"}]`, "ICE_SERVERS[0]: urls"},
		{"stun with a transport", `[{"urls":"stun:x?transport=udp"}]`, "takes no ?transport="},
		{"turn without a credential", `[{"urls":"turn:x","username":"u"}]`, "needs username and credential"},
		{"a credential that isn't a string", `[{"urls":"stun:x","credential":5}]`, "credential: input should be a valid string"},
		{"an extra field", `[{"urls":"stun:x","extra":"secret-ish"}]`, "extra: extra inputs are not permitted"},
		{"the second server", `[{"urls":"stun:x"},{"urls":"bad"}]`, "ICE_SERVERS[1]"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			_, err := ParseIceServers(tt.raw, false)
			if err == nil || !strings.Contains(err.Error(), tt.want) {
				t.Fatalf("err=%v, want %q", err, tt.want)
			}
			if strings.Contains(err.Error(), "secret-ish") {
				t.Fatalf("the error echoes a value: %v", err)
			}
		})
	}
}

// Whatever ICE_SERVERS holds, parsing never panics, and a list that parses converts and logs.
func FuzzParseIceServers(f *testing.F) {
	f.Add(`[{"urls":"stun:stun.l.google.com:19302"}]`)
	f.Add(`[{"urls":["turn:t.example.com:3478?transport=tcp"],"username":"u","credential":"c"}]`)
	f.Add(`[{"urls":[]}]`)
	f.Fuzz(func(t *testing.T, raw string) {
		servers, err := ParseIceServers(raw, true)
		if err != nil {
			return
		}
		if len(Pion(servers)) != len(servers) {
			t.Fatal("Pion drops servers")
		}
		for _, h := range Hosts(servers) {
			if !strings.HasPrefix(h, "stun:") && !strings.HasPrefix(h, "turn") {
				t.Fatalf("host %q", h)
			}
		}
	})
}
