# Technische beslissingen

| Beslissing | Gevolg |
| --- | --- |
| Python 3.13 met FastAPI, Pydantic, httpx, SQLAlchemy en Alembic | Getypeerde API, SQLite-migraties en reproduceerbare afhankelijkheden via uv |
| Vue 3, TypeScript, Vite en pnpm | Gebouwde statische interface met relatieve paden voor Ingress |
| EVCC als enige bron voor laadstatus en plannen | Companion leest terug na schrijfopdrachten, behandelt andere plannen als extern en integreert met energiecontext via uitlezen |
| WebSocket-signalen gevolgd door REST | Realtime verversing blijft mogelijk met dezelfde normalisatie als polling. Inkomende WebSocket-delta's worden samengevoegd. |
| Aparte Supervisor- en EVCC-integraties | Supervisor-authenticatie en lokaal ingestelde EVCC-authenticatie hebben gescheiden HTTP-clients |
| Gespecificeerde EVCC-releases voor laadopdrachten | Onbekende versies blijven alleen-lezen totdat de compatibiliteit geverifieerd is |
| SQLite-claim vóór EVCC-opdracht | Eén geclaimde stap kan hoogstens één keer worden uitgevoerd. Na een onderbreking tijdens een opdracht wordt die opdracht niet herhaald. |
| Energie gemeten vanaf het aanmaken van het plan | De app telt reeds geladen energie niet op bij het nieuwe doel |
| Koude Supervisor-back-up | Database en migraties blijven onder /data en worden samen hersteld |
| Configuratie en startup standaard in Testmodus | De eerste installatie kan via de telefoon en mockservers worden doorlopen voordat levende laadopdrachten worden geactiveerd |

De ingebouwde mobiele teksten gebruiken vaste, vertaalbare placeholders. De generieke veilige templatebewerking en regelgebaseerde engine volgen in fase 2. De Dockerfile bouwt uit bron met de twee lockbestanden. Het CI-proces bouwt en controleert het image zonder externe publicatie.
