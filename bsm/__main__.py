import argparse

from .actions import load_actions
from .config import load_accounts
from .routines import load_routines, run, run_routine
from .steps import TOOLS


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m bsm",
        description="Without arguments, opens the UI.",
    )
    parser.add_argument("--account", help="Account name from accounts.json, or 'all'")
    parser.add_argument("--routine", help="Routine name (file name in config/routines/)")
    parser.add_argument("--run", help="Run a single action (config/actions/ or built-in) or tool instead")
    parser.add_argument("--daily", action="store_true",
                        help="Run Daily Check-In (config/daily.toml) with the ticks saved in the panel")
    parser.add_argument("--login", metavar="NAME",
                        help="Switch the instance to this game account (its name on Home; logins in .env)")
    args = parser.parse_args()

    if not args.account:
        from .ui import App

        App().mainloop()
        return
    if [bool(args.routine), bool(args.run), args.daily, bool(args.login)].count(True) != 1:
        parser.error("pass one of --routine, --run, --daily or --login")

    routines = load_routines()
    actions = {**{name: a.run for name, a in load_actions().items()}, **TOOLS}
    if args.routine and args.routine not in routines:
        parser.error(f"Unknown routine '{args.routine}'. Known: {', '.join(routines) or '-'}")
    if args.run and args.run not in actions:
        parser.error(f"Unknown action '{args.run}'. Known: {', '.join(actions)}")

    accounts = load_accounts()
    if args.account.lower() != "all":
        accounts = [a for a in accounts if a.name.lower() == args.account.lower()]
    if not accounts:
        parser.error(f"Unknown account: {args.account}")

    if args.daily:
        from .daily import DONE, SKIPPED, load_choices, load_plan, run_daily

        plan = load_plan()

        def action(s):
            results = run_daily(s, load_choices(s.account.name, plan), plan=plan)
            return all(r.status in (DONE, SKIPPED) for r in results)
    elif args.login:
        from .login import switch_account

        action = lambda s: switch_account(s, args.login)  # noqa: E731
    elif args.run:
        action = actions[args.run]
    else:
        routine = routines[args.routine]
        action = lambda s: run_routine(s, routine)  # noqa: E731

    results = [run(account, action) for account in accounts]
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
