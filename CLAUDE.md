# Notes for AI agents

- **Never read, print, search or edit `.env`** (or `.env.*` other than `.env.example`). It holds
  game account logins. Don't `cat`, `grep`, `type`, `Get-Content` or open it, and don't run code
  that prints its values (e.g. `bsm.secrets` / `os.environ` dumps). `.env.example` shows the
  format; code reads logins only through `bsm.secrets.login()`.
- Don't run the login flow with real credentials: the user starts it from the panel.
