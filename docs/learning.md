# Learning

The agent remembers what you teach it, so you correct it once. Each correction becomes a short rule in a small plain file that every later session reads at its start. Nothing runs in the background and nothing leaves your computer.

## What it remembers

| What | Where | Stays |
|---|---|---|
| Your preferences ("always use tabs", "ask before adding art") | `~/.hoi4-agent/user.md` | On your computer, true in every mod |
| Lessons about this mod (a fact, a convention, a fix that worked) | `docs/mod/lessons.md` | In the mod, committed with it |
| Research results with their source | `docs/mod/findings.md` | In the mod, looked up on demand |
| Lessons every modder could use | `.hoi4-agent/learning/kit-candidates.md` | A drafted issue you can file, never sent by the agent |

Every file is small and capped, so what the agent loads at the start stays short. Each item has an id, a date and the evidence that made it a rule.

## What it does for you

- **You say it once.** A correction or a standing preference ("from now on", "never", "I said") is saved with the evidence, and the next session starts with it.
- **Rules become checks.** A rule that is forbidden or required text in some files is saved with a bad and a good sample, and `check.py` then runs it on every build.
- **Rules stay true.** A lesson that helped is marked used. A lesson that was wrong is marked contradicted and then retired. Old unused items age out.
- **Your data stays yours.** Every note is scanned and refused when it holds a secret, an email address, a path into your home folder or text that tries to instruct the model. Text from the web never becomes a rule without you.
- **Research is kept.** `learn.py findings <topic>` retrieves earlier results before the agent researches the same topic again.

## Using it

You do not need a command. Tell the agent what you want it to remember, and it saves the rule and names where it went. To look at everything it knows:

```
python -B .tools/learn/learn.py list
python -B .tools/learn/learn.py digest
```

`digest` prints what a session loads at its start. To correct or remove a rule, tell the agent, or use `patch`, `supersede` or `archive` with the item's id. Git keeps the history of the mod's files.

The full command list is in the [tools README](../.tools/README.md#learning-store).

## Questions

A question about learning, or a rule that does not behave as you expect? Ask on the [project Discord server](https://discord.gg/rAXesGcT2t).
