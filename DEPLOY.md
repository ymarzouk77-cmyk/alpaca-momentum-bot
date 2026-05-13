# Deploying alpaca-momentum-bot to a VPS

End-to-end: fresh Ubuntu 22.04 droplet → running bot in ~30-45 minutes.

All commands below are single-line, paste-safe (no inline `#` comments that zsh
won't strip). Every step has a verification at the end so you know it worked.

---

## What you'll set up

- A `$4/mo` Ubuntu 22.04 server on DigitalOcean (or any equivalent VPS)
- A non-root `mybot` user the bot runs as
- The repo cloned into `/home/mybot/alpaca-momentum-bot`
- Python 3.11+ + uv managing dependencies (same as on your Mac)
- A `systemd` service that keeps `mybot run` alive 24/7 and restarts it on failure
- `logrotate` rotating log files daily, keeping 30 days of compressed history
- A firewall allowing only SSH

---

## Phase 0 — Prerequisites (do these on your Mac)

### 0a. Push your repo to GitHub (5 min)

The deploy doc assumes the server clones the code from GitHub. Public repo is
fine — the repo contains no secrets (your `.env` is gitignored).

```bash
cd ~/projects/alpaca-momentum-bot
gh repo create alpaca-momentum-bot --public --source=. --remote=origin --push
```

If you don't have `gh` installed, create the repo manually at
[github.com/new](https://github.com/new), then:

```bash
git remote add origin https://github.com/YOUR_USERNAME/alpaca-momentum-bot.git
git branch -M main
git push -u origin main
```

Verify by visiting the repo page in a browser. You should see all your files.

### 0b. Generate an SSH key if you don't already have one (2 min)

```bash
ls ~/.ssh/id_ed25519.pub
```

If that prints the file, skip ahead. If it says "No such file":

```bash
ssh-keygen -t ed25519 -C "your_email@example.com"
```

Press Enter through all the prompts (default location, no passphrase is fine
for this purpose). Then:

```bash
cat ~/.ssh/id_ed25519.pub
```

Copy the entire output (one long line starting with `ssh-ed25519`). You'll
paste it into DigitalOcean in the next step.

### 0c. Create a DigitalOcean account and add your SSH key (5 min)

1. Sign up at [digitalocean.com](https://www.digitalocean.com) (they often
   give new accounts $200 in free credit — pick that up if available)
2. Settings → Security → Add SSH Key → paste the key from step 0b
3. Give it a name like "macbook"

---

## Phase 1 — Spin up the droplet (5 min)

1. DigitalOcean console → Droplets → Create Droplet
2. Region: pick the one closest to you (or NYC, doesn't matter much)
3. Image: Ubuntu **22.04 (LTS) x64**
4. Droplet Type: Basic
5. CPU options: Regular with SSD, **$4/mo** (1 GB / 1 CPU / 25 GB SSD)
6. Authentication: SSH key (select the key you uploaded in 0c)
7. Hostname: `alpaca-bot`
8. Create Droplet

Wait ~30 seconds for it to provision. Copy the droplet's IPv4 address from the
console — you'll use it in every step below as `<IP>`.

---

## Phase 2 — Initial server setup (10 min)

### 2a. First SSH in as root

```bash
ssh root@<IP>
```

Type `yes` if asked about the host key. You should see an Ubuntu welcome
banner.

### 2b. Update packages

```bash
apt update && apt upgrade -y
```

This may take a couple of minutes.

### 2c. Create the `mybot` user

```bash
adduser --disabled-password --gecos "" mybot
usermod -aG sudo mybot
mkdir /home/mybot/.ssh
cp ~/.ssh/authorized_keys /home/mybot/.ssh/authorized_keys
chown -R mybot:mybot /home/mybot/.ssh
chmod 700 /home/mybot/.ssh
chmod 600 /home/mybot/.ssh/authorized_keys
```

### 2d. Set up a firewall (SSH only)

```bash
ufw allow OpenSSH
ufw --force enable
ufw status
```

Should show `Status: active` with OpenSSH ALLOW.

### 2e. Switch to the `mybot` user for everything from here on

```bash
exit
```

Then from your Mac:

```bash
ssh mybot@<IP>
```

You should log in without a password prompt. **Verify the prompt now says
`mybot@alpaca-bot`** — every command from here runs as `mybot`, not root.

---

## Phase 3 — Install dependencies (5 min)

### 3a. Install Python, git, and curl

```bash
sudo apt install -y python3 python3-venv git curl logrotate
```

### 3b. Install uv

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then reload your shell so `uv` is on PATH:

```bash
source ~/.bashrc
uv --version
```

Should print something like `uv 0.11.x`.

### 3c. Set the server's timezone to UTC (it usually already is)

```bash
sudo timedatectl set-timezone UTC
timedatectl | grep "Time zone"
```

Should say `Time zone: Etc/UTC` or `UTC`. The bot's APScheduler explicitly
converts to America/New_York for market hours, so the server clock staying on
UTC is correct and standard.

---

## Phase 4 — Clone the repo and configure (10 min)

### 4a. Clone

```bash
cd ~
git clone https://github.com/YOUR_USERNAME/alpaca-momentum-bot.git
cd alpaca-momentum-bot
```

Replace `YOUR_USERNAME` with your GitHub username. After this, `pwd` should
print `/home/mybot/alpaca-momentum-bot`.

### 4b. Install dependencies into a venv

```bash
uv sync --all-extras
```

Takes a minute or two on first run. uv will fetch Python 3.11+ automatically.

### 4c. Create `.env` with your real credentials

```bash
cp .env.example .env
nano .env
```

Paste in your real `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`,
`DISCORD_REPORT_WEBHOOK`, `DISCORD_ALERT_WEBHOOK`. Keep `ALPACA_BASE_URL` as
the paper endpoint. If you set up healthchecks.io, uncomment and fill in
`HEALTHCHECKS_URL`.

Save with `Ctrl-O`, Enter, `Ctrl-X`.

### 4d. Smoke-test before installing the service

```bash
uv run python -m mybot.cli health
uv run python -m mybot.cli account
```

Both should print account info successfully. If they error, fix `.env` before
moving on.

### 4e. (Optional) preserve inception state from your laptop run

If your laptop bot already established `data/state.json` last night and you
want the VPS to use the same inception baseline:

```bash
exit
```

From your Mac:

```bash
scp ~/projects/alpaca-momentum-bot/data/state.json mybot@<IP>:/home/mybot/alpaca-momentum-bot/data/state.json
```

Then SSH back in:

```bash
ssh mybot@<IP>
cd alpaca-momentum-bot
```

If you skip this step, the VPS will re-establish inception on its first run —
which means the "since inception" metric resets to the VPS deploy date. For
paper trading this is fine; for a continuous record, copy the state.

---

## Phase 5 — Install the systemd service (5 min)

### 5a. Install the unit file

```bash
sudo cp ~/alpaca-momentum-bot/systemd/mybot.service /etc/systemd/system/mybot.service
sudo systemctl daemon-reload
```

### 5b. Enable and start it

```bash
sudo systemctl enable mybot
sudo systemctl start mybot
```

### 5c. Verify it's running

```bash
sudo systemctl status mybot
```

Should show `Active: active (running)`. Press `q` to exit.

```bash
sudo journalctl -u mybot --since "1 minute ago"
```

Should show "Scheduler started. Trade job @ 3:45 PM ET, report job @ 4:30 PM
ET (weekdays)." and then sit idle.

---

## Phase 6 — Install log rotation (3 min)

```bash
sudo cp ~/alpaca-momentum-bot/config/mybot.logrotate /etc/logrotate.d/mybot
sudo logrotate -d /etc/logrotate.d/mybot
```

The `-d` flag is a dry-run; it shouldn't error. Logs will rotate at the next
daily cron run (around 6 AM UTC by default).

---

## Phase 7 — Stop the laptop bot (if still running)

If the laptop bot is still running, **stop it now** before the VPS takes over.
Two bots fighting over the same paper account would double-submit MOC orders.

On your Mac, find the terminal running `caffeinate -i uv run mybot.cli run`
and press `Ctrl-C`. Or just close that Terminal window.

---

## Phase 8 — Verify the deployment end-to-end

### 8a. Check the service stays alive

```bash
sudo systemctl status mybot
```

`active (running)` confirmed.

### 8b. Wait for the next scheduled job

The trade job fires at **3:45 PM US Eastern Time** on the next weekday. The
report job fires at **4:30 PM ET**. After those fire, you'll see:

- Log lines in journald: `sudo journalctl -u mybot --since today`
- Log lines in the project's log files: `tail -f ~/alpaca-momentum-bot/logs/runtime.log`
- A new Discord message in your `#daily-reports` channel

### 8c. Set up healthchecks.io to detect silent failure (recommended)

If you didn't already, sign up at [healthchecks.io](https://healthchecks.io)
(free), create a check with period "1 day" and grace "1 hour", copy the ping
URL, and add `HEALTHCHECKS_URL=https://hc-ping.com/UUID` to your `.env`. Then:

```bash
sudo systemctl restart mybot
```

Now each successful trade and report job pings healthchecks.io, and if the
ping doesn't arrive for >24h, healthchecks.io emails you.

---

## Useful operational commands (reference)

| Action | Command |
|---|---|
| Check service status | `sudo systemctl status mybot` |
| View recent logs | `sudo journalctl -u mybot --since "1 hour ago"` |
| Follow logs live | `sudo journalctl -u mybot -f` |
| Restart the bot | `sudo systemctl restart mybot` |
| Stop the bot | `sudo systemctl stop mybot` |
| Read structured logs | `tail -n 100 ~/alpaca-momentum-bot/logs/runtime.log` |
| See trade decisions | `grep dual_momentum_decision ~/alpaca-momentum-bot/logs/signals.log` |
| Update the bot | `cd ~/alpaca-momentum-bot && git pull && uv sync --all-extras && sudo systemctl restart mybot` |

---

## Troubleshooting

**Service won't start.** Check `sudo journalctl -u mybot -n 50` for the
exception. Common causes: missing values in `.env`, wrong path in the unit
file (only if you put the project somewhere other than
`/home/mybot/alpaca-momentum-bot`).

**Service crashes repeatedly.** systemd will retry every 30s. Check the logs
for the actual error. The bot also posts to your Discord alert webhook on
unhandled exceptions, so check there.

**Discord reports stop arriving.** Either the bot is down (check status), or
the webhook URL changed/expired in your Discord channel settings.

**Disk full.** Run `df -h`. Most likely cache files in `data/bars/*` or
unrotated logs. logrotate should handle logs; the cache files are small
(<10 MB total) but you can `rm -rf data/bars/*.parquet` if needed — they'll
re-download.

**You want to migrate to a new VPS.** SSH into the old one, `scp` the
`data/` directory off, then follow this guide on the new VPS and `scp`
`data/` back before starting the service.
