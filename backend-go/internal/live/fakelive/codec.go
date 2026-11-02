package fakelive

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"

	"google.golang.org/genai"
)

// The client side of the wire costs what google.golang.org/genai v1.77.0 costs: these mirror
// Session.SendRealtimeInput, Session.send and Session.Receive (live.go) step by step, minus the
// socket. The SDK's converters are unexported; convert() rebuilds every map as they do (they
// copy known keys into new maps), so the per-message work is the same order. tests/load/
// fake_live.py does the same with the Python SDK's converters.

// deepMarshal is genai's: struct → JSON → map.
func deepMarshal(input any, out *map[string]any) error {
	b, err := json.Marshal(input)
	if err != nil {
		return fmt.Errorf("deepMarshal: unable to marshal input: %w", err)
	}
	if err := json.Unmarshal(b, out); err != nil {
		return fmt.Errorf("deepMarshal: unable to unmarshal input: %w", err)
	}
	return nil
}

// convert stands in for the *ToVertex / *FromVertex converters: a rebuilt copy of every map.
func convert(v any) any {
	switch x := v.(type) {
	case map[string]any:
		out := make(map[string]any, len(x))
		for k, val := range x {
			out[k] = convert(val)
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, val := range x {
			out[i] = convert(val)
		}
		return out
	default:
		return v
	}
}

// encodeRealtimeInput is Session.SendRealtimeInput's body.
func encodeRealtimeInput(in genai.LiveRealtimeInput) ([]byte, error) {
	m := map[string]any{}
	if err := deepMarshal(in, &m); err != nil {
		return nil, err
	}
	return json.Marshal(map[string]any{"realtimeInput": convert(m)})
}

// encodeClientMessage is Session.send's body (SendClientContent, SendToolResponse).
func encodeClientMessage(msg *genai.LiveClientMessage) ([]byte, error) {
	m := map[string]any{}
	if err := deepMarshal(msg, &m); err != nil {
		return nil, err
	}
	return json.Marshal(convert(m))
}

// encodeSetup is Live.Connect's setup message.
func encodeSetup(model string, cfg *genai.LiveConnectConfig) ([]byte, error) {
	m := map[string]any{}
	if err := deepMarshal(map[string]any{"model": model, "config": cfg}, &m); err != nil {
		return nil, err
	}
	body := convert(m).(map[string]any)
	delete(body, "config")
	body["setup"] = m["config"]
	return json.Marshal(body)
}

// decodeServerMessage is Session.Receive's body: JSON → map → converter → mapToStruct (JSON
// encode, then decode into LiveServerMessage, which base64-decodes the audio).
func decodeServerMessage(raw []byte) (*genai.LiveServerMessage, error) {
	m := map[string]any{}
	if err := json.Unmarshal(raw, &m); err != nil {
		return nil, fmt.Errorf("invalid message format: %w", err)
	}
	if m["error"] != nil {
		return nil, errors.New("received error in response")
	}
	conv := convert(m).(map[string]any)
	var b bytes.Buffer
	if err := json.NewEncoder(&b).Encode(conv); err != nil {
		return nil, err
	}
	out := new(genai.LiveServerMessage)
	if err := json.Unmarshal(b.Bytes(), out); err != nil {
		return nil, err
	}
	return out, nil
}

// marshalString is a JSON string literal.
func marshalString(t string) (string, error) {
	b, err := json.Marshal(t)
	return string(b), err
}
