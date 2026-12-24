# What makes this mod its own

Part of the [hoi4-new-mod](../SKILL.md) skill. Read it before the first message of every whole mod except a quick try. A country with a pretty flag, a leader in a coat and reused icons can belong to anybody. This page finds what belongs to this one only, by yourself, also when the user names no wish.

## 1. Research at minute 0, side by side

Send four helpers in the background (`general-purpose` in Claude Code, on the smaller model) in the same message that asks the user the first question. They search the web and the installed game while the user answers. Each returns at most 12 finished lines for `docs/mod/research.md`, `- [kind] fact, and what the mod can do with it (source: title and address)`, and no other text. They write no file.

| Helper | Looks for |
| --- | --- |
| Sources, `[myth]` or `[history]` | Who wrote it and when, versions that contradict each other, names of rulers, places and peoples, laws, customs, the disaster |
| Afterlife, `[history]` | Expeditions, maps, theories, frauds and books about it, above all what people in the 1920s and 1930s believed and did |
| Look, `[art]` | Buildings, dress, hair, metals, symbols, script, colours: from finds, old prints and paintings, each with the place it is shown |
| Games, `[vanilla]` and `[mod]` | What the base game and known mods already do with such a country, so that yours does something else |

A fact is a name, a number, an object or an act: "Its kings hunted a bull without weapons every fifth or sixth year", never "It had a rich culture". Write the lines into `research.md` when they are back. While your question to the user is open, a returning helper is no reason to ask it again: one short line about the best find is enough. Everything after this uses them.

## 2. Three directions that differ in idea

Not three ideologies or three sizes of one idea. Each says in two sentences what the country IS in 1936, what the player does there that no other country can do, and what can destroy it. Name the fact each one grows from.

## 3. One signature mechanic

Write it into `docs/mod/identity.md`. You propose it when the user has no wish of their own.

- It comes from a fact in the research. Take the fact away and the mechanic makes no sense.
- Its state changes every month by itself (`on_monthly_<TAG>`, which runs for this country only and needs no permission), and the player sees why.
- At least three choices, each with a price that hurts.
- There is a way to win big and a way to lose the country.
- It has its own window, and it touches the map, the focus tree, events and the AI.

| | Prester John's kingdom |
| --- | --- |
| Generic | "Faith" from 0 to 100, a button for more, a button for less, a bonus at 80 |
| Its own | A letter about 1165 promised Europe a king with endless armies. Every month the court decides what the next letters promise: soldiers, gold or a relic. Belief abroad brings allies and money. Expeditions come to see for themselves, and each promise they find empty turns a friend away. Win: the powers march for a king they never saw. Lose: the letters are exposed and everyone who believed comes to collect |

Build it right after the land and the tag, before the wide focus tree. The window follows `hoi4-scripted-gui/references/own-window.md`. The first focuses, the first event and the starting spirit all speak about it.

## 4. The look sheet

The `## Look` part of `identity.md`: shapes, metals, two or three colours as hex, at least five motifs, script or ornament, and people (faces, hair, dress, headgear). Each line names a fact. Copy the sheet into every picture prompt: flag, leader, focus icons, window, event pictures. The flag uses a sign from the sources, not a landscape. The leader wears what the sources describe, brought to 1936, never just a suit or a coat.

Own pictures: flag, leader, window, the picture of the first event, and the first five focuses of each main branch. Order them early and in the background. The rest may reuse the game's.

## 5. The swap test

Before you show the flag, the leader, the mechanic or the first version, replace the country's name in your head. What still fits another country goes back.

A fresh helper judges it: flag, leader and mechanic as soon as the first flag and portrait exist, in the background, because a flag that turns out generic at the end is made again while the user waits. The first event follows with its picture, before the `playable` stop. The helper gets the pictures, the mechanic in three sentences and the first event, with the country's name replaced by "X" and no word about what it should be, and answers for each piece which country or legend it belongs to and which others it would fit as well. Repair every piece that fits others and ask a new helper, once. After that the user decides, in a live build at once: show the piece, say in one sentence what the judge missed, and go on building. No third round of a picture without their wish. When they keep it, write `- <piece>: accepted "<their words>"`. Save the last answer as `docs/mod/audits/identity.md`: one line `- <piece>: own` or `- <piece>: generic`, each with the reason, for at least `flag`, `leader`, `mechanic` and `event`, then `Judge: <agent>` and `Verdict: pass`.
