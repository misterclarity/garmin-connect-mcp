# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - 2026-11-28

### Changed

- Read data through Garmin's official Connect Personal API with a user-created API key,
  replacing the unofficial web API and password login
- Rebuilt the tools around the Personal API: daily health, health trends, stress, Body Battery,
  heart rate, SpO2, sleep, sleep trends, HRV, activities, fitness (VO2 max, Fitness Age),
  weight, profile and menstrual cycle
- Resolve "today" in the Garmin account's timezone and split long date ranges into
  Garmin's per-request limits
- Replace the `auth` command with `setup` (save and test the API key) and add `check`

### Added

- `serve` command: Streamable HTTP server for Claude connectors on mobile, web and Desktop,
  protected by GitHub OAuth sign-in limited to an allowlist of GitHub users
- Deployment guide for a small Linux VM with Tailscale Funnel and a systemd user service

### Removed

- Tools that the Personal API cannot support: training readiness/status, challenges and
  badges, gear, devices, workouts management, activity social data, and all write operations

## [1.0.1] - 2026-05-19

### Changed

- Document published `uvx garmin-connect-mcp` usage as the primary setup path
- Simplify Claude Desktop configuration for published `uvx` usage
- Store interactive setup credentials in `~/.garminconnect.env` by default

## [1.0.0] - 2026-05-19

### Added

- Initial Garmin Connect MCP server release
- Garmin Connect activity, health, training, profile, device, gear, weight, workout, and women's health tools
- MCP resources for athlete profile, training readiness, and daily health context
- MCP prompts for training analysis, sleep quality, readiness checks, activity analysis, run comparison, and health summaries
- `garmin-connect-mcp` server entrypoint
- `garmin-connect-mcp auth` interactive authentication setup with MFA token persistence
- Docker image support via GitHub Container Registry

[2.0.0]: https://github.com/misterclarity/garmin-connect-mcp/compare/v1.0.1...v2.0.0
[1.0.1]: https://github.com/eddmann/garmin-connect-mcp/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/eddmann/garmin-connect-mcp/releases/tag/v1.0.0
