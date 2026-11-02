// Package samples embeds the dev room's interview content (a copy of
// backend/samples/general-bank-v2.json), so the binary runs from any directory.
package samples

import _ "embed"

// GeneralBankV2 is the dev room's default bank: an intro, four questions, a closing and
// spoken feedback.
//
//go:embed general-bank-v2.json
var GeneralBankV2 []byte
