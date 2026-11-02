package interview

import (
	"os"
	"strings"
)

func splitWords(s string) []string { return strings.Fields(s) }

func pyBool(v bool) string {
	if v {
		return "True"
	}
	return "False"
}

func fileExists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}
