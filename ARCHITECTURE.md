# Architectuur

EVCC Smart Companion is een lokale Home Assistant App. Ingress serveert Vue en FastAPI op dezelfde origin. FastAPI leest EVCC via REST, behandelt mobiele acties via de Home Assistant WebSocket en gebruikt SQLite onder /data. De app draait in één proces met één worker.

| Onderdeel | Verantwoordelijkheid |
| --- | --- |
| Integraties | EVCC en Home Assistant authenticatie, status, contracten en toegestane opdrachten |
| Domein | Sessies, accuberekening, lokale deadlines en configuratievalidatie |
| Flow | Identificatie, ontvangerselectie, notificatiestappen, bevestiging en annulering |
| Opslag | Configuratie, sessies, uitstaande acties en historie. Alembic migreert het schema. |
| Webinterface | Onboarding, profielen, status en diagnostiek |

Een fysieke aansluiting krijgt een lokale sessie-ID. Identificatie gebruikt een wachttijd en stabiliteitsvenster. Bij een betrouwbare ontkoppeling sluit de app de sessie en verwijdert hij de bijbehorende notificaties. Iedere verzonden actie hoort bij één stap en telefoon. De eerste geldige reactie claimt de stap in de database. Vóór een EVCC-opdracht leest de app opnieuw de actuele aansluiting en voertuigidentiteit uit.

De webinterface is een bedieningstool voor huishoudens met meerdere auto's of bestuurders. Het dashboard geeft op 1440×900 en 390×844 voorrang aan verbindingen, laadpunten, actieve sessies en acties. De live-indicatoren gebruiken tekst naast kleur. Setup, leeg, laden, gedeeltelijk beschikbaar, fout, succes en toegang geweigerd hebben eigen zichtbare feedback.
