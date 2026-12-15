# Wijzigingen

## 0.1.6

- Tik op de laadmelding om in Home Assistant het laadniveau en de eindtijd samen te kiezen. De pagina bevestigt het ingestelde plan en Companion laat de keuzemelding wissen.
- De laadplanpagina werkt ook vanuit **Laadflow testen** met een voorbeeldauto of opgeslagen voertuigprofiel.

## 0.1.5

- **Laadflow testen** stuurt de volledige laadflow naar een gekozen telefoon met een voorbeeldauto of een opgeslagen voertuigprofiel. De test gebruikt gesimuleerde EVCC-toestand en toont ook de bevestiging, wijziging en annulering.
- Voeg in **Voertuigen** een derde bijlaadpercentage en in **Tijdprofielen** een derde eindtijd toe als je drie vaste keuzes wilt. Laat het derde veld leeg om handmatige invoer aan te bieden.
- Companion vraagt Home Assistant eerst om de vorige melding te wissen en verstuurt daarna de vervolgstap of de bevestiging.

## 0.1.4

- Bij elk voertuig zie je alleen de gekoppelde gebruikers. Voeg iemand toe via een keuzelijst of kies **Ontkoppelen** naast een naam.
- **Notificaties** biedt een knop om een interactieve testmelding te sturen. De pagina laat zien welke keuze op de telefoon is gemaakt.

## 0.1.3

- **Gebruikers** toont Home Assistant-gebruikers en hun gekoppelde telefoons. Je kunt beide overnemen voor de notificatieroutering of een telefoon handmatig toevoegen.
- **Laadpunten** heeft een instelling om bijvoorbeeld boilers en warmtepompen te verbergen. Verborgen laadpunten tellen niet mee bij aangesloten voertuigen en actieve plannen op het dashboard.

## 0.1.2

- De installatiehulp zoekt automatisch naar de EVCC-add-on. Met **Automatisch verbinden** test en bewaart de app het gevonden adres.
- De verbinding zonder inloggegevens gebruikt de laad-API voor de test. EVCC kan daardoor worden gekoppeld voordat een beheerderswachtwoord is ingesteld.

## 0.1.1

- De Dockerfile kiest het Python-runtime-image rechtstreeks, ook wanneer Home Assistant Supervisor een andere waarde voor `BUILD_FROM` meegeeft.
- De app gebruikt het ingebouwde init-proces van Home Assistant voor het Docker-image zonder S6.

## 0.1.0

- Home Assistant App met Ingress, onboarding en Nederlandse en Engelse bediening.
- EVCC-verbinding, detectie van voertuigen, persistente aansluitingen en laadpunten.
- Mobiele meldingen met groepsroutering, gebruikersrechten, stille uren en unieke acties per telefoon.
- Standaardflow voor zonneladen, direct laden en slimladen. Slimladen ondersteunt energiedoelen en optionele absolute SoC-doelen.
- Bevestiging na EVCC-verificatie, wijzigen en annuleren van eigen plannen, deadlinevalidatie en DST-afhandeling.
- Lokaal testbare mockservers, Testmodus, berekeningsvoorbeeld, historie, API-diagnostiek en CI.
