# NestUnifi

NestUnifi zet Google Nest-camera's, -deurbellen en Nest Hubs in UniFi Protect. Elke camera verschijnt in je
netwerk als een eigen ONVIF-camera met een eigen adres, die je in Protect adopteert zoals elke andere camera.

## Wat je nodig hebt

- Een Linux-systeem dat altijd aan staat, met Docker Engine en Docker Compose v2. Een NAS, mini-pc of
  Raspberry Pi 4 of 5 met een 64-bits systeem voldoet (amd64 of arm64).
- Een **bedrade** netwerkaansluiting in hetzelfde netwerk als UniFi Protect. Via wifi werkt het niet, en ook
  niet met Docker Desktop op macOS of Windows.
- Nest-apparaten met vaste voeding in Google Home, onder een gewoon Google-account (geen Workspace).
- Eenmalig US$ 5 voor Google Device Access. Google vraagt dat bedrag zelf, bij het instellen.

## Installeren

Haal de twee bestanden op in een eigen map en start het script:

```sh
mkdir nestunifi && cd nestunifi
curl -fsSLO https://raw.githubusercontent.com/rvbcrs/NestUnifi/main/compose.yaml
curl -fsSLO https://raw.githubusercontent.com/rvbcrs/NestUnifi/main/install.sh
sh install.sh
```

Het script zoekt de netwerkinterface op, downloadt NestUnifi en start het. Aan het eind staat het adres van de
beheerpagina, bijvoorbeeld `http://192.168.1.10:8780/`. Open dat adres in je browser. De pagina leidt je in vijf
stappen door de koppeling met Google en het toevoegen van je camera's.

Liever met de hand, of via het beheerscherm van je NAS? Maak naast `compose.yaml` een bestand `.env` met de
naam van je bedrade interface en start het project:

```sh
echo "NESTUNIFI_LAN_INTERFACE=eth0" > .env
docker compose up -d
```

De naam van de interface vind je met `ip -4 route show default`, achter het woord `dev`.

## Instellingen in `.env`

| Naam | Betekenis | Standaard |
| --- | --- | --- |
| `NESTUNIFI_LAN_INTERFACE` | Bedrade netwerkinterface van dit systeem | wordt door `install.sh` ingevuld |
| `NESTUNIFI_PORT` | Poort van de beheerpagina | `8780` |
| `NESTUNIFI_HOSTNAMES` | Hostnamen waarmee je de pagina opent, gescheiden door komma's | leeg: alleen via het IP-adres |
| `NESTUNIFI_IMAGE` | Het image dat gestart wordt, bijvoorbeeld een vaste versie zoals `ghcr.io/rvbcrs/nestunifi:2026.11.25` | `ghcr.io/rvbcrs/nestunifi:latest` |

## Goed om te weten

- **Geen wachtwoord op de beheerpagina.** Iedereen in je thuisnetwerk kan haar openen, je camera's bekijken en
  instellingen wijzigen. Bezoekers van buiten je netwerk weigert ze. Zet de poort dus niet open in je router. Wil
  je de pagina van buitenaf bereiken, zet haar dan achter een dienst die zelf om een aanmelding vraagt, zoals
  Cloudflare Access, en zet die hostnaam in `NESTUNIFI_HOSTNAMES`.
- **Vaste adressen.** Elke camera vraagt zelf een adres aan bij je router, en na een herstart hetzelfde adres
  opnieuw. De meeste routers geven het dan terug, zodat Protect de camera's terugvindt. Wil je zekerheid, leg
  de adressen dan ook in je router vast.
- **Dit systeem zelf bereikt de camera-adressen niet.** Dat hoort bij deze netwerktechniek. Andere apparaten
  in je netwerk, zoals je UniFi-recorder, bereiken ze wel.
- **Gebruik je al een macvlan-netwerk in Docker op dezelfde interface** (bijvoorbeeld voor Pi-hole)? Docker
  staat er per interface één toe. Vervang dan in `compose.yaml` onderaan het blok onder `lan:` door
  `external: true` en `name: <naam van je bestaande netwerk>`. Een ipvlan-netwerk is niet geschikt.
- **Je gegevens** staan in de map `private/`, inclusief de koppeling met Google. Neem die map mee in je back-up
  en deel haar met niemand.
- **Back-up en verhuizen.** Onder het tandwiel op de beheerpagina download je een back-up van je instellingen en
  de koppeling met Google. Op een nieuw systeem zet je die daar terug, voordat je camera's toevoegt. Zet
  NestUnifi op het oude systeem eerst uit: beide zouden dezelfde netwerkadressen gebruiken.
- **Meldingen.** Protect kent van deze camera's alleen beweging. Vul onder het tandwiel het adres van een eigen
  webhook in, bijvoorbeeld van een automatisering in Home Assistant, en NestUnifi stuurt daar een JSON-bericht
  naartoe wanneer er wordt aangebeld, wanneer een persoon is gezien of wanneer er iets hapert: de koppeling met
  Google, het meldingskanaal of een camera die vijf minuten geen beeld geeft. Het bericht heeft de velden `title`,
  `message`, `event`, `camera` en `time`.
- **Komt beweging niet aan in Protect?** Kies bij de camera voor Testbeweging sturen. Staat die wel in de tijdlijn
  van Protect, dan ligt het aan het meldingskanaal van Google en wijst de beheerpagina de stap aan die het herstelt.
- **Geluid.** Protect neemt het geluid van je camera's op, ook bij camera's die je al had geadopteerd. Een camera
  zonder geluid krijgt een stil spoor. Het omzetten kost per camera ongeveer 5% van één processorkern en 45 MB
  geheugen zolang Protect opneemt; met veel camera's is dat op een Raspberry Pi merkbaar.
- **Camera's samenvoegen.** Met Samenvoegen op de beheerpagina zet je twee tot vier camera's naast elkaar in één
  beeld, met hun geluid in één spoor. Bekijk het eerst, of voeg het toe als camera: het krijgt een eigen adres in
  je netwerk en je adopteert het in Protect zoals elke andere camera. Het samenvoegen kost rekenkracht zolang
  iemand kijkt of Protect opneemt; op een Raspberry Pi is dat merkbaar. Valt een camera weg, dan blijft haar vak
  zwart tot ze terug is.
- **Rondom huis.** Kies bij Samenvoegen je deurbel en één tot drie andere camera’s. Kies onder *Beeld bij
  aanbellen* welke deurbel je twintig seconden groot wilt zien. Na de laatste beldruk komt het overzicht
  vanzelf terug. Het geluid van de mix loopt door. Dit werkt zodra de Google-meldingen zijn ingesteld en geldt
  ook voor het livebeeld en de opname in Protect. Bij een bestaande mix vind je dezelfde keuze onder het
  tandwiel van die camera.
- **Camera's aan en uit.** Met de schakelaar op elke kaart kies je welke camera's NestUnifi doorgeeft. Voor een camera
  die uit staat, vraagt NestUnifi geen beeld op bij Google, en ze verdwijnt uit je netwerk; Protect toont haar als
  offline en neemt niet op. Naam, adres en wachtwoord blijven bewaard. De Nest-camera zelf blijft werken in Google
  Home. Bij het schakelen haperen de andere camera's even.
- **Iconen voor beweging en geluid.** De beheerpagina toont een icoon in het beeld zolang er beweging of geluid is. Dit
  werkt zodra de Google-meldingen zijn ingesteld. Beweging meldt Google. Geluid meet NestUnifi zelf, omdat Google die
  melding in januari 2027 beëindigt: het vergelijkt het geluid met wat bij die camera gewoon is, zolang een recorder
  of kijker haar opvraagt. Kies onder het tandwiel van een camera bij *Beweging en geluid* hoe gevoelig dat is, en of de iconen ook in
  het beeld zelf komen, dus ook in Protect en in je opnames. Dat laatste kost bij een gewone camera veel rekenkracht,
  omdat NestUnifi haar beeld dan steeds opnieuw codeert; bij een samengesteld beeld scheelt het weinig.
- **RTSP.** Elke camera die aan staat, is ook met RTSP te openen, bijvoorbeeld in VLC, Home Assistant of Frigate. Het
  adres staat onder het tandwiel van de camera bij *RTSP-adres*. Log in met de gebruikersnaam en het wachtwoord van de
  camera.
- **Een probleem melden.** Onder het tandwiel download je een diagnosebestand met de versie, de toestand van elk
  onderdeel en de laatste logregels. Wachtwoorden en sleutels staan er niet in; namen en netwerkadressen van je
  camera's wel.
- **Bijwerken:** draai `sh install.sh` opnieuw. Het haalt de nieuwste versie op; je instellingen blijven staan.
  De beheerpagina meldt wanneer er een nieuwe versie is. Daarvoor vraagt NestUnifi eens per dag de lijst met
  versies op bij `ghcr.io`.

## Zelf bouwen

Wie de broncode aanpast, bouwt het image uit deze map in plaats van het te downloaden:

```sh
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```
