"""Writes backtest results as Markdown, always together with what they do not show."""

from collections import Counter
from collections.abc import Mapping
from decimal import Decimal

from backtesting.engine.backtest import BacktestResult
from core.domain.validation import ZERO
from core.performance.metrics import Metrics, calculate_metrics

FEW_TRADES = 100
FEW_DAYS = 60

LIMITS = (
    "Slippage and latency are fixed, whatever the order size, volatility or news. Their values, "
    "like commission, margin and contract details, are placeholders until checked with a broker.",
    "Stop-loss and take-profit are judged only at ticks, so a move between two ticks is unseen.",
    "How much of an order fills is a chosen model, not real market depth.",
    "There is no swap, margin call or currency conversion.",
    "A single strategy is tested in every market regime, even those it is not meant for. Only "
    "`decision` checks the regime and the estimated edge.",
    "That estimate rests on an assumed advantage, not on evidence.",
    "The parameters were not validated on separate data. A good result can be luck.",
)


def metrics_of(result: BacktestResult) -> Metrics:
    return calculate_metrics(
        [record.trade for record in result.trades],
        starting_balance=result.starting_balance,
        daily_equity=[equity for _, equity in result.daily_equity],
    )


def write_report(results: Mapping[str, BacktestResult], settings: Mapping[str, object]) -> str:
    """Return one document about all results, which must come from the same ticks."""
    if not results:
        raise ValueError("a report needs at least one result")
    first = next(iter(results.values()))
    period = (first.started_at, first.ended_at, first.ticks, first.starting_balance)
    for item in results.values():
        if (item.started_at, item.ended_at, item.ticks, item.starting_balance) != period:
            raise ValueError("the results come from different ticks or balances")
    lines = [
        "# Backtest report",
        "",
        "**Simulated on past data. It does not show that a strategy will be profitable.**",
        "",
        f"- Period: {first.started_at:%Y-%m-%d %H:%M} to {first.ended_at:%Y-%m-%d %H:%M} UTC",
        f"- Ticks: {first.ticks}, trading days: {len(first.daily_equity)}",
        f"- Starting balance: {first.starting_balance} USD, separately for each strategy",
        "",
        *_overview(results),
        "",
        *_warnings(results),
    ]
    for name, result in results.items():
        lines += ["", *_details(name, result)]
    lines += ["", "## Limits of this simulation", "", *(f"- {text}" for text in LIMITS)]
    lines += ["", "## Settings", "", "| Setting | Value |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in settings.items()]
    return "\n".join(lines) + "\n"


def _overview(results: Mapping[str, BacktestResult]) -> list[str]:
    lines = [
        "| Strategy | Trades | Net profit | Profit factor | Expectancy | Win rate "
        "| Max. drawdown | Sharpe | Sortino |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, result in results.items():
        metrics = metrics_of(result)
        cells = (
            str(metrics.trades),
            _money(metrics.net_profit),
            _number(metrics.profit_factor),
            _money(metrics.expectancy),
            _percent(metrics.win_rate),
            f"{_money(result.maximum_drawdown)} ({_percent(result.maximum_drawdown_rate)})",
            _number(metrics.sharpe),
            _number(metrics.sortino),
        )
        lines.append(f"| {name} | {' | '.join(cells)} |")
    return lines


def _warnings(results: Mapping[str, BacktestResult]) -> list[str]:
    lines = []
    few = [name for name, result in results.items() if len(result.trades) < FEW_TRADES]
    if few:
        lines.append(f"- Fewer than {FEW_TRADES} trades, so chance dominates: {', '.join(few)}.")
    days = len(next(iter(results.values())).daily_equity)
    if days < FEW_DAYS:
        lines.append(f"- Only {days} trading days, so Sharpe and Sortino mean little.")
    for name, result in results.items():
        if result.kill_switch is not None:
            lines.append(
                f"- **{name} is invalid:** the kill switch stopped it ({result.kill_switch})."
            )
        if result.is_open_at_end:
            lines.append(f"- {name} ends with an open position, which is not among its trades.")
    return ["**Read this first:**", "", *lines] if lines else []


def _details(name: str, result: BacktestResult) -> list[str]:
    metrics = metrics_of(result)
    slippage = sum((record.slippage for record in result.trades), ZERO)
    exits = Counter(record.exit_reason for record in result.trades)
    holding = metrics.average_holding_time
    return [
        f"## {name}",
        "",
        f"- Average win {_money(metrics.average_win)}, average loss {_money(metrics.average_loss)}",
        f"- Commission {_money(metrics.commission)}, slippage {_money(slippage)}; "
        "both are already part of the results",
        f"- Trades per day {_number(metrics.trades_per_day)}, average holding time "
        f"{'-' if holding is None else f'{holding.total_seconds() / 60:.1f} minutes'}",
        f"- Exits: {_counts(exits)}",
        f"- Net result by regime at entry: {_by_regime(result)}",
        f"- Proposals {result.proposals}, approved {result.approvals}, "
        f"never filled {result.unfilled_entries}",
        f"- Refusal reasons: {_counts(result.refusals)}",
    ]


def _by_regime(result: BacktestResult) -> str:
    groups: dict[str, list[Decimal]] = {}
    for record in result.trades:
        name = "unknown" if record.regime is None else record.regime.value
        groups.setdefault(name, []).append(record.trade.net_result)
    return (
        ", ".join(
            f"{name} {_money(sum(values, ZERO))} ({len(values)})"
            for name, values in sorted(groups.items())
        )
        or "none"
    )


def _counts(counter: Counter[str]) -> str:
    return ", ".join(f"{name} {count}" for name, count in counter.most_common()) or "none"


def _money(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _percent(value: float | Decimal | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"
