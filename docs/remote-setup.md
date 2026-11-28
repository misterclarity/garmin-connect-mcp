# Use your Garmin data in the Claude mobile app

This guide puts the Garmin Connect MCP server on a small always-on Linux machine (written
for an Oracle Cloud free-tier VM; a Linux PC at home works the same way) so you can ask
Claude about your stress, sleep, Body Battery and workouts from the **Claude app on Android
or iPhone**, as well as on claude.ai and Claude Desktop.

```
Garmin watch ──Bluetooth──▶ Garmin Connect app ──▶ Garmin cloud
                                                       │  official Personal API (read-only)
                                                       ▼
                              your VM: garmin-connect-mcp  ◀── Tailscale Funnel (HTTPS) ◀── Claude
```

Claude connects to the server from Anthropic's cloud, not from your phone. That is why
the server needs a public HTTPS address. Before Claude can read anything, you sign in
with GitHub, and only the GitHub accounts you list are let in.

**Time needed:** about 30 minutes. **Cost:** free (Garmin Personal API, Tailscale Personal
plan, GitHub, and your existing VM). The server uses about 100 MB of RAM.

**You need:** a Garmin Connect account your watch syncs to, a GitHub account, SSH access to
the VM, and a computer with a web browser for the one-time setup.

---

## 1. Create your Garmin Personal API key

1. On a computer, sign in to Garmin Connect and open
   <https://connect.garmin.com/app/settings/personalApiToken>.
2. Select **Create Key**, accept the terms, and choose an expiry period. One year means
   fewer renewals; Garmin emails you a week before it expires.
3. Select **Create** and copy the key. **Garmin shows it only once.** Keep it somewhere
   safe for the next step.

## 2. Install the server on the VM

SSH into the VM, then:

```bash
# git (Oracle Linux: dnf; Ubuntu: apt)
sudo dnf install -y git        # or: sudo apt-get install -y git

# uv, which also installs a suitable Python for you
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.local/bin/env

# The server itself
git clone https://github.com/misterclarity/garmin-connect-mcp.git ~/garmin-connect-mcp
cd ~/garmin-connect-mcp
uv sync --no-dev

# Save your Garmin key (input is hidden) and test it
.venv/bin/garmin-connect-mcp setup
```

`setup` should finish with `Connected to Garmin Connect. Account timezone: …`.

> If the repository is private, `git clone` asks for a GitHub username and token. Create a
> fine-grained token with read-only *Contents* access to this repository at
> <https://github.com/settings/tokens>.

## 3. Give the VM a public HTTPS address with Tailscale Funnel

Tailscale Funnel gives the VM an `https://….ts.net` address with a valid certificate. It
works over outbound connections, so you don't need to open firewall ports, edit Oracle's
security lists, or buy a domain.

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up                    # open the printed link and sign in (a free account is fine)
sudo tailscale funnel --bg 8000      # publish local port 8000 on https://<name>.ts.net
```

If `tailscale funnel` prints a link asking you to enable HTTPS certificates or Funnel for
your tailnet, open it, approve, and run the command again. `--bg` keeps Funnel running
across reboots.

Find your address:

```bash
tailscale funnel status
```

It looks like `https://instance-1.tail1234.ts.net`. This is your **public URL** in the
steps below.

## 4. Create a GitHub sign-in app

1. Open <https://github.com/settings/developers>, then **OAuth Apps** → **New OAuth App**.
2. Fill in:
   - **Application name:** `Garmin MCP` (any name)
   - **Homepage URL:** your public URL, e.g. `https://instance-1.tail1234.ts.net`
   - **Authorization callback URL:** your public URL + `/auth/callback`, e.g.
     `https://instance-1.tail1234.ts.net/auth/callback`
3. Select **Register application**. Copy the **Client ID**, then select **Generate a new
   client secret** and copy the secret.

## 5. Configure and test the server

On the VM:

```bash
cd ~/garmin-connect-mcp
cat > .env <<'EOF'
GARMIN_MCP_PUBLIC_URL=https://instance-1.tail1234.ts.net
GARMIN_MCP_GITHUB_CLIENT_ID=paste-client-id
GARMIN_MCP_GITHUB_CLIENT_SECRET=paste-client-secret
GARMIN_MCP_ALLOWED_GITHUB_USERS=your-github-username
EOF
chmod 600 .env
nano .env    # replace the placeholder values with yours
```

Start it once in the foreground to check it:

```bash
.venv/bin/garmin-connect-mcp serve
```

From your phone or computer, open `https://<your public URL>/health`. You should see
`{"status":"ok",…}`. Then stop the server with **Ctrl+C**.

## 6. Keep it running (systemd)

```bash
mkdir -p ~/.config/systemd/user
cp ~/garmin-connect-mcp/deploy/garmin-connect-mcp.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now garmin-connect-mcp
sudo loginctl enable-linger "$USER"     # start at boot and keep running after you log out

systemctl --user status garmin-connect-mcp
```

To watch the logs: `journalctl --user -u garmin-connect-mcp -f`.

## 7. Connect Claude

1. In a web browser (computer or phone), go to <https://claude.ai/customize/connectors>.
2. Select **+ Add** → **Add custom connector**.
3. Name: `Garmin`. URL: your public URL + `/mcp`, e.g.
   `https://instance-1.tail1234.ts.net/mcp`. Select **Continue**.
4. Keep the default sign-in settings and select **Add**, then **Connect** if it asks.
5. A page titled *Application Access Request* says Claude wants to access *Garmin Connect*,
   with the callback `https://claude.ai/api/mcp/auth_callback`. Select **Allow Access**.
6. Sign in to GitHub and **Authorize** the app you created in step 4.

The connector is tied to your Claude account, so the **Android app** has it too. In a
chat, tap **+** → **Connectors** and make sure **Garmin** is on. Then try:

- "How stressed was I this week, and what were my most stressful days?"
- "How did I sleep last night?"
- "Am I recovered enough for a hard workout today?"

Free Claude plans can add one custom connector; paid plans can add more.

---

## Maintenance

**Update the server:**

```bash
cd ~/garmin-connect-mcp && git pull && uv sync --no-dev
systemctl --user restart garmin-connect-mcp
```

**Renew the Garmin key** (when Garmin emails you, or if Claude reports the key was rejected):
create a new key as in step 1, then

```bash
cd ~/garmin-connect-mcp && .venv/bin/garmin-connect-mcp setup
systemctl --user restart garmin-connect-mcp
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Claude can't connect | Does `https://<public URL>/health` load? Run `tailscale funnel status` and `systemctl --user status garmin-connect-mcp`. The connector URL must end in `/mcp`. |
| GitHub sign-in works but Claude still isn't authorised | The logs say `Refused GitHub user …`: put that exact username in `GARMIN_MCP_ALLOWED_GITHUB_USERS` and restart. |
| GitHub shows "redirect_uri is not associated with this application" | The GitHub app's callback URL must be exactly your public URL + `/auth/callback`. |
| "Garmin rejected the Personal API key" | The key expired or was deleted: see *Renew the Garmin key*. |
| Today's numbers are missing or old | Data is only as fresh as the watch's last sync to the Garmin Connect app. |
| The service stops when you log out | Run `sudo loginctl enable-linger "$USER"`. |

## Security notes

- The server is read-only: it can't change anything in your Garmin account.
- The Garmin key stays on the VM, in a file only your user can read.
- Every request must carry a sign-in token for a GitHub account on your allowlist. The sign-in
  flow accepts only Claude's own callback address.
- Claude receives the data its tools return when you ask about it, as with any connector.
- For quick local experiments you can set `GARMIN_MCP_INSECURE_NO_AUTH=1` to skip sign-in.
  **Never** combine that with Tailscale Funnel or any public address: anyone who finds the
  URL could read your health data.
