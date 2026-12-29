# Persuasive Sales Copywriter

A Claude skill for writing persuasive, ethical sales copy. It combines seven psychological levers of influence with four copywriting and sales frameworks, and it only uses famous quotes it can trace to a source.

## What it does

- **Writes sales copy:** landing pages, ads, emails, sales pages and outreach.
- **Plans sales calls:** discovery questions based on SPIN Selling.
- **Designs customer journeys:** onboarding and other multi-step flows.
- **Spots manipulation:** checks a pitch or message for pressure tactics and suggests how to respond.
- **Finds real quotes:** looks up quotations and checks the exact words against the original book.

## What it uses

**Levers of influence:** Reciprocation, Commitment & Consistency, Social Proof, Liking, Authority, Scarcity and Unity.

| Framework | Stands for | Best for |
| :--- | :--- | :--- |
| PAS | Problem, Agitate, Solve | Landing pages, social ads, short copy |
| BAB | Before, After, Bridge | Emails, case studies, cold outreach |
| AIDA | Attention, Interest, Desire, Action | Sales pages, ad campaigns, promo emails |
| SPIN | Situation, Problem, Implication, Need-Payoff | High-ticket B2B and consultative sales |

## Install

**Claude Code:** copy `SKILL.md` and the `scripts` folder into `~/.claude/skills/persuasive-sales-copywriter/`.

**Claude app:** put `SKILL.md` and the `scripts` folder inside a folder called `persuasive-sales-copywriter`, zip that folder, and upload it as a skill in Claude's settings.

## Example requests

- "Write a landing page for my online course using PAS."
- "Draft a cold email to local cafe owners using BAB."
- "Give me SPIN questions for a discovery call."
- "Is this sales email manipulative?"
- "Find a verified Benjamin Franklin quote about time."

## Quote lookup

The skill runs `scripts/quotes.py` for you. To use it yourself, you need Python 3 and an internet connection:

```bash
python3 scripts/quotes.py author "Benjamin Franklin" --find time
python3 scripts/quotes.py topic "Persuasion"
```

It can only verify books on Project Gutenberg, so it mostly covers older, public-domain authors. If nothing can be verified, the skill says so instead of making up a quote.

## Files

| File | Purpose |
| :--- | :--- |
| `SKILL.md` | The skill's instructions |
| `scripts/quotes.py` | Finds and verifies quotes |

## Credits

- The seven levers are based on the work of Robert B. Cialdini, author of *Influence: The Psychology of Persuasion*.
- SPIN Selling was developed by Neil Rackham, author of *SPIN Selling*.
- Quotes are found and checked using Wikiquote, Wikidata, Gutendex and Project Gutenberg.

This is an independent summary. It is not affiliated with or endorsed by these authors or sites.
