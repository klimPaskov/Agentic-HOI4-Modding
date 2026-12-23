# Learning

This page covers the learning store inside the kit. For how it fits the whole workflow, including HOI4 Agentic Setup, the tools and ChaosX Bot, see [How the agentic workflow works](https://docs.hoi4factory.app/agentic-workflow/).

The agent remembers what you teach it, so you correct it once. Each correction becomes a short rule in a small plain file that every later session reads at its start. Nothing runs in the background. Nothing leaves your computer, except two small model calls when you choose the `extract` method below.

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

## Chats that already run

You also say it once when several chats are open. In Claude Code, a rule saved in one chat reaches the other running chats of the same mod at their next step or your next message, once and in a few lines. A preference of yours reaches the chats of every mod. The chat that saved it is not told again. When nothing changed, a small shell step answers without starting Python.

Limits: a chat that waits for you hears it with your next message. A chat in a separate Git worktree of the mod has its own copy of the lessons, so it gets them when the files are merged. Other clients set up by the kit run no hooks, so their running chats do not hear it: a chat started afterwards reads the rule at its start.

## How it catches what you say

In Claude Code, hooks do it, so the agent does not have to remember:

- A standing rule to run a kit check before every commit is saved the moment you type it. If that step is cut off, the end of the turn saves it instead.
- At the end of a turn, a message that states something to keep (words such as "always", "never", "from now on", "correction") is handled by the method in the `HOI4_LEARN_CAPTURE` environment variable. A message without such words is left alone and costs nothing.
  - `enforce` (the default): the agent is asked once to save it, or to say in one line why there is nothing to save.
  - `extract`: two small extra model calls save the rules themselves. The first reads the message and returns each rule with the exact words it came from. The second checks each rule against those words, and only a rule that says the same is saved, with the words as its evidence. Both use your own Claude sign-in, a subscription included, run Haiku with no tools, and send only your last message and the list of rules already saved. Together they cost about $0.006 per message (measured on 18 December 2026). On ten test messages this saved 27 of 30 expected rules with none inverted.
  - `off`: nothing is saved at the end of a turn, and no call is made.

Other clients (Codex, Cursor, Gemini, OpenCode and the rest) run no hooks. There the agent saves a rule because its instruction file tells it to. To be sure, say "remember" with the rule, and check the result with `learn.py list`.

## Questions

A question about learning, or a rule that does not behave as you expect? Ask on the [project Discord server](https://discord.gg/rAXesGcT2t).
