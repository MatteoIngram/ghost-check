# ghostcheck

**Know where every job application stands, including the ones that went silent.**

ghostcheck reads your Gmail (read-only, on your own machine), finds every application email, tracks each one through every stage — online test, HireVue, phone screen, interviews, assessment centre, Superday, offer — and uses a small statistical model to tell you when silence almost certainly means *no*.

![Dashboard](docs/dashboard.png)
<sub>Demo data; all companies are fictional.</sub>

- **Zero manual entry.** Applications are created from the emails themselves.
- **Every stage.** 10 ordered stages; an application only moves forward unless a company writes again.
- **Ghosting detection.** "Presumed rejected" is a probability, not an arbitrary day count.
- **Private by design.** Runs locally. Your mail never touches a ghostcheck server, because there isn't one. Only emails that pass a local job-related filter are sent to the Claude API for labelling, using your own API key.

## Quick start

```bash
pipx install git+https://github.com/<you>/ghostcheck     # or: pip install -e . from a clone
ghostcheck demo          # try it with fictional data first, no setup needed
```

Then, with your own inbox:

```bash
ghostcheck init          # stores your Anthropic API key and prints the Gmail setup steps
ghostcheck auth --client-secret ~/Downloads/client_secret_XXXX.json
ghostcheck serve         # opens http://127.0.0.1:8765 and syncs every 15 minutes
```

Requires Python 3.11+.

### Connecting Gmail (one-off, about 5 minutes)

ghostcheck uses *your own* Google Cloud OAuth client, so no third party ever gets access to your mailbox.

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project.
2. **APIs & Services → Library**: enable the **Gmail API**.
3. **OAuth consent screen**: choose *External*, add an app name and your email, and add yourself as a test user.
4. **Click "Publish app"** so the app is *In production*. You don't need Google's verification for personal use; you'll see an "unverified app" warning when you sign in, which is expected because the app is yours. (In *Testing* mode Google expires sign-ins every 7 days.)
5. **Credentials → Create credentials → OAuth client ID → Desktop app**, then download the JSON.
6. Run `ghostcheck auth --client-secret path/to/that.json`.

Scope requested: `gmail.readonly`. ghostcheck cannot send, delete or modify mail.

## Commands

| Command | What it does |
|---|---|
| `ghostcheck demo` | Dashboard with fictional sample data |
| `ghostcheck init` | Create `~/.ghostcheck`, save API key, show Gmail steps |
| `ghostcheck auth` | Connect Gmail (read-only) |
| `ghostcheck sync` | Fetch and classify new mail (first run: last 365 days) |
| `ghostcheck import-mbox FILE` | Backfill from a Google Takeout export |
| `ghostcheck serve` | Dashboard + background sync (`--no-background`, `--no-sync`) |
| `ghostcheck status` | Applications as a table in the terminal |
| `ghostcheck recompute` | Refit the silence model and refresh statuses |

Settings live in `~/.ghostcheck/config.toml` (`model`, `presume_threshold`, `min_confidence`, `sync_interval_minutes`, `initial_lookback_days`, `store_snippets`). Set `GHOSTCHECK_HOME` to use another folder.

## How it works

```
Gmail ─► server-side query ─► local prefilter ─► Claude (structured output) ─► match to application ─► state machine ─► silence model
```

1. **Server-side query.** Only mail from known applicant tracking systems (Workday, Greenhouse, Lever, Ashby, Oleeo/tal.net, SuccessFactors, HireVue…) or with application-related subjects is downloaded.
2. **Local prefilter.** A deterministic scorer (ATS domains, rejection and invitation phrasing, job-alert penalties) drops the rest before anything leaves your machine.
3. **Classification.** Claude labels each remaining email as `progress`, `status_update`, `rejection`, `offer`, `withdrawal` or `noise`, with the stage, company, role, requisition ID and a confidence. Output is forced through a JSON schema and validated again locally. Email text is treated as untrusted data.
4. **Entity resolution.** Gmail thread → requisition ID → normalised company plus fuzzy role similarity → company only. "J.P. Morgan" and "JPMorgan Chase & Co." resolve to the same company; two roles at one firm stay separate.
5. **State machine.** An application's state is always *re-derived* by folding its events in time order, so out-of-order imports, merges and manual edits never leave it inconsistent. Low-confidence or ambiguous emails go to a **Review** queue and don't change anything until you confirm them.

### The silence model

For each stage *s*, ghostcheck fits a **mixture cure model**:

- π = probability the company ever replies (1 − π is the ghosting rate)
- F(t) = log-normal distribution of reply times among companies that do reply

After *t* days without a reply:

$$P(\text{alive}\mid t)=\frac{\pi\,(1-F(t))}{\pi\,(1-F(t))+(1-\pi)}$$

When this falls below a threshold (default 10%) the application becomes **Presumed rejected**. If the company writes again, it reopens.

Parameters start from stage-level priors and are updated with *your own* history by MAP estimation. Replies are exact observations; applications still waiting are right-censored at their current silence. A Beta prior on π and a normal prior on the log-median keep small samples sensible. The **Silence model** page shows the fitted parameters next to the priors.

![Silence model](docs/silence-model.png)

## Privacy

- Everything is stored in one SQLite file in `~/.ghostcheck`. Full email bodies are not stored: only subject, sender and a 300-character snippet (`store_snippets = false` disables even that).
- Only emails that pass the local prefilter are sent to the Anthropic API, truncated to 4,000 characters.
- The dashboard binds to `127.0.0.1` and has no login. Don't expose it to a network.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Layout: `prefilter.py` (local filter), `classifier.py` (Claude), `matcher.py` (entity resolution), `tracker.py` (state machine and recompute), `survival.py` (silence model), `pipeline.py` (orchestration), `web/` (dashboard), `cli.py`.

## Roadmap

- Gmail push notifications instead of polling
- Recruiter-call and interview-date extraction from calendar invites
- Opt-in, anonymised contribution to a public **Ghosting Index** of firm response rates by stage

## Licence

AGPL-3.0-or-later. See `LICENSE`.
