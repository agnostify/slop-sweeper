## Check it live

1. From the checkout on a Mac, run `uv tool install .` in a fresh test account.
2. Confirm `slop-sweeper --help` lists scan, report, skill and schedule.
3. Run `slop-sweeper scan` twice and compare `slop-sweeper report --agent` with the local report.
4. Check the terminal output for path leaks in the agent summary. Keep local reports out of Git.
5. If you enabled a test schedule, run `slop-sweeper schedule off` before `uv tool uninstall slop-sweeper`.
