<p align="center">
  <img src="https://raw.githubusercontent.com/hoopsmc/Agentic-HOI4-Modding/main/docs/images/logo.png" width="96" height="96" alt="Agentic HOI4 Modding">
</p>

<h1 align="center">Agentic HOI4 Modding</h1>

<p align="center">
  Skills, specialist agents, an offline wiki and HOI4 tools that let your coding agent build <em>Hearts of Iron IV</em> mods.
</p>

<p align="center">
  <a href="https://github.com/hoopsmc/Agentic-HOI4-Modding/releases/latest"><img alt="Download" src="https://img.shields.io/github/v/release/hoopsmc/Agentic-HOI4-Modding?label=Download&logo=github&color=2ea44f"></a>
  <a href="https://discord.gg/rAXesGcT2t"><img alt="Discord" src="https://img.shields.io/badge/Discord-Join%20Community-7289da?logo=discord&logoColor=white"></a>
  <a href="https://www.youtube.com/@ChaosRedux"><img alt="YouTube" src="https://img.shields.io/badge/YouTube-Chaos%20Redux-ff0000?logo=youtube&logoColor=white"></a>
  <a href="https://ko-fi.com/hoopsmccann"><img alt="Ko-fi" src="https://img.shields.io/badge/Ko--fi-Support%20the%20Project-ff5e5b?logo=kofi&logoColor=white"></a>
  <a href="https://github.com/hoopsmc/Agentic-HOI4-Modding/issues"><img alt="Issues" src="https://img.shields.io/badge/Bugs%20%26%20Ideas-Issues-24292f?logo=github&logoColor=white"></a>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/catalog.md">Skills and agents</a> ·
  <a href="https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/manual-setup.md">Manual setup</a> ·
  <a href="https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/runtimes.md">Coding clients</a> ·
  <a href="https://hoopsmc.github.io/Agentic-HOI4-Modding/">Guide</a> ·
  <a href="https://hoi4factory.app">Website</a>
</p>

Make focus trees, events, decisions, maps, characters, ideas, technologies and whole countries, fix broken script, balance the AI, make the art and test the mod in the running game. Works with Claude Code, Codex, Cursor, GitHub Copilot and [many more coding clients](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/runtimes.md).

**Website:** [hoi4factory.app](https://hoi4factory.app): downloads, docs and the HOI4 Agentic Setup web edition.

## What your agent can do

- **Content:** focus trees, events and event chains, decisions and missions, ideas and national spirits, characters and leaders, ideologies, technologies and doctrines, equipment and divisions, diplomacy and wars, on-actions, scripted triggers and effects, and localisation.
- **Maps:** states, provinces, strategic regions and new land, built and previewed with HOI4 Agent Tools.
- **Interfaces:** scripted GUIs, super events and frame animations, previewed as the game draws them.
- **Art:** focus icons, event pictures, portraits, flags and the rest at the game's sizes with hoi4-imagegen, plus ComfyUI portrait workflows.
- **Fixing and checking:** finds and fixes broken script, checks compatibility with other mods, audits AI behaviour, focus trees, decisions and localisation, and inspects save games.
- **Live testing:** plays and checks the mod in the running game through HOI4 Live Tools (optional).
- **3D units:** from one picture to a unit on the map (optional, [below](#3d-units-from-one-picture)).
- **Learns your preferences,** so you correct it once.

Every skill and specialist agent is in the [catalog](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/catalog.md).

## Get started

1. Download **[HOI4 Agentic Setup](https://hoi4factory.app)** from the website and create a mod or import an existing one. This is the way to install the kit.
2. Pick your coding client and the workflows you want. The app installs the kit, the HOI4 tools and the MCP registrations, and can update, repair or remove them later.
3. Open the mod in your coding client and describe what you want to build or fix.

New to this? The [first-run guide](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/first-run.md) lists what you need first (Hearts of Iron IV, Git and a coding client, then Python and Node.js for your system) and how to check that your agent works.

> [!NOTE]
> HOI4 Agentic Setup installs a pinned kit version. The Download badge and the [releases](https://github.com/hoopsmc/Agentic-HOI4-Modding/releases/latest) are kit packages for a manual install.

Windows or macOS warns about an unknown publisher the first time? That is expected for the free builds. Follow the [Run anyway and Open Anyway guide](https://github.com/hoopsmc/HOI4-Mod-Setup/blob/main/docs/RUN_ANYWAY.md).

Prefer to do it by hand? Follow the [manual setup](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/manual-setup.md).

Something missing or untested? See the [known limits](docs/known-limits.md). The agent also [learns your preferences](docs/learning.md), so you correct it once.

For how the setup app, the kit, the tools and ChaosX Bot fit together, see [How the agentic workflow works](https://docs.hoi4factory.app/agentic-workflow/).

## What you get

- **Project instructions** (`CLAUDE.md`, or `AGENTS.md` for other clients) with your mod name, prefix and game folder.
- **Skills and specialist agents** for focus trees, events, decisions, country content, interfaces and assets. See the [catalog](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/catalog.md).
- **An offline HOI4 wiki** (`hoi4_wiki/`) the agent can read and search.
- **HOI4 tools** that build, preview and check the mod (below).

## Tools

- **[HOI4 Agent Tools](https://github.com/hoopsmc/hoi4-agent-tools)** builds focus trees, events, decisions and maps, previews them, finds modding rules and fixes script.
- **[hoi4-imagegen](https://github.com/hoopsmc/hoi4-imagegen-mcp)** makes focus icons, event pictures, portraits, flags and the rest at the game's sizes. Sign in with ChatGPT or use an API key.
- **Live testing** (optional, Windows and macOS) drives the running game through HOI4 Live Tools. See the [live-testing setup](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/.claude/skills/hoi4-live-playtest/references/setup.md).
- **3D models** (optional; Windows, Apple silicon Macs and Linux from HOI4 Agentic Setup 1.0.0 on, not Intel Macs; see [3D setup](docs/3d-setup.md)) made with the Tripo Studio MCP (first choice) or in Tripo's website in your own browser (the cheaper route) or with Meshy, then Blender and `io_pdx_mesh`. See [3D units](docs/3d-units.md), or [3D resources](docs/3d-resources.md) for every 3D page, tool and link in one list.

## 3D units from one picture

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/hoopsmc/Agentic-HOI4-Modding/main/docs/media/3d/k08-tank-picture.webp" alt="The reference picture of a bronze and blue light tank, made with hoi4-imagegen"></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/hoopsmc/Agentic-HOI4-Modding/main/docs/media/3d/k09-tank-model.webp" alt="The 3D model Tripo built from that picture, rendered in Blender"></td>
  </tr>
  <tr>
    <td>The reference picture, made with hoi4-imagegen</td>
    <td>The model Tripo built from it, before the kit turns it into game files</td>
  </tr>
</table>

<p align="center">
  <img src="https://raw.githubusercontent.com/hoopsmc/Agentic-HOI4-Modding/main/docs/media/3d/k11-war-brood.webp" width="100%" alt="A large armoured creature unit stands among the armies on the map in the game">
</p>

In the game: the War-Brood of the Chaos Redux mod, made with the kit's 3D workflow, among the armies on the map. See [3D units](docs/3d-units.md) for the route and what is proven.

## More HOI4 Factory tools

<table>
  <tr>
    <td width="50%" valign="top">
      <h3><a href="https://github.com/hoopsmc/hoi4-script-extender">HOI4 Script Extender</a></h3>
      Lets mods react to battles, close borders and change the ground with ordinary script. Windows, open beta 1.20.3.
    </td>
    <td width="50%" valign="top">
      <h3><a href="https://github.com/hoopsmc/hoi4-blender-tools">HOI4 Blender Tools</a></h3>
      Open, edit, check and export the game's models and animations in Blender.
    </td>
  </tr>
</table>

## Repository layout

| Path | Contents |
| --- | --- |
| `.claude/` | The canonical skills, agents and settings (Claude Code) |
| `.codex/`, `AGENTS_template.md` | Codex |
| `.tools/clients/` | The files of every other client, which HOI4 Agentic Setup installs at their real place |
| `.tools/` | Synchronizers, repository checks, the MCP bootstrap and the 3D pipeline |
| `hoi4_wiki/` | The offline HOI4 wiki |
| `docs/` | Guides and references |

Skills, agents and instructions are written once, for Claude Code. `sh .tools/py.sh .tools/sync/generators.py` regenerates every other client's copy ([details](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/.tools/sync/README.md)).

## License

[Apache License 2.0](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/LICENSE), the same as HOI4 Agentic Setup. Third-party material keeps its own terms (see [NOTICE](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/NOTICE) and the [Super Events asset lineage](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/super_events/README.md)). Most `hoi4_wiki/` pages are adapted from the [Hearts of Iron IV Wiki](https://hoi4.paradoxwikis.com/Category:Modding) and its editors under CC BY-SA 3.0, and the kit's additions use the same license. `hoi4_wiki/SOURCES.json` lists each page's source page, revision and capture date, and `hoi4_wiki/LICENSE.txt` has the terms.
