#!/usr/bin/env python3
"""
cdp_netzplan.py - erstellt per CDP einen rudimentaeren Netzplan.

Startet am Core-Switch, liest dort "show cdp neighbors detail" und arbeitet
sich rekursiv durch alle per CDP gefundenen Switches. APs, Telefone und
sonstige Geraete werden als Endpunkte eingezeichnet, aber nicht abgefragt.
Das Skript fuehrt ausschliesslich show-Befehle aus, es aendert nichts.

Ausgabe (Name per -o einstellbar):
  netzplan.html    - Diagramm, einfach im Browser oeffnen
  netzplan.drawio  - bearbeitbares Diagramm fuer draw.io / diagrams.net
  netzplan.md      - dasselbe Diagramm als Mermaid-Markdown (z. B. fuer die Doku)
  netzplan.csv     - Liste aller Verbindungen

Voraussetzung:
  pip install -r requirements.txt   (netmiko<5, paramiko<5)

Beispiele:
  python3 cdp_netzplan.py 10.0.0.1 -u admin
  python3 cdp_netzplan.py 10.0.0.1 -u admin --nur-infrastruktur
"""
import argparse
import csv
import getpass
import json
import re
import sys
from collections import defaultdict
from xml.sax.saxutils import escape

import paramiko
from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoAuthenticationException

# Aeltere IOS-Versionen (z. B. 2960X) koennen nur SHA1-basierte Schluesselaustausch-
# verfahren. Neuere Paramiko-Versionen bieten diese nicht mehr standardmaessig an.
# Hier werden sie als letzte Wahl wieder zugelassen, sofern Paramiko sie noch kennt.
ALTE_KEX = ['diffie-hellman-group14-sha1', 'diffie-hellman-group-exchange-sha1',
            'diffie-hellman-group1-sha1']
_bekannt = getattr(paramiko.Transport, '_kex_info', {})
_zusatz = [k for k in ALTE_KEX
           if k in _bekannt and k not in paramiko.Transport._preferred_kex]
paramiko.Transport._preferred_kex = tuple(paramiko.Transport._preferred_kex) + tuple(_zusatz)
ALTE_KEX_VERFUEGBAR = any(k in _bekannt for k in ALTE_KEX)

IP_RE = re.compile(r'^\d+\.\d+\.\d+\.\d+$')

KURZFORMEN = [
    ('TwentyFiveGigE', 'Twe'), ('HundredGigE', 'Hu'), ('FortyGigabitEthernet', 'Fo'),
    ('TenGigabitEthernet', 'Te'), ('GigabitEthernet', 'Gi'), ('FastEthernet', 'Fa'),
    ('Port-channel', 'Po'),
]


def kurz(intf):
    """TenGigabitEthernet1/0/5 -> Te1/0/5"""
    for lang, k in KURZFORMEN:
        if intf.startswith(lang):
            return k + intf[len(lang):]
    return intf


def name_norm(raw):
    """NETDETU02.int.gmgcolor.com -> NETDETU02, Seriennummern in Klammern weg."""
    raw = raw.split('(')[0].strip()
    return raw if IP_RE.match(raw) else raw.split('.')[0]


def klassifiziere(plattform, caps):
    if 'Switch' in caps:
        return 'switch'
    if 'Phone' in caps:
        return 'telefon'
    if re.search(r'AIR-|^C91\d\d|^CW91', plattform) or 'Trans-Bridge' in caps:
        return 'ap'
    return 'sonstiges'


def parse_cdp(text):
    """Zerlegt die Ausgabe von 'show cdp neighbors detail' in eine Liste von Nachbarn."""
    nachbarn = []
    for block in re.split(r'-{10,}', text):
        m = re.search(r'Device ID:\s*(\S+)', block)
        if not m:
            continue
        mgmt = re.search(r'Management address\(es\):\s*\n\s*IP(?:v4)? address:\s*(\d+\.\d+\.\d+\.\d+)', block)
        entry = re.search(r'IP(?:v4)? address:\s*(\d+\.\d+\.\d+\.\d+)', block)
        p = re.search(r'Platform:\s*(.+?),\s*Capabilities:\s*([^\n]*)', block)
        i = re.search(r'Interface:\s*([^,]+),\s*Port ID \(outgoing port\):\s*(\S+)', block)
        plattform = re.sub(r'^cisco\s+', '', p.group(1).strip(), flags=re.I) if p else ''
        caps = p.group(2).strip() if p else ''
        nachbarn.append({
            'name': name_norm(m.group(1)),
            'ip': (mgmt or entry).group(1) if (mgmt or entry) else '',
            'plattform': plattform,
            'caps': caps,
            'lokal': kurz(i.group(1).strip()) if i else '?',
            'remote': kurz(i.group(2).strip()) if i else '?',
            'typ': klassifiziere(plattform, caps),
        })
    return nachbarn


def abfragen(ip, user, pw):
    geraet = {'device_type': 'cisco_ios', 'host': ip, 'username': user,
              'password': pw, 'conn_timeout': 15}
    with ConnectHandler(**geraet) as c:
        hostname = c.find_prompt().strip('#>').strip()
        ausgabe = c.send_command('show cdp neighbors detail', read_timeout=90)
    return hostname, ausgabe


def crawlen(core, user, pw, max_tiefe, nur_infra):
    knoten = {}   # Name -> {typ, plattform, ip, status}
    kanten = {}   # Schluessel -> {a, a_if, b, b_if}
    besucht_ip, besucht_name = set(), set()
    warteschlange = [(core, None, 0)]
    start = None

    while warteschlange:
        ip, erwartet, tiefe = warteschlange.pop(0)
        if ip in besucht_ip or (erwartet and erwartet in besucht_name):
            continue
        besucht_ip.add(ip)
        print(f'-> {erwartet or ip} ({ip}) ... ', end='', flush=True)

        try:
            host, ausgabe = abfragen(ip, user, pw)
        except NetmikoAuthenticationException:
            print('Anmeldung fehlgeschlagen')
            if erwartet:
                knoten[erwartet]['status'] = 'fehler'
            elif tiefe == 0:
                sys.exit('Anmeldung am Core fehlgeschlagen.')
            continue
        except Exception as e:  # Timeout, Netz nicht erreichbar usw.
            print(f'nicht erreichbar ({type(e).__name__})')
            if erwartet:
                knoten[erwartet]['status'] = 'fehler'
            elif tiefe == 0:
                sys.exit('Core nicht erreichbar.')
            continue

        name = name_norm(host)
        start = start or name
        besucht_name.add(name)
        if erwartet:
            besucht_name.add(erwartet)
        k = knoten.setdefault(name, {'typ': 'switch', 'plattform': '', 'ip': ip, 'status': ''})
        k.update(ip=ip, status='ok')

        nachbarn = parse_cdp(ausgabe)
        print(f'{len(nachbarn)} CDP-Eintraege')

        for n in nachbarn:
            if nur_infra and n['typ'] not in ('switch', 'ap'):
                continue
            nk = knoten.setdefault(n['name'], {'typ': n['typ'], 'plattform': '', 'ip': '', 'status': ''})
            nk['plattform'] = nk['plattform'] or n['plattform']
            nk['ip'] = nk['ip'] or n['ip']
            schluessel = frozenset({(name, n['lokal']), (n['name'], n['remote'])})
            kanten.setdefault(schluessel, {'a': name, 'a_if': n['lokal'],
                                           'b': n['name'], 'b_if': n['remote']})
            if (n['typ'] == 'switch' and n['ip'] and n['name'] not in besucht_name
                    and tiefe < max_tiefe):
                warteschlange.append((n['ip'], n['name'], tiefe + 1))

    return knoten, kanten, start


DRAWIO_STIL = {
    'switch': 'rounded=1;whiteSpace=wrap;html=1;fillColor=#dae8fc;strokeColor=#6c8ebf;',
    'ap': 'ellipse;whiteSpace=wrap;html=1;fillColor=#d5e8d4;strokeColor=#82b366;',
    'telefon': 'shape=hexagon;perimeter=hexagonPerimeter2;whiteSpace=wrap;html=1;'
               'fillColor=#fff2cc;strokeColor=#d6b656;',
    'sonstiges': 'rounded=0;whiteSpace=wrap;html=1;fillColor=#f5f5f5;strokeColor=#666666;dashed=1;',
    'fehler': 'rounded=1;whiteSpace=wrap;html=1;fillColor=#f8cecc;strokeColor=#b85450;',
}


def drawio(knoten, kanten, start, breite=170, hoehe=60, abstand=30, ebenen_abstand=150):
    """Erzeugt eine draw.io-Datei mit einer Baumanordnung ab dem Start-Switch."""
    nachbarn = defaultdict(set)
    for e in kanten.values():
        if e['a'] != e['b']:
            nachbarn[e['a']].add(e['b'])
            nachbarn[e['b']].add(e['a'])

    # Ebenen per Breitensuche ab dem Start-Switch bestimmen
    ebene = {start: 0} if start in knoten else {}
    reihe = [start] if ebene else []
    while reihe:
        n = reihe.pop(0)
        for m in sorted(nachbarn[n]):
            if m not in ebene:
                ebene[m] = ebene[n] + 1
                reihe.append(m)
    letzte = max(ebene.values(), default=0)
    for n in knoten:                      # nicht verbundene Knoten ganz unten
        ebene.setdefault(n, letzte + 1)

    ebenen = defaultdict(list)
    for n, l in ebene.items():
        ebenen[l].append(n)

    # Ebene fuer Ebene anordnen, Kinder unter ihre Eltern sortieren
    x_pos = {}
    max_anzahl = max(len(v) for v in ebenen.values()) if ebenen else 1
    gesamt = max_anzahl * (breite + abstand)
    for l in sorted(ebenen):
        def schluessel(n):
            eltern = [x_pos[m] for m in nachbarn[n] if ebene.get(m) == l - 1 and m in x_pos]
            return (sum(eltern) / len(eltern) if eltern else float('inf'), knoten[n]['typ'] != 'switch', n)
        reihe = sorted(ebenen[l], key=schluessel)
        breite_ebene = len(reihe) * (breite + abstand)
        versatz = (gesamt - breite_ebene) / 2
        for i, n in enumerate(reihe):
            x_pos[n] = versatz + i * (breite + abstand)

    ids = {n: f'n{i}' for i, n in enumerate(knoten, start=2)}
    zellen = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for n, k in knoten.items():
        label = escape(n)
        if k['plattform']:
            label += '<br><font style="font-size:10px">' + escape(k['plattform']) + '</font>'
        if k['ip']:
            label += '<br><font style="font-size:10px">' + escape(k['ip']) + '</font>'
        stil = DRAWIO_STIL['fehler' if k['status'] == 'fehler' else k['typ']]
        zellen.append(
            f'<mxCell id="{ids[n]}" value="{escape(label, {chr(34): "&quot;"})}" style="{stil}" '
            f'vertex="1" parent="1"><mxGeometry x="{x_pos[n]:.0f}" y="{ebene[n] * ebenen_abstand}" '
            f'width="{breite}" height="{hoehe}" as="geometry"/></mxCell>')
    for i, e in enumerate(kanten.values()):
        if e['a'] == e['b']:
            continue
        label = escape(f"{e['a_if']} - {e['b_if']}", {chr(34): '&quot;'})
        zellen.append(
            f'<mxCell id="e{i}" value="{label}" style="endArrow=none;html=1;rounded=0;fontSize=9;'
            f'labelBackgroundColor=default;" edge="1" parent="1" source="{ids[e["a"]]}" '
            f'target="{ids[e["b"]]}"><mxGeometry relative="1" as="geometry"/></mxCell>')

    return ('<mxfile host="cdp_netzplan">\n  <diagram name="Netzplan" id="netzplan">\n'
            '    <mxGraphModel grid="1" gridSize="10" guides="1" tooltips="1" connect="1" '
            'arrows="1" fold="1" page="0" pageScale="1" math="0" shadow="0">\n      <root>\n        '
            + '\n        '.join(zellen) +
            '\n      </root>\n    </mxGraphModel>\n  </diagram>\n</mxfile>\n')


def mermaid(knoten, kanten):
    def mid(name):
        return 'n_' + re.sub(r'\W', '_', name)

    formen = {'switch': ('["', '"]'), 'ap': ('(["', '"])'),
              'telefon': ('(("', '"))'), 'sonstiges': ('{{"', '"}}')}
    zeilen = ['flowchart TB']
    for name, k in sorted(knoten.items()):
        label = name
        if k['plattform']:
            label += f"<br/><small>{k['plattform']}</small>"
        if k['ip']:
            label += f"<br/><small>{k['ip']}</small>"
        auf, zu = formen.get(k['typ'], formen['sonstiges'])
        zeilen.append(f'  {mid(name)}{auf}{label}{zu}')
        zeilen.append(f"  class {mid(name)} {'fehler' if k['status'] == 'fehler' else k['typ']}")
    for e in kanten.values():
        zeilen.append(f'  {mid(e["a"])} ---|"{e["a_if"]} - {e["b_if"]}"| {mid(e["b"])}')
    zeilen += [
        '  classDef switch fill:#E6F1FB,stroke:#185FA5,color:#042C53',
        '  classDef ap fill:#E1F5EE,stroke:#0F6E56,color:#04342C',
        '  classDef telefon fill:#FAEEDA,stroke:#854F0B,color:#412402',
        '  classDef sonstiges fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A',
        '  classDef fehler fill:#FCEBEB,stroke:#A32D2D,color:#501313',
    ]
    return '\n'.join(zeilen)


HTML = """<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><title>Netzplan</title>
<style>
  body {{ font-family: -apple-system, Helvetica, Arial, sans-serif; margin: 1.5rem; background: #fff; color: #222; }}
  #diagramm {{ overflow: auto; }}
  p {{ color: #666; font-size: 0.9rem; }}
</style>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
</head><body>
<h1>Netzplan</h1>
<p>{info}</p>
<div id="diagramm">Wird gezeichnet ...</div>
<script>
  const quelle = {quelle};
  mermaid.initialize({{ startOnLoad: false, securityLevel: 'loose', maxTextSize: 500000,
                       flowchart: {{ useMaxWidth: false }} }});
  mermaid.render('netzplan', quelle).then(r => {{
    document.getElementById('diagramm').innerHTML = r.svg;
  }});
</script>
</body></html>
"""


def main():
    ap = argparse.ArgumentParser(description='Netzplan per CDP erstellen')
    ap.add_argument('core', help='IP-Adresse des Core-Switches')
    ap.add_argument('-u', '--user', required=True, help='SSH-Benutzername')
    ap.add_argument('-o', '--out', default='netzplan', help='Basisname der Ausgabedateien')
    ap.add_argument('--max-tiefe', type=int, default=6, help='wie viele Switch-Ebenen tief')
    ap.add_argument('--nur-infrastruktur', action='store_true',
                    help='nur Switches und APs, keine Telefone/Server/VMs')
    args = ap.parse_args()

    if not ALTE_KEX_VERFUEGBAR:
        print(f'Hinweis: Paramiko {paramiko.__version__} kennt keine SHA1-KEX-Verfahren mehr.\n'
              '         Aeltere Switches (z. B. 2960X) sind dann evtl. nicht erreichbar.\n'
              '         Abhilfe: pip install "paramiko<5"\n')

    pw = getpass.getpass(f'Passwort fuer {args.user}: ')
    knoten, kanten, start = crawlen(args.core, args.user, pw, args.max_tiefe, args.nur_infrastruktur)

    quelle = mermaid(knoten, kanten)
    switches = sum(1 for k in knoten.values() if k['typ'] == 'switch')
    aps = sum(1 for k in knoten.values() if k['typ'] == 'ap')
    fehler = [n for n, k in knoten.items() if k['status'] == 'fehler']
    info = f'{switches} Switches, {aps} APs, {len(kanten)} Verbindungen'
    if fehler:
        info += f' - nicht abfragbar: {", ".join(sorted(fehler))}'

    with open(f'{args.out}.html', 'w', encoding='utf-8') as f:
        f.write(HTML.format(info=info, quelle=json.dumps(quelle)))
    with open(f'{args.out}.drawio', 'w', encoding='utf-8') as f:
        f.write(drawio(knoten, kanten, start))
    with open(f'{args.out}.md', 'w', encoding='utf-8') as f:
        f.write(f'# Netzplan\n\n{info}\n\n```mermaid\n{quelle}\n```\n')
    with open(f'{args.out}.csv', 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(['Geraet', 'Port', 'Nachbar', 'Nachbar-Port', 'Nachbar-Typ', 'Nachbar-Plattform', 'Nachbar-IP'])
        for e in sorted(kanten.values(), key=lambda e: (e['a'], e['a_if'])):
            nb = knoten[e['b']]
            w.writerow([e['a'], e['a_if'], e['b'], e['b_if'], nb['typ'], nb['plattform'], nb['ip']])

    print(f'\nFertig: {info}')
    print(f'Dateien: {args.out}.html, {args.out}.drawio, {args.out}.md, {args.out}.csv')


if __name__ == '__main__':
    main()
