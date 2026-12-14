# Local observation interchange (JSONL)

Each line contains exactly these fields:

```json
{"segment":1,"sensor":"example_sensor","config":"example-config-v1","label":"ACTIVE","note":"Synthetic example only","payload":{"example":true}}
```

- `segment`: integer ID from the current local database. Never reuse IDs across databases without checking recording and offsets.
- `sensor`: nonempty adapter name.
- `config`: nonempty configuration identifier; in a real adapter use a digest of the model version, preprocessing settings, and prompt.
- `label`: ACTIVE, REST_COMPATIBLE or UNKNOWN.
- `note`: local explanatory text.
- `payload`: JSON-compatible raw observations, including evidence provenance where applicable.

Exact duplicate imports are ignored. New records are appended. The latest observation for each sensor/configuration is used; different configurations can disagree, producing UNKNOWN. The latest human correction is always the effective annotation. Corrections never delete machine observations.

For privacy, no real payload examples are included. The HTML report omits raw payloads and notes. It contains local recording numbers and playback offsets, which can still be sensitive. Clock bounds helper accepts only consistent, neighbouring wall-clock anchors; it is not an OCR engine or a report integration.
