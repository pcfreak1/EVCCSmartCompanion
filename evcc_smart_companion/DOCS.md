# Handleiding

## Installatie in Home Assistant

Gebruik een Home Assistant-installatie met Supervisor en App Store. Open **Instellingen → Apps → App installeren → ⋮ → Repositories**, voeg de [GitHub-repository](https://github.com/pcfreak1/EVCCSmartCompanion) toe en installeer **EVCC Smart Companion**. Als je eerst lokaal wilt testen, kopieer je de appmap naar `/addons/evcc_smart_companion` en vernieuw je de App Store. De app verschijnt bij de lokale apps.

Start de app. Open **Webinterface openen** als Home Assistant-beheerder. Schakel **Tonen in zijbalk** in om de interface vanuit het zijmenu te openen. De app gebruikt Ingress op de interne poort 8099. De Home Assistant REST- en WebSocket-API's worden bereikt via de Supervisor-proxy met het bij de containerstart verstrekte token.

## EVCC koppelen

1. Open **Installatiehulp** en test Home Assistant. Controleer of de tijdzone klopt en mobiele events verbonden zijn.
2. Open **Verbindingen**. Companion zoekt automatisch naar de EVCC-add-on. Kies **Automatisch verbinden** bij de gevonden installatie om het adres te testen en op te slaan. Je kunt later opnieuw zoeken met **EVCC zoeken**.
3. Gebruik **Handmatige verbinding** voor een eigen adres of voor een server die authenticatie vraagt. Gebruik voor de standaard EVCC-add-on het lokale Home Assistant-adres op poort 7070 en kies **Geen**. Kies **API-sleutel** of **EVCC-wachtwoord** als jouw EVCC-server die authenticatie vereist. Test en sla op. Het veld **EVCC-link op de telefoon** kan verwijzen naar een adres dat voor je telefoons bereikbaar is.
4. Importeer voertuigen en laadpunten. De app bewaart bestaande profielen bij opnieuw importeren. Controleer per voertuig de accucapaciteit, percentages, eerste laadkeuze in de melding, energiedoelen en twee tijden voor morgen.

Versies 0.320.0 en 0.321.0 ondersteunen laadopdrachten. Andere versies kunnen op basis van hun statusrespons alleen-lezen worden bekeken. Ontdekking gebruikt met de standaard Supervisor-rol de appstatus, lokale netwerkgegevens en bekende EVCC App-identifiers. Companion koppelt via de lokale EVCC-laad-API. Bij deze versies is voor status en laadopdrachten geen EVCC-beheerdersaccount nodig. De beveiliging van EVCC en Ingress blijft behouden. [EVCC-installatie op Home Assistant](https://docs.evcc.io/en/installation/home-assistant/) · [EVCC API-router](https://github.com/evcc-io/evcc/blob/0.321.0/server/http.go)

## Ontvangers

Open **Gebruikers** om de actieve Home Assistant-gebruikers te zien. Kies **Gebruiker toevoegen** om de Home Assistant-gebruikers-ID en de gevonden telefoons over te nemen. Voor een bestaand profiel kun je nieuwe apparaten overnemen met **Gekoppelde telefoons toevoegen**. Kies **Telefoons en gebruikers zoeken** om de lijst te verversen.

Companion gebruikt de telefoons die via een apparaatvolger en een persoon aan een gebruiker in Home Assistant zijn gekoppeld. Je kunt een overige telefoon handmatig aan een profiel toevoegen met zijn `notify.mobile_app_*`-target. Je kunt eigen groepen maken met gebruikers en telefoons.

Open **Voertuigen** om de gekoppelde gebruikers per voertuig te zien. Kies een naam bij **Gebruikers** en klik op **Gebruiker toevoegen** om iemand te koppelen. Verwijder een koppeling met **Ontkoppelen** naast de naam. Kies bovenaan **Opslaan** om de wijzigingen te bewaren.

De app combineert ontvangers op voertuig- en laadpuntniveau. Als beide leeg zijn, gebruikt hij **Notificaties → Standaardontvangers**. Dubbele telefoons krijgen één bericht per stap. Stille uren gelden in de Home Assistant-tijdzone en kunnen over middernacht lopen. Een telefoon die is gekoppeld aan een gebruiker erft diens stille uren en actierechten, ook als hij direct aan een groep is toegevoegd.

Voor lokale aflevering configureer je Local Push in de Home Assistant Companion-app. Op iOS gelden voorwaarden voor de interne URL en wifi-SSID. Op Android stel je hiervoor de permanente verbinding in. Home Assistant beheert de aflevering en eventuele terugval op externe pushdiensten. [Handleiding voor Local Push](https://companion.home-assistant.io/docs/notifications/notification-local/)

Koppel voor persoonscontrole de Home Assistant-gebruikers-ID. Met die koppeling moet de eventcontext de juiste identiteit bevatten. Zonder gekoppelde identiteit autoriseert de app de respons via het willekeurige actietoken voor de telefoon en stap. Home Assistant geeft niet op alle platformen een betrouwbaar mobiel apparaat-ID mee. Een Home Assistant-beheerder en een ontvanger die zijn eigen actietoken doorgeeft, vallen binnen de vertrouwensgrens van deze opzet.

## Laadpunten verbergen

Open **Laadpunten**, vink bij een warmtepomp of boiler **Verbergen op het dashboard en uitsluiten van tellingen** aan en kies **Opslaan**. Het punt verdwijnt uit de laadpuntenlijst op het dashboard en telt daar niet mee bij aangesloten voertuigen en actieve plannen. In **Laadpunten** kun je het weer zichtbaar maken. Dezelfde pagina heeft een aparte instelling **Notificatieflow voor dit laadpunt**.

## Notificaties en laden

Kies onder **Notificaties** je telefoon en gebruik **Tekstmelding testen** voor een gewone melding of **Knoppen testen** voor een interactieve melding. Vouw de melding op je telefoon uit om **Keuze A** en **Keuze B** te zien. Tik binnen vijf minuten op een knop. Onder **Notificaties** verschijnt welke keuze is ontvangen. Deze test controleert de terugkoppeling via Home Assistant en kan ook met een gepauzeerde laadflow worden uitgevoerd. [Interactieve meldingen in de Companion-app](https://companion.home-assistant.io/docs/notifications/actionable-notifications/)

Met **Laadflow testen** doorloop je de echte meldingsstappen op je gekozen telefoon met een gesimuleerde aansluiting. Kies de **Voorbeeldauto** voor +30%, +60% en +90% met eindtijden 07:00, 12:00 en 18:00. Je kunt ook een opgeslagen voertuigprofiel kiezen om de eigen voorkeuren te testen. Meldingen beginnen met **Test** en het laadplan wordt alleen in de simulatie ingesteld. De laadflowtest werkt ook als EVCC offline is of de gewone laadflow gepauzeerd staat. Een nieuwe test vervangt de vorige. De test vervalt bij een herstart van Companion.

Tik op de melding zelf voor **Laadplan maken**. Kies op die pagina de gewenste hoeveelheid en eindtijd en klik op **Laadplan instellen**. Je ziet de bevestiging op dezelfde pagina. Companion laat de keuzemelding wissen. De link werkt zolang de laadstap openstaat, voor een Home Assistant-beheerder die via de melding laadplannen mag instellen. Android en de telefoon bepalen of de knoppen in het meldingenpaneel meteen zichtbaar zijn. [Links in Companion-meldingen](https://companion.home-assistant.io/docs/notifications/notifications-basic/#opening-a-url) · [Uitklapbare meldingen in Android](https://developer.android.com/develop/ui/views/notifications/expanded)

Activeer de standaardflow onder **Flows**. Laat **Testmodus** eerst aan. Een actieve aansluiting doorloopt de volgende stappen.

1. Na stabiele herkenning biedt de eerste melding zonneladen, slimladen of direct laden.
2. Slimladen biedt de opgeslagen percentages. Laat de derde keuze onder **Voertuigen** leeg om **Zelf invoeren** aan te bieden. Gebruik daar bijvoorbeeld `30`, `8 kWh` of `SoC 80`. Het laatste vereist een bekend actueel SoC, een ingeschakeld voertuigprofiel en ondersteuning in EVCC.
3. Kies een deadline voor morgen. Laat de derde keuze onder **Tijdprofielen** leeg om **Ander tijdstip** aan te bieden. Geldige invoer omvat `Vandaag 18:00`, `Morgen 07:00`, `Vrijdag 17:30`, `18-12 08:30` en `2026-12-18T08:30:00+01:00`. Nederlandse en Engelse dagwoorden worden herkend. Geef bij een dubbelzinnig tijdstip tijdens de klokverzetting een expliciete ISO-offset op. Een te krappe EVCC-prognose geeft een extra keuzestap.
4. Na EVCC-verificatie laat Companion de keuzemelding wissen en stuurt een bevestiging met **Wijzigen**, **Annuleren** en **Open EVCC**. Het beheer werkt zolang de bevestiging geldig is en het plan nog overeenkomt met de laatst geverifieerde versie. Een plan van een andere bron wordt beschermd tegen overschrijven. Je kunt dat plan via EVCC beheren. Het wissen kan op sommige telefoons afhangen van wanneer de Companion-app voor het laatst is geopend. [Meldingen wissen via de Companion-app](https://companion.home-assistant.io/docs/notifications/notifications-basic/#clearing)

Een laadverlies van 10% betekent dat 90% van de gemeten energie in de accu aankomt. De app deelt het gewenste accudoel door 0,9. Een handmatig kWh-doel is al aan de laadpaal gemeten. EVCC telt vanaf het moment waarop een energieplan wordt ingesteld. Een wijziging geeft dus een nieuw resterend doel vanaf dat moment. Een EVCC-analyse kan uitwijzen dat een energieplan niet geschikt is voor een voertuig met beschikbare SoC en capaciteit. In dat geval gebruik je, voor zover toegestaan, een absoluut SoC-doel.

Als niemand reageert, verloopt de melding. De app doet in dat geval geen laadopdracht. Na loskoppelen sluit de app de sessie en verwijdert hij de bijbehorende meldingen zodra Home Assistant bereikbaar is. Annuleren wist alleen het eigen plan. De actuele laadmodus blijft door EVCC beheerd.

## Databronnen en diagnostiek

**Databronnen** toont de genormaliseerde EVCC-gegevens en Home Assistant-entiteiten. Filters werken op veldnaam en waarde. Onder **Diagnostiek** kun je energie en deadlines doorrekenen, een aansluiting geïsoleerd simuleren en de laatste API-aanroepen inspecteren. Als je daarbij een aangesloten laadpunt opgeeft, gebruikt de berekening waar mogelijk de EVCC-planpreview. De API-trace bevat het systeem, de methode, een vast operationeel pad en de HTTP-status. Volledige request- en responsebodies blijven buiten de trace.

Bij een offline EVCC blijven de laatst ontvangen gegevens zichtbaar met een offline-status. De app wacht op een verse EVCC-status voor acties. WebSocket-updates versnellen het verversen. Polling blijft beschikbaar. Home Assistant WebSocket is nodig voor mobiele acties. Wanneer mobiele events niet verbonden zijn, levert de app nieuwe interactieve meldingen uit zodra het kanaal hersteld is. Een mobiele actie tijdens een onderbreking kan door Home Assistant worden gemist. Zolang de melding geldig is kan de ontvanger opnieuw kiezen.

## API en externe automatiseringen

Schakel **Companion-gebeurtenissen publiceren** in om Home Assistant-automatiseringen of Node-RED op de eventbus aan te sluiten.

- `evcc_smart_companion_vehicle_connected`, `evcc_smart_companion_vehicle_disconnected`, `evcc_smart_companion_vehicle_identified`
- `evcc_smart_companion_plan_created`, `evcc_smart_companion_plan_updated`, `evcc_smart_companion_plan_cancelled`
- `evcc_smart_companion_notification_answered`, `evcc_smart_companion_flow_completed`, `evcc_smart_companion_flow_failed`

Payloads hebben `session_id`, `loadpoint_id` en voor zover bekend `vehicle_id`. Laadplanevents kunnen `deadline`, `energy_kwh` of `soc` bevatten. Datums gebruiken ISO 8601. EVCC blijft de bron voor externe systemen die het daadwerkelijke laadplan nodig hebben, waaronder systemen die EVCC als input voor Victron Dynamic ESS gebruiken.

De interne API is bereikbaar onder het Ingress-pad. `GET api/sessions` geeft `sessions` en `flows` terug. `GET api/dashboard` geeft daarnaast de laatste snapshot en verbindingsstatus. `GET api/history` geeft recente gebeurtenissen. `GET api/bootstrap` geeft een CSRF-token voor dezelfde beheerder en appstart. Mutaties gebruiken JSON en `X-CSRF-Token`. De API gebruikt de Home Assistant Ingress-identiteit. Integraties zonder een Ingress-sessie kunnen de optionele Home Assistant-events lezen en EVCC direct uitlezen.

## Beveiliging, updates en herstel

Home Assistant Ingress draagt de gebruikers-ID over. De webserver accepteert Ingress-verkeer van de Supervisor en verifieert de beheerdersrol via Home Assistant. Als die status niet bevestigd kan worden, blijft de beheer-API gesloten. De container vraagt geen Docker-socket, hostnetwerk of privileged toegang. Home Assistant-aanroepen zijn beperkt tot de ingebouwde uitleesfuncties, mobiele `notify.mobile_app_*`-services en eigen events.

Een mobiele actie wordt vóór uitvoering transactioneel geclaimd. Na een onduidelijk EVCC-resultaat leest de app de toestand terug voordat hij een uitkomst bevestigt. Na herstart kan de gebruiker geldige openstaande stappen hervatten. Een al geclaimde opdracht wordt bij herstart nooit opnieuw verstuurd. Los- en opnieuw aankoppelen tijdens volledige uitval kan voor EVCC hetzelfde eindbeeld geven als één doorgaande aansluiting. Een volledige hardware-identiteit van de kabelsessie is niet beschikbaar via de ondersteunde API-contracten.

De appgegevens staan onder `/data/companion.sqlite`. Gebruik voor back-up een Home Assistant-back-up inclusief deze app. Supervisor stopt de app bij een koude back-up. Bescherm de back-up, want de SQLite-database bevat de EVCC-inloggegevens en tijdelijke actietokens. Maak een back-up vóór updates. Werk bij via Supervisor. De app migreert het schema bij het starten. Om een oudere versie en datastand terug te zetten, herstel je de app uit de bijbehorende back-up. Gebruik voor een losse SQLite-kopie de SQLite-back-upfunctie of stop eerst de app.

Regelgebaseerde tijdprofielen, volledig bewerkbare notificaties, de generieke flow-editor en snelvoorstellen staan op de roadmap. De app biedt de ingebouwde laadflow, gebruikers- en groepsroutering, voertuigvoorkeuren en configureerbare deadlines.
