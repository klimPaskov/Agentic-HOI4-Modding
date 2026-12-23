# Hand over a wish

1. Write the task in the form of [the brief](../../hoi4-subagents/references/brief.md). It carries the meaning, never their words.
2. Give it to the first of these that works:
   - **A chat already builds it and you can message chats:** send it the brief's path and one line.
   - **A chat already builds it and you cannot:** save the brief under `docs/plans/<feature_slug>/` and add one line to `docs/plans/requests.md`: `- <date> <brief path>: <what and how urgent>`. In Claude Code running chats get that line at their next step. The builder deletes its line when the work is done. Other clients run no such hook, so tell the user to say "check the requests" in the building chat, and why.
   - **Nobody builds it and you can start a chat:** offer that when the user will want to talk with the builder.
   - **Otherwise:** run the specialists of `hoi4-subagents` from this chat.
3. Tell them in one to three lines who has it and what you concluded or added yourself. That is where they correct you.

Do not show the brief or ask whether you may send it. A yes the builder's gate needs (a plan or a change to it, money, publishing) comes from the user's own message in that chat: say early that it will ask. A builder that disagrees on a technical point decides it. If it touches what the user wants, bring them both arguments and your view.
