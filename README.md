# Garmin Connect MCP Server

![Garmin Connect MCP Server](docs/heading.png)

An MCP server that lets Claude read your Garmin health and fitness data (stress, Body Battery,
sleep, HRV, heart rate, SpO2, activities and more) through **Garmin's official
[Personal API](https://developer.garmin.com/gc-developer-program/personal/)**.

- **Official and read-only.** It uses a Personal API key you create in Garmin Connect. Your
  Garmin password isn't needed, there are no MFA prompts, and it can't change anything in your
  account.
- **Works on your phone.** Run it as a remote server and use it from the Claude Android/iOS
  apps, claude.ai and Claude Desktop, protected by GitHub sign-in limited to your account.
- **Also runs locally** for Claude Desktop and Claude Code.

[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)

## How it works

```
Garmin watch ─▶ Garmin Connect app ─▶ Garmin cloud ─▶ Personal API ─▶ this server ─▶ Claude
```

The server never talks to the watch. It reads what your watch has synced to Garmin Connect,
so data is as current as the last sync.

## Setup

### 1. Get a Garmin Personal API key

Sign in at <https://connect.garmin.com/app/settings/personalApiToken>, select **Create Key**,
accept the terms, pick an expiry, and copy the key (it is shown only once).

### 2a. Claude mobile, web and Desktop (remote server)

Follow **[docs/remote-setup.md](docs/remote-setup.md)**. It walks through installing on a
small Linux VM (such as an Oracle Cloud free-tier instance), getting a free HTTPS address with
Tailscale Funnel, GitHub sign-in, and adding the connector in Claude.

### 2b. Claude Desktop or Claude Code on your computer (local)

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/misterclarity/garmin-connect-mcp.git
cd garmin-connect-mcp
uv sync --no-dev
uv run garmin-connect-mcp setup     # paste your key; it is saved to ~/.config/garmin/
```

Claude Desktop: Settings → Developer → Edit Config, then add the following (use the
absolute path to your clone):

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/garmin-connect-mcp", "garmin-connect-mcp"]
    }
  }
}
```

Fully quit and reopen Claude Desktop. For Claude Code:
`claude mcp add garmin -- uv run --directory /ABSOLUTE/PATH/TO/garmin-connect-mcp garmin-connect-mcp`.

## What you can ask

- "How stressed was I this week, and which days were worst?"
- "Why was my Body Battery so low yesterday?"
- "How did I sleep last night, and how does it compare to my average?"
- "Is my HRV trending down?"
- "Am I recovered enough for a hard workout today?"
- "Summarise my runs this month."

## Tools

| Tool | What it returns |
| --- | --- |
| `get_daily_health` | One day: stress (average, max, minutes per level), Body Battery (range, charged/drained, events), resting HR, steps, intensity minutes, calories, SpO2, respiration, hydration |
| `get_health_trends` | One row per day for up to a year: stress, high-stress minutes, Body Battery range, resting HR, steps, respiration, SpO2 |
| `get_stress` | Daily stress level and minutes in high/medium/low/rest, with most and least stressful days |
| `get_body_battery` | Body Battery per day: charged, drained, lowest/highest per time block, and what drained or charged it |
| `get_heart_rate` | Resting/min/max heart rate and an hour-by-hour profile for one day |
| `get_spo2` | Blood oxygen: daily, sleep and 7-day averages, lowest and latest |
| `get_sleep` | One night: stages, sleep score and components, feedback, sleep stress, HR, SpO2, respiration, sleep need |
| `get_sleep_trends` | One row per night with period averages |
| `get_hrv` | Overnight HRV, weekly average, status and personal baseline per night |
| `list_activities` | Workouts with duration, distance, HR, training effect/load, average stress and Body Battery change |
| `get_activity` | Full detail and splits for one activity |
| `get_fitness` | VO2 max changes over time and Fitness Age |
| `get_weight` | Weight and body composition with period averages |
| `get_profile` | Account settings (timezone, units) and heart rate zones |
| `get_menstrual_cycle` | Cycle day, phase and predictions |

Prompts: `stress_report`, `recovery_check`, `sleep_quality_report`, `health_summary`,
`training_review`. Resource: `garmin://health/today`.

Dates are interpreted in your Garmin account's timezone, so "today" is your today even when the
server runs in UTC. Long ranges are split into the per-request limits Garmin sets (for example
28 days for stress).

### What the Personal API does not provide

Minute-by-minute stress readings (daily stress figures and Body Battery per time block are
available), Training Readiness and Training Status, badges and challenges, gear, devices, and
any write access (logging weight, uploading workouts). These were available in version 1.x,
which used Garmin's unofficial web API and stopped working reliably after Garmin changed its
login in 2026.

## Configuration

Settings are environment variables, also read from a `.env` file in the working directory
(see [`.env.example`](.env.example)).

| Variable | Purpose |
| --- | --- |
| `GARMIN_PERSONAL_API_KEY` | Your Personal API key. Optional if saved with `garmin-connect-mcp setup` (stored in `~/.config/garmin/connect-personal-api-key`, the same place as Garmin's own client). |
| `GARMIN_PERSONAL_API_KEY_FILE` | Read the key from a different file. |
| `GARMIN_TIMEZONE` | Override the timezone (IANA name, e.g. `Europe/Berlin`). |
| `GARMIN_PERSONAL_API_BASE_URL` | `https://personal.connectapi.garmin.cn` for accounts registered in China. |
| `GARMIN_MCP_PUBLIC_URL` | Remote mode: the server's public HTTPS address. |
| `GARMIN_MCP_GITHUB_CLIENT_ID`, `GARMIN_MCP_GITHUB_CLIENT_SECRET` | Remote mode: GitHub OAuth app used for sign-in. |
| `GARMIN_MCP_ALLOWED_GITHUB_USERS` | Remote mode: comma-separated GitHub usernames allowed in. |
| `GARMIN_MCP_HOST`, `GARMIN_MCP_PORT` | Remote mode: listen address (default `127.0.0.1:8000`). |
| `GARMIN_MCP_ALLOWED_REDIRECT_URIS` | Remote mode: OAuth callback addresses allowed to sign in (default: Claude's). |
| `GARMIN_MCP_JWT_SIGNING_KEY` | Remote mode: optional key for signing Claude's access tokens (defaults to one derived from the GitHub secret). |
| `GARMIN_MCP_INSECURE_NO_AUTH` | Remote mode: `1` disables sign-in. Local testing only; never with a public address. |

Commands:

```
garmin-connect-mcp          # stdio server (Claude Desktop / Claude Code)
garmin-connect-mcp serve    # HTTP server for remote use, at <public URL>/mcp
garmin-connect-mcp setup    # save and test your Personal API key
garmin-connect-mcp check    # test the configured key
```

## Development

```bash
make deps          # install dependencies
make can-release   # lint, type-check and test (what CI runs)
make help          # all targets
```

Tests exercise the server through a real MCP client, with Garmin's and GitHub's HTTP APIs
replaced by in-process fakes.

## License

MIT License, see [LICENSE](LICENSE).

## Disclaimer

This project is not affiliated with, endorsed by, or sponsored by Garmin Ltd. or its
affiliates. Garmin, Garmin Connect, Body Battery and related names are trademarks of Garmin
Ltd. or its subsidiaries.
