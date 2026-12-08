# Strap

Strap reads an invoice, checks it against inventory, decides whether it can be paid, and pays it.
A person is asked only when something needs a second look.

Built for the [Galatiq invoice case](https://github.com/galatiq-ai/galatiq-case-invoices):
Acme Corp loses $2M a year to manual invoice processing, with a 30% error rate and 5-day delays.

**What changes for Acme**

- A clean invoice is paid in seconds, with no one touching it.
- A bad invoice is rejected with the exact reason: "GadgetX: 20 requested, 5 in stock."
- Anything unusual waits for one click from a person, with the reasons listed.
- The same invoice is never paid twice.

## Run it

You need [uv](https://docs.astral.sh/uv/) and an API key from Anthropic or xAI.

```bash
uv sync
cp .env.example .env          # then put your API key in .env
uv run python main.py --invoice_path=data/invoices/invoice_1001.txt
```

Other commands:

```bash
uv run python main.py --all                       # run every sample and print the scorecard
uv run python main.py --resume <run id> --approve # decide an invoice that is waiting (or --reject)
uv run python main.py --reset                     # forget all processed invoices
uv run pytest                                     # the tests; no API key needed
```

Every step is also written as one JSON line to `logs/runs.jsonl`. The inventory database
(`var/inventory.db`) is created on the first run.

## The web page

This part also needs [Node](https://nodejs.org) 20.9 or newer and [pnpm](https://pnpm.io).

```bash
uv run uvicorn strap.api:app --port 8000          # terminal 1
pnpm --dir web install && pnpm --dir web dev      # terminal 2, then open http://localhost:3000
```

Run a sample or upload an invoice, watch each stage fill in, and approve or reject
anything that is waiting.

## How it works

```
read file -> extract -> check -> validate -> check -> approve <-> critique -> outcome
              model     code     model+tool   code     model       model       code
```

1. **Extract.** A model reads the file (PDF, text, JSON, CSV, XML) into one invoice record.
   It copies what is printed and never fixes a number.
2. **Validate.** A model agent looks each item up in the inventory database. Code then checks
   quantities against stock, prices, the currency and the payment ledger.
3. **Approve.** One model recommends approve or reject. A second model reviews that
   recommendation and can send it back once.
4. **Outcome.** Plain code decides, in this order:
   - a hard rule failed → **rejected**
   - anything flagged, or the two models did not cleanly agree → **a person decides**
   - otherwise → **paid**

Two rules run through all of it:

- **Code has the last word.** The model can cause a rejection or ask for a person. It can never
  cause a payment that the rules do not allow.
- **Every model step is checked by code.** If the check fails, the model gets one or two more
  tries with the exact error, and then the invoice fails safe.

The rules and thresholds are in [`strap/rules.py`](strap/rules.py) and
[`strap/config.py`](strap/config.py). The graph is in [`strap/graph.py`](strap/graph.py).

## What should happen to each sample

`uv run python main.py --all` runs all 23 files (the case's 20 plus 3 of mine) and compares
each result with [`data/answer_key.csv`](data/answer_key.csv).

| Result | Files | Why |
|---|---|---|
| Paid | 1001, 1004, 1006, 1011 (PDF), 1015 | clean, in stock, under $10,000 |
| Rejected | 1002, 1005, 1007, 1013 | more requested than is in stock (1007 and 1013 also have totals that don't add up) |
| Rejected | 1003 | item has zero stock |
| Rejected | 1008, 1016 | item is not in the inventory |
| Rejected | 1009 | no vendor, negative quantity |
| Rejected | 1011 (text), 1012 (text) | duplicates of an invoice already paid or waiting |
| Waiting on a person | 1004 revised | same invoice number, different total |
| Waiting on a person | 1010 | a line priced 20% above the usual price |
| Waiting on a person | 1012 (PDF) | scanner damage was corrected while reading |
| Waiting on a person | 1014 | invoice is in EUR |
| Waiting on a person | 3 extra files | over $10,000; a misspelled item; a request to change bank details |

## Model

Claude (`claude-opus-5-5`) by default. To use Grok, change two lines in `.env`:

```bash
STRAP_MODEL=xai:grok-4.7
XAI_API_KEY=<your key>
```

## Left out on purpose

- Reading scanned images (the sample PDFs contain text).
- Currency conversion. A non-USD invoice goes to a person.
- Reducing stock after a payment. The case expects stock to stay fixed.
- Checking invoices against purchase orders or an approved-vendor list. The case provides only
  inventory.
- Running several invoices at the same time. They are processed one by one.
- Logins and multiple users.
