# Dev room check (manual)

1. `make dev-room` in one terminal. It prints `DEV_ROOM=1: /dev page and /ws/dev socket enabled`.
2. Open http://localhost:8000/dev in Chrome with headphones on. Click **Start interview**, allow the mic.
3. Expect, in order: `[event] {"event":"progress","position":1,"total":5}`, then the greeting plus question 1 plays,
   then `[sent] playback_done`. The server terminal shows `[ws]`, `[live]`, `[brain]`, `[lm]` lines interleaved.
4. Answer; after ~2 s of silence the next line plays and the counter advances (or a follow-up is asked).
5. Stay silent for `INACTIVITY_WARN_S` (default 60 s): the red banner appears and the interviewer asks if you're there;
   at `INACTIVITY_CANCEL_S` total the page shows `ended: CANCELLED`.
6. Finish all questions: `ended: COMPLETE` and the `[report]` JSON prints in the log panel.

Headless check with a fake microphone (no real mic needed, Live still real):

    google-chrome --use-fake-device-for-media-stream --use-fake-ui-for-media-stream \
      --use-file-for-fake-audio-capture=/path/to/answer.wav http://localhost:8000/dev
