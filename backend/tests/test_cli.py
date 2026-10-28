import json
import wave
from pathlib import Path

import pytest

from app.lm import cli
from app.models import AnalysisOutput, CheckOutput
from tests.fakes import lm as fake

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def write_wav(path: Path, seconds: float = 1.0, rate: int = 16000, channels: int = 1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x01" * int(rate * seconds) * channels)


@pytest.fixture(autouse=True)
def _reset():
    fake.reset()
    yield
    fake.reset()


def test_read_wav_rejects_wrong_format(tmp_path):
    bad = tmp_path / "x.wav"
    write_wav(bad, rate=44100)
    with pytest.raises(SystemExit, match="16 kHz"):
        cli.read_wav_16k(bad)


def test_clips_for_orders_followup_clips(tmp_path):
    for name in ("rate-limiter-10.wav", "rate-limiter.wav", "rate-limiter-2.wav", "other.wav"):
        write_wav(tmp_path / name, seconds=0.1)
    clips = cli.clips_for(tmp_path, "rate-limiter")
    assert len(clips) == 3
    assert cli.clips_for(tmp_path, "missing") == []


async def test_run_interview_feeds_clips_and_silence(tmp_path):
    write_wav(tmp_path / "rate-limiter.wav")
    write_wav(tmp_path / "rate-limiter-2.wav")  # answer to a follow-up
    # q1: follow_up then move_on; q2..q5 have no clips -> silence -> move_on
    fake.push(CheckOutput(reason="r", relevant=True, action="follow_up", say="Which algorithm?"))
    fake.push(CheckOutput(reason="r", relevant=True, action="move_on", say=""))
    fake.push(AnalysisOutput(summary="ok"))
    result = await cli.run_interview(SAMPLES / "bank.json", SAMPLES / "rubric.json", tmp_path)
    report = result["report"]
    assert len(report["questions"]) == 5
    assert report["questions"][0]["status"] == "graded"
    assert report["questions"][0]["followups"] == ["Which algorithm?"]
    assert result["transcript"][0]["interviewer"].startswith("Hi, I'll be your interviewer")
    assert result["transcript"][-1]["interviewer"].endswith("I'll put your feedback together now.")
    assert report["analysis"]["summary"] == "ok"
    assert report["overall_score"] is not None
    steps = [t["step"] for t in result["timings"]]
    assert steps[-1] == "total wall" and "analyze" in steps and steps.count("grade") == 5


def test_main_prints_json_and_writes_out(tmp_path, capsys):
    write_wav(tmp_path / "rate-limiter.wav")
    out = tmp_path / "report.json"
    code = cli.main(
        [
            "run",
            "--bank",
            str(SAMPLES / "bank.json"),
            "--rubric",
            str(SAMPLES / "rubric.json"),
            "--clips",
            str(tmp_path),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    printed = json.loads(captured.out)
    assert printed == json.loads(out.read_text())
    assert "report" in printed and "transcript" in printed and "timings" in printed
    assert "total wall" in captured.err  # timing table on stderr


def test_main_rejects_missing_clips_dir(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(
            [
                "run",
                "--bank",
                str(SAMPLES / "bank.json"),
                "--rubric",
                str(SAMPLES / "rubric.json"),
                "--clips",
                str(tmp_path / "nope"),
            ]
        )
