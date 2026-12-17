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
    args = parser.parse_args()

    if not args.account:
        from .ui import App

        App().mainloop()
        return
    if bool(args.routine) == bool(args.run):
        parser.error("pass either --routine or --run")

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

    if args.run:
        action = actions[args.run]
    else:
        routine = routines[args.routine]
        action = lambda s: run_routine(s, routine)  # noqa: E731

    results = [run(account, action) for account in accounts]
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
