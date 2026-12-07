# Hosting EngageIQ on your own Azure App Service (F1, free)

This guide hosts EngageIQ in your own Azure subscription. It needs no help from IT: no app
registration, no e-mail service, no domain and no special directory permissions.

- People sign in with their **@relevantz.com e-mail and a password**. The accounts live in
  EngageIQ's own SQLite database, which stores only scrypt hashes of the passwords.
- **You are the admin.** You add people under **Users & access** and send each one a temporary
  password. They choose their own password at first sign-in.
- Everything runs on **one free F1 plan** with two web apps.

```
Browser ──HTTPS──▶ <name>.azurewebsites.net (Next.js dashboard)  ──HTTPS──▶ <name>-api.azurewebsites.net (FastAPI)
                     │ /signin: e-mail + password                              │ users, roles, passwords (scrypt), audit
                     │ encrypted session cookie (8 h)                          │ checks X-API-Key + signed identity
                     └─ sends a 2-minute signed identity token ────────────────┘ SQLite in /home/data (persistent)
```


## 1. Deploy (and later redeploy) with one script

**Easiest: Azure Cloud Shell (nothing to install).** In the Azure Portal click the **Cloud Shell**
icon (`>_`, top bar), choose **Bash**, then:

```bash
git clone https://github.com/coolgan3004-pixel/EngageIQ.git engageiq && cd engageiq
bash scripts/deploy-azure.sh engageiq-gp admin@relevantz.com
```

To redeploy later: `cd engageiq && git pull && bash scripts/deploy-azure.sh engageiq-gp admin@relevantz.com`.
The Bash script does the same as the PowerShell script below.

**Or from a Windows PC.** Install the Azure CLI once and sign in with the account that owns the subscription:

```powershell
winget install Microsoft.AzureCLI
az login
```

Then, from the repository root:

```powershell
.\scripts\deploy-azure.ps1 -AppName engageiq-gp -AdminEmail your.name@relevantz.com
```

On the first run the script asks for **your admin password** twice: at least 10 characters with
letters and numbers. Only its scrypt hash is stored, as the `ENGAGEIQ_ADMIN_PASSWORD_HASH` app
setting. `-AppName` becomes the URL `https://engageiq-gp.azurewebsites.net` and must be globally
unique.

The script:

- Creates the resource group `rg-engageiq` (Central India), a **Linux F1 plan**, and the web apps
  `<AppName>` (Node 22) and `<AppName>-api` (Python 3.12). Both are HTTPS-only.
- Generates the API key, the identity secret and the session secret. When re-run, it reuses the
  existing values and keeps your admin password, so users stay signed in.
- Applies all settings: SQLite on `/home/data` with `DELETE` journal mode (WAL doesn't work on the
  App Service file share), logs on `/home/logs`, and F1 upload limits.
- Tries to restrict the API to the dashboard's outbound IP addresses, and warns if the plan doesn't
  allow it.
- Zips and deploys the API (Azure installs `requirements.txt`; database migrations run on start).
- Builds the dashboard as a standalone Next.js server and deploys it.

Re-run the same command after any code change. Options:
- `-SkipBuild`: reuse the last dashboard build.
- `-ResetAdminPassword`: set a new admin password (see below).
- `-ResourceGroup`, `-Location`, `-AllowedDomains`.
- `-Sku B1`: no sleep, and the scheduler becomes possible.

### Automatic deploys from GitHub (optional)

After the first run of the script, `.github/workflows/deploy-azure.yml` can redeploy on every push
to `main` once CI passes. It signs in to Azure with GitHub OIDC, so no Azure password or publish
profile is stored in GitHub. One-time setup, from PowerShell after `az login`:

```powershell
$repo = "coolgan3004-pixel/EngageIQ"          # owner/name on GitHub
$rg = "rg-engageiq"
$sub = az account show --query id -o tsv
$tenant = az account show --query tenantId -o tsv
$clientId = az ad app create --display-name "engageiq-github-deploy" --query appId -o tsv
az ad sp create --id $clientId -o none
az role assignment create --assignee $clientId --role "Website Contributor" `
    --scope "/subscriptions/$sub/resourceGroups/$rg" -o none
@{ name = "github-main"; issuer = "https://token.actions.githubusercontent.com";
   subject = "repo:${repo}:ref:refs/heads/main"; audiences = @("api://AzureADTokenExchange") } |
    ConvertTo-Json | Set-Content "$env:TEMP\fic.json"
az ad app federated-credential create --id $clientId --parameters "@$env:TEMP\fic.json" -o none
"AZURE_CLIENT_ID=$clientId"; "AZURE_TENANT_ID=$tenant"; "AZURE_SUBSCRIPTION_ID=$sub"
```

On GitHub, open **Settings → Secrets and variables → Actions → Variables** and add
`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` (printed above) and `AZURE_APP_NAME`
(the `-AppName` you used). These are identifiers, not secrets. Then run **Actions → Deploy to
Azure → Run workflow**, or just push to `main`. The workflow deploys code only; app settings and
secrets stay as the script set them. Until `AZURE_APP_NAME` is set, the workflow is skipped.

If your organisation doesn't allow you to create app registrations, keep using the script to deploy.

## 2. First sign-in and giving access

1. Open `https://<AppName>.azurewebsites.net` and sign in with your e-mail and the admin password
   you chose. You are admin because your address is in `ENGAGEIQ_ADMIN_EMAILS`.
2. **Settings → Data source → Upload a ZIP**: one folder per project, containing the sprint-metrics
   workbook and MOMs, exactly like the OneDrive folder. Then press **Refresh**.
3. **Users & access → Give someone access**: enter their e-mail and role, then press **Add**.
   - **Viewer**: read-only.
   - **Engagement Manager**: act on alerts and refresh.
   - **Admin**: also users, data source and settings.

   EngageIQ shows a **temporary password** (like `Hk7m-p9Qr-T4wz`) once. Copy it and send it
   privately, for example in a Teams chat, together with the URL.
4. At their first sign-in they must choose their own password. Until then they can't see anything
   else. The **Password** column shows *Temporary* until they do.

### Day-to-day account management

| Situation | What to do |
|---|---|
| Someone forgot their password | **Users & access → Reset password**. It issues a new temporary password and signs them out everywhere. |
| Someone typed a wrong password 5 times | The account is locked for 15 minutes (shown in the Password column). Wait, or reset the password. |
| Someone leaves the team | **Remove**: their access and password are deleted. Use the **Active** switch instead to pause access. |
| You want to change your own password | User menu (top right) → **Change password**. |
| **You** forgot the admin password | Re-run the deploy script with `-ResetAdminPassword` and choose a new one. It is applied when the API starts. |

Every change appears in **Access history**.

## 3. Daily use on F1

- In the morning, open the dashboard. Allow up to a minute if it was asleep.
- When new sprint data or MOMs are available, zip the project folders, then **Upload a ZIP** and
  press **Refresh**. Uploading replaces the previous ZIP.
- Logs: **App Service → Log stream**, or the files in `/home/logs` (Kudu:
  `https://<AppName>-api.scm.azurewebsites.net`).
- Backup: download `/home/data/engageiq.db` from Kudu (**Debug console → home/data**).

## Security notes

- **Passwords:**
  - Stored only as salted scrypt hashes (n=2^14, r=8), never in plain text or in logs.
  - Policy: at least 10 characters with letters and numbers, and not your e-mail name.
  - Temporary passwords are random (71 bits) and must be replaced at first sign-in.
- **Brute force:** 5 wrong passwords lock the account for 15 minutes, and each network is limited
  to 20 failed sign-ins per 15 minutes. "Wrong e-mail or password" doesn't reveal whether an
  account exists.
- **Sessions:**
  - An encrypted (A256GCM), HttpOnly, Secure, SameSite=Lax cookie that lasts 8 hours.
  - Changing or resetting a password ends all older sessions of that person.
  - Sign-in requests must come from the dashboard's own origin.
- **Access rules:**
  - Only addresses in `ENGAGEIQ_ALLOWED_DOMAINS` can be given access.
  - Bootstrap admins (`ENGAGEIQ_ADMIN_EMAILS`) can't be changed in the UI.
  - An admin can't change their own access, and the last admin can't be removed.
- The browser never calls the API. Every API call carries the API key plus a 2-minute HS256
  identity token, and roles are enforced in the API, so hidden buttons are only a convenience.
- Data is read-only: EngageIQ never writes to the sprint workbooks or MOMs.
- Secrets live only in App Service settings, never in the repository.
- `ENGAGEIQ_ALLOW_LOCAL_IDENTITY` must stay `false` on Azure. The script sets it.
