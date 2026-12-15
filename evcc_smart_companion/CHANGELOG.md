# Wijzigingen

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
