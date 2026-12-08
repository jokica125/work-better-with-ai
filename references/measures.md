# What is measured and how

All from the logs on this computer: Claude Code's in `~/.claude/projects` and Codex's in `~/.codex/sessions` (plus Codex's own session list, read-only, to tell which sessions were started by a person). Not included: plain chat on claude.ai or chatgpt.com, sessions on other computers or in the cloud, other tools, deleted logs. Codex stores older sessions compressed; they are read with Python 3.14 or newer, or with the `zstd` program if it is installed. Without either, the script says how many it left out. The session that is running the audit is left out.

## Prices

Dollar figures estimate what the same use would cost at list prices. On a subscription they show volume, not what was paid.

Prices are not fixed in the script, because models and prices change:

1. Claude Code writes the cost of its own calls into the logs. Where there is enough of that, the script works the price of each Claude model out of those records.
2. Otherwise it uses `references/prices.json`, a dated starting list. Where the logs hold some cost records for the model, the list price is scaled to match them.
3. Entries in `<out>/prices.json` win over both. That is where a looked-up price for a new model goes.
4. A model with no price from any of these is left unpriced: its tokens are reported, its dollars are not, and the report says so. The script never borrows another model's price.

Model names are taken from the logs as they are, so a model released after this skill was written shows up under its own name. When the starting list is more than six months old the script says so.

## Measures

| Measure | How |
|---|---|
| Estimated value of use | Tokens of every model call × price per model (input, output, cache read, cache write). |
| Very long session | The session holds 300k tokens or more, or 70% or more of the model's context window when the log gives the window (Codex does). |
| Prompts typed into a very long session | Share of the person's own typed messages sent when the session was already very long. |
| Cost of re-reading long history | Cost of the history re-read beyond 150k tokens per call on the main thread. Not all of it is avoidable; 150k is a choice, not a standard. |
| Restart after a break | Cost of reloading a session of more than 50k tokens after a break of more than an hour. |
| Limit hits | Claude Code: messages in the log saying a usage, weekly, monthly or per-model limit was reached. Codex: the log's own limit readings reaching 100%, counted once per limit window. |
| Helper agents | Calls made by helper agents (subagents) the assistant started, attached to the session a person started. Codex's automatic safety reviews are counted separately, not as helper agents. |
| Smaller-model scenario | Helper-agent tokens repriced on the dearest model of the same maker that the person has actually used and that costs at most 60% of the original. A scenario, not a saving: whether quality holds has to be tried. |
| Reasoning effort | Estimated value of use by the effort level the log records for each call. |
| Tool failures | Tool calls the log marks as failed, as a share of tool calls with a recorded result. |
| Last 30 days against the 30 before | The same measures for the two windows ending on the last day with activity. |

## Reading

A reader model reads a shortened transcript of each sampled session (messages cut, tool output removed, sessions over 400k characters cut to the first and last 200k) and fills in a fixed form (`reader-brief.md`): outcome, whether the result was checked and accepted, rework, corrections by cause, the first message, advice.

- Sample: two thirds are the sessions that used the most, one third are picked at random from the rest, short ones included. The report always says how many of how many sessions were read. Findings describe the sessions read.
- It is one model's judgement on one pass, not independently checked. Corrections in a cut middle are missed.
- A reader may answer "cannot tell"; such sessions are left out of the share they would affect, and the report gives the number it could judge.
- If a session went on well after it was read, it counts as unread and is read again.
- Verdicts made under older reading rules are not mixed in; the script says how many it ignored.
- Advice is ranked by how often its evidence shows up in the person's own sessions.

"What the assistant helps most with" may also quote the notes Claude Code's own `/insights` command leaves on the computer, if the person has run it; that is a separate, smaller sample and is labelled as such.

## Patterns (insights.json)

After the reading, the assistant running the skill looks across all session records and writes the patterns, rules and strengths shown at the top of the report. The script keeps an item only if it names at least two sessions that were really read (one, when fewer than six were read), and prints that count itself. So "seen in 9 of 35 sessions read" is a count of sessions the assistant listed, checked against the list of sessions read; the wording of the pattern is the assistant's judgement. The file is tied to the set of sessions read and is ignored, with a note, once that set changes. Nothing from it goes into the shared file.

The table by kind of work shows, per kind: sessions read, how many ended finished or mostly finished, corrections per 100 prompts, and estimated value. Kinds with fewer than two sessions are left out. Its counts are in the shared file; the patterns are not.

## Before and after

`trend` compares two stretches of time. The script notes the date of every run in `meta/runs.json`. When an earlier run is at least 7 days old (and at most 120), the split is that day: the days since then against the same number of days before. Otherwise it is the last 30 days against the 30 before. From the logs: prompts, estimated value, share of prompts typed into a very long session, stops per 100 prompts, limit hits. From reading, only when at least three sessions that started in each stretch were read: corrections per 100 prompts and the share that ended finished or mostly finished. A number is called better or worse only when it moved by at least a tenth and by a minimum amount (3 points for shares, 1 per 100 prompts, 1 limit hit, 5 points for finished); otherwise "about the same". Amount of use is shown without a verdict.

## Month by month

`monthly` holds the same numbers for every calendar month in the logs. The first and the current month are usually incomplete and are marked so; the comparison is between the last two complete months that have a value. Reading-based numbers (corrections per 100 prompts, share finished) are given for a month only when at least three sessions that started in it were read, so a first run with 15 sessions read usually shows them for one or two months. Reading more sessions fills in more months. Better, worse or about the same is decided as in the before-and-after table.

## Stops

A stop is the person interrupting the assistant mid-answer or refusing an action it wanted to take (Claude Code: a "[Request interrupted" entry; Codex: a `turn_aborted` event). Counted in the person's own sessions, once per event even when a session was forked. At 10 or more stops and 10 or more per 100 prompts the report suggests asking for a short plan first.

## Limits by day

`limit_days` holds the number of limit hits per calendar day (local time). The report draws the last 26 weeks as one square per day and names the weekday when at least 35% of four or more hits fall on it.

## Plan

`plans` in `prices.json` lists monthly subscription prices as found on the vendors' pricing pages on the date given there. The report sets the last 30 days of use, at list prices, against them per tool: below the cheapest plan, between two plans, or above the largest. When the person says what they pay (`--plan`, kept in `plan.json`), their own plan is used and the report says how many times its price the use was worth. A tool with use on models that have no known price is never called under-used. This is a yardstick for "is the plan used", not a saving.

## The team view

Every chart has one row per person, labelled with the name on their file. In the grid of patterns a cell is shaded by how often the pattern shows for that person, and framed when it passes the same threshold at which their own report recommends a change. Reading-based cells are fractions of the sessions read for that person, often a small number, so a single cell is a hint, not a measurement. "The next step for each person" takes the first item of that person's own report (their habits before setup) and one thing that already goes well. "Is the team getting better" is one grid: per person and measure, the last complete month, an arrow for the direction of the number and the month before; green and red mark a change for the better or worse, no colour a change too small to call (for limit hits: fewer than three in both months, or a change of one). When people have run the analysis before, the same grid can be switched to "since each person's last report". Below it, one line chart per measure with a line per person on one scale, ending at the last complete month; with more than eight people the lines are grey and the team median is drawn over them. The plan table and the limit calendars are per person as well.

## The shared file

Built field by field from an allowed list: counts, shares, dollar estimates and names from fixed category lists, plus the person's name (always). It also carries the before-and-after numbers, limit hits per day and, if the person said it, what their plan costs a month. A category a reader made up is dropped. It has no session titles, messages, quotes, file names, free-text advice or hours worked, and personal use is folded into "other". It still describes how one named person works, so it is theirs to send or not.
