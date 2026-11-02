package call

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

// KV is one member of a Msg.
type KV struct {
	K string
	V any
}

// Msg is a JSON event for the client with its keys in insertion order, as Python's dicts keep
// them: {"event": "say", "text": ..., "kind": ..., "redelivered": ...}.
type Msg []KV

// Ev builds a Msg: Ev("state", "state", "saying") is {"event":"state","state":"saying"}.
func Ev(event string, kv ...any) Msg {
	m := make(Msg, 0, 1+len(kv)/2)
	m = append(m, KV{"event", event})
	for i := 0; i+1 < len(kv); i += 2 {
		m = append(m, KV{kv[i].(string), kv[i+1]})
	}
	return m
}

// Event is the "event" member.
func (m Msg) Event() string {
	for _, kv := range m {
		if kv.K == "event" {
			s, _ := kv.V.(string)
			return s
		}
	}
	return ""
}

// Get returns a member's value.
func (m Msg) Get(k string) any {
	for _, kv := range m {
		if kv.K == k {
			return kv.V
		}
	}
	return nil
}

// MarshalJSON encodes the members in order, without HTML escaping (json.dumps doesn't).
func (m Msg) MarshalJSON() ([]byte, error) {
	var b bytes.Buffer
	b.WriteByte('{')
	for i, kv := range m {
		if i > 0 {
			b.WriteByte(',')
		}
		k, _ := json.Marshal(kv.K)
		b.Write(k)
		b.WriteByte(':')
		v, err := marshalNoEscape(kv.V)
		if err != nil {
			return nil, err
		}
		b.Write(v)
	}
	b.WriteByte('}')
	return b.Bytes(), nil
}

// Encode is JSON without HTML escaping (json.Marshal would escape <, > and & even in a
// MarshalJSON's output), as Python's json.dumps writes it.
func Encode(v any) ([]byte, error) { return marshalNoEscape(v) }

func marshalNoEscape(v any) ([]byte, error) {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	return bytes.TrimRight(b.Bytes(), "\n"), nil
}

// Repr renders the Msg as Python's dict repr, for the `[ws] → {...}` log line.
func (m Msg) Repr() string {
	var b strings.Builder
	b.WriteByte('{')
	for i, kv := range m {
		if i > 0 {
			b.WriteString(", ")
		}
		b.WriteString(pyRepr(kv.K))
		b.WriteString(": ")
		b.WriteString(pyRepr(kv.V))
	}
	b.WriteByte('}')
	return b.String()
}

// PyRepr renders a value as Python's repr (str, bool, None, numbers), for log lines.
func PyRepr(v any) string { return pyRepr(v) }

func pyRepr(v any) string {
	switch x := v.(type) {
	case nil:
		return "None"
	case bool:
		if x {
			return "True"
		}
		return "False"
	case string:
		return pyStr(x)
	case int:
		return strconv.Itoa(x)
	case int64:
		return strconv.FormatInt(x, 10)
	case float64:
		s := strconv.FormatFloat(x, 'f', -1, 64)
		if !strings.ContainsAny(s, ".eE") {
			s += ".0"
		}
		return s
	case Msg:
		return x.Repr()
	default:
		return fmt.Sprint(x)
	}
}

// pyStr is repr(str): single quotes unless the text holds a single quote and no double quote.
func pyStr(s string) string {
	q := byte('\'')
	if strings.Contains(s, "'") && !strings.Contains(s, `"`) {
		q = '"'
	}
	var b strings.Builder
	b.WriteByte(q)
	for _, r := range s {
		switch {
		case r == '\\':
			b.WriteString(`\\`)
		case r == rune(q):
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\r':
			b.WriteString(`\r`)
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte(q)
	return b.String()
}
