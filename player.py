from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import eval7
import random
from itertools import combinations

# Pre-flop hand strength categories
# Hands are bucketed into tiers so preflop decisions can be made via lookup
# rather than equity simulation (equity sims aren't meaningful pre-community-cards).
PREMIUM_HANDS = {('A', 'A'), ('K', 'K'), ('Q', 'Q'), ('J', 'J'), ('T', 'T'), ('A', 'K')}
STRONG_HANDS = {('9', '9'), ('8', '8'), ('7', '7'), ('A', 'Q'), ('A', 'J'), ('A', 'T'), ('K', 'Q'), ('K', 'J')}
PLAYABLE_HANDS = {('6', '6'), ('5', '5'), ('4', '4'), ('3', '3'), ('2', '2'),
                  ('A', '9'), ('A', '8'), ('A', '7'), ('A', '6'), ('A', '5'), ('A', '4'), ('A', '3'), ('A', '2'),
                  ('K', 'T'), ('K', '9'), ('Q', 'J'), ('Q', 'T'), ('J', 'T')}

RANK_ORDER = {'2':2,'3':3,'4':4,'5':5,'6':6,'7':7,'8':8,'9':9,'T':10,'J':11,'Q':12,'K':13,'A':14}


def classify_preflop(cards):
    """Bucket a starting hand into trash / playable / strong / premium
    based on standard Hold'em starting-hand strength conventions."""
    r1, s1 = cards[0][0], cards[0][1]
    r2, s2 = cards[1][0], cards[1][1]
    suited = (s1 == s2)

    # Normalize order so higher rank always comes first, for consistent lookups
    if RANK_ORDER[r1] < RANK_ORDER[r2]:
        r1, r2 = r2, r1

    pair = (r1 == r2)

    if pair:
        if RANK_ORDER[r1] >= 10:  return 'premium'   # TT+
        elif RANK_ORDER[r1] >= 7: return 'strong'    # 77-99
        else:                     return 'playable'  # 22-66

    key = (r1, r2)
    if key in PREMIUM_HANDS: return 'premium'

    if suited:
        # Suited hands get a strength bump since they carry flush potential
        if key in STRONG_HANDS: return 'premium'
        if key in PLAYABLE_HANDS: return 'strong'
        if abs(RANK_ORDER[r1] - RANK_ORDER[r2]) == 1 and RANK_ORDER[r2] >= 5: return 'playable'  # suited connectors
        if RANK_ORDER[r1] >= 10: return 'playable'  # suited broadway-ish
    else:
        if key in STRONG_HANDS: return 'strong'
        if key in PLAYABLE_HANDS: return 'playable'

    return 'trash'

def is_ultra_premium(cards):
    """True for AA, KK, QQ, AK — hands strong enough to warrant
    trap-style play (calling instead of re-raising) rather than standard premium play."""
    r1 = cards[0][0]
    r2 = cards[1][0]
    if r1 == r2 and RANK_ORDER[r1] >= 12:
        return True
    if {r1, r2} == {'A', 'K'}:
        return True
    return False

class Player(BaseBot):
    def __init__(self) -> None:
        # Match-long counters used to build a simple opponent model
        # (how often they fold, how often they've bet into us)
        self.hands_played = 0
        self.opp_folds = 0
        self.times_faced_bet = 0
        self.total_decisions = 0
        self.opp_river_overbets = 0
        self.opp_river_bets = 0
        self.opp_preflop_folds = 0

    def _calculate_equity(self, my_hand, board, opp_revealed_cards, iters=200):
        """Monte Carlo estimate of win probability: randomly deal out the
        remaining board + opponent hole cards many times and count wins/ties.
        If the auction revealed one of the opponent's cards, that's fixed
        rather than randomized, giving a more accurate estimate."""
        try:
            deck = eval7.Deck()
            my_cards = [eval7.Card(c) for c in my_hand]
            board_cards = [eval7.Card(c) for c in board]
            opp_known = [eval7.Card(c) for c in opp_revealed_cards] if opp_revealed_cards else []

            # Remove all cards we already know about from the simulation deck
            known = set(str(c) for c in my_cards + board_cards + opp_known)
            deck.cards = [c for c in deck.cards if str(c) not in known]

            wins = 0
            ties = 0
            for _ in range(iters):
                deck.shuffle()
                draw_board = 5 - len(board_cards)
                draw_opp = 2 - len(opp_known)

                drawn = deck.peek(draw_board + draw_opp)
                sim_board = board_cards + drawn[:draw_board]
                sim_opp_hole = opp_known + drawn[draw_board:]

                my_score = eval7.evaluate(my_cards + sim_board)
                opp_score = eval7.evaluate(sim_opp_hole + sim_board)

                if my_score > opp_score: wins += 1
                elif my_score == opp_score: ties += 0.5

            return (wins + ties) / iters
        except Exception:
            return 0.5  # fail safe: assume coinflip equity rather than crashing

    def _current_hand_score(self, my_hand, board):
        """Raw eval7 hand strength score given only the cards actually known
        (no randomization) — used to check literal current hand vs a revealed opp hand."""
        try:
            my_cards = [eval7.Card(c) for c in my_hand]
            board_cards = [eval7.Card(c) for c in board]
            return eval7.evaluate(my_cards + board_cards)
        except Exception:
            return -1

    def _opp_current_threat_fraction(self, my_hand, board, sample_limit=300):
        """Estimate what fraction of ALL possible opponent hole-card
        combinations would currently beat us on this board. This is different
        from equity: equity averages over future cards too, while this checks
        strength right now, which helps avoid over-betting into likely-strong
        opponent ranges (e.g. paired boards, coordinated boards)."""
        my_score = self._current_hand_score(my_hand, board)
        if my_score < 0: return 0.0

        deck = eval7.Deck()
        known_cards = set(my_hand + board)
        deck.cards = [c for c in deck.cards if str(c) not in known_cards]
        rem = [str(c) for c in deck.cards]

        combos = list(combinations(rem, 2))
        if not combos: return 0.0
        # Sample instead of enumerating all combos for speed
        if len(combos) > sample_limit: combos = random.sample(combos, sample_limit)

        threats = 0
        for a, b in combos:
            opp_cards = [eval7.Card(a), eval7.Card(b)]
            opp_score = eval7.evaluate(opp_cards + [eval7.Card(c) for c in board])
            if opp_score > my_score: threats += 1

        return threats / len(combos)

    def _get_escalated_bet(self, street, pot, min_raise, max_raise, equity):
        """Bet sizing for strong hands that scales up progressively across
        streets (flop -> turn -> river), so we build the pot gradually
        instead of committing too many chips before the hand is confirmed strong."""
        if street == 'flop': target = max(min_raise, min(120, int(pot * 0.5)))
        elif street == 'turn': target = max(min_raise, min(600, int(pot * 0.80)))
        elif street == 'river':
            # On the river the hand is fully resolved, so bet size can reflect
            # true confidence: bigger overbet if equity is very high
            if equity > 0.75: target = max(2000, int(pot * 1.5))
            else: target = max(min_raise, int(pot * 0.90))
        else: target = int(pot * 0.65)
        return min(max_raise, max(min_raise, target))

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        # Update opponent-model counters based on how the hand ended
        self.hands_played += 1
        if current_state.payoff > 0 and current_state.street == 'pre-flop':
            self.opp_preflop_folds += 1
        if current_state.payoff > 0 and current_state.street not in ('pre-flop', 'river'):
            self.opp_folds += 1

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        try:
            self.total_decisions += 1
            street = current_state.street
            b = getattr(current_state, "cost_to_call", 0)
            pot = getattr(current_state, "pot", 0)
            chips = getattr(current_state, "my_chips", 0)

            if current_state.can_act(ActionCall) and b > 0:
                self.times_faced_bet += 1

            # Simple opponent model derived from running counters
            fold_freq = self.opp_folds / max(1, self.hands_played)
            preflop_fold_freq = self.opp_preflop_folds / max(1, self.hands_played)
            aggression_freq = self.times_faced_bet / max(1, self.total_decisions)

            opp_is_tight = preflop_fold_freq > 0.30
            ultra_premium = is_ultra_premium(current_state.my_hand)

            def get_safe_bounds():
                # Engine API compatibility shim — different engine versions
                # expose raise limits under different attribute/method names
                if hasattr(current_state, 'get_raise_limits'): return current_state.get_raise_limits()
                elif hasattr(current_state, 'raise_bounds'): return current_state.raise_bounds
                return b + 20, chips

            # PRE-FLOP LOGIC (Stochastic Sizing + BB Defense + Trapping)
            if street in ['pre-flop', 'preflop']:
                hand_class = classify_preflop(current_state.my_hand)
                is_bb = getattr(current_state, "is_bb", False)

                if hand_class == 'trash':
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    if b <= 20 and is_bb: return ActionCall() # BB Defense Fix: cheap to defend big blind even with trash
                    return ActionFold()

                if hand_class == 'playable':
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    if b > 80: return ActionFold()
                    return ActionCall()

                if hand_class == 'strong':
                    if b > 150:
                        return ActionCall() if current_state.can_act(ActionCall) else ActionFold()
                    if current_state.can_act(ActionRaise) and b <= 40:
                        min_r, max_r = get_safe_bounds()
                        # Randomized raise size within a range to avoid being predictable
                        target = random.randint(45, 65) if opp_is_tight else random.randint(55, 75)
                        return ActionRaise(min(max_r, max(min_r, target)))
                    return ActionCall() if current_state.can_act(ActionCall) else ActionCheck()

                if hand_class == 'premium':
                    if ultra_premium:
                        if b > 200: # Trap big raises: just call instead of re-raising, to keep opponent's weaker hands in
                            return ActionCall() if current_state.can_act(ActionCall) else ActionFold()
                        if current_state.can_act(ActionRaise):
                            min_r, max_r = get_safe_bounds()
                            return ActionRaise(min(max_r, max(min_r, random.randint(85, 110))))
                    else:
                        if b > 200: return ActionFold()
                        if current_state.can_act(ActionRaise):
                            min_r, max_r = get_safe_bounds()
                            # Raise bigger against aggressive opponents to charge them for continuing
                            target = random.randint(85, 120) if aggression_freq > 0.40 else random.randint(70, 95)
                            return ActionRaise(min(max_r, max(min_r, target)))
                    return ActionCall() if current_state.can_act(ActionCall) else ActionCheck()

            # AUCTION LOGIC 
            if street == 'auction':
                equity = self._calculate_equity(
                    current_state.my_hand, current_state.board,
                    current_state.opp_revealed_cards, iters=80
                )
                if ultra_premium:
                    # Deliberately bid LOW with the strongest hands: a high bid here
                    # would signal strength to the opponent through bid size alone,
                    # so we sacrifice the peek to avoid leaking information.
                    return ActionBid(int(chips * 0.25))

                # Equity-tiered bidding: bid more aggressively at medium equity
                # where the peek's information value is highest (borderline hands
                # benefit most from knowing an opponent card), bid less at very
                # high/low equity where the extra info changes decisions less.
                if equity > 0.80: return ActionBid(int(chips * 0.06))
                elif equity > 0.50: return ActionBid(int(chips * 0.21))
                elif equity > 0.35: return ActionBid(int(chips * 0.11))
                else: return ActionBid(0)

            # POST-FLOP / TURN / RIVER LOGIC 
            iters = 100 if street in ('flop', 'auction') else 150
            equity = self._calculate_equity(
                current_state.my_hand, current_state.board,
                current_state.opp_revealed_cards, iters=iters
            )

            # If the auction revealed an opponent card and it currently beats us
            # outright with low equity to improve, play passively rather than
            # betting into a hand we can directly see is ahead.
            my_curr_score = self._current_hand_score(current_state.my_hand, current_state.board)
            if current_state.opp_revealed_cards:
                opp_curr_score = self._current_hand_score(current_state.opp_revealed_cards, current_state.board)
                if opp_curr_score > my_curr_score and equity < 0.30:
                    return ActionCheck() if current_state.can_act(ActionCheck) else ActionFold()

            # threat_frac: how much of the opponent's possible range beats us right now
            threat_frac = 0.0
            if len(current_state.board) >= 3:
                threat_frac = self._opp_current_threat_fraction(current_state.my_hand, current_state.board, sample_limit=300)

            pot_odds = b / (pot + b) if b > 0 else 0.0

            # RIVER-SPECIFIC
            if street == 'river':
                if b > 0:
                    if b > pot * 0.6: self.opp_river_overbets += 1
                    self.opp_river_bets += 1

                    # Bet-size-tiered calling thresholds: the bigger the bet relative
                    # to the pot, the higher the equity/lower the threat required to call
                    if b > 800:
                        if equity >= 0.72 and threat_frac < 0.20: return ActionCall()
                        return ActionFold()
                    elif b > pot * 0.6:
                        if equity >= 0.65 and threat_frac < 0.20: return ActionCall()
                        return ActionFold()
                    elif equity >= pot_odds + 0.05 and threat_frac < 0.30:
                        return ActionCall()
                    else:
                        return ActionFold()

                if current_state.can_act(ActionRaise):
                    min_r, max_r = get_safe_bounds()
                    if ultra_premium and equity > 0.65:
                        # maximum value-bet with our best hands on the river
                        bet = self._get_escalated_bet('river', pot, min_r, max_r, equity)
                        return ActionRaise(bet)
                    elif equity > 0.75 and threat_frac < 0.15:
                        bet = min(max_r, max(min_r, int(pot * 0.75)))
                        return ActionRaise(bet)
                    elif equity > 0.60 and threat_frac < 0.15:
                        bet = min(max_r, max(min_r, int(pot * 0.40)))
                        return ActionRaise(bet)

                if current_state.can_act(ActionCall):
                    if equity >= pot_odds + 0.05 and threat_frac < 0.25: return ActionCall()
                    return ActionFold()
                return ActionCheck() if current_state.can_act(ActionCheck) else ActionFold()


            # FLOP / TURN LOGIC
            base_call_threshold = pot_odds + 0.02
            base_raise_threshold = 0.62

            # Require more equity to continue/raise on threatening boards
            if threat_frac > 0.12:
                base_call_threshold += 0.08
                base_raise_threshold += 0.10

            # Exploit opponents who fold too much by raising more liberally
            if opp_is_tight and fold_freq > 0.50: base_raise_threshold = 0.48
            # Against aggressive opponents, call wider but require much more to raise ourselves
            if aggression_freq > 0.40:
                base_call_threshold -= 0.08
                base_raise_threshold = 0.78

            if current_state.can_act(ActionRaise):
                min_r, max_r = get_safe_bounds()
                if ultra_premium and equity > 0.55:
                    bet = self._get_escalated_bet(street, pot, min_r, max_r, equity)
                    return ActionRaise(bet)
                elif equity > base_raise_threshold and threat_frac < 0.25:
                    target = int(pot * 0.90) if equity > 0.80 else int(pot * 0.65)
                    return ActionRaise(min(max_r, max(min_r, target)))

            if current_state.can_act(ActionCall):
                if equity >= base_call_threshold and threat_frac < 0.30: return ActionCall()
                if equity > 0.45 and current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

            return ActionCheck() if current_state.can_act(ActionCheck) else ActionFold()

        except Exception as e:
            # Fail safe: to prevent crash mid-match, default to the cheapest legal action
            return ActionCheck() if getattr(current_state, "cost_to_call", 0) == 0 else ActionFold()


if __name__ == '__main__':
    run_bot(Player(), parse_args())