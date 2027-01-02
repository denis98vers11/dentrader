# GOLD SCALPER – projektállapot és következő lépések

**Frissítve:** 2027-01-02, a stratégiák négyéves vizsgálata (GOLD-026b) után.
**Alapja:** a teljes repository, a [specifikáció](GOLD_SCALPER_MASTER_SPEC.md), a Git-történet, a Pull Requestek és a CI-eredmények.

## Rövid összefoglaló

- **Kész:** adatbeolvasás, indikátorok, nyolc stratégia, rezsimfelismerés, szabályalapú döntési motor, kockázatkezelés, szimulált bróker, backtest, validáció, futtatható program és egyszerű Dashboard.
- **Még nincs:** betanított AI-modell és élő adatkapcsolat. A futtatható program ezért **kitalált (szimulált) árakkal** működik.
- **Egyik stratégia sem nyereséges.** Valódi XAU/USD árakon mind a 97 vizsgált változat veszített, 2022–2025-ben minden évben, és 2026 első kilenc hónapjában is. A veszteség nagyjából a költség: a jelzések érdemben nem jelzik előre az árat. Részletek: [docs/TRADING_SPEC.md](docs/TRADING_SPEC.md#result-on-real-prices).
- **Éles kereskedés nem lehetséges:** nincs hozzá bróker-adapter, a beállítás pedig csak a `paper` módot fogadja el.
- **Modellel sem találtunk használható jelzést.** 2022 januárja és 2026 szeptembere között, 5 perctől 4 óráig, 24 próbából egy sem felelt meg. Ezt az irányt lezártuk. Részletek: [docs/RESEARCH.md](docs/RESEARCH.md).
- **A legfontosabb hiány egy olyan jelzés, amely valóban előre jelzi az árat.** Enélkül az élő adat és a próbaidőszak nem ad értelmes eredményt.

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
| Stratégiák | A specifikáció nyolc stratégiája, mindegyik saját belépési, kilépési és érvénytelenítési szabállyal | `core/strategies` |
| Rezsim és döntés | Hét piaci állapot szabályalapú felismerése; legfeljebb egy javaslat, csak költségek után is pozitív becsült előnnyel | `core/regime`, `core/decision` |
| Kereskedési ciklus | Egy tick teljes feldolgozása az adattól az orderig; a backtest és a paper trading közös kódja | `core/execution/cycle.py` |
| Backtest és validáció | Mutatók, riport, walk-forward vizsgálat, érintetlen záró időszak, véletlen-vizsgálat, paraméterérzékenység | `backtesting`, `core/performance`, `scripts` |
| Futtatható program | Worker, JSON-napló, kill switch parancs, újraindítás nyitott pozíció mellett, helyi API és Dashboard. Leírás: [docs/OPERATIONS.md](docs/OPERATIONS.md) | `apps` |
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
| GOLD-020 | Stratégiák közös alapja, belépési korlát | [20](https://github.com/denis98vers11/dentrader/pull/20) | Kész |
| GOLD-021–023 | Nyolc stratégia | [21](https://github.com/denis98vers11/dentrader/pull/21) | A kód kész; valódi adaton mind veszteséges |
| GOLD-024 | Kereskedési ciklus és backtest motor | [22](https://github.com/denis98vers11/dentrader/pull/22) | Kész |
| GOLD-025 | Mutatók és riport | [23](https://github.com/denis98vers11/dentrader/pull/23) | Kész |
| GOLD-026 | Validációs eszközök | [25](https://github.com/denis98vers11/dentrader/pull/25) | Kész, valódi adaton lefutott: egyik stratégia sem felelt meg |
| GOLD-026b | A 97 változat vizsgálata 2022–2025 adatain | a GitHub PR-listájában | Kész: egyik sem felelt meg |
| GOLD-027–028 | Rezsimfelismerés és döntési motor | [24](https://github.com/denis98vers11/dentrader/pull/24) | Kész, feltételezett előnnyel |
| GOLD-029 | Kutatás: előre jelezhető-e az ár? | a GitHub PR-listájában | Kész: nincs a költségnél nagyobb jelzés, ezért modell nem került a rendszerbe |
| GOLD-029b | Ugyanez 2022–2025 adatain | a GitHub PR-listájában | Kész: egyik próba sem felelt meg |
| GOLD-030 | Újraindítás és válasz nélküli orderek kezelése | [28](https://github.com/denis98vers11/dentrader/pull/28) | Kész a szimulált brókerhez |
| GOLD-032 | Worker, napló, kill switch parancs, API | [27](https://github.com/denis98vers11/dentrader/pull/27) | Kész szimulált árakkal, Docker nélkül |
| GOLD-034 | Dashboard első változata | a GitHub PR-listájában | Kész, React nélkül |

| Sprint a specifikációban | Állapot |
|---|---|
| 1. Projektalap | Kód kész; az architektúra-átnézés (GOLD-007) lezárása nincs dokumentálva |
| 2. Piaci adatok és Feature Engine | Kész múltbeli fájlokhoz. Nincs élő adat és 1 órás gyertya |
| 3. Stratégiák | Kód kész, valódi adaton mind veszteséges |
| 4. Backtesting és költségmodell | Kész, valódi adaton lefutott |
| 5. Rezsim és AI döntési motor | Szabályalapú változat kész, betanított modell nincs |
| 6. Risk és execution megerősítése | Kész a szimulált brókerhez; valódi brókerrel való egyeztetés nincs |
| 7. Paper trading és monitoring | A program és a Dashboard fut szimulált árakkal; élő adat, riasztás és próbaidőszak hiányzik |

**Git és GitHub:** minden elkészült rész saját PR-ben, sikeres CI után kerül a `main` ágba. Az egyesített brancheket töröljük.

## 3. Mi működik ténylegesen?

| Állapot | Rész |
|---|---|
| **Működik, parancsból indítható** | Paper trading szimulált árakkal, Dashboard, kill switch, tickfájl importálása, backtest, stratégia-validáció, sebességmérés, tesztek |
| **Működik ezeken belül** | Indikátorok, stratégiák, rezsim, döntési motor, Risk Engine, kereskedési ciklus, Paper Broker, lemezre mentett állapot |
| **Részleges** | Order-tárolás: a napló minden ordert rögzít, de adatbázis nincs. Újraindításkor a várakozó orderek törlődnek |
| **Csak üres hely vagy terv** | ML-modellek, élő adat, Prometheus/Grafana monitoring, Docker |
| **Hiányzik** | Élő adatkapcsolat, betanított modell, éles bróker-adapter |

A döntési motor előnybecslése **feltételezés**: legfeljebb 20 százalékpont pluszt ad a véletlen esélyhez. Ezt semmilyen adat nem támasztja alá; egy validált modellnek kell felváltania.

## 4. Tesztek és eredmények

A frissítéskor lefuttatva, Windowson:

| Ellenőrzés | Eredmény |
|---|---|
| Összes teszt | ✅ 1800 sikeres, 0 hibás |
| Függőségek, lint, formázás, típusok, modulhatárok | ✅ Mind sikeres |
| CI Linuxon és Windowson | Minden PR-nél kötelező az egyesítés előtt |

| Tesztcsoport | Darab |
|---|---:|
| Domain modellek | 769 |
| Risk Engine | 147 |
| Stratégiák | 140 |
| Konfiguráció | 129 |
| Piaci adatok | 95 |
| Adapterek (import, tárolás) | 93 |
| Paper Broker | 74 |
| Bróker-interfész közös tesztjei | 62 |
| Indikátorok | 58 |
| Integráció, hibahelyzetek, többnapos próba, újraindítás, worker, API | 86 |
| Rezsim és döntési motor | 43 |
| Backtest, validáció, mutatók | 31 |
| Portfólió | 24 |
| Végrehajtási hibatípusok | 9 |
| Architektúra | 6 |

**További vizsgálatok:** független AI-ellenőrzés készült az adatfeldolgozásról, a Risk Engine-ről és a Paper Brokerről. Az utóbbinál kb. 11 500 szimulált teljesülés egyezett egy külön modellel. A GOLD-018 és GOLD-019 tesztjeit szándékosan elrontott kóddal is kipróbáltuk, a kereskedési ciklust is.

**Talált hiba:** a több folyamatban futó backtest Linuxon megakadt. A CI mutatta ki, a javítás a GOLD-025 része.

**Amit a tesztek nem bizonyítanak:**

- Az automatikus tesztek adatai mesterségesek. A valódi árakat külön vizsgálat használja.
- Nem mutatják meg, hogy egy stratégia nyereséges-e.
- Az adatfeldolgozás utoljára mért sebessége kb. 44 000 tick/másodperc volt, a kitűzött 50 000 alatt.

## 5. Mi hiányzik még?

**A valódi árakkal végzett paper tradinghez szükséges:**

1. Olyan jelzés vagy stratégia, amely valódi múltbeli adaton, költségekkel együtt is megfelel.
2. ML-modell, amely a jelzések minőségét becsüli, modellnyilvántartással.
3. Élő XAU/USD adatfolyam.
4. Riasztás, ha a program leáll vagy az adat elakad.
5. Docker-fájlok, ha a program szerveren fut majd.

**Ismert korlátok és nyitott kockázatok:**

| Téma | Mit jelent? | Mikor kell rendezni? |
|---|---|---|
| Spread-korlát | A stratégiák csak legfeljebb 0,50 USD spreadnél lépnek be. Ez 2022–2024-ben a percek 96–99%-a, 2025-ben 18%, 2026-ban csak 6,6% volt | Élő árak használata előtt |
| Feltételezett előny | A döntési motor becslése nem bizonyított | Validált modell vagy backtest után |
| Többnapos veszteségkorlát | Nincs | A paper trading előtt |
| Helyőrző értékek | A jutalék, csúszás, késleltetés, margin és lotméret nincs brókerhez igazítva | Az első komoly backtest előtt |
| Emberi kódátnézés | A kockázati és végrehajtási kódot csak AI ellenőrizte | Minél előbb, éles használat előtt kötelező |
| `main` ág védelme | Nincs bekapcsolva | Bármikor, a te engedélyeddel |
| Be- és kifizetés | A rendszer nem ismeri fel | A paper trading előtt |
| Kétszer átadott teljes kötés | Kétszer számítana; a szimulált bróker ilyet nem küld | Valódi bróker előtt |
| Nyitott pozíció újraindításkor | A program azonnal zárja, mert a terve nincs elmentve | Elfogadott viselkedés |
| Ünnepnapok | Nincs naptár, adathiányként jelennek meg | Az élő adat előtt |
| Swap és margin call | Nincs szimulálva | Jóváhagyott korlát, minden riportban fel kell tüntetni |

## 6. A következő feladatok sorrendje

**Ez javaslat.** A sorrend a specifikáció sprintjeit követi, a GOLD-számok újak. 2027-01-02-án azt kérted, hogy a munka külön jóváhagyás nélkül haladjon.

| Sorrend | Feladat | Tartalom | Akkor kész, ha |
|---:|---|---|---|
| 1 | **Döntés az irányról** | Új információforrás, technikai bemutató élő árakkal, vagy lezárás | A döntésed megvan |
| 2 | **GOLD-031** – Élő XAU/USD adat | Csak olvasó adatkapcsolat egy választott szolgáltatóhoz | Kapcsolatvesztés és újracsatlakozás tesztelve |
| 3 | **GOLD-033** – Monitoring | Prometheus és Grafana, riasztások | A specifikáció 18. fejezetének értékei láthatók |
| 4 | **GOLD-035** – Paper trading próbaidőszak | Folyamatos futás, napi összevetés a backtesttel | Előre rögzített elfogadási feltételek teljesülnek |

**A 2–4. feladat technikailag elvégezhető, de nyereséget nem hoz, amíg nincs használható jelzés.** 2026. október és november a végső próbára van félretéve, a kutatásban nem használható.

## Hogyan értsd az időbecsléseket?

Naptári dátumot nem lehet megalapozottan ígérni, mert a haladás a kredittől, a döntéseidtől, az adatszolgáltatótól és az eredményektől is függ.

Viszonyítási alap a Git-történetből: a GOLD-001–019 mentései kb. 2 óra 40 perc alatt készültek el, a várakozásokkal együtt. A GOLD-018 mentései között kb. 50, a GOLD-019-nél kb. 20 perc telt el. Ebből **durva becslés** készült az AI aktív munkaidejére. Nincs benne a döntésre, adatra és kreditre várás, az emberi átnézés és a próbaidőszak.

## 7. Mikor készül el a valós XAU/USD adatkapcsolat?

| Rész | Állapot | Mikor? |
|---|---|---|
| Valódi **múltbeli** adat | Kész: 2022-től 2026 novemberéig beolvasva | Elkészült |
| **Élő** adatfolyam | Nem kezdődött el, nincs kiválasztott szolgáltató | GOLD-031; becslés: kb. 0,5–1,5 óra aktív munka a szolgáltató kiválasztása után |

**Ami tőled kell hozzá:** adatszolgáltató választása, szükség esetén előfizetés vagy demófiók. Az esetleges kulcsot a helyi `.env` fájlba írod, sosem a chatbe vagy a GitHubra. A kapcsolat csak árat olvas, ordert nem küld.

## 8. Mikor készül el a teljes grafikus Dashboard?

**Az első változat kész.** Magyar nyelvű oldal a saját gépeden: számlaérték, napi eredmény, ár és spread, piaci állapot, nyitott pozíció, kockázati állapot, két grafikon, az utolsó döntések és egy kill switch gomb.

Ami a teljes változathoz hiányzik: kötések listája eredménnyel, korábbi napok, riasztások, és ha szükséges, a specifikációban szereplő React/Next.js. Ezt az élő adat után érdemes elkészíteni, becslés: kb. 1 óra aktív munka.

## 9. Mikor tesztelhető a teljes AI-alapú rendszer Paper Trading módban?

**A GOLD-029 és a GOLD-031 elkészülte után.** A hátralévő rész kb. 1–3 óra aktív AI-munka. Ehhez jön az adatra és a szolgáltatóra várás. Ez bizonytalan, mert a stratégiák és az ML eredménye előre nem ismert.

| Mérföldkő | Mi próbálható ki? |
|---|---|
| **Most** | A teljes program szimulált árakkal, Dashboarddal |
| **Most** | Stratégiák és a teljes szabályalapú döntési lánc valódi múltbeli árakon |
| GOLD-029 után | Ugyanez ML-modellel, ha az bizonyítottan jobb |
| **GOLD-031 után** | **Teljes rendszer élő árakon, szimulált pénzzel, Dashboarddal** |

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

Félkész vagy csak helyben meglévő fejlesztés nincs. A letöltött árak csak ezen a gépen vannak, a `research/datasets` mappában; elvesztésük esetén újra letölthetők. Az ellenőrzésekhez használt ideiglenes segédszkriptek nem részei a projektnek; elvesztésük nem okoz kárt, mert minden ellenőrzés a README parancsaival is futtatható.

### Érvényes szabályok

- Csak paper trading. Nincs valódi bróker, éles order vagy titok a repositoryban.
- A `GOLD_SCALPER_MASTER_SPEC.md` nem módosítható.
- Jelentések magyarul, a végén `TEENDŐM MOST` szakasszal.
- A fejlesztés külön jóváhagyás nélkül halad, a jelentés sorrendjében (2027-01-02-i kérésed). Ezt a fájlt minden egyesített feladat után frissíteni kell.
- A PR-folyamatot az AI önállóan kezeli: PR, sikeres CI, merge, a `main` ellenőrzése, branch törlése. Hibánál megáll és szól.
- A repository beállításait engedély nélkül nem módosítja, a védelmi szabályokat nem kerüli meg.

### Ezzel az üzenettel folytasd

Nyisd meg a `dentrader` mappát a Claude alkalmazás Code lapján, és másold be:

```text
Folytasd a GOLD SCALPER fejlesztését. Először olvasd el a PROJECT_STATUS_AND_NEXT_STEPS.md
és a GOLD_SCALPER_MASTER_SPEC.md fájlt, majd ellenőrizd a main ág, a PR-ek és a CI állapotát.
Ezután folytasd a 6. fejezet első olyan feladatával, amelyhez minden szükséges adat megvan.
Tartsd be a jelentés „Érvényes szabályok” részét.
```

### Amit az AI először ellenőrizzen

1. `git status` és `git pull --ff-only`: tiszta mappa, friss `main`.
2. `gh auth status`: él-e még a GitHub-bejelentkezés.
3. `uv sync --locked`, majd a README öt ellenőrzése. A frissítéskor 1800 teszt futott.
4. Nyitott PR-ek és a `main` utolsó CI-eredménye.

### Nyitott döntések

| Döntés | Javaslatom | Mikor kell? |
|---|---|---|
| Múltbeli adat forrása | **Eldőlt:** HistData.com, 2022. január–2026. november letöltve és beolvasva. Részletek: [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) | Második forrás akkor kell, ha egy stratégia megfelel |
| Élő adat szolgáltatója | Csak akkor választani, ha egy stratégia átment a validáción; a lehetőségek a [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) fájlban | GOLD-031 előtt |
| Többnapos veszteségkorlát | Legyen | Paper trading előtt |
| `main` ág védelme | Bekapcsolni, kötelező `CI passed` ellenőrzéssel | Bármikor |

## TEENDŐM MOST

1. **Kipróbálás, ha szeretnéd:** a lépések a [docs/OPERATIONS.md](docs/OPERATIONS.md) fájlban vannak. Az árak kitaláltak, az eredmény semmit sem mond a nyereségességről.
2. **Kézi teendő:** nincs. A múltbeli árak már be vannak olvasva.
3. **Helyi `.env` fájl:** ha készítettél ilyet, másold át bele a `MAX_ENTRY_DEVIATION=0.30` sort az `.env.example` fájlból.
4. **Pull Request, GitHub-jóváhagyás, parancs vagy teszt:** nincs teendőd.
5. **Döntés:** merre menjen tovább a projekt? Lehetőségek: lezárás, új információforrás keresése, vagy technikai bemutató élő árakkal.

**Nem sürgős, de fontos:** kérj meg egy fejlesztőt a kockázati és végrehajtási kód átnézésére: [PR 14](https://github.com/denis98vers11/dentrader/pull/14), [PR 18](https://github.com/denis98vers11/dentrader/pull/18) és [PR 22](https://github.com/denis98vers11/dentrader/pull/22).
