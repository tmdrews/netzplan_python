# cdp_netzplan

Erstellt per CDP automatisch einen Netzplan eines Cisco-Netzes.

Das Skript meldet sich per SSH an einem Start-Switch an, liest `show cdp neighbors detail`
und arbeitet sich rekursiv durch alle per CDP gefundenen Switches. APs, Telefone und sonstige
Geräte werden als Endpunkte eingezeichnet, aber nicht abgefragt. Es werden ausschließlich
`show`-Befehle ausgeführt, an der Konfiguration ändert sich nichts.

## Ausgabe

| Datei | Inhalt |
|---|---|
| `netzplan.html` | Diagramm (Mermaid), im Browser öffnen |
| `netzplan.drawio` | bearbeitbares Diagramm für draw.io / diagrams.net |
| `netzplan.md` | Mermaid-Diagramm für die Dokumentation |
| `netzplan.csv` | Liste aller Verbindungen (Semikolon-getrennt) |

## Installation

```bash
python3 -m venv ~/netzplan
source ~/netzplan/bin/activate
pip install -r requirements.txt
```

Die Versionsgrenzen in `requirements.txt` sind wichtig: Paramiko 5 unterstützt die
SHA1-Schlüsselaustauschverfahren und `ssh-rsa` nicht mehr, die ältere IOS-15-Switches
(z. B. 2960X, 2960L, C1000) benötigen.

## Aufruf

```bash
python3 cdp_netzplan.py <IP des Start-Switches> -u <Benutzer>
```

Optionen:

- `-o NAME` – Basisname der Ausgabedateien (Standard: `netzplan`)
- `--max-tiefe N` – wie viele Switch-Ebenen tief gesucht wird (Standard: 6)
- `--nur-infrastruktur` – nur Switches und APs, ohne Telefone, Server und VMs

Das Passwort wird einmal abgefragt und für alle Switches verwendet.

## Tipps

- Der Start-Switch kann beliebig sein, das Skript sucht in alle Richtungen.
  Bei einem Start am Rand des Netzes ggf. `--max-tiefe` erhöhen.
- In draw.io lässt sich die Anordnung über *Anordnen → Layout* (z. B. „Horizontaler Baum“)
  nachträglich anpassen.
- Nicht erreichbare Switches werden rot markiert und am Ende aufgelistet.
