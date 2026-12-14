import asyncio
from datetime import datetime, timedelta, timezone

from adnani.services.kucoin import KuCoinPublicMarketData


async def main() -> int:
    provider = KuCoinPublicMarketData()
    failures = []
    try:
        contracts = await provider.active_contracts()
        print(f"PASS contracts: {len(contracts)} active USDT-M contracts")
    except Exception as exc:
        print(f"FAIL contracts: {type(exc).__name__}")
        return 1

    if not contracts:
        print("FAIL contracts: no active USDT-M contracts returned")
        return 1

    contract = next(
        (item for item in contracts if item.get("symbol") == "XBTUSDTM"),
        contracts[0],
    )
    symbol = contract["symbol"]
    print(f"Testing symbol: {symbol}")

    for interval in ("15m", "1h", "4h"):
        try:
            candles = await provider.candles(symbol, interval, 60)
            print(f"PASS candles {interval}: {len(candles)} normalized candles")
        except Exception as exc:
            failures.append(f"candles {interval}")
            print(f"FAIL candles {interval}: {type(exc).__name__}: {str(exc)[:180]}")

    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp() * 1000)
    try:
        funding = await provider.funding_history(symbol, start_ms, end_ms)
        if funding:
            print(f"PASS historical funding: {len(funding)} records")
        else:
            failures.append("historical funding")
            print("FAIL historical funding: empty response")
    except Exception as exc:
        failures.append("historical funding")
        print(f"FAIL historical funding: {type(exc).__name__}: {str(exc)[:180]}")

    checks = (
        ("mark price", provider.mark_price(symbol)),
        ("current funding rate", provider.funding_rate(symbol)),
        ("order book depth20", provider.order_book(symbol, 20)),
        ("recent public trades", provider.recent_trades(symbol)),
    )
    results = await asyncio.gather(
        *(call for _, call in checks),
        return_exceptions=True,
    )
    for (label, _), result in zip(checks, results):
        if isinstance(result, Exception):
            failures.append(label)
            print(f"FAIL {label}: {type(result).__name__}: {str(result)[:180]}")
        else:
            print(f"PASS {label}")

    if failures:
        print("Live verification incomplete: " + ", ".join(failures))
        return 1
    print("All tested public KuCoin endpoints responded and passed normalization.")
    print("This verifies connectivity and payload shape, not strategy profitability.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
