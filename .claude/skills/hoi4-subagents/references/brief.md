# The brief

The form for work handed to another agent or chat: a subagent prompt, or a task from a talk chat (`hoi4-talk`). The receiver has seen none of your conversation.

## The meaning, never the words

- Describe the result and its reason. Do not quote the user or retell the talk.
- Their opinions, and how sure they or you are about a solution, stay behind. A solution they only named is a suggestion. What they decided is fixed.
- Frustration, urgency and emphasis become engineering requirements of the same strength, in the line `Weight`:

| What you heard | What the brief says |
|---|---|
| the same fault again | the earlier attempts, looked up in the plans and in Git, and why each was not enough. Remove the root cause, another workaround is rejected |
| something agreed is still unfinished | finishing it is the requirement, with its rank. It is no option |
| it takes too long, costs too much or needs them too often | the limit they accept, as a hard limit |
| it looks or plays badly | what fails against the accepted target or the promised behaviour, and that this state does not count as a result |

- A demand stays a demand. Never "if possible", "try to" or "could also". Add no requirement they did not mean only to sound strong.
- Give each line one kind: fixed, taken for granted (and why you think so), your own idea (optional) or unknown (and what to assume). A line that fits none stays out.

## The form

One clear fix needs Goal, Weight, Wanted, Limits and Proof. Everything else needs every line.

```
Goal: <the result in one or two sentences>
Why: <what the player or the user gets from it>
Weight: <rank and reason, earlier attempts, the cause to remove, what is not acceptable as a result, or "ordinary">
The weight is part of the goal. It asks for no quick or pleasing answer: no shortcut, no hidden problem, no repair of a symptom. If the goal cannot be reached, say so with evidence.
Wanted:
- Fixed: <each requirement on its own line, with its numbers, names and limits>
- Taken for granted: <what is expected without being said, and why>
- Own idea, optional: <free to drop>
- Unknown: <open points and what to assume>
Context: <mod root, files to read first, exact errors, what was already checked or ruled out>
Limits: <what may change, what stays as it is, who else works on which files>
Done when: <what anyone can observe>
Proof: <the command or page that shows it>
If the request or a suggestion looks wrong, say so once, with the reason, and say what you would do instead. Then build what is fixed.
```

Before sending, read the user's messages once more against the list: each wish has its line, and none became weaker.
