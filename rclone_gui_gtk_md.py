#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rclone GUI - versione GTK3 (layout a schede).

Requisiti (su Raspberry Pi OS sono già installati):
    sudo apt install python3-gi gir1.2-gtk-3.0
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

# Stesso file della versione Tk: le impostazioni sono condivise tra le due
CONFIG_FILE = os.path.join(os.path.expanduser("~"), ".config", "rclone_gui", "config.json")

MAX_LOG_LINES = 4000

CSS = b"""
.field-title { font-weight: bold; }
.status { font-weight: bold; }
.small { font-size: 90%; }
.stat-blue { color: #1a56db; font-weight: bold; }
.stat-green { color: #15803d; font-weight: bold; }
.timer-countdown { color: #1a56db; font-weight: bold; }
textview.logview, textview.logview text { background-color: #1e1e1e; color: #d4d4d4; }
"""

# (comando, argomenti per eseguire "rclone config")
TERMINALS = [
    ("lxterminal", ["-e", "rclone config"]),
    ("xfce4-terminal", ["-e", "rclone config"]),
    ("mate-terminal", ["-e", "rclone config"]),
    ("gnome-terminal", ["--", "rclone", "config"]),
    ("konsole", ["-e", "rclone", "config"]),
    ("xterm", ["-e", "rclone", "config"]),
]


# ----------------------------------------------------------------------
# Utilità
# ----------------------------------------------------------------------
def ui(fn, *args):
    """Esegue fn(*args) nel thread principale di GTK (usabile da qualsiasi thread)."""
    def _run():
        fn(*args)
        return False
    GLib.idle_add(_run)


def later(ms, fn, *args):
    """Esegue fn(*args) una sola volta tra `ms` millisecondi."""
    def _run():
        fn(*args)
        return False
    GLib.timeout_add(ms, _run)


def run_async(work, done):
    """Esegue work() in un thread e poi done(risultato) nel thread GTK (o done(eccezione))."""
    def target():
        try:
            res = work()
        except Exception as e:  # noqa: BLE001
            res = e
        ui(done, res)
    threading.Thread(target=target, daemon=True).start()


def message(parent, kind, title, text=""):
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=kind,
                          buttons=Gtk.ButtonsType.OK, text=title)
    if text:
        d.format_secondary_text(text)
    d.run()
    d.destroy()


def choose_folder(parent, title):
    d = Gtk.FileChooserDialog(title=title, transient_for=parent,
                              action=Gtk.FileChooserAction.SELECT_FOLDER)
    d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Seleziona", Gtk.ResponseType.OK)
    path = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
    d.destroy()
    return path


def label(text, css=None, xalign=0.0):
    lb = Gtk.Label(label=text)
    lb.set_xalign(xalign)
    if css:
        lb.get_style_context().add_class(css)
    return lb


# ----------------------------------------------------------------------
# Finestra log
# ----------------------------------------------------------------------
class LogWindow:
    def __init__(self, parent):
        self.parent = parent
        self.win = Gtk.Window(title="Log Rclone GUI")
        self.win.set_transient_for(parent)
        self.win.set_default_size(700, 450)
        self.win.connect("delete-event", self.on_close)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        self.win.add(box)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.set_vexpand(True)
        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.set_monospace(True)
        self.view.get_style_context().add_class("logview")
        self.buf = self.view.get_buffer()
        self.end_mark = self.buf.create_mark("end", self.buf.get_end_iter(), False)
        sw.add(self.view)
        box.pack_start(sw, True, True, 0)

        bar = Gtk.Box(spacing=6)
        clear_btn = Gtk.Button(label="Pulisci")
        clear_btn.connect("clicked", lambda _b: self.clear())
        save_btn = Gtk.Button(label="Salva")
        save_btn.connect("clicked", lambda _b: self.save())
        close_btn = Gtk.Button(label="Chiudi")
        close_btn.connect("clicked", lambda _b: self.on_close())
        bar.pack_start(clear_btn, False, False, 0)
        bar.pack_start(save_btn, False, False, 0)
        bar.pack_end(close_btn, False, False, 0)
        box.pack_start(bar, False, False, 0)

        self.log("Finestra log pronta")

    def log(self, msg):
        try:
            ts = datetime.now().strftime("%H:%M:%S")
            self.buf.insert(self.buf.get_end_iter(), f"[{ts}] {msg}\n")
            if self.buf.get_line_count() > MAX_LOG_LINES:  # evita che il log rallenti la GUI
                self.buf.delete(self.buf.get_start_iter(), self.buf.get_iter_at_line(1000))
            self.buf.move_mark(self.end_mark, self.buf.get_end_iter())
            self.view.scroll_mark_onscreen(self.end_mark)
        except Exception as e:  # noqa: BLE001
            print(f"ERRORE LOG: {e}")

    def clear(self):
        self.buf.set_text("")
        self.log("Log pulito")

    def save(self):
        d = Gtk.FileChooserDialog(title="Salva log", transient_for=self.win,
                                  action=Gtk.FileChooserAction.SAVE)
        d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Salva", Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        d.set_current_name("rclone_log.txt")
        filename = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if not filename:
            return
        try:
            start, end = self.buf.get_bounds()
            with open(filename, "w", encoding="utf-8") as f:
                f.write(self.buf.get_text(start, end, False))
            message(self.win, Gtk.MessageType.INFO, "Successo", f"Log salvato in:\n{filename}")
        except Exception as e:  # noqa: BLE001
            message(self.win, Gtk.MessageType.ERROR, "Errore", f"Impossibile salvare: {e}")

    def on_close(self, *_):
        self.win.hide()
        return True  # non distruggere la finestra: si riapre con il pulsante Log

    def show(self):
        self.win.show_all()
        self.win.present()


# ----------------------------------------------------------------------
# Finestra principale
# ----------------------------------------------------------------------
class RcloneGUI:
    def __init__(self):
        self.process = None
        self.is_running = False
        self.start_time = None

        self.last_speed = "--"
        self.last_eta = "--"
        self.last_transferred = "--"
        self.last_files = "--/--"
        self.last_deleted = "0"
        self.last_renamed = "0"
        self.last_errors = "0"
        self.job_index, self.job_total, self.job_pct, self.have_bytes = 0, 1, 0, False

        self.timer_source = None
        self.next_run_time = None
        self._elapsed_source = None
        self._save_source = None
        self._persist_ready = False
        self._menu = None

        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.win = Gtk.Window(title="Rclone GUI - Raspberry Pi")
        self.win.set_default_size(720, -1)
        self.log_window = LogWindow(self.win)

        self.build_ui()
        self.load_config()
        self.connect_persist_signals()
        self._persist_ready = True

        self.win.connect("delete-event", self.on_close)
        self.win.connect("focus-in-event", self.on_focus)
        self.win.connect("destroy", lambda _w: Gtk.main_quit())

        self.log("GUI Rclone avviata!")
        self.log(datetime.now().strftime("%d/%m/%Y %H:%M:%S"))

    # ------------------------------------------------------------------
    # COSTRUZIONE INTERFACCIA (layout a schede)
    # ------------------------------------------------------------------
    def build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_border_width(8)
        self.win.add(root)

        root.pack_start(self.build_paths(), False, False, 0)

        top = Gtk.Box(spacing=6)
        top.pack_start(self.build_ops(), False, False, 0)
        top.pack_end(self.build_buttons(), False, False, 0)
        root.pack_start(top, False, False, 0)

        root.pack_start(self.build_progress(), False, False, 0)

        nb = Gtk.Notebook()
        for name, builder in (("Opzioni", self.build_opts),
                              ("Parametri", self.build_params),
                              ("Timer", self.build_timer)):
            nb.append_page(builder(), Gtk.Label(label=name))
        root.pack_start(nb, True, True, 0)

        self.on_operation_change()

    def build_paths(self):
        g = Gtk.Grid(column_spacing=6, row_spacing=4)
        self.source_entry = Gtk.Entry()
        self.dest_entry = Gtk.Entry()
        rows = (("Sorgente/i", self.source_entry, self.browse_source, "Sorgente"),
                ("Destinazione/i (root)", self.dest_entry, self.browse_dest, "Destinazione"))
        for r, (text, entry, local, title) in enumerate(rows):
            g.attach(label(text, "field-title"), 0, r, 1, 1)
            entry.set_hexpand(True)
            g.attach(entry, 1, r, 1, 1)
            b_local = Gtk.Button(label="Locale")
            b_local.connect("clicked", lambda _b, f=local: f())
            b_cloud = Gtk.Button(label="Cloud")
            b_cloud.connect("clicked", lambda _b, e=entry, t=title: self.browse_remote_into(e, t))
            g.attach(b_local, 2, r, 1, 1)
            g.attach(b_cloud, 3, r, 1, 1)
        self.add_src_btn = Gtk.Button(label="+ Altra")
        self.add_src_btn.connect("clicked", self.add_source_menu)
        g.attach(self.add_src_btn, 4, 0, 1, 1)
        self.add_dest_btn = Gtk.Button(label="+ Altra")
        self.add_dest_btn.connect("clicked", self.add_dest_menu)
        g.attach(self.add_dest_btn, 4, 1, 1, 1)
        return g

    def build_ops(self):
        box = Gtk.Box(spacing=6)
        box.pack_start(label("Operazione", "field-title"), False, False, 0)
        self.op_radios = {}
        first = None
        for name in ("bisync", "copy", "sync", "move"):
            rb = Gtk.RadioButton.new_with_label_from_widget(first, name.capitalize())
            if first is None:
                first = rb
            rb.connect("toggled", self.on_radio_toggled)
            self.op_radios[name] = rb
            box.pack_start(rb, False, False, 0)
        return box

    def build_buttons(self):
        box = Gtk.Box(spacing=4)
        box.set_homogeneous(True)
        self.start_btn = Gtk.Button(label="▶ Avvia")
        self.start_btn.connect("clicked", lambda _b: self.start_transfer())
        self.stop_btn = Gtk.Button(label="■ Ferma")
        self.stop_btn.connect("clicked", lambda _b: self.stop_transfer())
        self.stop_btn.set_sensitive(False)
        cfg = Gtk.Button(label="Config")
        cfg.connect("clicked", lambda _b: self.open_config())
        test = Gtk.Button(label="Test")
        test.connect("clicked", lambda _b: self.test_rclone())
        log = Gtk.Button(label="Log")
        log.connect("clicked", lambda _b: self.log_window.show())
        for b in (self.start_btn, self.stop_btn, cfg, test, log):
            box.pack_start(b, True, True, 0)
        return box

    def build_progress(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.progress_bar = Gtk.ProgressBar()
        box.pack_start(self.progress_bar, False, False, 0)
        self.status_label = label("Pronto", "status")
        box.pack_start(self.status_label, False, False, 0)

        stats = Gtk.Box(spacing=4)
        pairs = (("Velocità", "speed_label", "stat-blue", "--"),
                 ("ETA", "eta_label", "stat-blue", "--"),
                 ("Trasferito", "transferred_label", "stat-green", "--"),
                 ("File", "files_label", "stat-green", "--/--"))
        for txt, attr, css, init in pairs:
            stats.pack_start(label(txt + ":", "small"), False, False, 0)
            val = label(init, css)
            val.set_margin_end(14)
            stats.pack_start(val, False, False, 0)
            setattr(self, attr, val)
        box.pack_start(stats, False, False, 2)

        info = Gtk.Box()
        self.elapsed_label = label("Tempo: --", "small")
        self.stats_label = label("Eliminati 0 | Rinominati 0 | Errori 0", "small")
        info.pack_start(self.elapsed_label, False, False, 0)
        info.pack_end(self.stats_label, False, False, 0)
        box.pack_start(info, False, False, 0)
        return box

    def build_opts(self):
        g = Gtk.Grid(column_spacing=16, row_spacing=4)
        g.set_border_width(8)
        specs = (("dry_run", "Dry run", False),
                 ("verbose", "Output dettagliato", True),
                 ("no_traverse", "No traverse", False),
                 ("resync", "Resync (1° avvio bisync)", False),
                 ("delete_after", "Elimina sorgente (move)", False),
                 ("notify", "Notifica a fine", True))
        self.checks = {}
        for k, (key, text, default) in enumerate(specs):
            cb = Gtk.CheckButton(label=text)
            cb.set_active(default)
            self.checks[key] = cb
            g.attach(cb, k % 3, k // 3, 1, 1)
        cb = Gtk.CheckButton(label="Crea cartella destinazione con nome sorgente")
        cb.set_active(True)
        self.checks["auto_folder"] = cb
        g.attach(cb, 0, 2, 3, 1)
        return g

    def build_params(self):
        g = Gtk.Grid(column_spacing=6, row_spacing=4)
        g.set_border_width(8)
        self.bandwidth_entry = Gtk.Entry()
        self.bandwidth_entry.set_width_chars(8)
        self.transfers_spin = Gtk.SpinButton.new_with_range(1, 16, 1)
        self.transfers_spin.set_value(4)
        self.checkers_spin = Gtk.SpinButton.new_with_range(1, 32, 1)
        self.checkers_spin.set_value(8)
        self.buffer_entry = Gtk.Entry()
        self.buffer_entry.set_width_chars(8)
        self.buffer_entry.set_text("16M")
        items = (("Velocità max", self.bandwidth_entry), ("Trasferimenti", self.transfers_spin),
                 ("Controlli", self.checkers_spin), ("Buffer", self.buffer_entry))
        for k, (text, widget) in enumerate(items):
            lb = label(text, "small", xalign=1.0)
            lb.set_margin_start(0 if k == 0 else 10)
            g.attach(lb, 2 * k, 0, 1, 1)
            g.attach(widget, 2 * k + 1, 0, 1, 1)
        g.attach(label("Extra", "small", xalign=1.0), 0, 1, 1, 1)
        self.extra_entry = Gtk.Entry()
        self.extra_entry.set_hexpand(True)
        g.attach(self.extra_entry, 1, 1, 7, 1)
        return g

    def build_timer(self):
        box = Gtk.Box(spacing=6)
        box.set_border_width(8)
        self.timer_check = Gtk.CheckButton(label="Esecuzione automatica")
        self.timer_check.connect("toggled", self.on_timer_toggle)
        box.pack_start(self.timer_check, False, False, 0)
        box.pack_start(label("ogni", "small"), False, False, 0)
        self.timer_spin = Gtk.SpinButton.new_with_range(1, 999, 1)
        self.timer_spin.set_value(30)
        self.timer_spin.set_sensitive(False)
        box.pack_start(self.timer_spin, False, False, 0)
        self.timer_combo = Gtk.ComboBoxText()
        for unit in ("minuti", "ore", "giorni"):
            self.timer_combo.append(unit, unit)
        self.timer_combo.set_active_id("minuti")
        self.timer_combo.set_sensitive(False)
        box.pack_start(self.timer_combo, False, False, 0)
        self.timer_countdown = label("Disabilitato", "timer-countdown")
        box.pack_end(self.timer_countdown, False, False, 0)
        return box

    # ------------------------------------------------------------------
    # LETTURA IMPOSTAZIONI DAI WIDGET
    # ------------------------------------------------------------------
    def operation(self):
        for name, rb in self.op_radios.items():
            if rb.get_active():
                return name
        return "bisync"

    def chk(self, key):
        return self.checks[key].get_active()

    def get_sources(self):
        """Elenco sorgenti: nel campo Sorgente sono separate da ';'"""
        return [x.strip() for x in self.source_entry.get_text().split(";") if x.strip()]

    def get_dests(self):
        """Elenco destinazioni: nel campo Destinazione sono separate da ';'"""
        return [x.strip() for x in self.dest_entry.get_text().split(";") if x.strip()]

    def timer_unit(self):
        return self.timer_combo.get_active_id() or "minuti"

    # ------------------------------------------------------------------
    # PERSISTENZA IMPOSTAZIONI (stesso formato della versione Tk)
    # ------------------------------------------------------------------
    # Volutamente NON salvati: Dry run e Resync (sono "una tantum") e lo stato
    # acceso/spento del Timer (non deve partire da solo all'apertura).
    def collect_settings(self):
        return {
            "source": self.source_entry.get_text(), "dest": self.dest_entry.get_text(),
            "operation": self.operation(),
            "auto_folder": self.chk("auto_folder"), "verbose": self.chk("verbose"),
            "no_traverse": self.chk("no_traverse"), "delete_after": self.chk("delete_after"),
            "notify": self.chk("notify"),
            "bandwidth": self.bandwidth_entry.get_text(),
            "transfers": str(self.transfers_spin.get_value_as_int()),
            "checkers": str(self.checkers_spin.get_value_as_int()),
            "buffer": self.buffer_entry.get_text(), "extra_args": self.extra_entry.get_text(),
            "timer_value": str(self.timer_spin.get_value_as_int()),
            "timer_unit": self.timer_unit(),
        }

    def apply_settings(self, data):
        entries = {"source": self.source_entry, "dest": self.dest_entry,
                   "bandwidth": self.bandwidth_entry, "buffer": self.buffer_entry,
                   "extra_args": self.extra_entry}
        for key, widget in entries.items():
            if isinstance(data.get(key), str):
                widget.set_text(data[key])
        if data.get("operation") in self.op_radios:
            self.op_radios[data["operation"]].set_active(True)
        for key in ("auto_folder", "verbose", "no_traverse", "delete_after", "notify"):
            if isinstance(data.get(key), bool):
                self.checks[key].set_active(data[key])
        spins = (("transfers", self.transfers_spin), ("checkers", self.checkers_spin),
                 ("timer_value", self.timer_spin))
        for key, spin in spins:
            v = data.get(key)
            if isinstance(v, (str, int)) and str(v).isdigit() and int(v) > 0:
                spin.set_value(int(v))
        if data.get("timer_unit") in ("minuti", "ore", "giorni"):
            self.timer_combo.set_active_id(data["timer_unit"])

    def load_config(self):
        """Ripristina percorsi e impostazioni dall'ultimo utilizzo"""
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except Exception as e:  # noqa: BLE001
            self.log(f"Impossibile leggere {CONFIG_FILE}: {e}")
            return
        if not isinstance(data, dict):
            return
        self.apply_settings(data)
        self.on_operation_change()  # riallinea Resync / Elimina sorgente all'operazione
        self.log("Percorsi e impostazioni ripristinati dall'ultimo utilizzo")

    def connect_persist_signals(self):
        for w in (self.source_entry, self.dest_entry, self.bandwidth_entry,
                  self.buffer_entry, self.extra_entry):
            w.connect("changed", self.schedule_save)
        for key in ("auto_folder", "verbose", "no_traverse", "delete_after", "notify"):
            self.checks[key].connect("toggled", self.schedule_save)
        for spin in (self.transfers_spin, self.checkers_spin, self.timer_spin):
            spin.connect("value-changed", self.schedule_save)
        self.timer_combo.connect("changed", self.schedule_save)

    def schedule_save(self, *_):
        """Salva mezzo secondo dopo l'ultima modifica (non a ogni tasto)"""
        if self._save_source is not None:
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(500, self._save_cb)

    def _save_cb(self):
        self._save_source = None
        self.save_config()
        return False

    def save_config(self):
        try:
            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            tmp = CONFIG_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.collect_settings(), f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_FILE)
        except Exception as e:  # noqa: BLE001
            self.log(f"Impossibile salvare le impostazioni: {e}")

    def on_close(self, *_):
        if self._save_source is not None:
            GLib.source_remove(self._save_source)
            self._save_source = None
        self.save_config()
        return False  # prosegue con la chiusura normale

    def on_focus(self, *_):
        self.win.set_urgency_hint(False)
        return False

    # ------------------------------------------------------------------
    # SORGENTI / DESTINAZIONE
    # ------------------------------------------------------------------
    def source_basename(self, source):
        clean = source.strip().rstrip("/")
        basename = clean.split("/")[-1]
        if ":" in basename:
            parts = basename.split(":", 1)
            basename = parts[1] if len(parts) > 1 else ""
        return basename

    def browse_source(self):
        folder = choose_folder(self.win, "Seleziona sorgente")
        if folder:
            self.source_entry.set_text(folder)
            self.log(f"Sorgente: {folder}")

    def browse_dest(self):
        folder = choose_folder(self.win, "Seleziona destinazione root")
        if folder:
            self.dest_entry.set_text(folder)
            self.log(f"Destinazione root: {folder}")

    def pick_remote(self, title):
        return RemoteBrowser(self.win, title, self.log).run()

    def browse_remote_into(self, entry, title):
        path = self.pick_remote(title)
        if path:
            entry.set_text(path)

    def add_source_menu(self, btn):
        self.popup_add_menu(btn, self.add_source)

    def add_dest_menu(self, btn):
        self.popup_add_menu(btn, self.add_dest)

    def popup_add_menu(self, btn, handler):
        menu = Gtk.Menu()
        for text, kind in (("Cartella locale...", "local"), ("Cartella cloud...", "cloud")):
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _i, k=kind: handler(k))
            menu.append(item)
        menu.show_all()
        self._menu = menu  # tiene un riferimento finché il menu è aperto
        menu.popup_at_widget(btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def add_source(self, kind):
        if kind == "local":
            folder = choose_folder(self.win, "Aggiungi cartella sorgente")
        else:
            folder = self.pick_remote("Sorgente (aggiungi)")
        if not folder:
            return
        cur = self.source_entry.get_text().strip()
        self.source_entry.set_text(f"{cur}; {folder}" if cur else folder)
        self.log(f"Sorgente aggiunta: {folder}")

    def add_dest(self, kind):
        if kind == "local":
            folder = choose_folder(self.win, "Aggiungi destinazione")
        else:
            folder = self.pick_remote("Destinazione (aggiungi)")
        if not folder:
            return
        cur = self.dest_entry.get_text().strip()
        self.dest_entry.set_text(f"{cur}; {folder}" if cur else folder)
        self.log(f"Destinazione aggiunta: {folder}")

    def get_actual_dest(self, source=None, dest=None):
        """Calcola la destinazione reale aggiungendo il nome della cartella sorgente"""
        if source is None:
            srcs = self.get_sources()
            source = srcs[0] if srcs else ""
        if dest is None:
            dests = self.get_dests()
            dest = dests[0] if dests else ""
        source = source.strip()
        dest = dest.strip()
        if not source or not dest:
            return dest
        if self.chk("auto_folder"):
            basename = self.source_basename(source)
            if basename:
                new_dest = dest + basename if dest.endswith("/") else dest + "/" + basename
                self.log(f"Destinazione automatica: {new_dest}")
                return new_dest
        return dest

    def create_destination_folders(self, dest):
        """Crea la cartella di destinazione se non esiste (chiamata dal thread di lavoro)"""
        if not dest:
            return True
        try:
            if ":" in dest:
                cmd = ["rclone", "mkdir", dest]
                self.log(f"Creazione cartella remoto: {' '.join(cmd)}")
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if result.returncode == 0:
                    self.log(f"Cartella remoto pronta: {dest}")
                else:
                    self.log(f"Errore creazione cartella: {result.stderr}")
            else:
                self.log(f"Creazione cartella locale: {dest}")
                os.makedirs(dest, exist_ok=True)
                self.log(f"Cartella locale pronta: {dest}")
        except Exception as e:  # noqa: BLE001
            self.log(f"Errore creazione cartelle: {e}")
        return True

    # ------------------------------------------------------------------
    # OPERAZIONE / TIMER
    # ------------------------------------------------------------------
    def on_radio_toggled(self, rb):
        if not rb.get_active():
            return  # GTK emette il segnale anche per il pulsante che si disattiva
        self.on_operation_change()
        if self._persist_ready:
            self.schedule_save()

    def on_operation_change(self):
        bisync = self.operation() == "bisync"
        self.checks["resync"].set_sensitive(bisync)
        self.checks["delete_after"].set_sensitive(not bisync)
        if not bisync:
            self.checks["resync"].set_active(False)

    def on_timer_toggle(self, *_):
        on = self.timer_check.get_active()
        self.timer_spin.set_sensitive(on)
        self.timer_combo.set_sensitive(on)
        if on:
            self.start_timer()
            self.log("Timer abilitato")
        else:
            self.stop_timer()
            self.log("Timer disabilitato")

    def start_timer(self):
        if not self.timer_check.get_active():
            return
        value = self.timer_spin.get_value_as_int()
        unit = self.timer_unit()
        seconds = value * {"minuti": 60, "ore": 3600, "giorni": 86400}.get(unit, 60)
        self.next_run_time = time.time() + seconds
        self.log(f"Timer impostato: ogni {value} {unit} ({seconds} secondi)")
        if self.timer_source is None:
            self.timer_source = GLib.timeout_add(1000, self.update_countdown)
        self.show_countdown()

    def stop_timer(self):
        if self.timer_source is not None:
            GLib.source_remove(self.timer_source)
            self.timer_source = None
        self.next_run_time = None
        self.timer_countdown.set_text("Disabilitato")

    def show_countdown(self):
        remaining = max(0, (self.next_run_time or time.time()) - time.time())
        hours, minutes, seconds = int(remaining // 3600), int((remaining % 3600) // 60), int(remaining % 60)
        if hours > 0:
            text = f"{hours}h {minutes}m {seconds}s"
        elif minutes > 0:
            text = f"{minutes}m {seconds}s"
        else:
            text = f"{seconds}s"
        self.timer_countdown.set_text("Prossimo avvio tra " + text)

    def update_countdown(self):
        """Chiamata ogni secondo da GLib; restituire True la mantiene attiva"""
        if not self.timer_check.get_active() or not self.next_run_time:
            self.timer_source = None
            return False
        if self.next_run_time - time.time() <= 0:
            self.log("Timer scaduto - Avvio trasferimento automatico")
            self.start_transfer()
            self.start_timer()  # riarma il timer (la sorgente GLib esiste già)
            return True
        self.show_countdown()
        return True

    # ------------------------------------------------------------------
    # RCLONE: terminale, test
    # ------------------------------------------------------------------
    def open_config(self):
        for term, args in TERMINALS:
            if shutil.which(term):
                try:
                    subprocess.Popen([term] + args, start_new_session=True)
                    self.log("Terminale config aperto")
                except Exception as e:  # noqa: BLE001
                    message(self.win, Gtk.MessageType.ERROR, "Errore", str(e))
                return
        message(self.win, Gtk.MessageType.WARNING, "Errore",
                "Terminale non trovato.\nInstalla: sudo apt install xterm")

    def test_rclone(self):
        self.log("=" * 50)
        self.log("TEST RCLONE")

        def work():
            out = []
            path = shutil.which("rclone")
            if not path:
                return out + ["✖ rclone NON trovato"], "rclone non installato"
            out.append(f"✔ rclone: {path}")
            try:
                r = subprocess.run(["rclone", "version"], capture_output=True, text=True, timeout=5)
                if r.returncode == 0:
                    out.append(f"✔ Versione: {r.stdout.splitlines()[0]}")
            except Exception as e:  # noqa: BLE001
                out.append(f"✖ Errore versione: {e}")
            cfg = os.path.expanduser("~/.config/rclone/rclone.conf")
            out.append(f"✔ Config: {cfg}" if os.path.exists(cfg) else "⚠ Config non trovato")
            try:
                r = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=10)
                if r.returncode == 0 and r.stdout.strip():
                    out += [f"   • {x}" for x in r.stdout.strip().split("\n")]
                else:
                    out.append("⚠ Nessun remoto")
            except Exception as e:  # noqa: BLE001
                out.append(f"✖ Errore: {e}")
            return out, None

        def done(res):
            if isinstance(res, Exception):
                self.log(f"Errore: {res}")
                message(self.win, Gtk.MessageType.ERROR, "Errore", str(res))
                return
            lines, err = res
            for ln in lines:
                self.log(ln)
            self.log("=" * 50)
            if err:
                message(self.win, Gtk.MessageType.ERROR, "Errore", err)
            else:
                message(self.win, Gtk.MessageType.INFO, "Test", "Test completato. Vedi il log.")

        run_async(work, done)

    def log(self, msg):
        # sicuro anche se chiamato dal thread di trasferimento
        if threading.current_thread() is threading.main_thread():
            self.log_window.log(msg)
        else:
            ui(self.log_window.log, msg)

    # ------------------------------------------------------------------
    # TRASFERIMENTO
    # ------------------------------------------------------------------
    def build_command(self, source, dest_root=None):
        """Restituisce (destinazione reale, comando) per una coppia sorgente/destinazione"""
        op = self.operation()
        source = source.strip()
        dest = self.get_actual_dest(source, dest_root)
        if not source or not dest:
            raise ValueError("Sorgente e destinazione obbligatorie")
        cmd = ["rclone", op, source, dest]
        bw = self.bandwidth_entry.get_text().strip()
        if bw:
            cmd.extend(["--bwlimit", bw])
        cmd.extend(["--transfers", str(self.transfers_spin.get_value_as_int())])
        cmd.extend(["--checkers", str(self.checkers_spin.get_value_as_int())])
        buf = self.buffer_entry.get_text().strip()
        if buf:
            cmd.extend(["--buffer-size", buf])
        if self.chk("verbose"):
            cmd.append("-v")
        if self.chk("dry_run"):
            cmd.append("--dry-run")
        if self.chk("no_traverse"):
            cmd.append("--no-traverse")
        if op == "bisync":
            if self.chk("resync"):
                cmd.append("--resync")
                self.log("Aggiunto flag --resync (primo avvio bisync)")
        elif op == "move" and self.chk("delete_after"):
            cmd.append("--delete-empty-src-dirs")
        cmd.append("--progress")
        extra = self.extra_entry.get_text().strip()
        if extra:
            cmd.extend(extra.split())
        return dest, cmd

    def start_transfer(self):
        if self.is_running:
            self.log("Trasferimento già in corso")
            return
        sources = self.get_sources()
        dests = self.get_dests()
        if not sources or not dests:
            message(self.win, Gtk.MessageType.ERROR, "Errore", "Sorgente e destinazione obbligatorie")
            return
        if len(dests) > 1:
            if self.operation() == "move":
                message(self.win, Gtk.MessageType.ERROR, "Più destinazioni",
                        "Con Move i file vengono eliminati dalla sorgente dopo la prima destinazione: "
                        "le altre resterebbero vuote.\n\n"
                        "Usa Copy, Sync o Bisync, oppure lascia una sola destinazione.")
                return
            norm = [d.rstrip("/") for d in dests]
            if len(set(norm)) != len(norm):
                message(self.win, Gtk.MessageType.ERROR, "Più destinazioni",
                        "Ci sono destinazioni duplicate: rimuovi quelle uguali.")
                return
        if len(sources) > 1:
            if not self.chk("auto_folder"):
                message(self.win, Gtk.MessageType.ERROR, "Più cartelle",
                        "Con più sorgenti attiva 'Crea cartella destinazione con nome sorgente': "
                        "altrimenti finirebbero tutte nella stessa destinazione "
                        "(con Sync/Bisync si cancellerebbero i file delle altre).")
                return
            names = [self.source_basename(x) for x in sources]
            if "" in names or len(set(names)) != len(names):
                message(self.win, Gtk.MessageType.ERROR, "Più cartelle",
                        "Due sorgenti hanno lo stesso nome di cartella (o una è la radice di un remoto) "
                        "e finirebbero nella stessa destinazione. Trasferiscile separatamente.")
                return
        try:
            jobs = []
            for src in sources:          # una sorgente alla volta...
                for dst in dests:        # ...verso ogni destinazione, in sequenza
                    dest, cmd = self.build_command(src, dst)
                    jobs.append((src, dest, cmd))
        except ValueError as e:
            message(self.win, Gtk.MessageType.ERROR, "Errore", str(e))
            return

        op, resync = self.operation(), self.chk("resync")  # letti qui: il thread non tocca i widget

        self.last_speed = self.last_eta = self.last_transferred = "--"
        self.last_files = "--/--"
        self.last_deleted = self.last_renamed = self.last_errors = "0"
        self.reset_stat_labels()
        self.elapsed_label.set_text("Tempo: --")

        self.job_index, self.job_total, self.job_pct, self.have_bytes = 0, len(jobs), 0, False
        self.is_running = True
        self.start_time = time.time()
        self.start_btn.set_sensitive(False)
        self.stop_btn.set_sensitive(True)
        self.status_label.set_text("In corso...")
        self.progress_bar.set_fraction(0)

        threading.Thread(target=self.run_transfer, args=(jobs, op, resync), daemon=True).start()

        if self._elapsed_source is None:
            self._elapsed_source = GLib.timeout_add(1000, self.update_elapsed)

    def update_elapsed(self):
        if not (self.is_running and self.start_time):
            self._elapsed_source = None
            return False
        minutes, seconds = divmod(int(time.time() - self.start_time), 60)
        hours, minutes = divmod(minutes, 60)
        text = f"{hours}h {minutes}m {seconds}s" if hours > 0 else f"{minutes}m {seconds}s"
        self.elapsed_label.set_text(f"Tempo: {text}")
        return True

    def run_transfer(self, jobs, op, resync):
        """Thread di lavoro: esegue una cartella dopo l'altra. Non tocca mai i widget."""
        failed = []
        error = None
        try:
            total = len(jobs)
            for idx, (src, dest, cmd) in enumerate(jobs):
                if not self.is_running:
                    break
                self.begin_job(idx, total, src, dest)
                self.log("=" * 40)
                self.log("Verifica creazione cartelle destinazione...")
                self.create_destination_folders(dest)
                self.log(f"Comando: {' '.join(cmd)}")
                self.process = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1, universal_newlines=True)
                for line in self.process.stdout:
                    if not self.is_running:
                        break
                    self.log(line.strip())
                    self.parse_progress(line)
                self.process.wait()
                rc = self.process.returncode
                if self.is_running:
                    ui(self.set_progress, 100)
                    if rc != 0:
                        failed.append((src, rc))
                        self.log(f"{src}: terminato con errore {rc}")
        except Exception as e:  # noqa: BLE001
            error = str(e)
        completed = self.is_running and error is None
        self.is_running = False
        ui(self.finish_transfer, completed, failed, len(jobs), op, resync, error)

    def finish_transfer(self, completed, failed, total, op, resync, error):
        """Eseguita nel thread GTK a fine trasferimento"""
        self.start_btn.set_sensitive(True)
        self.stop_btn.set_sensitive(False)
        if error:
            self.log(f"Errore: {error}")
            self.status_label.set_text("✖ Errore imprevisto")
            return
        if not completed:  # interrotto dall'utente: lo stato lo ha già impostato stop_transfer
            return
        self.progress_bar.set_fraction(1.0)
        if not failed:
            self.status_label.set_text("✔ Completato con successo!" if total == 1
                                       else f"✔ Completati {total} trasferimenti con successo!")
            self.log("Trasferimento completato con successo!")
            later(100, self.notify_completion)
        else:
            msg = (f"✖ Errore (codice {failed[-1][1]})" if total == 1
                   else f"✖ Errori in {len(failed)}/{total} trasferimenti")
            self.status_label.set_text(msg)
            self.log(f"Trasferimento terminato con errori: {msg}")
            later(100, self.notify_error)
            if op == "bisync" and not resync:
                later(500, message, self.win, Gtk.MessageType.WARNING, "Bisync fallito",
                      "Bisync richiede il flag --resync al primo utilizzo.\n\n"
                      "Spunta 'Resync (1° avvio bisync)', poi riprova.")

    def stop_transfer(self):
        if self.process and self.is_running:
            self.log("Stop richiesto")
            self.is_running = False
            proc = self.process
            proc.terminate()

            def kill_if_alive():
                if proc.poll() is None:
                    proc.kill()
                return False
            GLib.timeout_add_seconds(5, kill_if_alive)
            self.status_label.set_text("■ Interrotto")

    # ---- statistiche (chiamate nel thread GTK) ----
    def begin_job(self, idx, total, src, dest):
        """Azzera le statistiche all'inizio di ogni cartella (thread di lavoro)"""
        self.job_index, self.job_total, self.job_pct, self.have_bytes = idx, total, 0, False
        self.last_speed = self.last_eta = self.last_transferred = "--"
        self.last_files = "--/--"
        self.last_deleted = self.last_renamed = self.last_errors = "0"
        name = self.source_basename(src) or src
        ui(self.reset_stat_labels)
        if total > 1:
            ui(self.status_label.set_text, f"Lavoro {idx + 1}/{total}: {name} → {dest}")

    def reset_stat_labels(self):
        self.speed_label.set_text("--")
        self.eta_label.set_text("--")
        self.transferred_label.set_text("--")
        self.files_label.set_text("--/--")
        self.update_stats_info()

    def set_progress(self, percent):
        """Barra unica: avanza solo (niente salti avanti/indietro), complessiva su tutte le cartelle"""
        self.job_pct = max(self.job_pct, percent)
        n = max(1, self.job_total)
        self.progress_bar.set_fraction(min(1.0, (self.job_index + self.job_pct / 100.0) / n))

    def update_stats_info(self):
        self.stats_label.set_text(
            f"Eliminati {self.last_deleted} | Rinominati {self.last_renamed} | Errori {self.last_errors}")

    def parse_progress(self, line):
        """Legge l'output di rclone (thread di lavoro): aggiorna solo tramite ui()"""
        try:
            if "%" not in line and "Transferred:" not in line and "Checks:" not in line:
                return
            m = re.search(r"([\d.]+\s*[KMGT]?i?B/s)", line)
            if m:
                speed = m.group(1).strip()
                if speed != self.last_speed and speed != "0 B/s":
                    self.last_speed = speed
                    ui(self.speed_label.set_text, speed)
            m = re.search(r"ETA\s+([\d\-]+[smh]?)", line)
            if m:
                eta = m.group(1).strip()
                if eta != "-" and eta != self.last_eta:
                    self.last_eta = eta
                    ui(self.eta_label.set_text, eta)
            m = re.search(r"Transferred:\s+([\d.]+\s*[KMGT]?i?B)\s*/\s*([\d.]+\s*[KMGT]?i?B),\s*(\d+)%", line)
            if m:
                self.have_bytes = True
                ui(self.set_progress, int(m.group(3)))
                new_trans = f"{m.group(1).strip()} / {m.group(2).strip()}"
                if new_trans != self.last_transferred:
                    self.last_transferred = new_trans
                    ui(self.transferred_label.set_text, new_trans)
            m = re.search(r"Transferred:\s+(\d+)\s*/\s*(\d+),\s*(\d+)%", line)
            if m:
                new_files = f"{m.group(1)} / {m.group(2)}"
                if new_files != self.last_files:
                    self.last_files = new_files
                    ui(self.files_label.set_text, new_files)
                    if not self.have_bytes:  # la barra segue i byte; i file solo se non ci sono byte
                        ui(self.set_progress, int(m.group(3)))
            m = re.search(r"Checks:\s+(\d+)\s*/\s*(\d+)", line)
            if m:
                new_files = f"{m.group(1)} / {m.group(2)}"
                if new_files != self.last_files:
                    self.last_files = new_files
                    ui(self.files_label.set_text, new_files)
            for attr, pattern in (("last_deleted", r"Deleted:\s+(\d+)"),
                                  ("last_renamed", r"Renamed:\s+(\d+)"),
                                  ("last_errors", r"Errors:\s+(\d+)")):
                m = re.search(pattern, line)
                if m and m.group(1) != getattr(self, attr):
                    setattr(self, attr, m.group(1))
                    ui(self.update_stats_info)
        except Exception:  # noqa: BLE001
            pass

    # ---- notifiche ----
    def send_notification(self, text, icon):
        try:
            subprocess.run(["notify-send", "Rclone GUI", text, "-i", icon, "-t", "5000"], timeout=2)
        except Exception:  # noqa: BLE001
            pass

    def notify_completion(self):
        if not self.chk("notify"):
            return
        self.send_notification("✔ Trasferimento completato!", "dialog-information")
        self.win.set_urgency_hint(True)
        message(self.win, Gtk.MessageType.INFO, "Trasferimento completato",
                "Il trasferimento è stato completato con successo!\n\n"
                f"Operazione: {self.operation()}\n"
                f"File: {self.last_files}\n"
                f"Velocità: {self.last_speed}")

    def notify_error(self):
        if not self.chk("notify"):
            return
        self.send_notification("✖ Errore nel trasferimento!", "dialog-error")
        self.win.set_urgency_hint(True)


# ----------------------------------------------------------------------
# Browser dei remoti cloud
# ----------------------------------------------------------------------
class RemoteBrowser:
    def __init__(self, parent, title, log_func):
        self.parent = parent
        self.log_func = log_func
        self.current_remote = None
        self.current_path = ""
        self.result = None
        self._req = 0
        self._closed = False

        self.dialog = Gtk.Dialog(title=f"Cloud - {title}", transient_for=parent, modal=True)
        self.dialog.set_default_size(600, 500)
        area = self.dialog.get_content_area()
        area.set_spacing(6)
        area.set_border_width(8)

        pb = Gtk.Box(spacing=4)
        self.path_entry = Gtk.Entry()
        self.path_entry.set_text("Seleziona remoto")
        self.path_entry.set_editable(False)
        refresh = Gtk.Button.new_from_icon_name("view-refresh", Gtk.IconSize.BUTTON)
        refresh.set_tooltip_text("Aggiorna")
        refresh.connect("clicked", lambda _b: self.refresh())
        up = Gtk.Button.new_from_icon_name("go-up", Gtk.IconSize.BUTTON)
        up.set_tooltip_text("Cartella superiore")
        up.connect("clicked", lambda _b: self.go_up())
        pb.pack_start(self.path_entry, True, True, 0)
        pb.pack_start(refresh, False, False, 0)
        pb.pack_start(up, False, False, 0)
        area.pack_start(pb, False, False, 0)

        self.store = Gtk.ListStore(str, str, str)  # icona, nome, tipo (remote/folder/file)
        self.tree = Gtk.TreeView(model=self.store)
        self.tree.set_headers_visible(False)
        col = Gtk.TreeViewColumn("Nome")
        pix = Gtk.CellRendererPixbuf()
        txt = Gtk.CellRendererText()
        col.pack_start(pix, False)
        col.pack_start(txt, True)
        col.add_attribute(pix, "icon-name", 0)
        col.add_attribute(txt, "text", 1)
        self.tree.append_column(col)
        self.tree.connect("row-activated", lambda *_a: self.explore_selected())
        self.tree.get_selection().connect("changed", self.on_select)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.tree)
        area.pack_start(sw, True, True, 0)

        bb = Gtk.Box(spacing=6)
        self.explore_btn = Gtk.Button(label="Esplora")
        self.explore_btn.set_sensitive(False)
        self.explore_btn.connect("clicked", lambda _b: self.explore_selected())
        select_btn = Gtk.Button(label="Seleziona")
        select_btn.connect("clicked", lambda _b: self.select_current())
        new_btn = Gtk.Button(label="Nuova cartella")
        new_btn.connect("clicked", lambda _b: self.create_folder())
        cancel_btn = Gtk.Button(label="Annulla")
        cancel_btn.connect("clicked", lambda _b: self.dialog.response(Gtk.ResponseType.CANCEL))
        for b in (self.explore_btn, select_btn, new_btn):
            bb.pack_start(b, False, False, 0)
        bb.pack_end(cancel_btn, False, False, 0)
        area.pack_start(bb, False, False, 0)

        self.status = Gtk.Label(label="Caricamento...")
        self.status.set_xalign(0)
        area.pack_start(self.status, False, False, 0)
        self.dialog.show_all()

    def log(self, msg):
        self.log_func(f"[Browser] {msg}")

    def run(self):
        """Mostra il browser e restituisce il percorso scelto (o None)"""
        self.load_remotes()
        self.dialog.run()
        self._closed = True
        self.dialog.destroy()
        return self.result

    def _next_req(self):
        self._req += 1
        return self._req

    def load_remotes(self):
        self.current_remote = None
        self.current_path = ""
        self.path_entry.set_text("Seleziona remoto")
        self.status.set_text("Caricamento...")
        self.log("Caricamento remoti...")
        req = self._next_req()

        def work():
            return subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=10)

        def done(res):
            if self._closed or req != self._req:
                return
            if isinstance(res, Exception):
                self.status.set_text(f"Errore: {res}")
                return
            self.store.clear()
            if res.returncode == 0 and res.stdout.strip():
                remotes = res.stdout.strip().split("\n")
                for remote in remotes:
                    self.store.append(["network-server", remote.rstrip(":") + ":", "remote"])
                self.status.set_text(f"{len(remotes)} remoti. Doppio click o Esplora.")
                self.log(f"{len(remotes)} remoti trovati")
            else:
                self.status.set_text("Nessun remoto. Usa 'Config'.")
                self.log("Nessun remoto")

        run_async(work, done)

    def refresh(self):
        if self.current_remote:
            self.navigate_to(self.current_remote, self.current_path)
        else:
            self.load_remotes()

    def go_up(self):
        if self.current_path:
            parent = "/".join(self.current_path.split("/")[:-1])
            self.navigate_to(self.current_remote, parent)
        elif self.current_remote:
            self.load_remotes()

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        if it is None:
            return None
        return model[it][1], model[it][2]

    def on_select(self, _selection):
        sel = self.selected()
        self.explore_btn.set_sensitive(bool(sel) and sel[1] in ("remote", "folder"))

    def explore_selected(self):
        sel = self.selected()
        if not sel:
            return
        name, kind = sel
        if kind == "remote":
            self.navigate_to(name.rstrip(":"), "")
        elif kind == "folder":
            new_path = f"{self.current_path}/{name}" if self.current_path else name
            self.navigate_to(self.current_remote, new_path)

    def navigate_to(self, remote, path):
        self.current_remote = remote
        self.current_path = path
        remote_path = f"{remote}:{path}"
        self.path_entry.set_text(remote_path)
        self.status.set_text("Caricamento...")
        req = self._next_req()

        def work():
            return subprocess.run(["rclone", "lsf", remote_path], capture_output=True, text=True, timeout=30)

        def done(res):
            if self._closed or req != self._req:
                return
            if isinstance(res, Exception):
                message(self.dialog, Gtk.MessageType.ERROR, "Errore", str(res))
                return
            if res.returncode != 0:
                message(self.dialog, Gtk.MessageType.ERROR, "Errore", res.stderr)
                return
            self.store.clear()
            lines = res.stdout.strip().split("\n") if res.stdout.strip() else []
            folders = sorted(x.rstrip("/") for x in lines if x.endswith("/"))
            files = sorted(x for x in lines if not x.endswith("/"))
            for f in folders:
                self.store.append(["folder", f, "folder"])
            for f in files:
                self.store.append(["text-x-generic", f, "file"])
            self.status.set_text(f"{len(folders)} cartelle, {len(files)} file")

        run_async(work, done)

    def select_current(self):
        if self.current_remote:
            self.result = f"{self.current_remote}:{self.current_path}"
            self.log(f"Selezionato: {self.result}")
            self.dialog.response(Gtk.ResponseType.OK)
        else:
            message(self.dialog, Gtk.MessageType.WARNING, "Attenzione", "Seleziona un remoto.")

    def create_folder(self):
        if not self.current_remote:
            message(self.dialog, Gtk.MessageType.WARNING, "Attenzione", "Seleziona un remoto.")
            return
        d = Gtk.Dialog(title="Nuova cartella", transient_for=self.dialog, modal=True)
        d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Crea", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(6)
        box.set_border_width(8)
        box.pack_start(Gtk.Label(label="Nome:", xalign=0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_activates_default(True)
        box.pack_start(entry, False, False, 0)
        d.show_all()
        name = entry.get_text().strip() if d.run() == Gtk.ResponseType.OK else ""
        d.destroy()
        if not name:
            return
        if self.current_path:
            path = f"{self.current_remote}:{self.current_path}/{name}"
        else:
            path = f"{self.current_remote}:{name}"

        def work():
            return subprocess.run(["rclone", "mkdir", path], capture_output=True, text=True, timeout=10)

        def done(res):
            if self._closed:
                return
            if isinstance(res, Exception):
                message(self.dialog, Gtk.MessageType.ERROR, "Errore", str(res))
            else:
                self.refresh()

        run_async(work, done)


def main():
    app = RcloneGUI()
    app.win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
