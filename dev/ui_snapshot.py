# -*- coding: utf-8 -*-
"""
UI-Snapshot-Harness – läuft INNERHALB von QGIS (über `--code`), gestartet von
dev/run_ui_test.py. Nicht Teil des Plugins, wird nicht ausgeliefert.

Ablauf:
  1. Plugin aus dem Dev-Profil laden und das Panel öffnen
  2. Jeden Tab screenshotten
  3. Sucheinstellungen aufklappen, Zustand aller Quellen-Checkboxen protokollieren
  4. Mit API-Key: echte Suche ausführen, die an die API übergebenen Parameter
     mitschneiden, Ergebnisliste und den ersten Detaildialog screenshotten
  5. report.json schreiben und QGIS beenden

Konfiguration über Umgebungsvariablen (setzt run_ui_test.py):
  POLISCOPE_DEV_OUT           Ausgabeordner für PNGs und report.json
  POLISCOPE_DEV_PLUGIN        Plugin-Ordnername im Profil (Junction)
  POLISCOPE_DEV_QUERY         Suchbegriff(e) für die Testsuche, mehrere mit "||"
  POLISCOPE_DEV_PROJECT       optional: .qgz/.qgs, das vorher geladen wird
                              (Kartenausschnitt für die BBox-Suche)
  POLISCOPE_DEV_DETAILS       Anzahl Detaildialoge je Suche (Default 2)
  POLISCOPE_DEV_API_KEY_FILE  optional: Datei mit API-Key, wird ins Dev-Profil
                              übernommen (QSettings) – die Datei selbst löscht
                              run_ui_test.py danach
"""
import json
import os
import traceback

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem,
                       QgsProject, QgsRectangle)
from qgis.PyQt.QtCore import QSettings, QTimer
from qgis.PyQt.QtWidgets import QApplication, QDialog, QTabWidget
from qgis.utils import iface, loadPlugin, plugins, startPlugin

OUT = os.environ.get("POLISCOPE_DEV_OUT", os.path.join(os.getcwd(), "ui_out"))
PLUGIN = os.environ.get("POLISCOPE_DEV_PLUGIN", "poliscope_qgis_plugin")
QUERIES = [q.strip() for q in os.environ.get(
    "POLISCOPE_DEV_QUERY", "Windenergie Bebauungsplan").split("||") if q.strip()]
PROJECT = os.environ.get("POLISCOPE_DEV_PROJECT")
DETAILS_PER_RUN = int(os.environ.get("POLISCOPE_DEV_DETAILS", "2"))
KEY_FILE = os.environ.get("POLISCOPE_DEV_API_KEY_FILE")

os.makedirs(OUT, exist_ok=True)
report = {"screenshots": [], "log": [], "errors": [], "steps": {}}


def _on_log(message, tag, level):
    if tag == "Poliscope":
        report["log"].append(f"[{int(level)}] {message}")


QgsApplication.messageLog().messageReceived.connect(_on_log)


def pump(n=20):
    for _ in range(n):
        QApplication.processEvents()


def shot(widget, name):
    pump()
    path = os.path.join(OUT, f"{name}.png")
    widget.grab().save(path)
    report["screenshots"].append(path)


def checkbox_state(cb):
    return {"enabled": cb.isEnabled(), "checkable": cb.isCheckable(),
            "checked": cb.isChecked(), "text": cb.text()}


def finish():
    with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    # Kein regulärer Shutdown: QGIS 3.44 stürzt mit geladenem Projekt in
    # ~QgisApp → QgsProject::clear (Layerbaum) ab und zeigt dem Nutzer den
    # Crash-Dialog. Settings sichern und Prozess direkt beenden.
    QSettings().sync()
    QgsProject.instance().setDirty(False)
    os._exit(0)


def run_steps():
    try:
        if KEY_FILE and os.path.exists(KEY_FILE):
            with open(KEY_FILE, encoding="utf-8") as f:
                key = f.read().strip()
            s = QSettings()
            s.beginGroup("PoliscopePlugin")
            s.setValue("api_key", key)
            s.endGroup()
            s.sync()
            report["steps"]["api_key_imported"] = True

        if PROJECT:
            # Projekt laden; Kartenausschnitt kommt aus dem Projekt
            if not iface.addProject(PROJECT):
                raise RuntimeError(f"Projekt {PROJECT} konnte nicht geladen werden")
            pump(100)
            report["steps"]["project"] = PROJECT
        else:
            # Karte auf Deutschland (für BBox-Suche)
            QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
            iface.mapCanvas().setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
            iface.mapCanvas().setExtent(QgsRectangle(5.8, 47.2, 15.1, 55.1))
            iface.mapCanvas().refresh()
        iface.mainWindow().resize(1400, 900)
        pump(50)
        shot(iface.mainWindow(), "qgis_main_window")

        if not loadPlugin(PLUGIN) or not startPlugin(PLUGIN):
            raise RuntimeError(f"Plugin {PLUGIN} konnte nicht geladen werden")
        plugin = plugins[PLUGIN]
        plugin.run()
        dock = plugin.dockwidget
        dock.setFloating(True)
        dock.resize(480, 1000)
        dock.show()
        pump(50)

        report["steps"]["api_connected"] = plugin.api is not None
        report["steps"]["version_up_to_date"] = getattr(
            plugin, "QGIS_PLUGIN_VERSION_UP2DATE", None)

        tabs = dock.findChild(QTabWidget, "tabWidget")
        for i in range(tabs.count()):
            tabs.setCurrentIndex(i)
            shot(dock, f"tab{i}_{tabs.tabText(i).replace(' ', '_')}")

        # Suche-Tab: Einstellungen aufklappen, Quellen protokollieren
        for i in range(tabs.count()):
            if tabs.tabText(i).strip().lower().startswith("suche"):
                tabs.setCurrentIndex(i)
        plugin.gbSucheinstellungen_search.setCollapsed(False)
        shot(dock, "search_settings")
        report["steps"]["sources_search"] = {
            name: checkbox_state(getattr(plugin, name)) for name in (
                "cbTOPs_search", "cbTOPBeschreibungen_search", "cbVorlagen_search",
                "cbVorlagenBeschreibungen_search", "cbDokumente_search")}
        report["steps"]["sources_focusregion"] = {
            name: checkbox_state(getattr(plugin, name)) for name in (
                "cbTOPs_focusregion", "cbTOPBeschreibungen_focusregion",
                "cbVorlagen_focusregion", "cbVorlagenBeschreibungen_focusregion",
                "cbDokumente_focusregion")}

        if plugin.api is None:
            report["steps"]["search"] = "übersprungen (kein gültiger API-Key)"
            return

        # API-Aufruf mitschneiden
        calls = []
        orig_search = plugin.api.search

        def spy_search(*args, **kwargs):
            calls.append(kwargs)
            return orig_search(*args, **kwargs)

        plugin.api.search = spy_search
        plugin.gbSucheinstellungen_search.setCollapsed(True)

        source_cbs = [plugin.cbTOPs_search, plugin.cbTOPBeschreibungen_search,
                      plugin.cbVorlagen_search, plugin.cbVorlagenBeschreibungen_search,
                      plugin.cbDokumente_search]
        runs = []
        for qi, query in enumerate(QUERIES):
            for variant in ("alle", "nur_dokumente"):
                for cb in source_cbs:
                    cb.setChecked(variant == "alle" or cb is plugin.cbDokumente_search)
                calls.clear()
                plugin.results_search = []
                plugin.leQuery_search.setText(query)
                plugin.searchBbSearchButton.click()
                pump(50)
                tag = f"q{qi}_{variant}"
                shot(dock, f"search_{tag}")
                results = plugin.results_search or []
                doc_groups = [rg for rg in results
                              if any(h.chunk_type == "document" for h in rg.hits)]
                run = {
                    "query": query, "variant": variant,
                    "api_params": [dict(c) for c in calls],
                    "result_groups": len(results),
                    "group_types": sorted({rg.group_type for rg in results}),
                    "groups_with_document_hits": len(doc_groups),
                    "hit_chunk_types": sorted({h.chunk_type for rg in results for h in rg.hits}),
                    "top": [{
                        "group": rg.group_key, "type": rg.group_type,
                        "title": (rg.context.proposal or rg.context.meeting
                                  or rg.context.document or {}).get("title"),
                        "entity": rg.context.entity_name, "date": rg.context.date,
                        "score": rg.score,
                        "hits": [{"chunk_type": h.chunk_type, "score": h.score,
                                  "text": (h.text or "")[:160]} for h in rg.hits],
                    } for rg in results[:5]],
                }
                runs.append(run)

                # Detaildialoge: bevorzugt Gruppen mit Dokument-Treffern
                targets = (doc_groups or results)[:DETAILS_PER_RUN]
                for di, target in enumerate(targets):
                    name = f"detail_{tag}_{di}"

                    def grab_dialog(name=name):
                        for w in QApplication.topLevelWidgets():
                            if isinstance(w, QDialog) and w.isVisible():
                                w.resize(900, 900)
                                shot(w, name)
                                w.reject()
                                return
                        report["errors"].append(f"Detaildialog {name} nicht gefunden")

                    QTimer.singleShot(2500, grab_dialog)
                    plugin.showDetailDialog(target)  # blockiert bis grab_dialog schließt
        report["steps"]["search"] = runs
    except Exception:
        report["errors"].append(traceback.format_exc())


def main():
    try:
        run_steps()
    finally:
        finish()


# Sicherheitsnetz: nach 9 Minuten hart beenden
QTimer.singleShot(540000, lambda: (report["errors"].append("Timeout"), finish()))
QTimer.singleShot(1500, main)
