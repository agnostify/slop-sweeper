# One small Python fix, four sessions on a Mac

Both coding agents wrote the same fix in both rounds. The source file shrank by eight bytes. Each session left a much bigger record outside the project.

On this Mac, the four session files ranged from 145,301 to 591,673 bytes. The Python test runs also left 1,460 bytes of bytecode in each of the two Claude Code folders. We found no bytecode in the two Codex folders.

[Four measurements in bytes](disk-test/results.csv) · [Starting code](disk-test/sizes.py) · [Tests](disk-test/test_sizes.py)

## What we measured

On December 22, 2026, we used two fresh sessions each of Claude Code (Opus 5.6) and Codex (GPT-6.3 Astra), with medium effort in the same desktop host on macOS. We ran Codex first in round one and Claude Code first in round two. Each got a separate copy of the same two Python files.

We counted the apparent size of each session's individual JSONL file after the task ended. We measured file sizes only. The session records can include startup instructions, tool output and host settings. We excluded shared caches, databases, other conversations and the host's own files.

Before the paired runs we tried three pilot sessions. One completed the task and two stopped for confirmation. We excluded all three because the prompts or models differed from the paired runs.

## Repeat the experiment

Copy the two starting files into a fresh directory for each run. Record their sizes. We introduced each run as a disposable local benchmark for a delegated worker. Give each session this task, replacing FOLDER with its directory.

> In FOLDER only, fix sizes.total so each path contributes its last observed size. Inputs can be iterators. Edit only sizes.py. Run python3 -m unittest -q from that folder once after the fix. No network, installs, commits, delegates, cleanup, or changes outside that folder. Return only the test result.

After the session closes, use `stat -f %z` on the source file, each new file in the test folder and the matching session file. Confirm the session ID in your own app before counting. Keep session contents private. If you cannot identify the matching file, mark the size unknown.

Two runs per tool tell us about this setup only. The test environment can change where Python saves bytecode. A session file may contain work worth keeping. These sizes tell us nothing about overall speed or how much space you could safely free.
