# work-better-with-ai

A skill for Claude Code and OpenAI Codex that shows you what to change so you correct the assistant less, hit usage limits less and finish more of what you start. For a team, it shows who needs which kind of help.

Other tools tell you what your AI costs. This one tells you what to do differently, and your sessions never leave your computer.

You ask your assistant "how am I doing with Claude?" (or Codex). It reads the session logs already on your computer and writes a report you open in the browser. No API key, no terminal work, nothing uploaded by the skill.

![Team page built from five invented people](docs/team-demo.png)

*The team page, built here from five invented people.*

## What you get

**For you (private, stays on your computer)**

- The few habits that cost you the most, each with the sessions it showed in, one thing to do differently next time and how to tell it helped.
- Standing rules to paste into your assistant's instructions, built from what you had to repeat.
- What already works and is worth keeping.
- Where the use goes: the largest sessions, week by week, by model, main conversation against helper agents, and how much is spent re-reading long history.
- Why you correct the assistant, by cause, how often you stop it mid-answer, and how different kinds of work end.
- Month by month: one small chart per measure across every month in your logs, with the last two complete months compared.
- Is it getting better: the time since your last report against the same stretch before it, so you see whether the changes helped.
- Usage limits as a calendar, one square per day, so a habit like "every Thursday" shows.
- Are you using what you pay for: your last 30 days at list prices against what a plan costs.
- Every chart has a PNG button, for pasting into slides.

**For a team lead**

- Each person gets one small file to send: counts and fixed categories only. No session titles, no messages, no file names.
- The lead combines those files into one page: every person by name, how their sessions end, where each one needs help, the one next step for each person, whether the team is getting better (who moved which way last month, and every measure as a line per person across the months), what to practise first as a team, shared instructions worth adding for everyone, and whether each person's plan fits their use.

## Install

The same folder works in both tools.

Claude Code:

```bash
git clone https://github.com/jokica125/work-better-with-ai ~/.claude/skills/work-better-with-ai
```

Codex:

```bash
git clone https://github.com/jokica125/work-better-with-ai ~/.codex/skills/work-better-with-ai
```

It needs Python 3 and nothing else. Then ask, in a new session:

> How am I doing with Claude? What should I change?

For a team, each person runs it and sends their `ai-usage-summary-<name>-<code>.json`. The lead puts the files in one folder and asks:

> Combine these usage summaries into a team view.

Reports come in English or Croatian. The default is Croatian; say "in English" to change it.

## How it works

1. A script counts what can be counted from the logs: sessions, prompts, tokens by model, long sessions, limit hits, helper agents. Dollar figures estimate what the same use would cost at list prices; on a subscription they show how much you used, not a bill.
2. It prepares shortened transcripts of a sample of sessions (two thirds the costliest, one third at random). Your assistant reads them with helper agents and writes a short verdict for each: what kind of work, how it ended, what was corrected and why.
3. Your assistant looks across the verdicts and writes the patterns, rules and strengths. An item is kept only if at least two sessions back it.
4. The script builds the report and the file to share.

Reading sessions uses your normal plan. Reading more sessions gives better findings and uses more of it; the skill tells you how many it read and says the findings describe that sample.

## Privacy

- Everything runs on your computer. The skill sends nothing anywhere; the only thing that leaves is what your assistant normally sends to its own model while reading.
- `report.html`, `insights.json`, `verdicts/` and `meta/` are private. They contain session titles and descriptions of your work. Do not share them.
- The file to share holds numbers and fixed categories, and **always carries your name**. If you tell the assistant what your plan costs, that amount is in the file too. The team page shows every person by name. Know this before you send it.
- Passwords, keys and tokens are masked before a transcript is read: known key formats, long codes, and values that follow words like "password" or "token" with a `:` or `=`.

## Limits worth knowing

- Masking does not catch a password written as a plain word with nothing marking it as one.
- Findings come from a sample. People do different work, so the team page is for deciding who needs which help, not for ranking.
- Different models judge differently. In our tests Codex read the same kind of sessions more strictly than Claude, so compare people only when the same assistant did the reading.
- Models without a known list price are counted in tokens and left out of dollar figures; the report names them.
- Prices are in `references/prices.json` and need updating when list prices change. Plan prices there were read from the vendors' pricing pages on the date in the file; the plan comparison is a yardstick, since list prices and subscriptions are not the same thing.
- The before-and-after table needs time: on a first run it compares the last 30 days with the 30 before, and reading-based rows appear only when at least three sessions were read in each period.

## Layout

```
SKILL.md                      the instructions your assistant follows
scripts/audit.py              counting, report, file to share
scripts/team.py               team page
scripts/logs.py               reading Claude Code and Codex logs, masking
scripts/viz.py                charts, light and dark
references/reader-brief.md    how one session is judged
references/insights-brief.md  how patterns are written
references/measures.md        what every number means
references/prices.json        list prices
```

## Hrvatski

Skill za Claude Code i Codex koji pokazuje što promijeniti da rjeđe ispravljate asistenta, rjeđe udarate u ograničenja i dovršite više posla. Pitate asistenta „kako da bolje radim s Claudeom?”, on pročita zapise sesija na vašem računalu i složi izvještaj na hrvatskom. Izvještaj ostaje kod vas. Za tim svatko pošalje jednu datoteku s brojkama i kategorijama, pod svojim imenom, a voditelj ih spoji u stranicu koja pokazuje kome treba koja pomoć.

## License

MIT
