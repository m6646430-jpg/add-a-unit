# Can I add a unit to this house?

A free AI agent for real estate agents. Type an address and the buyer's question. It reads the city's own map and the official zoning by-law, then answers in plain words, with the by-law section and page for every rule.

**Works for Windsor, Ontario only** (zones RD1.1 to RD1.5 and RD2.1, detached house). For any other city it needs to be set up with that city's map and by-law.

**Information only. Not legal, planning or investment advice. The city has the final word.**

## How it works

| Step | Who | What it does |
|---|---|---|
| 1. Map | code, no AI | Finds the lot on the city map: zone, lot size, buildings, site exceptions |
| 2. By-law | code, no AI | Pulls the rules for that zone from the official by-law PDF. Every quote is re-checked word for word. A quote that is not found is left out |
| 3. Analyst | AI model | Answers the buyer's question using only those quoted rules |
| 4. Checker | a second AI model + code | Confirms every cited section and page really is in the report. If not, the answer goes back |

The answer has five parts: short answer, confirmed by the by-law, watch out, not known yet, and questions to ask the city.

## Run it

You need Python 3.9 or newer and one key from [openrouter.ai](https://openrouter.ai).

```bash
pip install -r requirements.txt
export OPENROUTER_API_KEY=your-key
python3 unit.py --web
```

Then open http://localhost:8765 and type an address in the city's format, for example `123 MAIN ST`.

Or in the terminal:

```bash
python3 unit.py "123 MAIN ST" "Can my buyer add a basement suite and a backyard home?"
```

The first run downloads the official by-law PDF from the city's website (about 5 MB).

## Cost

The code is free. The two AI models cost about 3 to 4 US cents per question on OpenRouter in my tests, and one answer took about 30 seconds.

## Limits

- A matching quote proves the words are in the by-law. It does not prove the plan will be approved.
- Map shapes are not a survey. Floodplain, services and building code are not checked.
- The by-law copy is April 2026. If the city updates it, change `PDF_URL` in `check.py`, delete the `official/` folder and run again.
- Reports in `reports/` contain real addresses. Keep them private.

## Want this for your city or your business?

I am a GenAI engineer and I build AI systems. Message me on Instagram: [@heymahesh.ai](https://instagram.com/heymahesh.ai)

MIT licence.
