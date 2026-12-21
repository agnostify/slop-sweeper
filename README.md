# Slop Sweeper

Slop Sweeper shows you what your coding agents left on your Mac and what might be slowing it down.

Run it after a long coding session. See which builds have sat untouched for a month and which programs keep using the most memory. Ask your agent to investigate one finding and suggest a fix you can measure.

**You decide what changes.** A sweep leaves your projects and running apps alone. Even an old folder can hold your only copy of a day's work.

## Run your first sweep

On macOS with [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git installed, run this in Terminal.

```sh
uv tool install git+https://github.com/agnostify/slop-sweeper.git@v0.1.0
slop-sweeper scan
```

If your shell can't find the command, run `uv tool update-shell` and open a new Terminal window.

The scanner checks known agent folders and projects in `~/Developer` and `~/Projects`. To check a different project folder, use `--root`.

```sh
slop-sweeper scan --root ~/Code
```

## Read the results

The report ranks findings and suggests a check for each one. A process can use a lot of CPU during a normal build. Look for repeats when the Mac should be idle.

The scanner uses names, sizes and dates. It skips file contents and linked folders. A scan covers up to 600,000 entries and flags partial results. For large collections, scan a smaller project folder. Growth estimates need comparable measurements at least 20 hours apart.

## Ask your agent to investigate

Choose the command for the agent you use.

```sh
slop-sweeper skill install claude
slop-sweeper skill install codex
```

Open a new session in your project and try this.

> Use Slop Sweeper to find one thing that could speed up my tests. Show me how you'd check it and wait for me before making changes.

Preview what the skill will see with `slop-sweeper report --agent`. It leaves out local paths and program names. Your agent may send the summary to its provider. Scheduled sweeps run locally without calling an AI model.

## Pick a schedule

Sweeps run on demand until you choose a schedule. For a daily check, run these commands.

```sh
slop-sweeper schedule daily
slop-sweeper schedule status
```

Daily runs at 9:30 a.m. local time. Use `slop-sweeper schedule daily --at 17:30` to change it. You can also choose `hourly` or an interval from `15m` to `168h`. Interval runs can be missed while your Mac sleeps.

Read the latest results with `slop-sweeper report`. The full report includes local paths and program names. It stays in `~/Library/Application Support/slop-sweeper` with up to 200 summaries from the past 90 days. Keep that folder private.

## Remove Slop Sweeper

Turn off the schedule before uninstalling the tool.

```sh
slop-sweeper schedule off
uv tool uninstall slop-sweeper
```

Saved reports and installed skills stay on your Mac. To remove them too, use Finder to move the following folders to Trash. Only remove skills you installed with Slop Sweeper.

* `~/Library/Application Support/slop-sweeper`
* `~/.claude/skills/slop-sweeper`
* `~/.agents/skills/slop-sweeper`

## License

[MIT](LICENSE) · Agnostify
