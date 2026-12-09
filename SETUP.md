# EngageIQ Setup Guide

## Local Development (Windows)

### One Command Setup

After cloning the repo, run this **one command** to set up everything:

```powershell
cd engageiq
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\scripts\setup-local.ps1
```

The script will:
1. Ask you to choose an **admin password** (10+ characters, letters and numbers)
2. Generate all secrets automatically
3. Create `.env` and `web\.env.local` files
4. Install npm packages
5. Build the dashboard
6. Start the API and dashboard

That's it. Open **http://localhost:3000** and sign in with:
- **Email:** `admin@localhost` (or your own e-mail if you passed `-Email`)
- **Password:** the one you just chose

### Options

**Sign in with your work e-mail instead:**
```powershell
.\scripts\setup-local.ps1 -Email your.name@relevantz.com
```

**Setup only, don't start the app:**
```powershell
.\scripts\setup-local.ps1 -NoStart
```

**Development with live reload:**
```powershell
.\scripts\setup-local.ps1 -NoStart
.\scripts\start.ps1 -Dev
```

**Reset your admin password:**
```powershell
Remove-Item .env, web\.env.local
.\scripts\setup-local.ps1
```

---

## Azure Production Deployment

Same behavior as local: password-based sign-in. See [docs/hosting-azure.md](docs/hosting-azure.md) for the full guide.

**One command to deploy to Azure from Cloud Shell (Bash):**
```bash
git clone https://github.com/coolgan3004-pixel/EngageIQ.git engageiq && cd engageiq
bash scripts/deploy-azure.sh engageiq-gp your.name@relevantz.com
```

The script asks for your admin password and handles everything else.

---

## Prerequisites

| Tool | Version | Where to get |
|---|---|---|
| Python | 3.12+ | https://python.org or Microsoft Store |
| Node.js | 20+ (22 LTS recommended) | https://nodejs.org |
| Git | any | https://git-scm.com |

**On Windows:** `winget install Python.Python.3.12 OpenJS.NodeJS.LTS Git.Git`

---

## Troubleshooting

**"npm not found"**
- Install Node.js from https://nodejs.org, then close and reopen PowerShell.

**"The system cannot find the path specified" or "running scripts is disabled"**
- Run: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**Dashboard shows "Server configuration incomplete"**
- The setup script didn't finish. Run it again: `.\scripts\setup-local.ps1`

**"Python venv not found"**
- Run: `python -m venv .venv` and then `.\setup-local.ps1` again.

---

## What the setup script does

1. **Checks prerequisites:** Python, npm, Node.
2. **Prompts for admin password:** 10+ characters with letters and numbers.
3. **Generates secrets:**
   - `ENGAGEIQ_API_KEY`: shared between API and dashboard (32 random characters).
   - `ENGAGEIQ_IDENTITY_SECRET`: signed tokens between dashboard and API (48 random characters).
   - `AUTH_SECRET`: session encryption (48 random characters).
4. **Creates `.env`** (Python API configuration):
   - API key and identity secret
   - Admin e-mail and password hash
   - Allowed domains
5. **Creates `web\.env.local`** (Next.js dashboard configuration):
   - Same API key and identity secret
   - Session secret
   - Sign-in mode: `password`
6. **Installs npm packages** in the `web/` folder.
7. **Builds the dashboard** as a standalone Next.js server.
8. **Starts both apps** (unless you use `-NoStart`):
   - API: http://127.0.0.1:8000
   - Dashboard: http://localhost:3000

Both local and production use **password-based sign-in** — same behavior everywhere.
