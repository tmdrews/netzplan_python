# netzplan_python

Python-Skripte, die ein Cisco-Netz per CDP erkunden. Beide melden sich per SSH an einem
Start-Switch (z. B. dem Core) an und arbeiten sich rekursiv durch alle per CDP gefundenen
Switches. Es werden ausschließlich `show`-Befehle ausgeführt, an der Konfiguration ändert
sich nichts.

| Skript | Zweck |
|---|---|
| [`cdp_netzplan.py`](#cdp_netzplanpy) | erstellt einen Netzplan (Diagramm + Verbindungsliste) |
| [`ios_versionen.py`](#ios_versionenpy) | listet die Softwareversionen aller Switches als CSV |

## Installation

```bash
python3 -m venv ~/netzplan
source ~/netzplan/bin/activate
pip install -r requirements.txt
```

Die Versionsgrenzen in `requirements.txt` sind wichtig: Paramiko 5 unterstützt die
SHA1-Schlüsselaustauschverfahren und `ssh-rsa` nicht mehr, die ältere IOS-15-Switches
(z. B. 2960X, 2960L, C1000) benötigen. Beide Skripte geben einen Hinweis aus, wenn die
installierte Paramiko-Version diese Verfahren nicht mehr kennt.

Bei beiden Skripten wird das Passwort einmal abgefragt und für alle Switches verwendet.

## cdp_netzplan.py

Liest auf jedem Switch `show cdp neighbors detail` und zeichnet daraus einen Netzplan.
APs, Telefone und sonstige Geräte werden als Endpunkte eingezeichnet, aber nicht abgefragt.

### Aufruf

```bash
python3 cdp_netzplan.py <IP des Start-Switches> -u <Benutzer>
```

Optionen:

- `-o NAME` – Basisname der Ausgabedateien (Standard: `netzplan`)
- `--max-tiefe N` – wie viele Switch-Ebenen tief gesucht wird (Standard: 6)
- `--nur-infrastruktur` – nur Switches und APs, ohne Telefone, Server und VMs

### Ausgabe

| Datei | Inhalt |
|---|---|
| `netzplan.html` | Diagramm (Mermaid), im Browser öffnen |
| `netzplan.drawio` | bearbeitbares Diagramm für draw.io / diagrams.net |
| `netzplan.md` | Mermaid-Diagramm für die Dokumentation |
| `netzplan.csv` | Liste aller Verbindungen (Semikolon-getrennt) |

### Tipps

- Der Start-Switch kann beliebig sein, das Skript sucht in alle Richtungen.
  Bei einem Start am Rand des Netzes ggf. `--max-tiefe` erhöhen.
- In draw.io lässt sich die Anordnung über *Anordnen → Layout* (z. B. „Horizontaler Baum“)
  nachträglich anpassen.
- Nicht erreichbare Switches werden rot markiert und am Ende aufgelistet.

## ios_versionen.py

Liest auf jedem Switch `show version` und `show cdp neighbors detail` und sammelt so die
Softwareversionen (IOS bzw. IOS-XE) aller per CDP erreichbaren Switches. Weiterverfolgt
werden nur CDP-Nachbarn, die sich als *Switch* melden; APs, Telefone usw. werden übersprungen.

### Aufruf

```bash
python3 ios_versionen.py <IP des Start-Switches> -u <Benutzer>
```

Optionen:

- `-o DATEI` – Name der CSV-Datei (Standard: `ios_versionen.csv`)
- `--max-tiefe N` – wie viele Switch-Ebenen tief gesucht wird (Standard: 8)

Während des Laufs wird für jeden Switch eine Zeile mit Plattform und Version ausgegeben.

### Ausgabe

`ios_versionen.csv`, Semikolon-getrennt und UTF-8 mit BOM (lässt sich direkt in Excel öffnen),
nach Nodename sortiert:

| Spalte | Inhalt |
|---|---|
| Nodename | Hostname ohne Domain |
| Plattform | Modell aus `show version`, bei Stacks z. B. `C9300-48P (Stack, 3 Member)`; falls nicht ermittelbar, die Plattform aus CDP |
| IP Adresse | Management-IP laut CDP (beim Start-Switch die angegebene IP) |
| Softwareversion | z. B. `15.2(7)E8` oder `17.09.04a` |

Switches, die nicht abgefragt werden konnten, stehen trotzdem in der Liste. In der Spalte
*Softwareversion* steht dann `nicht erreichbar` bzw. `Anmeldung fehlgeschlagen`.
Schlägt die Anmeldung schon am Start-Switch fehl, bricht das Skript ab.
