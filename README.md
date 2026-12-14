# Local Video Evidence Toolkit

A small, offline-first tool for reviewing video in short intervals, recording observations, and producing an auditable behavioural timeline. It is an early reference implementation, not a trained sleep classifier or a medical device.

## What works

- Index local videos into ten-second intervals, including the shorter final interval.
- Identify duplicate source files by SHA-256 and resume without duplicating intervals.
- Review clips with sound in a local browser; save and revise labels.
- Import structured observations from other tools without deleting original results.
- Keep human corrections separate from machine observations.
- Generate an HTML report without source filenames, paths, or free-text notes.
- Reuse small, tested helpers for decoder timing, model-output parsing, camera-clock consistency and GPU discovery.

## Try it with no personal footage

Requires Python 3.10+ and existing FFmpeg/FFprobe (with H.264/AAC encoding support). Linux is the intended starting platform. No Python packages, network services, model weights or automatic downloads are needed for this demo.

From this folder, run:

```sh
python3 toolkit.py --work "$HOME/video-review-demo" demo
python3 toolkit.py --work "$HOME/video-review-demo" serve
```

Open the local address printed in the terminal. Play a synthetic test-pattern clip and choose a label. The report updates as you save. Use Ctrl+C to stop, then run the same serve command to resume. The test pattern contains no people, private recordings or real clock dates.

## Use your own recordings

Choose an input folder and a **private working folder outside this repository**. Only use footage you are authorised to process.

```sh
python3 toolkit.py --work "$HOME/private-video-review" index /path/to/recordings
python3 toolkit.py --work "$HOME/private-video-review" serve
```

Keep source recordings unchanged. Identical content is deduplicated. Do not mix modified versions of the same recording unless you want to count them separately. Indexing checks file content and reads reported media durations. Playback is an FFmpeg conversion for review; the source remains the authoritative evidence. Overlapping recordings are not deduplicated by clock time.

## Labels

| Label | Meaning |
|---|---|
| ACTIVE | Observed activity compatible with wakefulness; not clinical proof. |
| REST_COMPATIBLE | Observed rest-compatible behaviour; not proof of sleep. |
| UNKNOWN | Missing, conflicting or insufficient evidence. |

The tool intentionally does not convert missing detections into sleep or assign invented confidence probabilities. Human labels are annotations, not independently verified physiological truth.

## Import observations from local AI or other sensors

Run `python3 toolkit.py --work "$HOME/private-video-review" list` to obtain local segment IDs and offsets. Create a JSON Lines file using the contract in [docs/OBSERVATIONS.md](docs/OBSERVATIONS.md). Then run:

```sh
python3 toolkit.py --work "$HOME/private-video-review" import /path/to/observations.jsonl
```

No model is bundled or automatically run. External adapters must establish that their source, interval, target and configuration are correct. A new observation is preserved in the history. Conflicting latest observations produce UNKNOWN; human corrections take precedence.

## Test and inspect

```sh
python3 -m unittest discover -s tests -v
```

Optional: examine an existing llama.cpp executable's device listing:

```sh
python3 toolkit.py --work "$HOME/video-review-demo" devices /path/to/llama-server
```

Device discovery alone does not prove GPU inference. See [docs/ENGINEERING_LESSONS.md](docs/ENGINEERING_LESSONS.md) for proposed integration and validation practices.

## Privacy and release status

All data stays local in this starter. The review server binds to loopback, has a host check and a correction token, and is intended for one trusted local operator. It is not hardened for shared workstations or public hosting. No telemetry, external assets or automatic installations are included.

The working database, notes, clips, fingerprints, paths, and generated reports remain private by default. Even reports without names can reveal routines. Never publish your working folder. See [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md).

**Status:** experimental starter. Not an export of a private production pipeline. Automated camera registration, OCR extraction, model scheduling, calibrated confidence scoring and medical validation are not included. Camera-clock reconciliation is a tested helper, not wired into the report. No accuracy claims are made.

A public redistribution licence has not yet been selected. Before publishing, choose a licence you are authorised to apply to this code. No third-party model files or weights are distributed here.
