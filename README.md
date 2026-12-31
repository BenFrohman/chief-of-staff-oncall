# chief-of-staff-oncall

[![CI](https://github.com/BenFrohman/chief-of-staff-oncall/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/BenFrohman/chief-of-staff-oncall/actions/workflows/ci.yml) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25849002.svg)](https://doi.org/10.5281/zenodo.25849002)

On-call notification triage and escalation for a Grok Bot agent acting as a chief of staff. Incoming items are sorted into four tiers, duplicates are collapsed, related items are bundled into one ask, and only the items that need the owner are escalated by phone or text.

Author: Benjamin Frohman ([ORCID 0009-0006-7068-3718](https://orcid.org/0009-0006-7068-3718))

## Tiers

| Tier | Meaning | Delivery |
| --- | --- | --- |
| P0 CALL | Needs a decision or action within about an hour, blocks work, puts money or security at risk, or has a deadline today | Voice call. If unanswered or answered by voicemail, leave a voicemail with the same script, then send an SMS with the same content |
| P1 TEXT | Needed today, but not within the hour | SMS only |
| P2 DIGEST | Worth knowing, no same-day action | Batched into one digest at 8 AM and 6 PM Central |
| P3 LOG | Record only | Written to the queue, never sent |

Volume alone never raises a tier. A burst of low-priority messages stays low priority.

## P0/P1 script

Every call, voicemail and text uses the same script:

1. One-sentence headline
2. What is needed from the owner
3. The options
4. The deadline
5. What happens if nothing is done

The script must fit under 45 seconds spoken. The check allows at most 110 words, which is about 44 seconds at 150 words per minute. `cos check-script` enforces it, and `cos escalate` refuses to send a longer script.

## Quiet hours

From 10 PM to 7 AM in `TZ_NAME` (default `America/Chicago`), everything is held except a P0 that is security or money. During quiet hours, a P0 security or money escalation bundles only other P0 security or money items; the rest stay held. Held items are released at 7 AM with `cos release-held`.

## Setup

Requires Python 3.11 or newer.

```bash
git clone https://github.com/BenFrohman/chief-of-staff-oncall.git
cd chief-of-staff-oncall
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

Copy the example environment file and fill it in locally. Do not commit `.env`. The CLI does not read `.env` itself, so export its variables in each shell (bash or zsh) before running `cos`:

```bash
cp .env.example .env
# fill in .env, then:
set -a; source .env; set +a
```

### Environment variables

| Variable | Purpose |
| --- | --- |
| `TWILIO_ACCOUNT_SID` | Twilio account SID |
| `TWILIO_AUTH_TOKEN` | Twilio auth token |
| `TWILIO_FROM_NUMBER` | Twilio number that places calls and sends texts, in E.164 format |
| `ONCALL_TO_NUMBER` | The owner's phone number, in E.164 format |
| `QUEUE_PATH` | JSONL queue file. Defaults to `./queue.jsonl` |
| `TZ_NAME` | Timezone for quiet hours. Defaults to `America/Chicago` |

Credentials are read only from the environment. If any Twilio credential is missing, escalation runs as a dry run.

To store the queue elsewhere, set `QUEUE_PATH`:

```bash
export QUEUE_PATH="$HOME/.cos-oncall/queue.jsonl"
```

That path is an example. Set `QUEUE_PATH` to wherever your own queue lives. The code does not hardcode it.

### Twilio setup

1. Create a Twilio account and buy a voice- and SMS-capable phone number.
2. Put the account SID, auth token, Twilio number and the owner's number in the environment variables above.
3. Trial accounts can call and text only verified numbers, and they prepend a trial notice to messages. Upgrade the account before relying on it for on-call.
4. Run a dry run first: `cos escalate <id> --dry-run`.

The voice call sends TwiML `<Say>` with the script and sets `MachineDetection=DetectMessageEnd`, so a voicemail greeting finishes before the script is spoken. A call counts as unanswered when its status is `no-answer`, `busy`, `failed` or `canceled`, or when answering-machine detection reports a machine or fax. After an unanswered call, the service places one more call with the same detection so the voicemail can be left, then sends the SMS.

The service checks a call every 2 seconds for up to 180 seconds, stopping as soon as the call reaches a final status. If there is still no final status, the call is not treated as answered: the service sends the SMS and returns `call_timeout_and_sms`.

## CLI

```bash
cos triage examples/p0-security.json
cos escalate <id> --dry-run
cos digest
cos check-script "Headline. Needed from you: decide. Options: yes or no. Deadline: today. If you do nothing: it waits."
cos release-held
```

- `cos triage <json>` accepts a JSON object, a path to a JSON file, or `-` for stdin. It classifies or validates the tier, drops duplicates, links items that share a `bundle_key`, and appends the item to the queue.
- `cos escalate <id>` calls or texts according to the tier, unless quiet hours hold it. `--dry-run` prints the planned call or text and does not contact Twilio. Dry run is also the default when credentials are missing.
- `cos digest` prints open P2 items, grouping a shared `bundle_key`, and marks them digested. `--peek` prints without marking.
- `cos check-script <text>` reports the word count and estimated spoken seconds.
- `cos release-held` escalates items that quiet hours held, once it is 7 AM or later.

### Triage input

```json
{
  "source": "email",
  "summary": "One-sentence headline",
  "ask": "What the owner needs to do",
  "options": ["Option A", "Option B"],
  "deadline": "today 3 PM",
  "if_nothing": "What happens if the owner does nothing",
  "tier": "P1",
  "needed_today": true,
  "security_at_risk": false,
  "money_at_risk": false,
  "blocks_work": false,
  "needs_within_hour": false,
  "deadline_today": false,
  "log_only": false,
  "category": "general",
  "dedupe_key": "optional stable key",
  "bundle_key": "optional group key"
}
```

If `tier` is omitted, the signals decide it. `category` is one of `security`, `money`, `work`, `deadline`, or `general`, and it controls the quiet-hours exception.

### Queue record

Each line is a JSON object with `id`, `received_at`, `source`, `tier`, `summary`, `ask`, `options`, `deadline`, `if_nothing` and `digested`, plus status fields used for holding, dedupe and bundling.

## Twice-daily digest

Schedule `cos digest` at 8 AM and 6 PM in `America/Chicago`, and `cos release-held` at 7 AM. Example cron entries, with the environment loaded by the scheduler:

```cron
0 7 * * *  cd /path/to/chief-of-staff-oncall && cos release-held
0 8 * * *  cd /path/to/chief-of-staff-oncall && cos digest
0 18 * * * cd /path/to/chief-of-staff-oncall && cos digest
```

A Grok Bot routine can run the same commands on that schedule.

## How a Grok Bot agent uses it

1. When an item arrives, the agent decides the tier with the rubric in [`skills/chief-of-staff-triage/SKILL.md`](skills/chief-of-staff-triage/SKILL.md).
2. It runs `cos triage` with the item as JSON.
3. For P0 or P1, it writes the script, checks it with `cos check-script`, and runs `cos escalate <id>`.
4. For P2, it leaves the item for the next digest. For P3, it leaves the log entry alone.
5. It contacts only the owner. It does not email or message anyone else on the owner's behalf.

## Secret scanning

- `.gitleaks.toml` extends the default gitleaks rules.
- `.githooks/pre-commit` runs gitleaks on staged changes. Enable it with `git config core.hooksPath .githooks`, or use `pre-commit install` with `.pre-commit-config.yaml`.
- `.github/workflows/ci.yml` runs pytest on Python 3.11, 3.12 and 3.13 and scans the full git history with gitleaks.

## Clone the bot

[`docs/bot-template.md`](docs/bot-template.md) describes the bot profile, triage rules and contact limits so someone else can recreate the agent and point it at this tool.

## Citing

If you use this software, please cite version 0.1.0 by Benjamin Frohman. See [`CITATION.cff`](CITATION.cff) for machine-readable citation metadata.

Zenodo DOI: [10.5281/zenodo.25849002](https://doi.org/10.5281/zenodo.25849002) (concept DOI for all versions).

Version v0.1.0 is archived at [10.5281/zenodo.25849003](https://doi.org/10.5281/zenodo.25849003).

Paper: CC BY 4.0 (Zenodo); code: MIT (this repository).

```bibtex
@software{frohman_chief_of_staff_oncall_2026,
  author  = {Frohman, Benjamin},
  title   = {chief-of-staff-oncall},
  year    = {2026},
  url     = {https://github.com/BenFrohman/chief-of-staff-oncall},
  doi     = {10.5281/zenodo.25849002},
  license = {MIT}
}
```

## Security

To report a vulnerability, see [`SECURITY.md`](SECURITY.md).

## License

MIT. See [`LICENSE`](LICENSE).
