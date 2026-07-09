# Pokerbots IITM : Sneak Peek Hold'em Bot

A No-Limit Texas Hold'em poker bot built for the **IIT Pokerbots Competition 2026**, played under a custom variant called **Sneak Peek Hold'em**. 

## **Finished 49th out of 500 bots** in the competition. ##

Standard No-Limit Hold'em with one twist: after the flop, both players submit **sealed bids in a second-price auction** to peek at one of the opponent's hole cards.

- Higher bidder wins the auction and pays the *lower* of the two bids into the pot
- Winner sees one randomly chosen hole card of the opponent; loser gets no information
- Ties: both players pay their bid and both get to peek
- One betting round follows the auction, then the turn card is dealt and play continues as standard Hold'em

**Format:** 1000 rounds, 5000 chips/round, blinds 10/20. Bankroll accumulates across rounds; highest cumulative bankroll wins.
This auction mechanic changes the strategic calculus significantly — bidding too aggressively with strong hands leaks information (opponent infers strength from bid size), while underbidding forfeits a real informational edge. A core part of this bot's design is managing that tradeoff.

**Time Management:**
There are limits on the response time of your bot. If the bot violates any of the two below time constraints, then it automatically looses the round (and any subsequent rounds in case the 20 seconds limit is breached)
- Every time the engine queries the bot, it gets 2 seconds to respond.
- The total response time (summation of response times of all queries in a match) is limited to 20 seconds.

## Approach

The bot combines several techniques rather than relying on a single strategy:

**1. Preflop hand classification**
Hole cards are bucketed into `premium` / `strong` / `playable` / `trash` tiers using standard starting-hand charts (pairs, suited/offsuit connectors, ranked by Hold'em hand-strength conventions), with a separate `ultra-premium` flag (AA/KK/QQ/AK) that triggers trap-style play — calling big raises instead of re-raising, to avoid folding out weaker hands.

**2. Monte Carlo equity estimation**
Post-auction and postflop decisions use `eval7` to run hand-vs-range equity simulations (100–200 iterations depending on street), accounting for any hole card revealed via the auction mechanic.

**3. Auction bidding strategy**
Bids are sized based on estimated equity, deliberately kept information-lean for very strong hands (bidding low with premium holdings to avoid signaling strength through bid size) while extracting value more aggressively at mid-range equity.

**4. Opponent modeling**
Running stats : preflop fold frequency, postflop fold frequency, and aggression frequency (how often the opponent bets/raises), are tracked across the match and used to adjust thresholds (e.g. bluffing more against opponents who fold too often, tightening up against aggressive ones).

**5. Threat-aware postflop play**
Beyond raw equity, the bot estimates a "threat fraction" - the proportion of the opponent's possible remaining hole-card combinations that currently beat the bot's hand on the given board - and uses this to avoid overvaluing hands that look strong in isolation but are behind a likely opponent range.

**6. Street-specific bet sizing**
Betting scales progressively across flop → turn → river for strong made hands, escalating bet size as the hand's true strength solidifies, rather than committing chips too early.

## Approaches Explored

Before settling on the final rule-based + Monte Carlo hybrid, a few alternative strategies were prototyped and evaluated:

- **ML-based model** — trained a XGBoost model predict actions/equity directly. Dropped because inference was too slow for real-time decision-making within the engine's per-move time limit.
- **Precomputed equity tables** — lookup-based equity instead of live simulation. Dropped because it didn't generalize well to the auction mechanic, which introduces conditional information (a revealed opponent card) that static tables weren't built to handle.
- **Gaussian process / math-driven bot** — a more theoretically grounded approach to modeling opponent ranges. Dropped for being too rigid to adapt to actual opponent behavior in-match.
- **Standalone profiler bot** — a bot built purely around opponent-tendency profiling. Dropped as a standalone strategy since it overfit to specific opponent styles and didn't generalize; the useful parts (fold/aggression tracking) were folded into the final bot's opponent-modeling layer instead.

This iterative process, testing faster/more theoretical approaches before converging on a real-time-feasible hybrid, shaped the final design more than any single technique.

## Results

- **Placed 49th out of 500 competing bots** in the IIT Pokerbots Competition 2026 (certificate linked below)
- Bot combined rule-based preflop play, Monte Carlo equity simulation, and opponent-adaptive post-flop logic to remain competitive across 1000 rounds per match

## Tech Stack

- Python
- [`eval7`](https://github.com/JulianAndrews/eval7) — hand evaluation and equity simulation
- Competition-provided engine framework (`pkbot`: actions, states, runner)

## Repository Structure

```
pokerbots-iitm/
├── README.md
├── requirements.txt
├── .gitignore
└── player.py            
```

## Running the Bot

This bot runs within the official IIT Pokerbots competition engine. Clone the [competition engine repo] (link if public) and place this bot in the appropriate directory, then run:

```bash
python player.py
```
engine arguments

They are instantiated from the files specified in `config.py`. Their names are also taken from the same file.

For example,
```python
BOT_1_NAME = 'BotA'
BOT_1_FILE = './example_bot.py'

BOT_2_NAME = 'BotB'
BOT_2_FILE= './example_bot.py'
```
With the above config, the bots are both instantiated using the algorithms specified in `./example_bot.py` and named `BotA` and `BotB`.

## Team

Built by Stochastic Sharks and Prajith Saravanan for IIT Pokerbots 2026.
Placement certificate available on docs

## License

MIT
