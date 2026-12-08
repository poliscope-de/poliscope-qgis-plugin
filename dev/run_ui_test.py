# -*- coding: utf-8 -*-
"""
Startet ein echtes QGIS mit separatem Profil "poliscope-dev", lädt das Plugin
direkt aus diesem Repo (Junction), führt dev/ui_snapshot.py aus und gibt den
Bericht aus. Screenshots landen in dev/out/ (gitignored).

    python dev/run_ui_test.py [--query "Suchbegriff"] [--api-key-file PFAD]

--api-key-file übernimmt den Key einmalig ins Dev-Profil und löscht die Datei
danach. Das normale QGIS-Profil des Nutzers wird nicht angefasst.
"""
import argparse
import glob
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = "poliscope-dev"
PLUGIN_NAME = "poliscope_qgis_plugin"
OUT = os.path.join(REPO, "dev", "out")


def find_qgis():
    env = os.environ.get("QGIS_BIN")
    if env:
        return env
    candidates = []
    for pattern in (r"C:\Program Files\QGIS*\bin\qgis-ltr-bin.exe",
                    r"C:\Program Files\QGIS*\bin\qgis-bin.exe",
                    r"C:\OSGeo4W\bin\qgis-ltr-bin.exe",
                    r"C:\OSGeo4W\bin\qgis-bin.exe"):
        candidates += glob.glob(pattern)
    if not candidates:
        sys.exit("QGIS nicht gefunden – QGIS_BIN setzen.")
    return sorted(candidates)[-1]


def ensure_profile_link():
    plugins_dir = os.path.join(os.environ["APPDATA"], "QGIS", "QGIS3", "profiles",
                               PROFILE, "python", "plugins")
    os.makedirs(plugins_dir, exist_ok=True)
    link = os.path.join(plugins_dir, PLUGIN_NAME)
    if not os.path.exists(link):
        subprocess.check_call(["cmd", "/c", "mklink", "/J", link, REPO],
                              stdout=subprocess.DEVNULL)
    return link


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", default="Windenergie Bebauungsplan",
                    help='mehrere Suchbegriffe mit "||" trennen')
    ap.add_argument("--api-key-file")
    ap.add_argument("--project", help=".qgz/.qgs, das vor dem Test geladen wird")
    ap.add_argument("--details", type=int, default=2,
                    help="Detaildialoge je Suche (Default 2)")
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    qgis = find_qgis()
    ensure_profile_link()
    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, "*")):
        os.remove(f)

    env = dict(os.environ,
               POLISCOPE_DEV_OUT=OUT,
               POLISCOPE_DEV_PLUGIN=PLUGIN_NAME,
               POLISCOPE_DEV_QUERY=args.query)
    env["POLISCOPE_DEV_DETAILS"] = str(args.details)
    if args.project:
        env["POLISCOPE_DEV_PROJECT"] = os.path.abspath(args.project)
    if args.api_key_file:
        env["POLISCOPE_DEV_API_KEY_FILE"] = os.path.abspath(args.api_key_file)

    cmd = [qgis, "--profile", PROFILE, "--nologo", "--skipversioncheck",
           "--code", os.path.join(REPO, "dev", "ui_snapshot.py")]
    try:
        subprocess.run(cmd, env=env, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        print("QGIS-Timeout")
    finally:
        if args.api_key_file and os.path.exists(args.api_key_file):
            os.remove(args.api_key_file)

    report_path = os.path.join(OUT, "report.json")
    if not os.path.exists(report_path):
        sys.exit("Kein report.json – QGIS ist vermutlich vor dem Skript abgebrochen.")
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(1 if report.get("errors") else 0)


if __name__ == "__main__":
    main()
