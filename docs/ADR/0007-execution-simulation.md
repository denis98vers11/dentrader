# ADR 0007: Execution simulation

**Status:** Accepted

## Decision

| Topic | Rule for the paper broker |
|---|---|
| Market orders | Fill at the bid or ask plus a fixed slippage, always against the trader |
| Latency | An order cannot fill earlier than a fixed time after it was created |
| Commission | Half of `COMMISSION_PER_LOT` at entry and half at exit |
| Stop-loss | Triggers on the price at which the position closes, and fills at the actual market price plus slippage. A price jump makes the loss larger than planned |
| Take-profit | Fills at exactly its price, even if the market jumps to a better one |
| Swap and margin call | Not simulated |

- Slippage and latency are fixed, not random, so a replay always gives the same result.
- The simulated slippage of a round trip may not exceed `SLIPPAGE_ALLOWANCE`, because the Risk Engine
  sizes positions with that allowance.
- A fill names its reason. A stop-loss or take-profit fill carries the ID of the entry order that it
  was attached to, because no separate order exists for it.

- Stop-loss and take-profit have no latency, because a broker holds them next to the market. When a
  stop triggers or a take-profit fills, all open orders are cancelled, so none can exceed or reopen
  the position.
- A stop-loss that fills late, after a strong recovery, never gets a better price than the take-profit.

## Consequences

- Because of latency, an entry can fill at a worse price than the Risk Engine planned with. The loss at
  the stop would then be larger than planned. Since GOLD-020, an entry beyond `MAX_ENTRY_DEVIATION` is
  cancelled, and the deviation is part of the planned loss.
- An existing `.env` must be extended with the three `PAPER_` settings in `.env.example`.
- The default values are placeholders until they are checked against a broker.
- Positions held over 17:00 New York look slightly better or worse than in reality, as swap is missing.
