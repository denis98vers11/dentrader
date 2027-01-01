# GOLD_SCALPER_MASTER_SPEC.md

**Projekt:** GOLD SCALPER  
**Verzió:** 1.0 – Initial Engineering Specification  
**Státusz:** Development / Paper Trading Only  
**Instrumentum:** XAU/USD  
**Kereskedési stílus:** Intraday scalping  
**Tervezett tartási idő:** 1–10 perc  
**Fejlesztési platform:** Windows  
**Backend nyelv:** Python 3.12+  
**Bróker:** Még nincs kiválasztva  
**Végrehajtás:** Brókerfüggetlen adapterarchitektúra  
**Első cél:** Tesztelhető, reprodukálható paper-trading rendszer

---

# 1. Projektcél

Egy moduláris, AI-támogatott, automatizált XAU/USD scalping rendszer létrehozása.

A rendszer feladata:

1. Piaci adatok fogadása és feldolgozása.
2. Piaci rezsim felismerése.
3. Több kereskedési stratégia párhuzamos értékelése.
4. A megfelelő stratégia kiválasztása.
5. Belépési és kilépési jelzések előállítása.
6. Kockázati ellenőrzés.
7. Szimulált megbízások végrehajtása.
8. Eredmények naplózása és elemzése.
9. Modellek és stratégiák teljesítményének folyamatos értékelése.

A rendszernek lehetősége kell legyen arra, hogy ne kereskedjen, ha a feltételek nem megfelelőek.

A `NO_TRADE` teljes értékű döntés.

## 1.1. Nem cél az első verzióban

- Garantált napi profit.
- Felügyelet nélküli modellmódosítás.
- Azonnali éles kereskedés.
- Korlátlan tőkeáttétel.
- Martingale vagy veszteség utáni automatikus pozícióduplázás.
- Ellenőrizetlen, internetről letöltött stratégiák automatikus élesítése.
- LLM közvetlen használata a valós idejű orderküldési útvonalban.

---

# 2. Alapvető architekturális elvek

## 2.1. Moduláris felépítés

Minden fő funkció külön modul legyen.

A stratégiák nem kommunikálhatnak közvetlenül a brókerrel.

A stratégiák csak jelzést adhatnak a Decision Engine számára.

Az Execution Engine csak a Risk Engine által jóváhagyott megbízást hajthatja végre.

## 2.2. AI és determinisztikus kód szétválasztása

AI feladata:

- Piaci rezsim felismerése.
- Jelminőség becslése.
- Stratégia kiválasztásának támogatása.
- Paraméterek offline optimalizálása.
- Teljesítményelemzés.

Determininsztikus komponensek feladata:

- Pozícióméretezés.
- Kockázati limitek.
- Ordervalidáció.
- Stop-loss ellenőrzés.
- Orderállapot-kezelés.
- Kill switch.
- Duplikált megbízások megakadályozása.

Az AI nem írhatja felül a determinisztikus risk szabályokat.

## 2.3. Reprodukálhatóság

Minden kereskedési döntéshez rögzíteni kell:

- Időbélyeg.
- Piaci adat azonosítója.
- Aktív modellverzió.
- Aktív stratégia.
- Stratégiai paraméterek.
- Rezsimbesorolás.
- Jelzés.
- Risk Engine eredmény.
- Végrehajtási eredmény.
- Későbbi PnL.

Azonos input és azonos konfiguráció esetén a determinisztikus komponenseknek azonos eredményt kell adniuk.

---

# 3. Technológiai stack

| Komponens | Technológia |
|---|---|
| Programozási nyelv | Python 3.12+ |
| Dependency management | uv |
| API | FastAPI |
| Adatfeldolgozás | Polars, NumPy |
| ML | LightGBM, XGBoost |
| ML utilities | scikit-learn |
| Rezsimfelismerés | HMM, későbbi fázisban |
| Adatbázis | PostgreSQL |
| Idősoros adatok | TimescaleDB opcionális |
| Cache | Redis |
| Tesztelés | Pytest |
| Lint | Ruff |
| Type checking | mypy vagy Pyright |
| Konténerizáció | Docker |
| Monitoring | Prometheus + Grafana |
| Dashboard | React / Next.js későbbi fázisban |
| Verziókezelés | Git + GitHub |
| CI | GitHub Actions |

Az első sprintben PostgreSQL és Redis nem kötelező. Az alapvető adatmodellek és repository interfészek készüljenek el úgy, hogy később ezek bevezethetők legyenek.

---

# 4. Rendszerarchitektúra

```text
                    MARKET DATA PROVIDER
                            |
                            v
                    MARKET DATA ENGINE
                            |
                +-----------+-----------+
                |                       |
                v                       v
           DATA STORAGE             FEATURES
                                        |
                                        v
                                 REGIME ENGINE
                                        |
                                        v
                                STRATEGY ENGINE
                                        |
                                        v
                                DECISION ENGINE
                                        |
                                        v
                                   RISK ENGINE
                                        |
                              APPROVED / REJECTED
                                        |
                                        v
                                EXECUTION ENGINE
                                        |
                          +-------------+-------------+
                          |                           |
                          v                           v
                    PAPER BROKER                LIVE ADAPTER
                    (INITIAL ONLY)              (FUTURE ONLY)
                          |
                          v
                    PORTFOLIO ENGINE
                          |
                          v
                    PERFORMANCE ENGINE
                          |
                          v
                    DASHBOARD / LOGGING
```

A kezdeti implementációban kizárólag a PAPER BROKER adapter aktiválható.

---

# 5. Repository struktúra

```text
gold-scalper/
│
├── apps/
│   ├── api/
│   │   ├── main.py
│   │   └── routes/
│   │
│   └── worker/
│       └── main.py
│
├── core/
│   ├── config/
│   ├── domain/
│   ├── market_data/
│   ├── features/
│   ├── regime/
│   ├── strategies/
│   ├── decision/
│   ├── risk/
│   ├── execution/
│   ├── portfolio/
│   └── performance/
│
├── adapters/
│   ├── market_data/
│   ├── brokers/
│   │   ├── base.py
│   │   └── paper/
│   └── storage/
│
├── research/
│   ├── notebooks/
│   ├── experiments/
│   └── datasets/
│
├── backtesting/
│   ├── engine/
│   ├── execution_model/
│   └── reports/
│
├── models/
│   ├── artifacts/
│   └── registry/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   └── replay/
│
├── infra/
│   ├── docker/
│   └── monitoring/
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── TRADING_SPEC.md
│   ├── API_CONTRACTS.md
│   ├── RISK_POLICY.md
│   └── ADR/
│
├── scripts/
├── .github/
│   └── workflows/
│
├── .env.example
├── .gitignore
├── pyproject.toml
├── docker-compose.yml
└── README.md
```

---

# 6. Domain modellek és interfészek

A modulok közötti kommunikáció típusos Python objektumokkal történjen.

Példa alapmodellek:

```python
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    NO_TRADE = "NO_TRADE"


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class MarketTick:
    symbol: str
    timestamp: datetime
    bid: Decimal
    ask: Decimal
    source: str


@dataclass(frozen=True)
class TradingSignal:
    symbol: str
    timestamp: datetime
    action: SignalAction
    strategy_id: str
    confidence: float
    stop_loss: Decimal | None
    take_profit: Decimal | None
    model_version: str | None


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reason: str
    approved_quantity: Decimal
    maximum_loss: Decimal
```

További domain modellek:

- Candle
- MarketFeatures
- MarketRegime
- StrategyResult
- OrderRequest
- Order
- Fill
- Position
- AccountSnapshot
- PortfolioSnapshot
- RiskLimits
- PerformanceSnapshot

Minden pénzügyi értékhez Decimal használata ajánlott. Float kizárólag statisztikai és ML-számításokhoz használható, megfelelő konverzióval.

## 6.1. Broker interface

A brókerfüggetlen adapter kötelező szerződése:

```python
from typing import Protocol


class BrokerAdapter(Protocol):

    async def connect(self) -> None:
        ...

    async def disconnect(self) -> None:
        ...

    async def get_account(self):
        ...

    async def get_positions(self):
        ...

    async def get_quote(self, symbol: str):
        ...

    async def submit_order(self, request):
        ...

    async def cancel_order(self, order_id: str):
        ...

    async def get_order(self, order_id: str):
        ...
```

Az interfész nem feltételezhet konkrét brókert.

Minden adapternek ugyanazokat a contract teszteket kell teljesítenie.

## 6.2. Paper Broker

Az első végrehajtási adapter:

`adapters/brokers/paper/`

Feladata:

- Szimulált számla.
- Szimulált pozíciók.
- Buy és sell megbízások.
- Fill szimuláció.
- Spread modellezés.
- Slippage modellezés.
- Commission konfiguráció.
- Stop-loss és take-profit kezelés.
- Orderállapotok.
- Számlaegyenleg frissítése.

A Paper Broker ne feltételezze, hogy minden megbízás azonnal és teljes egészében teljesül.

A szimuláció dokumentálja a fill modell korlátait.

---

# 7. Market Data Engine

## 7.1. Feladat

A Market Data Engine felelős a piaci adatok fogadásáért, ellenőrzéséért és normalizálásáért.

Kezelendő adatok:

- Bid.
- Ask.
- Spread.
- Tick timestamp.
- OHLC gyertyák.
- Tick volume, ha rendelkezésre áll.
- Historikus adatok.
- Adatforrás azonosítója.

## 7.2. Validáció

Minden tick ellenőrzendő:

- Bid és ask pozitív.
- Ask nem kisebb a bidnél.
- Időbélyeg érvényes.
- Duplikált tick kiszűrve.
- Out-of-order tick kezelve.
- Extrém spread jelölve.
- Adatkapcsolat állapota monitorozva.

Ha az adatfolyam stale vagy hibás, új kereskedési jel nem hajtható végre.

A stale threshold konfigurációs érték legyen, ne hardcode-olt feltételezés.

## 7.3. Időkeretek

Kezdeti elemzési időkeretek:

- Tick.
- 1 perc.
- 5 perc.
- 15 perc.
- 1 óra.

A tervezett pozíciótartás 1–10 perc.

A stratégia használhat hosszabb időkeretű kontextust is.

---

# 8. Feature Engine

A Feature Engine a normalizált piaci adatokból számítja a modellek és stratégiák bemeneteit.

Kezdeti indikátorok:

- EMA 9.
- EMA 20.
- EMA 50.
- RSI 14.
- ATR 14.
- VWAP.
- Bollinger Bands.
- MACD.
- Donchian Channel.
- Rolling volatility.
- Candle body / wick ratio.
- Spread.
- Momentum.
- Return over multiple windows.

Minden feature esetén:

1. Definiálni kell a számítási módszert.
2. Dokumentálni kell a szükséges múltbeli adatokat.
3. Tesztelni kell a warm-up viselkedést.
4. Biztosítani kell, hogy jövőbeli adat ne szivárogjon a múltbeli feature-be.

A feature számítás kizárólag az adott döntési időpontig elérhető információt használhatja.

---

# 9. Market Regime Engine

A rendszer a piac állapotát kategorizálja.

Kezdeti rezsimek:

- TRENDING_UP.
- TRENDING_DOWN.
- RANGING.
- HIGH_VOLATILITY.
- LOW_VOLATILITY.
- BREAKOUT.
- UNKNOWN.

Első implementáció:

- Determinisztikus baseline szabályok.
- ATR.
- EMA meredekség.
- ADX, ha implementálva van.
- Rolling volatility.
- Price range.

Későbbi implementáció:

- HMM.
- LightGBM.
- Ensemble regime classifier.

Az `UNKNOWN` rezsimben a rendszer alapértelmezés szerint nem nyithat új pozíciót.

A modell confidence értéke és a rezsimváltás naplózandó.

---

# 10. Strategy Engine

Minden stratégia önálló, tesztelhető modul.

Kötelező stratégia interfész:

```python
class Strategy:
    strategy_id: str

    def evaluate(self, market_snapshot):
        """
        Return a StrategyResult.
        Must not execute orders.
        """
        raise NotImplementedError
```

Kezdeti stratégiák:

1. VWAP Mean Reversion.
2. EMA Momentum.
3. EMA Pullback.
4. Breakout.
5. Bollinger Mean Reversion.
6. RSI Reversal.
7. ATR Volatility Expansion.
8. Donchian Breakout.

Minden stratégia tartalmazza:

- Entry conditions.
- Exit conditions.
- Invalidation conditions.
- Stop-loss szabály.
- Take-profit szabály.
- Maximum tartási idő.
- Piaci rezsim kompatibilitás.
- Spread limit.
- Minimum szükséges adat.
- Paraméterek.
- Unit tesztek.

A stratégiák nem módosíthatják a globális risk limiteket.

A stratégiák csak javasolt belépési és kilépési paramétereket adhatnak.

---

# 11. Decision Engine

A Decision Engine összegzi a stratégiák eredményeit.

Lehetséges döntések:

- BUY.
- SELL.
- NO_TRADE.

Input:

- Market features.
- Market regime.
- Strategy results.
- Model predictions.
- Current portfolio state.
- Spread.
- Data quality.

Output:

- Action.
- Selected strategy.
- Confidence.
- Expected net edge estimate.
- Proposed stop-loss.
- Proposed take-profit.
- Reason codes.

A Decision Engine nem küldhet közvetlenül ordert.

## 11.1. Döntési szabályok

A rendszer csak akkor adhat kereskedési jelzést, ha:

- Az adat minősége megfelelő.
- A spread elfogadható.
- A stratégia kompatibilis az aktuális rezsimmel.
- A jelzés megfelel az előre meghatározott küszöbértékeknek.
- A várható előny a becsült költségeket figyelembe véve is pozitív.
- A pozíció nem ütközik a portfóliókorlátokba.

A modell confidence nem tekinthető automatikusan valószínűségnek.

A confidence kalibrációját külön validálni kell.

---

# 12. Risk Engine

A Risk Engine az egyik legfontosabb komponens.

Az AI nem írhatja felül.

Kezdeti tesztkonfiguráció:

| Paraméter | Kiinduló tesztérték |
|---|---:|
| Kockázat / trade | 0,25% equity |
| Napi veszteségkorlát | 1% equity |
| Egyszerre nyitott pozíció | 1 |
| Egymást követő veszteségek után | 3 után pause |
| Kötelező stop-loss | Igen |
| Martingale | Tiltott |
| Új order stale feed esetén | Tiltott |

Ezek tesztparaméterek, nem igazoltan optimális vagy éles kereskedésre alkalmas értékek.

A risk engine ellenőrizze:

- Számlaegyenleg.
- Equity.
- Elérhető margin.
- Aktív pozíciók.
- Aktív megbízások.
- Napi realized és unrealized PnL.
- Spread.
- Slippage.
- Stop-loss távolság.
- Pozícióméret.
- Bróker instrumentum-specifikáció.

A pozícióméretet az instrumentum contract size, tick value, minimum lot, lot step és devizakonverzió figyelembevételével kell kiszámítani.

Ha ezek az adatok nem elérhetők vagy nem validáltak, order nem engedélyezhető.

## 12.1. Kill switch

A kill switch:

- Letiltja az új order nyitását.
- Leállítja a stratégia-végrehajtási ciklust.
- Naplózza az okot.
- Megőrzi a nyitott pozíciók állapotát.
- A pozíciózárás módját külön, biztonságosan definiált eljárás kezeli.

A kill switch működését automatizált tesztnek kell igazolnia.

---

# 13. Execution Engine

Az Execution Engine a jóváhagyott ordert továbbítja a kiválasztott adapternek.

Kezdeti módban:

`EXECUTION_MODE=paper`

A `live` mód az első verzióban nem támogatott.

Kötelező funkciók:

- Order létrehozás.
- Order ID.
- Idempotency key.
- Order state tracking.
- Fill tracking.
- Partial fill kezelés.
- Cancel.
- Timeout.
- Retry policy.
- Duplicate order prevention.
- Broker state reconciliation.

A timeout nem jelent automatikusan sikertelen ordert. A rendszernek először ellenőriznie kell a brókeroldali állapotot.

---

# 14. Backtesting

A backtestingnek modelleznie kell:

- Bid/ask spread.
- Commission.
- Slippage.
- Latency.
- Partial fills, amennyiben modellezhető.
- Stop-loss és take-profit végrehajtás.
- Pozíciótartási idő.
- Kereskedési időszakok.

Kötelező tesztmódszerek:

- Train / validation / test szétválasztás.
- Out-of-sample teszt.
- Walk-forward validation.
- Paraméterérzékenység.
- Piaci rezsimenkénti elemzés.
- Monte Carlo vagy trade sequence stresszteszt.

Metrikák:

- Net profit.
- Profit factor.
- Expectancy.
- Maximum drawdown.
- Sharpe.
- Sortino.
- Win rate.
- Average win / loss.
- Slippage.
- Trade frequency.
- Average holding time.

A backtest nem lehet kizárólag gyertyazáró áron történő idealizált végrehajtás.

A végrehajtási modell korlátait a riportban fel kell tüntetni.

---

# 15. Machine Learning

Kezdeti ML stack:

- LightGBM.
- XGBoost.
- scikit-learn.
- HMM későbbi fázisban.

Első ML feladat:

A stratégiai jelzések minőségének becslése.

A targetet úgy kell kialakítani, hogy a jövőbeli információ ne szivárogjon a feature-be.

A target definiálásakor figyelembe kell venni:

- Entry ár.
- Exit szabály.
- Spread.
- Commission.
- Slippage.
- Időhorizont.

A modellek verziózott artifactként tárolandók.

A modellek automatikus éles frissítése tilos.

Új modell csak az alábbi kapuk teljesülése után kerülhet paper vagy későbbi live környezetbe:

1. Reprodukálható tanítás.
2. Validációs teszt.
3. Out-of-sample teszt.
4. Leakage ellenőrzés.
5. Baseline összehasonlítás.
6. Verziózott jóváhagyás.

---

# 16. LLM és MCP használata

Az LLM-ek fejlesztési és kutatási asszisztensként működnek.

Használati területek:

- Stratégia-kutatás.
- Dokumentáció.
- Kódgenerálás.
- Code review.
- Hibakeresés.
- Backtest riportok magyarázata.
- Kísérletek összefoglalása.

Nem használhatók közvetlenül tick-by-tick orderküldésre.

MCP opcionálisan használható fejlesztői integrációkhoz, például dokumentáció, GitHub vagy monitoring rendszerek eléréséhez.

Az MCP nem helyettesíti a gyors, típusos, determinisztikus trading API-t.

---

# 17. Windows fejlesztői környezet

Ajánlott:

- Windows 11.
- Git.
- Python 3.12+.
- uv.
- VS Code.
- GitHub Copilot opcionálisan.
- Docker Desktop.
- WSL2 opcionálisan.

Az alkalmazás Linux-kompatibilis konténerben is fusson.

A Windows legyen a fejlesztői környezet; a későbbi VPS Linux környezetben futtassa a szolgáltatásokat.

## 17.1. Első telepítési parancsok

```powershell
mkdir gold-scalper
cd gold-scalper

git init

uv init --python 3.12

uv add fastapi uvicorn polars numpy pydantic pydantic-settings
uv add --dev pytest pytest-asyncio ruff mypy

mkdir core
mkdir adapters
mkdir tests
mkdir docs
mkdir scripts
```

A projekt minden függőségét verziózott lockfile rögzítse.

## 17.2. Környezeti változók

`.env.example`

```dotenv
APP_ENV=development
EXECUTION_MODE=paper

SYMBOL=XAUUSD

LOG_LEVEL=INFO

DATABASE_URL=
REDIS_URL=

BROKER_PROVIDER=none

MAX_OPEN_POSITIONS=1
RISK_PER_TRADE=0.0025
DAILY_LOSS_LIMIT=0.01

ENABLE_LIVE_TRADING=false
```

Valódi API-kulcsot tilos Gitbe commitolni.

---

# 18. Monitoring és logging

Minden döntés strukturált JSON logot írjon.

Kötelező mezők:

- timestamp.
- component.
- event_type.
- symbol.
- strategy_id.
- model_version.
- correlation_id.
- decision.
- reason.
- execution_status.

Monitoring:

- Data feed status.
- Tick latency.
- Spread.
- Strategy signals.
- Rejected signals.
- Orders.
- Fills.
- Open positions.
- Realized PnL.
- Unrealized PnL.
- Daily drawdown.
- Risk status.
- Worker health.

---

# 19. Tesztelési stratégia

## Unit tests

Minden domain logika és modul külön tesztelendő.

## Integration tests

- Market Data → Feature Engine.
- Feature Engine → Strategy Engine.
- Strategy Engine → Decision Engine.
- Decision Engine → Risk Engine.
- Risk Engine → Paper Broker.

## Contract tests

Minden broker adapter ugyanazon interfésztesztet teljesítse.

## Failure tests

Kötelező szcenáriók:

- Piaci adatkapcsolat megszakad.
- Duplikált tick.
- Stale tick.
- Extrém spread.
- Broker timeout.
- Duplicate order.
- Partial fill.
- Reject.
- Hibás pozícióméret.
- Risk limit elérése.
- Kill switch aktiválása.
- Worker újraindítása nyitott pozíció mellett.

---

# 20. Biztonság és jogosultságok

A rendszer kezdetben paper-only.

A következő feltételek nélkül nincs live mód:

- Bróker kiválasztva.
- Instrumentum-specifikáció validálva.
- Historikus adatok ellenőrizve.
- Backtest sikeres.
- Paper trading sikeres.
- Risk tesztek sikeresek.
- Reconciliation tesztek sikeresek.
- Kézi jóváhagyás.

A live mód későbbi külön fejlesztési mérföldkő.

---

# 21. Fejlesztési mérföldkövek

| Fázis | Tartalom |
|---|---|
| Sprint 1 | Projektalap, domain modellek, config, CI, paper adapter skeleton |
| Sprint 2 | Market data és feature engine |
| Sprint 3 | Stratégia-modulok |
| Sprint 4 | Backtesting és költségmodell |
| Sprint 5 | Regime és AI decision engine |
| Sprint 6 | Risk és execution hardening |
| Sprint 7 | Paper trading és monitoring |
| Későbbi fázis | Brókerintegráció és külön live-readiness validáció |

---

# 22. Definition of Done

Egy fejlesztési feladat akkor kész, ha:

1. A kód típusos.
2. A lint sikeres.
3. Az unit tesztek sikeresek.
4. Az integrációs tesztek sikeresek.
5. Dokumentáció frissítve.
6. Nincs hardcode-olt titok.
7. Nincs ismeretlen, rejtett orderküldési útvonal.
8. A hibaállapotok kezelve vannak.
9. A PR reviewer jóváhagyta.
10. A CI sikeres.

A kritikus risk és execution kódot legalább egy másik fejlesztő vagy független reviewer ellenőrizze.

---

# 23. Első sprint – cél

**Időtartam:** 10 munkanap  
**Cél:** működő, tesztelhető projektalap létrehozása.

A sprint végére:

- A repository működik.
- A projekt telepíthető Windows alatt.
- A típusos domain modellek elkészültek.
- A konfiguráció validált.
- A Paper Broker alap interfésze működik.
- A tesztkörnyezet fut.
- A CI pipeline működik.
- Nincs live orderküldési lehetőség.

## Sprint 1 – feladatlista

### GOLD-001 – Repository bootstrap

**Felelős:** Codex

Feladatok:

- Repository struktúra létrehozása.
- `pyproject.toml`.
- Python környezet.
- Dependency management.
- Ruff.
- Pytest.
- Type checking.
- README.
- `.gitignore`.
- `.env.example`.

Elfogadási kritériumok:

- Tiszta Windows környezetben telepíthető.
- A tesztparancs fut.
- A lint parancs fut.
- A type check fut.
- Nincs titok a repositoryban.

### GOLD-002 – Domain modellek

**Felelős:** Claude Code

Feladatok:

- MarketTick.
- Candle.
- TradingSignal.
- StrategyResult.
- RiskDecision.
- OrderRequest.
- Order.
- Fill.
- Position.
- AccountSnapshot.

Elfogadási kritériumok:

- Típusos modellek.
- Validált pénzügyi mezők.
- Enumok.
- Időbélyeg-kezelés.
- Unit tesztek.

### GOLD-003 – Configuration system

**Felelős:** Codex

Feladatok:

- Pydantic Settings.
- Környezeti változók.
- Konfigurációs validáció.
- Paper-only enforcement.
- Risk konfiguráció.

Elfogadási kritériumok:

- Hiányzó kritikus konfiguráció esetén fail-fast.
- `live` mód nem engedélyezett.
- Hibás risk értékek elutasítva.
- A titkok nem jelennek meg logban.

### GOLD-004 – Broker abstraction

**Felelős:** Claude Code

Feladatok:

- BrokerAdapter Protocol.
- Order interface.
- Account interface.
- Position interface.
- Quote interface.
- Contract tests.

Elfogadási kritériumok:

- Az adapterfüggetlen tesztek elkészülnek.
- Nincs konkrét brókerfüggőség a core modulban.
- Az adapter hibái típusosan kezelhetők.

### GOLD-005 – Paper Broker skeleton

**Felelős:** Claude Code

Feladatok:

- PaperBroker osztály.
- Szimulált account.
- Szimulált order state.
- Submit order.
- Cancel order.
- Get positions.
- Get account.

Elfogadási kritériumok:

- Szimulált order létrehozható.
- Order állapot lekérdezhető.
- Duplikált order nem hozható létre.
- A pozícióállapot konzisztens.
- Külső brókerhez nem kapcsolódik.

### GOLD-006 – CI pipeline

**Felelős:** Copilot Agent / Codex

Feladatok:

- GitHub Actions.
- Python telepítés.
- Dependency install.
- Ruff.
- Type checking.
- Pytest.

Elfogadási kritériumok:

- Minden PR-nél automatikusan lefut.
- Hibás teszt esetén a pipeline sikertelen.
- A main branch védett.

### GOLD-007 – Architecture review

**Felelős:** Codex

Feladatok:

- Modulhatárok ellenőrzése.
- Függőségi irányok ellenőrzése.
- Import cycle ellenőrzése.
- Risk bypass keresése.
- Broker coupling keresése.
- Dokumentáció ellenőrzése.

Elfogadási kritériumok:

- Írásos review report.
- Minden kritikus hiba javítva.
- Nincs közvetlen strategy → broker útvonal.
- Nincs live orderküldés.

---

# 24. Első sprint napi ütemezése

| Nap | Fő feladat |
|---|---|
| 1. | Repo, architektúra, CI alap |
| 2. | Domain modellek |
| 3. | Config és validáció |
| 4. | Broker interface |
| 5. | Paper Broker skeleton |
| 6. | Order és account tesztek |
| 7. | Integration tests |
| 8. | CI és dokumentáció |
| 9. | Független review és hibajavítás |
| 10. | Sprint demo és elfogadás |

A feladatok részben párhuzamosan végezhetők, de a közös domain modellek és interface-ek elfogadása után kezdődjön a rájuk épülő implementáció.

---

# 25. AI agent működési szabályok

Minden agent:

- Csak a neki kiosztott feladatot implementálhatja.
- Nem módosíthatja önkényesen a domain szerződéseket.
- Nem módosíthatja a risk policy-t.
- Nem adhat hozzá brókerfüggőséget a core modulhoz.
- Nem engedélyezhet live módot.
- Nem hagyhat ki tesztet azért, mert az hibát jelez.
- Minden PR-ben leírja a módosításokat.
- Megadja a lefuttatott teszteket és azok eredményét.
- Jelzi a fennmaradó kockázatokat.

## Agent report template

```markdown
# Task Report

## Task ID
GOLD-XXX

## Summary
What was implemented?

## Files changed
List all modified files.

## Tests
List executed tests and results.

## Acceptance criteria
- [ ] Criterion 1
- [ ] Criterion 2

## Known limitations
List unresolved limitations.

## Security / risk impact
Describe any impact.

## Ready for review
YES / NO
```

---

# 26. Sprint 1 végső elfogadási feltételei

A sprint akkor sikeres, ha:

- [ ] Windows fejlesztői környezet működik.
- [ ] Repository felépült.
- [ ] Domain modellek implementálva.
- [ ] Config rendszer validál.
- [ ] Broker interface elkészült.
- [ ] Paper Broker skeleton működik.
- [ ] Unit tesztek sikeresek.
- [ ] Integration tesztek sikeresek.
- [ ] CI sikeres.
- [ ] Nincs live trading.
- [ ] Nincs közvetlen strategy-to-broker kapcsolat.
- [ ] Architecture review lezárult.

**Sprint 1 eredménye:** egy stabil szoftveres alap, amelyre a következő sprintben már valódi XAU/USD piaci adatfeldolgozást lehet építeni.

---

# 27. Első fejlesztési prioritás

A fejlesztés sorrendje:

1. Stabil adat- és domainmodell.
2. Brokerfüggetlen architektúra.
3. Paper execution.
4. Market data.
5. Stratégiai modulok.
6. Backtesting.
7. AI döntési motor.
8. Risk hardening.
9. Paper trading.
10. Külön live-readiness projekt.

**A projekt sikerének mércéje nem az, hogy a bot minél hamarabb nyisson pozíciót, hanem hogy a teljes döntési és végrehajtási folyamat reprodukálható, mérhető, biztonságos és tesztelhető legyen.**
