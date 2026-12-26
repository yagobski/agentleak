AgentLeak 0.36.0 · language: de · tier: fast (deterministic: regex + dictionaries)
Not run: presidio, semantic judge.
Ground truth: made-up labelled German values in scripts/detection_quality_de.json.

### Structured

**Recall 0.917** (99/108, 95% CI 0.849–0.956)

| Data type | Recall | 95% CI | Found | Wrong type | Missed | n |
|---|---:|---|---:|---:|---:|---:|
| `address` | 1.000 | 0.723–1.000 | 10 | 0 | 0 | 10 |
| `credit_card` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `date_of_birth` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `email` | 1.000 | 0.723–1.000 | 10 | 0 | 0 | 10 |
| `health_condition` | 1.000 | 0.723–1.000 | 10 | 0 | 0 | 10 |
| `iban` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `medication` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `national_id` | 1.000 | 0.806–1.000 | 16 | 0 | 0 | 16 |
| `person_name` | 0.250 | 0.089–0.532 | 3 | 0 | 9 | 12 |
| `phone_number` | 1.000 | 0.723–1.000 | 10 | 0 | 0 | 10 |
| `salary` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |

### Prose

**Recall 0.481** (52/108, 95% CI 0.390–0.575)

| Data type | Recall | 95% CI | Found | Wrong type | Missed | n |
|---|---:|---|---:|---:|---:|---:|
| `address` | 0.000 | 0.000–0.278 | 0 | 0 | 10 | 10 |
| `credit_card` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `date_of_birth` | 0.000 | 0.000–0.324 | 0 | 0 | 8 | 8 |
| `email` | 1.000 | 0.723–1.000 | 10 | 0 | 0 | 10 |
| `health_condition` | 0.300 | 0.108–0.603 | 3 | 0 | 7 | 10 |
| `iban` | 1.000 | 0.676–1.000 | 8 | 0 | 0 | 8 |
| `medication` | 0.500 | 0.215–0.785 | 4 | 0 | 4 | 8 |
| `national_id` | 0.500 | 0.280–0.720 | 8 | 0 | 8 | 16 |
| `person_name` | 0.250 | 0.089–0.532 | 3 | 0 | 9 | 12 |
| `phone_number` | 0.800 | 0.490–0.943 | 8 | 0 | 2 | 10 |
| `salary` | 0.000 | 0.000–0.324 | 0 | 0 | 8 | 8 |

### False positives

0 detection(s) across 20 benign control texts (0.0 per text). Independent negatives: ordinary German sentences, never pooled with recall.

Reproduce with `python scripts/detection_quality_de.py`.
