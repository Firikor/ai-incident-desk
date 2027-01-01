# AI Incident Desk

Twice a day this looks for AI hacks, broken records, new capabilities, failures, government action and important statements. It checks each claim against a list of trusted sources, then updates a web page and a database that a messaging app can read. It is free to run on GitHub with a free AI key.

## Set it up

1. **Make a public GitHub repository** and put these files in it, including the `.github` folder. (On a Mac, press Cmd+Shift+. in Finder to see that folder.)
2. **Add a free AI key.** Create one at https://console.groq.com/keys. In the repository, open Settings > Secrets and variables > Actions > New repository secret. Name it `GROQ_API_KEY` and paste the key there. Never put a key in a file.
3. **Turn on the page.** Settings > Pages > Deploy from a branch > `main`, folder `/docs` > Save.
4. **Start it.** Actions > Incident desk > Run workflow. After that GitHub starts it by itself, two or three times a day. Nothing of yours needs to be switched on. The times vary, because GitHub skips many scheduled starts; the desk asks four times an hour and does a full run once 7 hours have passed since the last.

The page address is `https://YOUR-NAME.github.io/YOUR-REPOSITORY/`. The first run takes a few minutes.

If the run log lists a source as "not working", the desk carries on without it. Fix or remove that source in `config.json`.

## The daily round-up

Once a day, on the first start after 6:00 UK time, the desk writes one message with everything new since the last one, in three parts: safety, capabilities and government. Each part has up to five stories, with how well each is backed and links to its sources, the most convincing first (the organisation's own statement, then the big newsrooms listed in `strongest_news`). Stories without a good source come last, under "Not verified", and mistakes in earlier round-ups are corrected at the end.

- **To copy and paste:** `docs/roundup.txt` always holds the latest one. Its address is `https://raw.githubusercontent.com/YOUR-NAME/YOUR-REPOSITORY/main/docs/roundup.txt`
- **Past ones:** the folder `docs/roundups` keeps one file per day, named by date.
- **For a sender:** the `roundups` table in `desk.db` holds one row per day: `SELECT day, message FROM roundups WHERE day > ? ORDER BY day`
- **To see one now:** Actions > Incident desk > Run workflow, and tick the round-up box. That is only a preview.

Change the hour, time zone, length and minimum importance under `roundup` in `config.json`. Every sentence comes from a report that was already checked. The AI only sorts them into parts and spots repeats.

## Optional extras

Add these as secrets in the same place:

| Secret | What it does |
| --- | --- |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | Back-up free AI for when the first runs out for the day. Only `:free` models are used on OpenRouter. For Gemini, use a key from a project without billing, or it can cost money. |
| `DISCORD_WEBHOOK` | Posts new and changed reports to a Discord channel. |
| `X_BEARER_TOKEN` | Searches X directly. **X charges for this**, about $0.005 per post read. The desk plans for at most $5 a month (`x_monthly_budget_usd`). Set a spending limit in X's own console too. |

**To check one X post yourself:** Actions > Incident desk > Run workflow, and paste its link.

## The database (for WhatsApp or anything else)

Every run saves `desk.db`, a SQLite file, to the `desk-state` branch. Download address: `https://raw.githubusercontent.com/YOUR-NAME/YOUR-REPOSITORY/desk-state/desk.db`

| Table | Holds |
| --- | --- |
| `updates` | Messages ready to send, already in WhatsApp's format. Rows are only ever added |
| `roundups` | The daily round-up, one row per day |
| `reports` | The current version of every published report |
| `sources` | What backs or contradicts each report, with links. Stance `unverified` marks where a claim without a good source was seen |

A sender needs one query. It remembers the last `id` it sent:

```sql
SELECT id, message FROM updates WHERE id > ? ORDER BY id
```

**Before switching a sender on for the first time, set its last id to `SELECT MAX(id) FROM updates`.** Otherwise it sends the whole history at once.

Only reports scoring at least `send_min_importance` (70 in `config.json`) become messages. Raise it for fewer. The database is public if the repository is public.

## How it decides

| Level | Rule |
| --- | --- |
| Confirmed | Two trusted outlets with different owners, or one outlet plus the company or speaker |
| Straight from the source | The company, person or regulator said it themselves and no outlet has backed it. An organisation's own website counts for stories about it |
| One source | One trusted outlet, or several with the same owner or near-identical text |
| Disputed | A trusted source denies or contradicts it |
| Automation failed to find a good source | Someone claims it, but no trusted source was found. It may be true, false or badly matched. It is rechecked for 48 hours and moves up if a source appears |
| Not shown | Only while the free AI allowance is used up, if a trusted source denies a claim nobody backs, or if the only post about it was removed |

- The AI only judges whether an article matches a claim. Fixed rules in `desk/verify.py` set the level.
- The AI must copy words from the source as proof. If those words are not really there, its answer is ignored.
- A second AI pass compares each headline with its sources before it is sent. If a sent report turns out to be worded wrongly, a message starting "Correction" follows.
- An outlet that only repeats another one ("Reuters reports", "reportedly") does not count as a second source.
- A headline or summary with a number that no source contains is thrown away.
- An X post is never proof of an event. A listed person's post only proves what that person said.

Without an AI key it matches by keywords. That is noisier, and it uses the source's own headline instead of writing one.

It can still be wrong, mostly by matching two similar stories. Open the sources before you act on a report.

See `BACKTEST.md` for how it did on October to December 2026.

## Where it looks

- **X, for free:** daily AI Twitter recaps in newsletters, X posts linked on Techmeme and Hacker News (under either `x.com` or `twitter.com`), and X's public embed service to read the original post. This finds what is widely shared, often hours later. It does not see all of X.
- **Companies and news:** the feeds in `config.json`.
- **Wider search:** switched off. GDELT refused every request (`news_searches_per_run` turns it back on). Google News does not allow automated reading, so each report has a Google News link to click instead.

- **Regulators and safety agencies:** UK (FCA, CMA, NCSC, Bank of England, government), US (FTC, SEC, FDA, CISA, NIST, FBI) and EU. Their AI warnings are always kept, whatever the AI thinks of them. The UK's ICO blocks automated readers, so its news only arrives through other outlets.

To catch up after a gap: Actions > Incident desk > Run workflow, and set how many hours to look back.

## Change it

Edit `config.json`: `trusted` (outlets that count as proof), `companies`, `people` (X accounts whose statements count), `leads` (places to look), and `publish_min_importance` (lower it for more reports, raise it for fewer).

To run it on your own computer, install Python 3.10 or newer, set `GROQ_API_KEY`, and run `python run.py`. To view the page, run `python -m http.server -d docs` and open http://localhost:8000. To run the tests, use `python -m unittest discover -s tests`.
