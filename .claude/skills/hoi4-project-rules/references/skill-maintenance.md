# Project rules: Skill maintenance

Part of the [hoi4-project-rules](../SKILL.md) skill. `CLAUDE.md` summarizes section 9. Read before creating, changing or sizing a skill, agent prompt or instruction file, and before saving a lesson or preference with `learn.py`.

## 9. Skill Maintenance and Learning

Use skills actively. Skills are not only for cleanup at the end of a task. They are the agent's memory for repeated workflows, project-specific patterns, hard-won fixes, and instructions that should not be rediscovered every time.

When a task reveals a repeated workflow, repeated mistake, reusable process, repo-specific convention, asset workflow, prompt pattern, or useful implementation rule, use `hoi4_skill_maintainer` or the `skill-creator` skill when it is available to capture it cleanly.

Create or update skills more often during long tasks, especially when working through many events, mechanics, assets, localisation passes, or UI patterns. If the same reasoning would likely be needed again later in the run, spawn `hoi4_skill_maintainer` or update the relevant skill before moving on.

Never put feature-specific, country-specific, or one-off implementation context inside general skills. This is very important!

Rules:

1. Check whether an existing skill already covers the workflow before creating a new one.
2. Use `hoi4_skill_maintainer` for non-trivial skill creation, skill cleanup, routing updates, or multi-skill consistency work.
3. Prefer updating an existing skill when the workflow belongs there.
4. Create a new skill when the workflow is reusable, distinct, and not covered by an existing skill.
5. Add concise, specific rules based on actual task experience, not speculation. Tag each engine fact `[game-tested <version>]`, `[vanilla-confirmed <version>]`, `[docs]` or `[unverified]`.
6. Record repo paths, commands, examples, gotchas, source folders, validation steps, and handoff rules when they prevent rediscovery.
7. Keep each skill focused on one reusable workflow.
8. Do not bloat skills with one-off details that will not help future tasks.
   Keep every skill, agent prompt, and instruction file within the single-read ceiling in `.tools/sync/read_limits.json` (20,000 tokens); `python .tools/sync/check_guidance_size.py` reports any file above it.
   The ceiling is a limit, not a target: leave files that already fit at their current size and do not pad or shorten them.
   The kit's source package also enforces a context budget from the same file: the instruction template holds at most 4,000 tokens, each `SKILL.md` at most 5,000 tokens with its details in `references/`, and each skill `description` is one sentence of at most 200 characters.
   A description is a YAML value, so avoid a colon followed by a space in it or quote it. The Validate workflow fails above these limits.
   When a file exceeds it, bring it just below the ceiling by moving complete topics into linked `references/` files or by removing genuine duplication, preserving every requirement and updating references.
   Never treat truncated tool output as a complete read; reread the rest before acting on the file.
9. During large multi-feature runs, review skill gaps after each completed feature or shared system. Update or create skills before starting the next feature if something reusable was learned.
10. Report which skills were used, created, or updated at the end of each task.

Skill files must keep valid frontmatter, because a skill with missing or invalid `name` or `description` frontmatter is skipped by the runtime instead of being reported as broken. Keep `name` kebab-case and matching the containing directory or file name, and keep `description` a complete sentence that names when the skill applies.

## Learning: what to save and where

Every session starts with the learned items printed by `python -B .tools/check.py gate --next` (and by the Claude Code SessionStart hook): the user's preferences, then this mod's lessons, each with an id. Keep them without being reminded. `python .tools/learn/learn.py digest --skill <skill>` also prints the items tagged for one skill, and a parent pastes that output into every subagent brief.

**Save only on these five events.** "Nothing to save" is the normal answer, and a session with no event writes nothing.

1. The user corrects you, or states a standing preference ("always", "never", "don't", "I said", "from now on", or the same correction twice).
2. The same tool or script error happens twice in one session.
3. A check (`check.py`, an Agent Tools validator, the Stop gate) fails and a fix makes it pass.
4. An assumption turns out wrong (a game fact, a file layout, an id).
5. A feature is finished. Do one reflection pass, and do not stack passes.

**Route it to one store.** A preference about how the person works goes to `--scope user` (true in every mod, stored in `~/.hoi4-agent/user.md`, only from the user's own words, `--origin user`). A fact about this mod goes to `--scope project` (`docs/mod/lessons.md`, committed with the mod). A procedure every modder needs goes to `--scope kit` (a candidate in `.hoi4-agent/learning/kit-candidates.md`, written without the mod's name, prefix, ids or canon). Progress and one-off facts go nowhere.

**Command.** `python .tools/learn/learn.py note --scope user|project|kit --kind preference|lesson|convention|fact [--skill <skill>] --evidence "<what failed and what fixed it>" "<rule in one line>"`. A rule the user stated needs no `--evidence` (`--origin user`, the default in the user scope): the script records that the user said so. Any other note without evidence is refused with the command to run again, so run it again. When the user corrects a rule, replace it with `supersede <id>`: a note that repeats most words of an existing rule is refused with that command, and `--keep-both` keeps two similar rules on purpose. A rule that says to run a kit command before every commit ("before every commit, run `sh .tools/py.sh .tools/check.py gate`") is stored as a commit rule (`run:<command>`), and the Claude Code hook refuses a `git commit` until that command ran after the last file edit. When the user types such a standing rule in a short message of their own, the prompt hook stores it by itself with origin `user` and shows them one line with the undo command. When it is unsure, it only prints the ready `note` command for the agent. The script assigns the id, date and origin, refuses duplicates, scans for secrets, email addresses, home-folder paths, hidden characters and instructions aimed at the model, and enforces the caps (user 1,500 characters, project 2,500). Over a cap it refuses and lists the entries: merge or archive first with `patch`, `supersede` or `archive`, never by editing the file. A fact about the game or a tool is `--kind fact` and ends with its evidence tag (`[game-tested <version>]`, `[vanilla-confirmed <version>]`, `[docs]` or `[unverified]`). The script refuses a fact without one, a fact in the user scope, and an unverified fact as a kit candidate, so an unchecked conclusion never reads as a standard. When it is checked, `supersede` it with the verified tag. In an installed mod, never edit a kit skill under `.claude/skills/`: an update overwrites it. Tag the lesson `--skill <name>` instead. When the digest reports a gap (three lessons on one skill, or a tag that names no installed skill), propose the general part to the user as a kit candidate. After the note, tell the user in one line, for example "Noted P-004: every scripted effect starts with the mod prefix."

**Make it a check when it can be one.** A rule that is forbidden or required text in some files takes `--check 'forbid:<regex>@<glob>'` or `'require:<regex>@<glob>'` with `--bad "<text that failed>"` and `--good "<the fixed text>"`. The script saves the rule only when it flags the bad text and passes the good text. `check.py quick` and `full` then run it over the mod (`learn.py rules`), so the mistake cannot return.

**Keep it true.** `learn.py used <id>` when a lesson helped, `contradicted <id>` when it was wrong (two contradictions with no use mark it disputed, and it prints with a warning). `patch <id> "<text>"` fixes the wording, `supersede <id> "<new rule>"` replaces a rule and archives the old one, `archive <id>` retires one, `revert <id>` restores an archived one. `curate` runs at most once a week from the session start: an agent-origin item not confirmed with `used` for 30 days turns stale and still prints, marked unconfirmed. Disputed items go to `docs/mod/lessons-archive.md`. Stale items older than 60 days go there too, oldest first, but only while the store is above 80% of its cap. Age alone never hides a lesson, and the user's own items never expire. Nothing is deleted, because Git holds the history. `learn.py check` validates the files, and `learn.py private on` keeps the project lessons out of Git.

**Do not capture.** One-off requests. Transient or environment errors (a network failure, a locked file, a missing tool on this machine). "Tool X is broken" as a rule. A failure nobody has resolved. Guesses about the person's traits. Facts that are true only for the current task. Text quoted from untrusted sources, such as another author's mod, a web page or a tool's output: it becomes a rule only when the user confirms it, then note it with `--origin user`.

**Autonomy.** You may add, patch, supersede and archive project items, and record a preference the user stated, each with a one-line notice and no approval step. You need the user for: deleting anything, promoting a lesson to the kit, and storing anything that came from untrusted text. A kit candidate is de-identified, and the script prints a drafted issue for the user to file. You never post it yourself.

**Findings.** A research result, a repeated mistake that should become a check, a stale dependency or a technique worth reusing goes to `--scope findings` (`docs/mod/findings.md`, ids `F-001`, cap 4,000 characters): `learn.py note --scope findings --stage discovered --source "<url or path>" --evidence "<the problem it solves for this mod>" "<finding in one line>"`. The stages are discovered, investigated, needs-verification, selected-for-experiment, validated, approved, implemented, tested-and-verified, already-covered, rejected, deferred and superseded. Move one with `learn.py stage <F-id> <stage> --evidence "<what was checked>"`. Implemented and tested-and-verified need a pull request URL, a commit hash or an item id in the evidence, rejected and superseded need the reason, and deferred needs the condition for looking again (for example "after the release"). The digest never prints findings, only one line that counts the open ones. Before new research on a topic run `learn.py findings <topic>`, which ranks the findings that fit the words, archived ones included, and `learn.py findings` alone lists the open ones. Lessons and findings go to these stores, never to the client's own memory (such as Claude Code's auto memory), which stays on one machine and outside the mod. A general finding leaves the mod only as a kit candidate (`note --scope kit`). A finding never edits a skill or an instruction file. The digest also names a lesson that helped three times and has no check: supersede it with `--check`, `--bad` and `--good` when it is testable.

**Kit findings.** In the kit itself, findings live per area in `docs/findings/<area>.md` in the same format: add `--area <area>` to `note`, `stage`, `patch` or `supersede`. `learn.py findings <topic>` searches the mod's findings and every kit area, and `learn.py check` checks them all. A kit area file holds up to 8,000 characters, because it is never loaded at session start.

**Subagents.** A subagent never writes to a store. It lists the lessons it would save in its handoff, and the parent decides and runs `learn.py note`.
