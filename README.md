# ![Slop Sweeper for macOS](docs/cover.png)

**Your coding agent finished the job. What did it leave on your Mac?**

Slop Sweeper finds old builds, oversized sessions and programs that keep eating memory. It shows you what to check first without deleting a file.

[Run your first sweep](#run-your-first-sweep) · [Ask your agent](#ask-your-agent-to-investigate) · [Schedule](#pick-a-schedule)

![A demo sweep ranks 6 GB of old builds ahead of a 256 MB session and leaves both alone.](docs/scan.png)

*Demo files, real scan. Slop Sweeper flagged 6 GB of old builds for review and left the active project alone.*

## Run your first sweep

Open **Terminal** on your Mac. With [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/downloads/mac), run one scan without installing the command permanently.

```sh
uvx --from git+https://github.com/agnostify/slop-sweeper.git@v0.2.0 slop-sweeper scan
```

The scan saves a private report on your Mac. To run the commands below or schedule scans, install the tool.

```sh
uv tool install git+https://github.com/agnostify/slop-sweeper.git@v0.2.0
slop-sweeper scan
```

Start with **What to look at first**. Each finding tells you where to look, why it matters and what to check before changing anything.

<details>
<summary>Check the install or scan a different folder</summary>

Run `slop-sweeper --version` to check the install.

The command should print `slop-sweeper 0.2.0`.

If your shell can't find the command, run `uv tool update-shell` and open a new Terminal window.

The scanner checks known agent folders and projects in `~/Developer` and `~/Projects`. Replace the default project folders with your own using `--root`.

```sh
slop-sweeper scan --root ~/Code
```

</details>

## Share a scan without showing project names

```sh
slop-sweeper share
```

This saves `slop-sweeper.png` in the current folder using your last scan. It never uploads the image or replaces a file. Use `slop-sweeper share --output friday.png` to pick a new name.

![Sample scan card with old builds, idle checkouts, session files and repeated resource findings](docs/share.png)

*Example with made-up numbers.* The image shows flagged findings. Partial counts can be low. File sizes are estimates, and an old checkout can still hold your only copy of a fix.

Review the image before posting. It leaves out paths and program names. Keep the full report private.

[See what two coding agents left behind after the same bug fix](docs/disk-test.md)

## Ask your agent to investigate

Run the command for your agent.

```sh
# Claude Code
slop-sweeper skill install claude
```

```sh
# Codex
slop-sweeper skill install codex
```

Already using the [Skills CLI](https://skills.sh/docs)? Instead of the built-in skill installer, run `npx skills add agnostify/slop-sweeper` and select your agent. Add `--list` to preview the skill first. You still need the Slop Sweeper command on your Mac.

Open a new session in your project and try this.

> Use Slop Sweeper to pick one thing to check first. Show me the evidence, suggest a reversible fix and tell me how we'll measure the difference. Wait for me before changing anything.

**Here's what your agent sees.** Run `slop-sweeper report --agent` to preview the summary. Your agent may send it to its provider. The summary leaves out local paths and program names.

![The agent summary from the same demo shows measurements for old builds and large sessions without naming files or projects.](docs/agent.png)

## Pick a schedule

Run a sweep whenever you like, or have your Mac check daily at 9:30 a.m. local time.

```sh
slop-sweeper schedule daily
```

To choose a different time, run `slop-sweeper schedule daily --at 17:30`. You can also use `hourly` or a custom interval like `30m` or `6h`.

Read the latest results with `slop-sweeper report`. Scheduled sweeps run locally without calling an AI model. The full report includes paths and program names. Keep it private.

<details>
<summary>What gets scanned and saved</summary>

Slop Sweeper checks names, sizes and dates. It skips file contents and linked folders. Even an old folder can hold your only copy of a day's work.

Each sweep checks up to 600,000 entries and flags partial results. Sizes are estimates. Growth checks compare measurements at least 20 hours apart. A single CPU or memory reading can't tell you why your Mac is slow.

The latest report and up to 200 summaries from the past 90 days stay in `~/Library/Application Support/slop-sweeper`.

Run `slop-sweeper schedule status` to check your schedule. Custom intervals range from `15m` to `168h`. Your Mac can miss interval runs while asleep.

</details>

<details>
<summary>Turn off scheduled sweeps or uninstall</summary>

Turn off the schedule before uninstalling the tool.

```sh
slop-sweeper schedule off
uv tool uninstall slop-sweeper
```

Saved reports and installed skills stay on your Mac. To remove them too, move the following folders to Trash in Finder. Only remove skills you installed with Slop Sweeper.

* `~/Library/Application Support/slop-sweeper`
* `~/.claude/skills/slop-sweeper`
* `~/.agents/skills/slop-sweeper`

</details>

## More from Agnostify

Built by [Agnostify](https://agnostify.com) · Free under the [MIT license](LICENSE)

[X](https://x.com/agnostify) · [Instagram](https://www.instagram.com/agnostify.app) · [TikTok](https://www.tiktok.com/@agnostify) · [YouTube](https://www.youtube.com/@agnostifyhq) · [LinkedIn](https://www.linkedin.com/company/agnostify) · [Substack](https://agnostify.substack.com)

**[Join the Agnostify app waitlist](https://agnostify.com/app?join=email)** to get an email when it opens.
