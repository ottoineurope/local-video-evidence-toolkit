# Engineering lessons and proposed architecture

These are general lessons from iterative local video-analysis development, not a clinical research paper. No private recordings, reference labels, results, dates or personal examples are supplied.

## Keep the layers separate

1. Inventory recordings; hash original bytes; record timestamps and coverage.
2. Use inexpensive deterministic movement and audio measurements before expensive visual inference.
3. Apply target-region checks; camera movement and another person's activity can invalidate attribution. Confirm the region again if alignment is uncertain.
4. Use model observations to describe behaviour, not to declare physiological sleep.
5. Combine evidence explicitly; preserve disagreements and missing values. Do not count a repeated answer from the same model as independent corroboration.
6. Keep an append-only observation history and human correction history. Regenerate reports from stored facts, not from newly invented model descriptions.

## Failure modes worth testing

| Failure | Safeguard |
|---|---|
| A runtime silently executes on CPU | Inspect device enumeration, explicitly select the intended GPU, confirm offloaded layers and process-specific memory/activity during a real inference. Device listing or memory growth alone is not sufficient. |
| A vision model gives a plausible answer without seeing the image | Use independent synthetic image challenges with changed colours/shapes; check actual image bytes and response completion. |
| Reasoning text repeats the final fields | Parse only a balanced final answer; reject duplicate or missing fields and truncated answers. Keep raw output. |
| A valid decoder interval ends milliseconds beyond the audio | Clamp only small rounding differences; reject substantial overruns and retain raw boundaries. |
| Camera OCR disagrees across nearby frames | Compare observed clock offsets across a recording. Reject conflicts, identify estimates, and leave unsupported clock time unavailable. |
| A camera changes position | Re-establish target regions. Do not assume that fixed image coordinates identify a person. |
| A model detects a phone, voice or movement | Distinguish playback from vocalisation, device presence from manipulation, other-person motion from target activity. None independently proves continuous wakefulness. |
| Low light makes a person hard to see | Preserve UNKNOWN. Contrast enhancement can amplify noise; require measured benefit before adopting it. |
| A reporting error occurs after hours of inference | Save each expensive result first. Regenerate reports from checkpoints without model reruns. |

## Practical extension roadmap

- A manifest-driven job queue with stable source and model-configuration fingerprints.
- Adapter interface for motion, voice activity, pose, transcription, and vision-language observations.
- Synthetic capability gates before running private media through a model.
- OCR on original clock crops with timestamps, checked consistency, and uncertainty flags.
- Episode grouping for faster review, while preserving original short intervals.
- Independent validation on held-out recordings, including negative and hard-to-see examples. Report recall, precision, coverage and uncertainty separately.

Do not advertise a sleep detection accuracy percentage unless the reference standard, sampling scheme, data split and scoring rules support the claim. Quiet wakefulness can be indistinguishable from sleep on ordinary CCTV.
