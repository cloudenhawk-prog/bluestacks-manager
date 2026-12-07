import argparse

from .config import load_accounts
from .routines import load_routines, run, run_routine, run_task
from .steps import STEPS, TOOLS
from .tasks import load_tasks


def main() -> None:
    routines = load_routines()
    actions = {
        **STEPS,
        **{name: (lambda s, n=name: run_task(s, load_tasks()[n])) for name in load_tasks()},
        **TOOLS,
    }

    parser = argparse.ArgumentParser(
        prog="python -m bsm",
        description="Without arguments, opens the UI.",
    )
    parser.add_argument("--account", help="Account name from accounts.json, or 'all'")
    parser.add_argument("--routine", choices=routines, default="daily", help="Default: daily")
    parser.add_argument("--run", choices=actions, help="Run a single step, task or tool instead")
    args = parser.parse_args()

    if not args.account:
        from .ui import App

        App().mainloop()
        return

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
