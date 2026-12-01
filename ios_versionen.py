#!/usr/bin/env python3
"""
ios_versionen.py - sammelt per CDP die Softwareversionen aller Cisco-Switches.

Startet am angegebenen Switch, liest "show version" und "show cdp neighbors detail"
und arbeitet sich rekursiv durch alle per CDP gefundenen Switches. Es werden
ausschliesslich show-Befehle ausgefuehrt.

Ausgabe: CSV mit den Spalten Nodename; Plattform; IP Adresse; Softwareversion

Voraussetzung:
  pip install -r requirements.txt   (netmiko<5, paramiko<5)

Beispiel:
  python3 ios_versionen.py 10.0.0.1 -u admin
"""
import argparse
import csv
import getpass
import re
import sys

import paramiko
from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoAuthenticationException

# Aeltere IOS-Versionen koennen nur SHA1-Schluesselaustausch, siehe README.
ALTE_KEX = ['diffie-hellman-group14-sha1', 'diffie-hellman-group-exchange-sha1',
            'diffie-hellman-group1-sha1']
_bekannt = getattr(paramiko.Transport, '_kex_info', {})
paramiko.Transport._preferred_kex = tuple(paramiko.Transport._preferred_kex) + tuple(
    k for k in ALTE_KEX if k in _bekannt and k not in paramiko.Transport._preferred_kex)
ALTE_KEX_VERFUEGBAR = any(k in _bekannt for k in ALTE_KEX)

IP_RE = re.compile(r'^\d+\.\d+\.\d+\.\d+$')


def name_norm(raw):
    """SWITCH01.example.local -> SWITCH01"""
    raw = raw.split('(')[0].strip()
    return raw if IP_RE.match(raw) else raw.split('.')[0]


def parse_version(text):
    """Liest Softwareversion und Plattform aus 'show version'."""
    # IOS-XE nennt die Version in einer eigenen Zeile, klassisches IOS in der ersten
    m = (re.search(r'Cisco IOS XE Software, Version\s+(\S+)', text)
         or re.search(r'Cisco IOS Software.*?Version\s+([^,\s]+)', text))
    version = m.group(1) if m else 'unbekannt'

    modelle = re.findall(r'Model [Nn]umber\s*:\s*(\S+)', text)
    if not modelle:
        modelle = re.findall(r'^cisco\s+(\S+)\s+\(', text, flags=re.M)
    plattform = modelle[0] if modelle else ''
    if len(modelle) > 1:
        plattform += f' (Stack, {len(modelle)} Member)'
    return version, plattform


def parse_cdp_switches(text):
    """Liefert (Name, IP, Plattform) aller Switches aus 'show cdp neighbors detail'."""
    switches = []
    for block in re.split(r'-{10,}', text):
        name = re.search(r'Device ID:\s*(\S+)', block)
        caps = re.search(r'Capabilities:\s*([^\n]*)', block)
        if not name or not caps or 'Switch' not in caps.group(1):
            continue
        mgmt = re.search(r'Management address\(es\):\s*\n\s*IP(?:v4)? address:\s*(\d+\.\d+\.\d+\.\d+)', block)
        entry = re.search(r'IP(?:v4)? address:\s*(\d+\.\d+\.\d+\.\d+)', block)
        ip = (mgmt or entry).group(1) if (mgmt or entry) else ''
        plattform = re.search(r'Platform:\s*(.+?),', block)
        plattform = re.sub(r'^cisco\s+', '', plattform.group(1).strip(), flags=re.I) if plattform else ''
        switches.append((name_norm(name.group(1)), ip, plattform))
    return switches


def abfragen(ip, user, pw):
    geraet = {'device_type': 'cisco_ios', 'host': ip, 'username': user,
              'password': pw, 'conn_timeout': 15}
    with ConnectHandler(**geraet) as c:
        hostname = c.find_prompt().strip('#>').strip()
        version = c.send_command('show version', read_timeout=60)
        cdp = c.send_command('show cdp neighbors detail', read_timeout=90)
    return hostname, version, cdp


def main():
    ap = argparse.ArgumentParser(description='IOS-Versionen aller Switches per CDP sammeln')
    ap.add_argument('start', help='IP-Adresse des Start-Switches (z. B. Core)')
    ap.add_argument('-u', '--user', required=True, help='SSH-Benutzername')
    ap.add_argument('-o', '--out', default='ios_versionen.csv', help='Name der CSV-Datei')
    ap.add_argument('--max-tiefe', type=int, default=8, help='wie viele Switch-Ebenen tief')
    args = ap.parse_args()

    if not ALTE_KEX_VERFUEGBAR:
        print(f'Hinweis: Paramiko {paramiko.__version__} kennt keine SHA1-KEX-Verfahren mehr.\n'
              '         Aeltere Switches sind dann evtl. nicht erreichbar.\n'
              '         Abhilfe: pip install "netmiko<5" "paramiko<5"\n')

    pw = getpass.getpass(f'Passwort fuer {args.user}: ')

    ergebnisse = {}                       # Name -> (Plattform, IP, Version)
    besucht_ip, besucht_name = set(), set()
    warteschlange = [(args.start, None, '', 0)]

    while warteschlange:
        ip, erwartet, cdp_plattform, tiefe = warteschlange.pop(0)
        if ip in besucht_ip or (erwartet and erwartet in besucht_name):
            continue
        besucht_ip.add(ip)
        print(f'-> {erwartet or ip} ({ip}) ... ', end='', flush=True)

        try:
            host, version_text, cdp_text = abfragen(ip, args.user, pw)
        except NetmikoAuthenticationException:
            print('Anmeldung fehlgeschlagen')
            if tiefe == 0:
                sys.exit('Anmeldung am Start-Switch fehlgeschlagen.')
            ergebnisse[erwartet] = (cdp_plattform, ip, 'Anmeldung fehlgeschlagen')
            continue
        except Exception as e:
            print(f'nicht erreichbar ({type(e).__name__})')
            if tiefe == 0:
                sys.exit('Start-Switch nicht erreichbar.')
            ergebnisse[erwartet] = (cdp_plattform, ip, 'nicht erreichbar')
            continue

        name = name_norm(host)
        besucht_name.add(name)
        if erwartet:
            besucht_name.add(erwartet)
        version, plattform = parse_version(version_text)
        ergebnisse[name] = (plattform or cdp_plattform, ip, version)
        print(f'{plattform or cdp_plattform}, {version}')

        for n_name, n_ip, n_plattform in parse_cdp_switches(cdp_text):
            if n_ip and n_name not in besucht_name and tiefe < args.max_tiefe:
                warteschlange.append((n_ip, n_name, n_plattform, tiefe + 1))

    with open(args.out, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(['Nodename', 'Plattform', 'IP Adresse', 'Softwareversion'])
        for name in sorted(ergebnisse):
            plattform, ip, version = ergebnisse[name]
            w.writerow([name, plattform, ip, version])

    print(f'\nFertig: {len(ergebnisse)} Switches in {args.out}')


if __name__ == '__main__':
    main()
