# First run

From download to a working agent in a few minutes. These are the steps HOI4 Agentic Setup's own fresh-install test follows on Windows and Linux, so each one has been checked.

## Before you start

You need a copy of Hearts of Iron IV, Git (on Windows, [Git for Windows](https://git-scm.com/download/win), which also provides the `sh` the project hooks use) and a coding client (Claude Code, Codex or another one the app lists).

**Accounts and costs.** HOI4 Agentic Setup, the kit and the HOI4 tools are free. The coding client needs its own account with its vendor, and most need a paid plan or API credit. Generated images use your ChatGPT sign-in or an image API key. 3D units (optional) use your own Tripo account (the [Tripo referral link](https://studio.tripo3d.ai/?utm_source=creator_invite&utm_medium=linkcopy&utm_campaign=referral_landing_page&invite_code=WZ7AIS&uid=2251799817726814) gives sign-up benefits).

Setup also needs these on your computer, and cannot install them for you:

- **Windows:** Python 3.13 from [python.org](https://www.python.org/downloads/windows/) (3.10 or newer works, but the 3D option needs 3.11 to 3.13, not 3.14). Node.js is optional: if it is missing, the HOI4 Agent Tools bootstrap installs Node.js 24 for your Windows user. If you already have a newer Node.js, such as 26, install Node.js 24 instead, because HOI4 Agent Tools supports only 22.19 or newer within 22, and 24.
- **macOS:** Python 3.13 from [python.org](https://www.python.org/downloads/macos/) or Homebrew (3.10 or newer works; check `python3 --version`, the one from Apple's Command Line Tools can be older). Node.js is not needed. HOI4 Agent Tools needs an Apple silicon Mac. See the [macOS guide](macos.md).
- **Linux:** Node.js 22 (22.19 or newer) or 24 from your package manager, so that `/usr/bin/node` is owned by a package. The distribution packages of Ubuntu 22.04 (Node 12), Ubuntu 24.04 (Node 18) and Debian 12 (Node 18) are too old. NodeSource's `node_22.x` repository works. A Node from nvm, a tarball or a Windows install in WSL does not count, and the Node check blocks the install. Python 3 is the system `python3`. See the [Linux setup guide](linux.md).

## Install

1. Download [HOI4 Agentic Setup](https://github.com/hoops-mccann-dev/HOI4-Mod-Setup/releases/latest). On Linux run `sudo apt install ./HOI4-Mod-Setup-linux-x64.deb` from the folder you downloaded it to. If the system warns about an unknown publisher, follow the [Run anyway guide](https://github.com/hoops-mccann-dev/HOI4-Mod-Setup/blob/main/docs/RUN_ANYWAY.md).
2. On "Start a mod project", choose **Create new mod** (or **Import existing mod** for a mod you already have). Pick the assistant that helps you fill in the next screens.
3. Enter the mod name and a one-line description, then approve the project folder and descriptor path the assistant suggests.
4. Choose your coding client under "Coding environments". Leave "Install hoi4-imagegen" checked if you want generated images.
5. Accept the defaults on the workflow and credential screens. Live testing and 3D are optional and can be added later.
6. Choose Skip Git setup if the mod is not a repository yet, then review the changes and select **Start installation**. The app downloads the pinned kit, installs it and runs the HOI4 Agent Tools bootstrap and health check. This takes about one to two minutes.
7. "Project ready" means the instructions, skills, wiki and MCP registrations are in place and the HOI4 Agent Tools server answered its health check.

## Check that your agent works

1. Open the mod folder in your coding client and approve the project MCP server when it asks.
2. In Claude Code, run `/mcp`. `hoi4_agent_tools` should show as connected.
3. Ask: "Use hoi4_mod_index on this mod." The agent should return an index of your mod without errors.
4. Then describe what you want to build, for example "Add a focus tree for my country", or a whole mod in one line, such as "Make a mod where the Hanseatic League comes back as a Baltic power". For a whole mod the agent drafts a short brief, asks one batch of questions with a suggested answer for each (reply "use your suggestions" to accept them all), then builds the mod feature by feature, a playable core first, and keeps going until its completion check passes. Its plan and progress stay in `docs/mod/`, so a new session picks up where the last one stopped.

If a step fails, open the app, choose **Manage an existing project** on the start screen (or **Manage installation** on the Ready screen), then **Update and repair**, and reconnect the client. Problems and ideas go to the [issue tracker](https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/issues).
