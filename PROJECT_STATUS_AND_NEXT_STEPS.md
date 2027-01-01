# GOLD SCALPER – projektállapot és következő lépések

**Készült:** 2027-01-01. **Vizsgált változat:** `main`, `2ed213e` commit.
**Alapja:** a teljes repository, a [specifikáció](GOLD_SCALPER_MASTER_SPEC.md), a Git-történet, a 18 Pull Request és a CI-eredmények.

## Rövid összefoglaló

- **Kész az alap:** adatbeolvasás, indikátorok, kockázatkezelés és szimulált bróker, 1492 sikeres teszttel.
- **Még nem kereskedik:** nincs stratégia, backtest, döntési motor, AI-modell, élő adatkapcsolat, elindítható alkalmazás és Dashboard.
- **Nyereségességről semmit sem tudunk.** Valódi XAU/USD adattal a rendszer még nem futott.
- **Éles kereskedés nem lehetséges:** nincs hozzá bróker-adapter, a beállítás pedig csak a `paper` módot fogadja el.
- **Következő javasolt feladat:** a Sprint 3 (stratégiák) terve. Még nincs jóváhagyva.

*Fogalmak: a **commit** egy mentési pont. A **branch** egy külön munkaág. A **Pull Request (PR)** javaslat egy branch beolvasztására, a **merge** maga a beolvasztás. A **CI** a GitHubon automatikusan lefutó ellenőrzés.*

## 1. Mi készült el eddig?

| Terület | Elkészült | Hol van? |
|---|---|---|
| Projektalap | Python 3.12, rögzített függőségek, kódellenőrzők, öt automatikusan ellenőrzött modulhatár | `pyproject.toml`, `uv.lock` |
| Domain modellek | Ellenőrzött, nem módosítható adatmodellek: tick, gyertya, jelzés, order, teljesülés, pozíció, számla, kockázati döntés | `core/domain` |
| Konfiguráció | Hibás vagy hiányzó beállításnál hibaüzenetet ad; az éles módot elutasítja | `core/config`, `.env.example` |
| Bróker-interfész | Egységes felület, típusos hibák, dupla order elleni védelem, közös tesztcsomag minden későbbi adapterhez | `core/execution` |
| Piaci adatok | CSV-tickfájl beolvasása és ellenőrzése, tárolás Parquet formátumban, 1, 5 és 15 perces gyertyák, kereskedési idők, adatkimaradások | `core/market_data`, `adapters/market_data`, `adapters/storage` |
| Indikátorok | EMA 9/20/50, RSI, ATR, VWAP, Bollinger, MACD, Donchian, volatilitás, gyertyaarányok, momentum, hozamok, spread; jövőbeli adat kizárva | `core/features` |
| Risk Engine | Pozícióméret, napi veszteségkorlát, szünet három veszteség után, kill switch (vészleállító), újraindítást túlélő állapot | `core/risk`, `core/portfolio` |
| Paper Broker | Szimulált orderek spreaddel, csúszással, jutalékkal, késleltetéssel, részteljesüléssel, stop-losszal és take-profittal | `adapters/brokers/paper` |
| CI | Minden PR és minden `main`-változás ellenőrzése Linuxon és Windowson | `.github/workflows/ci.yml` |
| Dokumentáció | Architektúra, adatok, indikátorok, kockázati szabályok, interfészek, hét döntési jegyzőkönyv | `docs` |

## 2. Befejezett GOLD-feladatok és sprintek

A specifikáció csak a GOLD-001–007 feladatot számozza. A későbbi számokat a fejlesztés közben, az általad jóváhagyott tervekben vezettük be.

| Feladat | Tartalom | PR | Állapot |
|---|---|---|---|
| GOLD-001 | Repository alapja | [8](https://github.com/denis98vers11/dentrader/pull/8) | Kész |
| GOLD-002 | Domain modellek | [7](https://github.com/denis98vers11/dentrader/pull/7) | Kész |
| GOLD-003 | Konfiguráció | [3](https://github.com/denis98vers11/dentrader/pull/3) | Kész |
| GOLD-004 | Bróker-interfész | [5](https://github.com/denis98vers11/dentrader/pull/5) | Kész |
| GOLD-005 | Paper Broker váza és integrációs tesztek | [4](https://github.com/denis98vers11/dentrader/pull/4), [2](https://github.com/denis98vers11/dentrader/pull/2) | Kész |
| GOLD-006 | CI | [6](https://github.com/denis98vers11/dentrader/pull/6), [1](https://github.com/denis98vers11/dentrader/pull/1) | Kész |
| GOLD-007 | Architektúra átnézése | – | **Nem igazolt:** a `docs/reviews` mappa üres |
| GOLD-008–016 | Adatmodellek, kereskedési idők, import, tárolás, gyertyák, VWAP, indikátorok, Feature Engine, visszajátszás | [9](https://github.com/denis98vers11/dentrader/pull/9) | Kész |
| GOLD-017 | Az AI-ellenőrzés importhibáinak javítása | [9](https://github.com/denis98vers11/dentrader/pull/9) | Kész |
| GOLD-018 | Risk Engine, öt részben | [10](https://github.com/denis98vers11/dentrader/pull/10)–[14](https://github.com/denis98vers11/dentrader/pull/14) | Kész, emberi átnézés nélkül |
| GOLD-019 | Valósághűbb Paper Broker, négy részben | [15](https://github.com/denis98vers11/dentrader/pull/15)–[18](https://github.com/denis98vers11/dentrader/pull/18) | Kész, emberi átnézés nélkül |

| Sprint a specifikációban | Állapot |
|---|---|
| 1. Projektalap | Kód kész; az architektúra-átnézés (GOLD-007) lezárása nincs dokumentálva |
| 2. Piaci adatok és Feature Engine | Kész múltbeli fájlokhoz. Nincs élő adat és 1 órás gyertya |
| 3. Stratégiák | Nem kezdődött el |
| 4. Backtesting és költségmodell | A költségmodell a Paper Brokerben kész, a backtest nem kezdődött el |
| 5. Rezsim és AI döntési motor | Nem kezdődött el |
| 6. Risk és execution megerősítése | A Risk Engine előre elkészült, az Execution Engine hiányzik |
| 7. Paper trading és monitoring | Nem kezdődött el |

**Git és GitHub:** mind a 18 PR egyesítve van, a jelentés előtt nem volt nyitott PR. A 28 régi branch törölve van, teljes tartalmuk a `main` része.

## 3. Mi működik ténylegesen?

| Állapot | Rész |
|---|---|
| **Működik, parancsból indítható** | Tickfájl importálása, sebességmérés, tesztek és ellenőrzések |
| **Működik, de csak tesztek használják** | Indikátorok számítása, Risk Engine, kill switch, mentett kockázati állapot, Paper Broker |
| **Részleges** | Paper Broker: újraindításkor elveszíti az állapotát. Naplózás: csak a kockázatkezelő naplóz, a kért egységes JSON-napló nincs kész. Order-tárolás: csak interfész |
| **Csak üres hely vagy terv** | Stratégiák, rezsimfelismerés, döntési motor, teljesítménymérés, backtest, API, worker, ML-modellek, monitoring, Docker |
| **Hiányzik** | Élő adatkapcsolat, Dashboard, éles bróker-adapter |

Az Execution Engine feladatait, vagyis a részek összekötését most tesztkód mutatja be: `tests/integration/paper_system.py`. Ez **nem** használható alkalmazásként.

## 4. Tesztek és eredmények

A jelentéshez újra lefuttatva a `main` ágon, Windowson:

| Ellenőrzés | Eredmény |
|---|---|
| Összes teszt | ✅ 1492 sikeres, 0 hibás |
| Függőségek, lint, formázás, típusok, modulhatárok | ✅ Mind sikeres |
| [CI a `main` ágon](https://github.com/denis98vers11/dentrader/actions/runs/53208241102) | ✅ Linuxon és Windowson is sikeres |
| CI-futások a jelentés előtt | ✅ Mind a 28 listázott futás sikeres |

| Tesztcsoport | Darab |
|---|---:|
| Domain modellek | 766 |
| Risk Engine | 145 |
| Konfiguráció | 125 |
| Piaci adatok | 95 |
| Adapterek (import, tárolás) | 87 |
| Paper Broker | 69 |
| Bróker-interfész közös tesztjei | 62 |
| Indikátorok | 58 |
| Integráció, hibahelyzetek, többnapos próba | 46 |
| Portfólió | 24 |
| Végrehajtási hibatípusok | 9 |
| Architektúra | 6 |

**További vizsgálatok:** független AI-ellenőrzés készült az adatfeldolgozásról, a Risk Engine-ről és a Paper Brokerről. Az utóbbinál kb. 11 500 szimulált teljesülés egyezett egy külön modellel. A GOLD-018 és GOLD-019 tesztjeit szándékosan elrontott kóddal is kipróbáltuk.

**Amit a tesztek nem bizonyítanak:**

- Minden tesztadat mesterséges. Valódi szolgáltatói fájl még nem volt.
- Nem mutatják meg, hogy egy stratégia nyereséges-e.
- Az adatfeldolgozás utoljára mért sebessége kb. 44 000 tick/másodperc volt, a kitűzött 50 000 alatt.

## 5. Mi hiányzik még?

**A paper tradinghez szükséges:**

1. Nyolc stratégia a specifikáció 10. fejezete szerint.
2. Backtest, teljesítménymutatók, out-of-sample és walk-forward vizsgálat.
3. Rezsimfelismerés és döntési motor.
4. ML-modell, amely a jelzések minőségét becsüli, modellnyilvántartással.
5. Execution Engine: orderkövetés, időtúllépés, újrapróbálás, egyeztetés a brókerrel, tartós tárolás.
6. Élő XAU/USD adatfolyam.
7. Worker (folyamatosan futó program), API, JSON-napló, monitoring, kill switch parancs.
8. Grafikus Dashboard.

**Ismert korlátok és nyitott kockázatok:**

| Téma | Mit jelent? | Mikor kell rendezni? |
|---|---|---|
| Ármozgás a nyitás előtt | A veszteség a tervezettnél nagyobb lehet. Példa: 24,93 USD terv mellett 1 USD mozgásnál 33,03 USD | Sprint 3 tervében dönteni, az Execution Engine-ben megvalósítani |
| Többnapos veszteségkorlát | Nincs | A paper trading előtt |
| Helyőrző értékek | A jutalék, csúszás, késleltetés, margin és lotméret nincs brókerhez igazítva | Az első komoly backtest előtt |
| Emberi kódátnézés | A kockázati és végrehajtási kódot csak AI ellenőrizte | Minél előbb, éles használat előtt kötelező |
| `main` ág védelme | Nincs bekapcsolva | Bármikor, a te engedélyeddel |
| Be- és kifizetés | A rendszer nem ismeri fel | A paper trading előtt |
| Kétszer átadott teljes kötés | Kétszer számítana | Execution Engine |
| Ünnepnapok | Nincs naptár, adathiányként jelennek meg | Az élő adat előtt |
| Swap és margin call | Nincs szimulálva | Jóváhagyott korlát, minden riportban fel kell tüntetni |

## 6. A következő feladatok sorrendje

**Ez javaslat.** A sorrend a specifikáció sprintjeit követi, a GOLD-számok újak. Minden sprint előtt külön terv és a jóváhagyásod kell.

| Sorrend | Feladat | Tartalom | Akkor kész, ha |
|---:|---|---|---|
| 1 | **GOLD-020** – Sprint 3 terve és a stratégiák közös alapja | Közös interfész, paraméterek, spread-korlát, maximális tartási idő, döntés a belépési korlátról | Egy minta-stratégia jelzést ad, de ordert nem tud küldeni |
| 2 | **GOLD-021** – Trendkövető stratégiák | EMA Momentum, EMA Pullback | Szabályok leírva, belépés, kilépés és érvénytelenítés tesztelve |
| 3 | **GOLD-022** – Visszatérő stratégiák | VWAP Mean Reversion, Bollinger Mean Reversion, RSI Reversal | Mint fent |
| 4 | **GOLD-023** – Kitöréses stratégiák | Breakout, Donchian Breakout, ATR Volatility Expansion | Mint fent; mind a nyolc stratégia átment egy közös visszajátszáson |
| 5 | **GOLD-024** – Backtest motor | Ugyanazt a Risk Engine-t és Paper Brokert használja, mint később a paper trading | Ugyanaz a bemenet mindig ugyanazt az eredményt adja |
| 6 | **GOLD-025** – Mutatók és riport | Nettó eredmény, profit factor, drawdown, Sharpe, Sortino, korlátok felsorolása | Kézzel kiszámolt példákkal egyezik |
| 7 | **GOLD-026** – Megbízhatósági vizsgálat | Train/validation/test, walk-forward, paraméterérzékenység, Monte Carlo | Valódi múltbeli adaton lefutott riport |
| 8 | **GOLD-027** – Rezsimfelismerés | Szabályalapú első változat; `UNKNOWN` esetén nincs új pozíció | Átfedő rezsimek sorrendje eldöntve és tesztelve |
| 9 | **GOLD-028** – Döntési motor | BUY, SELL vagy NO_TRADE, költségek utáni várható előnnyel és indoklással | Stratégiától a Risk Engine-ig végigfut |
| 10 | **GOLD-029** – ML-modell | Jelzések minőségének becslése LightGBM-mel vagy XGBoosttal | Jobb a szabályalapú változatnál nem látott adaton; különben nem kapcsoljuk be |
| 11 | **GOLD-030** – Execution Engine | Orderkövetés, időtúllépés, egyeztetés, tartós tárolás, belépési korlát | Nyitott pozíció melletti újraindítás tesztelve |
| 12 | **GOLD-031** – Élő XAU/USD adat | Csak olvasó adatkapcsolat egy választott szolgáltatóhoz | Kapcsolatvesztés és újracsatlakozás tesztelve |
| 13 | **GOLD-032** – Worker, API és napló | A részek összekötése, kill switch parancs, JSON-napló, Docker | Paper módban felügyelten fut |
| 14 | **GOLD-033** – Monitoring | Prometheus és Grafana, riasztások | A specifikáció 18. fejezetének értékei láthatók |
| 15 | **GOLD-034** – Grafikus Dashboard | React/Next.js felület | Lásd a 8. pontot |
| 16 | **GOLD-035** – Paper trading próbaidőszak | Folyamatos futás, napi összevetés a backtesttel | Előre rögzített elfogadási feltételek teljesülnek |

A GOLD-026-hoz és a GOLD-029-hez elegendő **valódi múltbeli adat** kell. A GOLD-031 előrehozható, ha előbb szeretnél élő árakat látni.

## Hogyan értsd az időbecsléseket?

Naptári dátumot nem lehet megalapozottan ígérni, mert a haladás a kredittől, a döntéseidtől, az adatszolgáltatótól és az eredményektől is függ.

Viszonyítási alap a Git-történetből: a GOLD-001–019 mentései kb. 2 óra 40 perc alatt készültek el, a várakozásokkal együtt. A GOLD-018 mentései között kb. 50, a GOLD-019-nél kb. 20 perc telt el. Ebből **durva becslés** készült az AI aktív munkaidejére. Nincs benne a döntésre, adatra és kreditre várás, az emberi átnézés és a próbaidőszak.

## 7. Mikor készül el a valós XAU/USD adatkapcsolat?

| Rész | Állapot | Mikor? |
|---|---|---|
| Valódi **múltbeli** adat | Az import kész, valódi fájllal nincs kipróbálva | Amint van megfelelő fájl |
| **Élő** adatfolyam | Nem kezdődött el, nincs kiválasztott szolgáltató | GOLD-031; becslés: kb. 0,5–1,5 óra aktív munka a szolgáltató kiválasztása után |

**Ami tőled kell hozzá:** adatszolgáltató választása, szükség esetén előfizetés vagy demófiók. Az esetleges kulcsot a helyi `.env` fájlba írod, sosem a chatbe vagy a GitHubra. A kapcsolat csak árat olvas, ordert nem küld.

## 8. Mikor készül el a teljes grafikus Dashboard?

**Nem kezdődött el.** A specifikáció „későbbi fázisba” teszi, és egyik sprinthez sem rendeli. Javaslatom a GOLD-034, mert előbb kell egy futó rendszer, amelynek van mit megjelenítenie. Becslés: kb. 1–2 óra aktív munka a GOLD-032 után.

Javasolt tartalom: ár és spread, adatkapcsolat állapota, nyitott pozíció, napi eredmény, kockázati korlátok, jelzések és elutasítások okai, kötések listája, tőkegörbe, kill switch. Egy egyszerű, csak olvasható változat korábban, a GOLD-032 részeként is elkészülhet.

## 9. Mikor tesztelhető a teljes AI-alapú rendszer Paper Trading módban?

**A GOLD-020–032 elkészülte után.** Becslés: kb. 5–10 óra aktív AI-munka, több munkamenetre elosztva. Ez bizonytalan, mert a stratégiák és az ML eredménye előre nem ismert.

| Mérföldkő | Mi próbálható ki? |
|---|---|
| GOLD-026 után | Stratégiák múltbeli adaton, AI nélkül |
| GOLD-028 után | Teljes döntési lánc múltbeli adaton, szabályalapon |
| GOLD-029 után | Ugyanez ML-modellel, ha az bizonyítottan jobb |
| **GOLD-032 után** | **Teljes rendszer élő árakon, szimulált pénzzel** |
| GOLD-034 után | Ugyanez grafikus felülettel |

Az „AI” itt a jelzéseket értékelő ML-modellt jelenti. Nyelvi modell (LLM) a specifikáció szerint nem küldhet ordert, és az AI nem írhatja felül a Risk Engine-t. Ha az ML nem bizonyul jobbnak, a szabályalapú változat marad.

## 10. Mi szükséges a későbbi saját éles használathoz?

Ez külön projekt, külön jóváhagyással. **Most semmi sem készült hozzá, és nincs bekapcsolva.** A specifikáció 20. fejezetének feltételei mind kötelezők:

1. **Bróker kiválasztása.**
2. **Instrumentumadatok ellenőrzése** a bróker valódi értékeivel: lot, margin, jutalék, swap.
3. **Múltbeli adatok ellenőrzése.**
4. **Sikeres backtest** nem látott adaton, költségekkel együtt.
5. **Sikeres paper trading.** Javaslatom legalább 2–3 hónap, többféle piaci helyzetben; az elfogadási feltételeket előre kell rögzíteni.
6. **Sikeres kockázati tesztek**, többnapos veszteségkorláttal.
7. **Sikeres egyeztetési tesztek** a bróker állapotával, először demófiókon.
8. **Kézi jóváhagyásod.**

További javaslatok:

- A kockázati és végrehajtási kódot fejlesztő nézze át.
- Legyen biztonságos kulcskezelés, felügyelt szerver, riasztás és leírt vészhelyzeti eljárás.
- Tájékozódj a helyi szabályokról és az adózásról szakembernél.
- Az első éles időszak legkisebb mérettel, felügyelettel induljon.

A tőkeáttételes kereskedésben a befektetett pénz elveszhet. Jó backtest vagy paper eredmény sem garantál nyereséget.

## Folytatás a következő munkamenetben

### Mi van biztonságban?

| Mi? | Hol? |
|---|---|
| Teljes kód, tesztek, dokumentáció, ez a jelentés | GitHub, `main` ág |
| Fejlesztési szabályok és döntések | `docs/ADR`, `docs/RISK_POLICY.md`, `docs/MARKET_DATA.md`, `docs/API_CONTRACTS.md` |
| Nyelvi és PR-szabályok | Claude helyi memóriája **ezen a gépen**, ezért lent is szerepelnek |

Félkész vagy csak helyben meglévő fejlesztés nincs. Az ellenőrzésekhez használt ideiglenes segédszkriptek nem részei a projektnek; elvesztésük nem okoz kárt, mert minden ellenőrzés a README parancsaival is futtatható.

### Érvényes szabályok

- Csak paper trading. Nincs valódi bróker, éles order vagy titok a repositoryban.
- A `GOLD_SCALPER_MASTER_SPEC.md` nem módosítható.
- Jelentések magyarul, a végén `TEENDŐM MOST` szakasszal.
- Új feladat csak jóváhagyott terv után indulhat.
- A PR-folyamatot az AI önállóan kezeli: PR, sikeres CI, merge, a `main` ellenőrzése, branch törlése. Hibánál megáll és szól.
- A repository beállításait engedély nélkül nem módosítja, a védelmi szabályokat nem kerüli meg.

### Ezzel az üzenettel folytasd

Nyisd meg a `dentrader` mappát a Claude alkalmazás Code lapján, és másold be:

```text
Folytasd a GOLD SCALPER fejlesztését. Először olvasd el a PROJECT_STATUS_AND_NEXT_STEPS.md
és a GOLD_SCALPER_MASTER_SPEC.md fájlt, majd ellenőrizd a main ág, a PR-ek és a CI állapotát.
Ezután készítsd el a GOLD-020 (Sprint 3, stratégiák) részletes tervét a nyitott kérdésekkel
és a belépési korlátra vonatkozó javaslattal. Kódot csak a jóváhagyásom után írj.
Tartsd be a jelentés „Érvényes szabályok” részét.
```

### Amit az AI először ellenőrizzen

1. `git status` és `git pull --ff-only`: tiszta mappa, friss `main`.
2. `gh auth status`: él-e még a GitHub-bejelentkezés.
3. `uv sync --locked`, majd a README öt ellenőrzése. A jelentés idején 1492 teszt futott.
4. Nyitott PR-ek és a `main` utolsó CI-eredménye.

### Nyitott döntések

| Döntés | Javaslatom | Mikor kell? |
|---|---|---|
| Belépési korlát ármozgás esetén | Legyen: túl nagy mozgásnál ne nyisson pozíciót | Sprint 3 terve |
| Átfedő rezsimek sorrendje | A tervben konkrét javaslat készül | GOLD-027 |
| Múltbeli adat forrása | Bid/ask tickadat, lehetőleg több évről | GOLD-026 előtt |
| Élő adat szolgáltatója | Összehasonlítás után választani | GOLD-031 előtt |
| Többnapos veszteségkorlát | Legyen | Paper trading előtt |
| `main` ág védelme | Bekapcsolni, kötelező `CI passed` ellenőrzéssel | Bármikor |

## TEENDŐM MOST

1. **Kézi teendő:** most nincs kötelező teendőd. Minden fel van töltve a GitHubra.
2. **Pull Request:** nem kell megnyitnod, átnézned vagy egyesítened semmit.
3. **Jóváhagyás a GitHubon:** nincs teendőd.
4. **Parancs vagy teszt futtatása:** nincs teendőd.
5. **Döntés:** ha lesz kredited, másold be a fenti folytató üzenetet. Addig semmi sem fut és semmi sem változik.

**Ha közben haladni szeretnél, ez a két dolog segít a legtöbbet, de egyik sem sürgős:**

- Keress valódi, múltbeli XAU/USD bid/ask tickadatot. A szükséges formátum a [docs/MARKET_DATA.md](docs/MARKET_DATA.md) fájlban van.
- Kérj meg egy fejlesztőt a kockázati és végrehajtási kód átnézésére: [PR 14](https://github.com/denis98vers11/dentrader/pull/14) és [PR 18](https://github.com/denis98vers11/dentrader/pull/18).
