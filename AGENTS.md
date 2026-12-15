# Instructies voor wijzigingen

- Bewaar de grens tussen EVCC, Home Assistant en Companion. Wijzig fysieke laadinstellingen uitsluitend via de gecontroleerde EVCC-adapter.
- Voeg een contractbron en regressietest toe bij wijzigingen aan EVCC-endpoints of de interpretatie van energiedoelen.
- Gebruik tests en mockservers voor controle. Gebruik alleen echte installaties wanneer de eigenaar daar toestemming voor geeft.
- Gebruik voor schemawijzigingen een Alembic-migratie. Behoud herstartgedrag en configureerbare standaardwaarden.
- Houd gebruikersgerichte teksten vertaalbaar. Zie README.md voor ontwikkelcommando's.
