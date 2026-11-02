#!/usr/bin/env bash
# AMI-57: build the directory copied to the VM as ~/loadtest/ (run on your machine).
#   tests/load/stage.sh STAGE_DIR [GIT_REF] [VOICE_WAV]
# - the server side of the harness (server.py, fake_live.py, sampler.sh, vm_run.sh);
# - backend_tests/tests/fakes/lm.py, the fake LM (LM_FAKE=1 imports it; the image has no tests/),
#   taken from GIT_REF (default HEAD), which must be the commit the VM's image was built from;
# - samples/: the dev room's bank and rubric (the image has only app/), from GIT_REF too;
# - voice.wav, the interviewer's voice (default: a calibration clip).
# Every file is made world-readable: the container runs as a non-root user (BUGS.md #19).
set -euo pipefail
umask 022
STAGE=${1:?usage: stage.sh STAGE_DIR [GIT_REF] [VOICE_WAV]}
REF=${2:-HEAD}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
VOICE=${3:-$REPO/calibration/clips/challenge-strong.wav}

rm -rf "$STAGE"
mkdir -p "$STAGE/backend_tests/tests/fakes" "$STAGE/samples"
cp "$HERE"/server.py "$HERE"/fake_live.py "$HERE"/sampler.sh "$HERE"/vm_run.sh "$STAGE/"
for f in tests/__init__.py tests/fakes/__init__.py tests/fakes/lm.py; do
  git -C "$REPO" show "$REF:backend/$f" >"$STAGE/backend_tests/$f"
done
for f in general-bank-v2.json general-rubric.json; do # the dev room's content (DEV_BANK/RUBRIC)
  git -C "$REPO" show "$REF:backend/samples/$f" >"$STAGE/samples/$f"
done
cp "$VOICE" "$STAGE/voice.wav"
chmod -R a+rX "$STAGE"
chmod a+x "$STAGE"/*.sh "$STAGE"/server.py
echo "staged $(git -C "$REPO" rev-parse --short "$REF") into $STAGE:"
find "$STAGE" -type f | sed "s|$STAGE/|  |" | sort
