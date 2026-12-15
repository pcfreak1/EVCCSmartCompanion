# EVCC Smart Companion

Een lokale Home Assistant App voor laadplannen via interactieve meldingen. Zodra EVCC een voertuig herkent, kunnen ingestelde ontvangers op hun telefoon kiezen voor zonneladen, slimladen of direct laden. Bij slimladen kan de gebruiker een percentage bijladen, kWh invoeren of, voor een geschikt voertuig, een absoluut SoC-doel instellen.

**Fase 1 · versie 0.1.6.** De app start met de standaardflow gepauzeerd en Testmodus ingeschakeld. Onder **Notificaties** kun je de mobiele laadflow met een voorbeeldauto testen. Tik op de melding om het laadplan in één keer in te vullen. Een nieuw energiedoel voor **30% van 26,8 kWh** is **8,04 kWh extra** aan de laadpaal bij 0% laadverlies. Met 10% laadverlies is het doel aan de laadpaal 8,93 kWh.

Bekijk het dashboard met demogegevens op [desktop](docs/screenshots/desktop.png), [mobiel](docs/screenshots/mobile.png) en in [donker thema](docs/screenshots/dark.png).

## Installatie

Open **Instellingen → Apps → App installeren → ⋮ → Repositories**. Voeg de [GitHub-repository](https://github.com/pcfreak1/EVCCSmartCompanion) toe en installeer **EVCC Smart Companion**. Start de app, open de webinterface en zet desgewenst **Tonen in zijbalk** aan. Deze versie bouwt het image via Supervisor voor **amd64** of **aarch64**.

Je kunt de app ook lokaal op Home Assistant OS installeren. Kopieer de map [evcc_smart_companion](evcc_smart_companion) naar de lokale apps-map `/addons/evcc_smart_companion`, bijvoorbeeld via de `addons`-share van Samba. Vernieuw de App Store en installeer de vermelding onder lokale apps. Neem de bronbestanden en lockfiles mee. Ontwikkelmappen zoals `.venv` en `node_modules` mogen wegblijven. Meer details staan in [de handleiding](evcc_smart_companion/DOCS.md) en de [Home Assistant-repositoryhandleiding](https://contributors.home-assistant.io/apps/guides/repository/).

## Lokaal ontwikkelen en testen

Vereisten zijn Python 3.13 met [uv](https://docs.astral.sh/uv/), Node.js 24 en pnpm 11.25.0. Voer de commando's vanaf de repositoryroot uit.

```sh
cd evcc_smart_companion
uv sync --locked
uv run pytest -q
cd frontend
pnpm install --frozen-lockfile
pnpm test
pnpm build
pnpm exec playwright install chromium
pnpm e2e
```

Open de handmatige demo met `uv run python -m tests.dev_stack` vanuit `evcc_smart_companion`. De webinterface draait op [poort 8099](http://127.0.0.1:8099/). De demo start EVCC en Home Assistant als twee lokale mockservers met fictieve gegevens, en wist de tijdelijke demodatabase bij normaal afsluiten. De gesimuleerde notificaties zijn te bekijken op [de mock-notificatiepagina](http://127.0.0.1:8123/mock/notifications).

## Documentatie

- [Installatie, configuratie, API, diagnostiek en herstel](evcc_smart_companion/DOCS.md)
- [Architectuur](ARCHITECTURE.md) en [technische beslissingen](docs/DECISIONS.md)
- [Compatibiliteit en verificatie](docs/COMPATIBILITY.md)
- [Roadmap](ROADMAP.md) en [ontwikkelbacklog](BACKLOG.md)
- [Democonfiguratie](evcc_smart_companion/examples/demo.json) en [wijzigingslog](evcc_smart_companion/CHANGELOG.md)

Onafhankelijk project onder de [MIT-licentie](LICENSE).
