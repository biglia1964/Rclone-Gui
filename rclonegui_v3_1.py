#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rclone GUI v3 - GTK3 + System Tray + Multi-Profilo (UUID) + Scheduler Indipendente
+ Sequenza Manuale + Parsing \r/\n + Browser Cloud File/Cartella.

Unisce le feature di rclonegui_claude.py (v1) e rclonegui_profili.py (v2).
"""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
try:
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3
    HAVE_APPINDICATOR = True
except (ImportError, ValueError):
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator3
        HAVE_APPINDICATOR = True
    except (ImportError, ValueError):
        HAVE_APPINDICATOR = False

from gi.repository import Gdk, GLib, Gtk

# ---------- COSTANTI E PATH ----------
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "rclone_gui")
CONFIG_FILE_LEGACY = os.path.join(CONFIG_DIR, "config.json")       # v1 legacy
PROFILES_FILE_LEGACY = os.path.join(CONFIG_DIR, "profiles.json")   # v2 legacy
PROFILES_FILE_V3 = os.path.join(CONFIG_DIR, "profiles_v3.json")    # v3 current
MAX_LOG_LINES = 5000

CSS = b"""
.field-title { font-weight: bold; }
.status { font-weight: bold; }
.small { font-size: 90%; }
.stat-blue { color: #1a56db; font-weight: bold; }
.stat-green { color: #15803d; font-weight: bold; }
.timer-countdown { color: #1a56db; font-weight: bold; }
textview.logview, textview.logview text { background-color: #1e1e1e; color: #d4d4d4; }
"""

TERMINALS = [
    ("lxterminal", ["-e", "rclone config"]), ("xfce4-terminal", ["-e", "rclone config"]),
    ("mate-terminal", ["-e", "rclone config"]), ("gnome-terminal", ["--", "rclone", "config"]),
    ("ptyxis", ["--", "rclone", "config"]), ("kgx", ["--", "rclone", "config"]),
    ("konsole", ["-e", "rclone", "config"]), ("tilix", ["-e", "rclone config"]),
    ("terminator", ["-e", "rclone config"]), ("kitty", ["rclone", "config"]),
    ("alacritty", ["-e", "rclone", "config"]), ("xterm", ["-e", "rclone config"]),
    ("uxterm", ["-e", "rclone config"]),
]

# ---------- UTILITY THREAD/GTK ----------
def ui(fn, *args):
    def _run():
        fn(*args)
        return False
    GLib.idle_add(_run)

def later(ms, fn, *args):
    def _run():
        fn(*args)
        return False
    GLib.timeout_add(ms, _run)

def run_async(work, done):
    def target():
        try:
            res = work()
        except Exception as e:
            res = e
        ui(done, res)
    threading.Thread(target=target, daemon=True).start()

# ---------- DIALOG HELPERS ----------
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

def choose_file(parent, title):
    d = Gtk.FileChooserDialog(title=title, transient_for=parent,
                              action=Gtk.FileChooserAction.OPEN)
    d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Seleziona", Gtk.ResponseType.OK)
    path = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
    d.destroy()
    return path

def choose_save(parent, title, name):
    d = Gtk.FileChooserDialog(title=title, transient_for=parent,
                              action=Gtk.FileChooserAction.SAVE)
    d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Salva", Gtk.ResponseType.OK)
    d.set_do_overwrite_confirmation(True)
    d.set_current_name(name)
    path = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
    d.destroy()
    return path

def ask_text(parent, title, prompt, default=""):
    d = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "OK", Gtk.ResponseType.OK)
    d.set_default_response(Gtk.ResponseType.OK)
    box = d.get_content_area()
    box.set_spacing(6); box.set_border_width(8)
    box.pack_start(Gtk.Label(label=prompt, xalign=0), False, False, 0)
    entry = Gtk.Entry()
    entry.set_text(default)
    entry.set_width_chars(40)
    entry.set_activates_default(True)
    box.pack_start(entry, False, False, 0)
    d.show_all()
    text = entry.get_text().strip() if d.run() == Gtk.ResponseType.OK else ""
    d.destroy()
    return text

def ask_yes_no(parent, title, text=""):
    d = Gtk.MessageDialog(transient_for=parent, modal=True,
                          message_type=Gtk.MessageType.QUESTION,
                          buttons=Gtk.ButtonsType.YES_NO, text=title)
    if text:
        d.format_secondary_text(text)
    ok = d.run() == Gtk.ResponseType.YES
    d.destroy()
    return ok

def label(text, css=None, xalign=0.0):
    lb = Gtk.Label(label=text)
    lb.set_xalign(xalign)
    if css:
        lb.get_style_context().add_class(css)
    return lb

# ---------- LOG WINDOW ----------
class LogWindow:
    def __init__(self, parent):
        self.parent = parent
        self.win = Gtk.Window(title="Log Rclone GUI v3")
        self.win.set_transient_for(parent)
        self.win.set_default_size(800, 500)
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

        self.log("Finestra log pronta (v3)")

    def log(self, msg):
        try:
            ts = datetime.now().strftime("%H:%M:%S")
            self.buf.insert(self.buf.get_end_iter(), f"[{ts}] {msg}\n")
            if self.buf.get_line_count() > MAX_LOG_LINES:
                self.buf.delete(self.buf.get_start_iter(), self.buf.get_iter_at_line(1000))
            self.buf.move_mark(self.end_mark, self.buf.get_end_iter())
            if self.win.get_visible():
                self.view.scroll_mark_onscreen(self.end_mark)
        except Exception as e:
            print(f"ERRORE LOG: {e}")

    def clear(self):
        self.buf.set_text("")
        self.log("Log pulito")

    def save(self):
        d = Gtk.FileChooserDialog(title="Salva log", transient_for=self.win,
                                  action=Gtk.FileChooserAction.SAVE)
        d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Salva", Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        d.set_current_name(f"rclone_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        filename = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if not filename:
            return
        try:
            start, end = self.buf.get_bounds()
            with open(filename, "w", encoding="utf-8") as f:
                f.write(self.buf.get_text(start, end, False))
            message(self.win, Gtk.MessageType.INFO, "Successo", f"Log salvato in:\n{filename}")
        except Exception as e:
            message(self.win, Gtk.MessageType.ERROR, "Errore", f"Impossibile salvare: {e}")

    def on_close(self, *_):
        self.win.hide()
        return True

    def show(self):
        self.win.show_all()
        self.win.present()

# ---------- MAIN APPLICATION ----------
class RcloneGUI:
    def __init__(self):
        # Stato Trasferimento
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
        self.current_file_name = ""
        self._transferring = []
        self._last_transf_time = 0.0
        self._ui_last = 0.0
        self._kind_cache = {}

        # Timer / Scheduler
        self.timer_source = None          # Countdown UI profilo attivo
        self.next_run_time = None
        self._elapsed_source = None
        self._save_source = None
        self._persist_ready = False
        self.profile_scheduler_source = None # Scheduler globale (tick 5s)

        # Profili / Sequenza
        self.profiles: Dict[str, Dict] = {} # uuid -> {name, settings, next_run_at, timer_enabled, sequence}
        self.active_profile_id: Optional[str] = None
        self._loading_profile = False
        self.seq_active = False
        self.seq_queue: List[str] = []
        self.seq_total = 0
        self._skip_notify = False

        # System Tray
        self.tray_icon = None
        self.quitting = False
        self._menu = None

        # CSS
        css = Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # Finestra Principale
        self.win = Gtk.Window(title="Rclone GUI v3")
        self.win.set_default_size(780, -1)
        self.log_window = LogWindow(self.win)

        self.build_ui()
        self.load_profiles_v3() # Carica/Migra
        self.connect_persist_signals()
        self._persist_ready = True

        self.init_system_tray()

        self.win.connect("delete-event", self.on_close)
        self.win.connect("focus-in-event", self.on_focus)
        self.win.connect("destroy", self.on_destroy)

        self.log("=" * 50)
        self.log("Rclone GUI v3 avviata!")
        self.log(datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
        if self.active_profile_id:
            self.log(f"Profilo attivo: {self.get_profile_name(self.active_profile_id)}")

    # ---------- SYSTEM TRAY ----------
    def init_system_tray(self):
        icon_name = "drive-harddisk-symbolic"
        if HAVE_APPINDICATOR:
            try:
                self.tray_icon = AppIndicator3.Indicator.new(
                    "rclone-gui-v3", icon_name, AppIndicator3.IndicatorCategory.SYSTEM_SERVICES)
                self.tray_icon.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
                self.tray_icon.set_title("Rclone GUI v3")
                self.tray_icon.set_menu(self.build_tray_menu())
                self.log("System Tray attivo (AppIndicator3)")
                return
            except Exception as e:
                self.log(f"AppIndicator3 fallito: {e}")

        try:
            self.tray_icon = Gtk.StatusIcon.new_from_icon_name(icon_name)
            self.tray_icon.set_title("Rclone GUI v3")
            self.tray_icon.set_visible(True)
            self.tray_icon.connect("activate", self.on_tray_activate)
            self.tray_icon.connect("popup-menu", self.on_tray_popup)
            self.log("System Tray attivo (Gtk.StatusIcon fallback)")
        except Exception as e:
            self.log(f"Impossible System Tray: {e}")
            self.tray_icon = None

    def build_tray_menu(self):
        menu = Gtk.Menu()
        item_show = Gtk.MenuItem(label="Mostra / Nascondi")
        item_show.connect("activate", lambda _: self.toggle_window())
        menu.append(item_show)
        item_log = Gtk.MenuItem(label="Apri Log")
        item_log.connect("activate", lambda _: self.log_window.show())
        menu.append(item_log)
        sep = Gtk.SeparatorMenuItem()
        menu.append(sep)
        item_quit = Gtk.MenuItem(label="Esci")
        item_quit.connect("activate", lambda _: self.quit_application())
        menu.append(item_quit)
        menu.show_all()
        return menu

    def on_tray_activate(self, _icon):
        self.toggle_window()

    def on_tray_popup(self, _icon, button, activate_time):
        menu = self.build_tray_menu()
        menu.popup(None, None, None, None, button, activate_time)

    def toggle_window(self):
        if self.win.get_visible():
            self.win.hide()
        else:
            self.win.show_all()
            self.win.present()

    def quit_application(self):
        self.quitting = True
        if self.tray_icon:
            if HAVE_APPINDICATOR and hasattr(self.tray_icon, 'set_status'):
                self.tray_icon.set_status(AppIndicator3.IndicatorStatus.PASSIVE)
            elif hasattr(self.tray_icon, 'set_visible'):
                self.tray_icon.set_visible(False)
        self.win.destroy()

    # ---------- UI BUILD ----------
    def build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_border_width(8)
        self.win.add(root)

        root.pack_start(self.build_profiles_bar(), False, False, 0)
        root.pack_start(self.build_paths(), False, False, 0)
        
        top = Gtk.Box(spacing=6)
        top.pack_start(self.build_ops(), False, False, 0)
        top.pack_end(self.build_buttons(), False, False, 0)
        root.pack_start(top, False, False, 0)
        
        root.pack_start(self.build_progress(), False, False, 0)

        nb = Gtk.Notebook()
        for name, builder in (("Opzioni", self.build_opts),
                              ("Parametri", self.build_params),
                              ("Timer", self.build_timer),
                              ("Sequenza", self.build_sequence)):
            nb.append_page(builder(), Gtk.Label(label=name))
        root.pack_start(nb, True, True, 0)
        
        self.on_operation_change()

    # --- Barra Profili (Nuova v3) ---
    def build_profiles_bar(self):
        box = Gtk.Box(spacing=6)
        box.set_border_width(2)
        box.pack_start(label("Profilo", "field-title"), False, False, 0)
        
        self.profile_combo = Gtk.ComboBoxText()
        self.profile_combo.set_hexpand(True)
        self.profile_combo.connect("changed", self.on_profile_changed)
        box.pack_start(self.profile_combo, True, True, 0)

        btn_new = Gtk.Button(label="Nuovo")
        btn_new.connect("clicked", self.create_profile_dialog)
        btn_save = Gtk.Button(label="Salva")
        btn_save.connect("clicked", lambda _b: self.save_active_profile(show_message=True))
        btn_rename = Gtk.Button(label="Rinomina")
        btn_rename.connect("clicked", self.rename_profile_dialog)
        btn_del = Gtk.Button(label="Elimina")
        btn_del.connect("clicked", self.delete_profile)
        btn_exp = Gtk.Button(label="Esporta…")
        btn_exp.connect("clicked", self.export_profiles)
        btn_imp = Gtk.Button(label="Importa…")
        btn_imp.connect("clicked", self.import_profiles)

        for b in (btn_new, btn_save, btn_rename, btn_del, btn_exp, btn_imp):
            box.pack_start(b, False, False, 0)
        return box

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
        for name in ("bisync", "copy", "sync", "move", "copyto", "moveto"):
            rb = Gtk.RadioButton.new_with_label_from_widget(first, name.capitalize())
            if first is None: first = rb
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

        info = Gtk.Box(spacing=10)
        self.elapsed_label = label("Tempo: --", "small")
        self.current_file_label = label("File: —", "small")
        self.current_file_label.set_ellipsize(3)
        self.current_file_label.set_max_width_chars(60)
        self.stats_label = label("Eliminati 0 | Rinominati 0 | Errori 0", "small")
        info.pack_start(self.elapsed_label, False, False, 0)
        info.pack_start(self.current_file_label, True, True, 0)
        info.pack_end(self.stats_label, False, False, 0)
        box.pack_start(info, False, False, 0)
        return box

    def build_opts(self):
        g = Gtk.Grid(column_spacing=16, row_spacing=4)
        g.set_border_width(8)
        specs = (("dry_run", "Dry run (simula)", False),
                 ("verbose", "Output dettagliato (-v)", True),
                 ("no_traverse", "No traverse", False),
                 ("resync", "Resync (1° avvio bisync)", False),
                 ("delete_after", "Elimina cartelle sorgente vuote (move/moveto)", False),
                 ("notify", "Notifica a fine", True),
                 ("skip_newer", "Salta file più recenti in destinazione", True))
        self.checks = {}
        for k, (key, text, default) in enumerate(specs):
            cb = Gtk.CheckButton(label=text)
            cb.set_active(default)
            self.checks[key] = cb
            g.attach(cb, k % 3, k // 3, 1, 1)
        cb = Gtk.CheckButton(label="Crea sottocartella con nome sorgente (cartelle)")
        cb.set_active(True)
        self.checks["auto_folder"] = cb
        g.attach(cb, 0, 3, 3, 1)
        return g

    def build_params(self):
        g = Gtk.Grid(column_spacing=6, row_spacing=4)
        g.set_border_width(8)
        self.bandwidth_entry = Gtk.Entry()
        self.bandwidth_entry.set_width_chars(8)
        self.bandwidth_entry.set_tooltip_text("Es. 1M, 500k, off")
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
        g.attach(label("Extra args", "small", xalign=1.0), 0, 1, 1, 1)
        self.extra_entry = Gtk.Entry()
        self.extra_entry.set_hexpand(True)
        self.extra_entry.set_tooltip_text("Argomenti extra rclone (es. --exclude '*.tmp' --drive-chunk-size 64M)")
        g.attach(self.extra_entry, 1, 1, 7, 1)
        return g

    def build_timer(self):
        box = Gtk.Box(spacing=6)
        box.set_border_width(8)
        self.timer_check = Gtk.CheckButton(label="Esecuzione automatica (Scheduler)")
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

    # --- Tab Sequenza (da v1) ---
    def build_sequence(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        box.pack_start(label("Spunta i profili da eseguire in sequenza (manuale):", "small"), False, False, 0)
        self.seq_store = Gtk.ListStore(bool, str, str) # active, uuid, name
        self.seq_tree = Gtk.TreeView(model=self.seq_store)
        self.seq_tree.set_headers_visible(False)
        tog = Gtk.CellRendererToggle()
        tog.connect("toggled", self.on_seq_toggled)
        self.seq_tree.append_column(Gtk.TreeViewColumn("Esegui", tog, active=0))
        self.seq_tree.append_column(Gtk.TreeViewColumn("Profilo", Gtk.CellRendererText(), text=2))
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.set_min_content_height(120)
        sw.add(self.seq_tree)
        box.pack_start(sw, True, True, 0)

        bar = Gtk.Box(spacing=6)
        up = Gtk.Button(label="▲ Su")
        up.connect("clicked", lambda _b: self.seq_move(-1))
        down = Gtk.Button(label="▼ Giù")
        down.connect("clicked", lambda _b: self.seq_move(1))
        self.seq_confirm_check = Gtk.CheckButton(label="Chiedi conferma prima di ogni passo")
        self.seq_confirm_check.connect("toggled", lambda _c: self.save_profiles())
        run = Gtk.Button(label="▶ Avvia Sequenza")
        run.connect("clicked", lambda _b: self.start_sequence())
        bar.pack_start(up, False, False, 0)
        bar.pack_start(down, False, False, 0)
        bar.pack_start(self.seq_confirm_check, False, False, 8)
        bar.pack_end(run, False, False, 0)
        box.pack_start(bar, False, False, 0)
        return box

    # ---------- PROFILE MANAGEMENT (v3 Logic) ----------
    def get_profile_name(self, pid: str) -> str:
        return self.profiles.get(pid, {}).get("name", pid[:8])

    def get_profile_settings(self, pid: str) -> Dict:
        return self.profiles.get(pid, {}).get("settings", {})

    def get_default_settings(self) -> Dict:
        return {
            "source": "", "dest": "", "operation": "bisync",
            "auto_folder": True, "verbose": True, "no_traverse": False,
            "resync": False, "delete_after": False, "notify": True,
            "bandwidth": "", "transfers": "4", "checkers": "8", "buffer": "16M",
            "extra_args": "", "timer_value": "30", "timer_unit": "minuti", "timer_enabled": False,
            "dry_run": False
        }

    def profiles_payload(self) -> Dict:
        return {
            "version": 3,
            "active_profile": self.active_profile_id,
            "profiles": {pid: {
                "name": p.get("name", "Senza nome"),
                "settings": p.get("settings", {}),
                "timer_enabled": p.get("timer_enabled", False),
                "next_run_at": p.get("next_run_at"),
                "sequence": p.get("sequence", [])
            } for pid, p in self.profiles.items()}
        }

    def save_profiles(self):
        if not getattr(self, "_persist_ready", False):
            return
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = PROFILES_FILE_V3 + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.profiles_payload(), f, ensure_ascii=False, indent=2)
            os.replace(tmp, PROFILES_FILE_V3)
        except Exception as e:
            self.log(f"Impossibile salvare profili v3: {e}")

    def load_profiles_v3(self):
        # 1. Prova v3
        data = self._try_load_json(PROFILES_FILE_V3)
        if data and data.get("version") == 3 and isinstance(data.get("profiles"), dict):
            self.profiles = data["profiles"]
            self.active_profile_id = data.get("active_profile")
            if self.active_profile_id not in self.profiles:
                self.active_profile_id = next(iter(self.profiles)) if self.profiles else None
            self.log(f"Caricato formato v3 ({len(self.profiles)} profili)")
        else:
            # 2. Migrazione v2 (profiles.json)
            data = self._try_load_json(PROFILES_FILE_LEGACY)
            if data and isinstance(data.get("profiles"), dict):
                self.log("Migrazione da v2 (profiles.json)...")
                self.profiles = {}
                for pid, p in data["profiles"].items():
                    self.profiles[pid] = {
                        "name": p.get("name", pid[:8]),
                        "settings": p.get("settings", {}),
                        "timer_enabled": p.get("settings", {}).get("timer_enabled", False),
                        "next_run_at": p.get("next_run_at"),
                        "sequence": []
                    }
                self.active_profile_id = data.get("active_profile")
                self.save_profiles() # Salva subito in v3
            else:
                # 3. Migrazione v1 (config.json)
                legacy = self._try_load_json(CONFIG_FILE_LEGACY)
                if legacy and isinstance(legacy, dict):
                    self.log("Migrazione da v1 (config.json)...")
                    pid = uuid.uuid4().hex[:12]
                    self.profiles = {pid: {
                        "name": "Profilo predefinito (v1)",
                        "settings": legacy,
                        "timer_enabled": False,
                        "next_run_at": None,
                        "sequence": []
                    }}
                    self.active_profile_id = pid
                    self.save_profiles()
                else:
                    # 4. Nuovo profilo vuoto
                    self.log("Nessuna configurazione trovata. Creazione profilo default.")
                    pid = uuid.uuid4().hex[:12]
                    self.profiles = {pid: {
                        "name": "Profilo 1",
                        "settings": self.get_default_settings(),
                        "timer_enabled": False,
                        "next_run_at": None,
                        "sequence": []
                    }}
                    self.active_profile_id = pid
                    self.save_profiles()

        # Assicura campi mancanti e carica UI
        for pid, p in self.profiles.items():
            p.setdefault("settings", self.get_default_settings())
            p.setdefault("timer_enabled", False)
            p.setdefault("next_run_at", None)
            p.setdefault("sequence", [])
        
        self._loading_profile = True
        try:
            self.refresh_profile_combo()
            self.refresh_sequence_store()
            if self.active_profile_id:
                self.apply_settings(self.get_profile_settings(self.active_profile_id))
                self.update_profile_countdown()
        finally:
            self._loading_profile = False
        
        self.on_operation_change()
        self.ensure_profile_scheduler()

    def _try_load_json(self, path: str) -> Optional[Dict]:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except Exception as e:
            self.log(f"Errore lettura {path}: {e}")
            return None

    def refresh_profile_combo(self, select_id: Optional[str] = None):
        if not hasattr(self, "profile_combo"): return
        self.profile_combo.remove_all()
        # Ordina per nome
        sorted_pids = sorted(self.profiles.keys(), key=lambda k: self.profiles[k].get("name", "").lower())
        for pid in sorted_pids:
            self.profile_combo.append(pid, self.profiles[pid].get("name", pid))
        
        target = select_id or self.active_profile_id
        if target in self.profiles:
            self.profile_combo.set_active_id(target)

    def on_profile_changed(self, combo):
        if self._loading_profile: return
        pid = combo.get_active_id()
        if not pid or pid not in self.profiles: return
        
        # Salva impostazioni correnti nel profilo vecchio
        if self.active_profile_id and self.active_profile_id in self.profiles:
            self.profiles[self.active_profile_id]["settings"] = self.collect_settings()
        
        self.active_profile_id = pid
        self._loading_profile = True
        try:
            self.apply_settings(self.get_profile_settings(pid))
            self.refresh_sequence_store() # La sequenza è per-profilo
            self.on_operation_change()
            self.update_profile_countdown()
        finally:
            self._loading_profile = False
        
        self.save_profiles()
        self.log(f"Profilo caricato: {self.get_profile_name(pid)}")

    def create_profile_dialog(self, *_):
        name = ask_text(self.win, "Nuovo Profilo", "Nome del profilo:", "Nuovo Profilo")
        if not name: return
        if any(p.get("name", "").casefold() == name.casefold() for p in self.profiles.values()):
            message(self.win, Gtk.MessageType.WARNING, "Nome duplicato", "Esiste già un profilo con questo nome.")
            return
        
        # Clona impostazioni attuali come base
        base_settings = self.collect_settings() if self.active_profile_id else self.get_default_settings()
        
        pid = uuid.uuid4().hex[:12]
        self.profiles[pid] = {
            "name": name, "settings": base_settings,
            "timer_enabled": False, "next_run_at": None, "sequence": []
        }
        self.active_profile_id = pid
        self.save_profiles()
        self.refresh_profile_combo(pid)
        self.log(f"Creato profilo: {name}")

    def rename_profile_dialog(self, *_):
        if not self.active_profile_id: return
        old = self.get_profile_name(self.active_profile_id)
        name = ask_text(self.win, "Rinomina Profilo", "Nuovo nome:", old)
        if not name or name == old: return
        if any(p.get("name", "").casefold() == name.casefold() for pid, p in self.profiles.items() if pid != self.active_profile_id):
            message(self.win, Gtk.MessageType.WARNING, "Nome duplicato", "Esiste già un profilo con questo nome.")
            return
        self.profiles[self.active_profile_id]["name"] = name
        self.save_profiles()
        self.refresh_profile_combo(self.active_profile_id)
        self.log(f"Profilo rinominato: {name}")

    def save_active_profile(self, show_message=False):
        if not self.active_profile_id or self.active_profile_id not in self.profiles: return
        self.profiles[self.active_profile_id]["settings"] = self.collect_settings()
        self.save_profiles()
        if show_message:
            self.log(f"Profilo salvato: {self.get_profile_name(self.active_profile_id)}")
            message(self.win, Gtk.MessageType.INFO, "Profilo salvato", "Impostazioni aggiornate.")

    def delete_profile(self, *_):
        if len(self.profiles) <= 1:
            message(self.win, Gtk.MessageType.WARNING, "Non consentito", "Deve rimanere almeno un profilo.")
            return
        pid = self.active_profile_id
        name = self.get_profile_name(pid)
        if not ask_yes_no(self.win, "Eliminare profilo?", f"Eliminare '{name}'? L'operazione è irreversibile."): return
        
        del self.profiles[pid]
        self.active_profile_id = next(iter(self.profiles))
        self.save_profiles()
        self._loading_profile = True
        try:
            self.refresh_profile_combo()
            self.apply_settings(self.get_profile_settings(self.active_profile_id))
            self.refresh_sequence_store()
            self.on_operation_change()
        finally:
            self._loading_profile = False
        self.update_profile_countdown()
        self.log(f"Profilo eliminato: {name}")

    def export_profiles(self, *_):
        path = choose_save(self.win, "Esporta Profili v3", "rclone_gui_v3_profiles.json")
        if not path: return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.profiles_payload(), f, ensure_ascii=False, indent=2)
            message(self.win, Gtk.MessageType.INFO, "Esportazione", f"Profili salvati in:\n{path}")
        except Exception as e:
            message(self.win, Gtk.MessageType.ERROR, "Errore", f"Impossibile esportare: {e}")

    def import_profiles(self, *_):
        path = choose_file(self.win, "Importa Profili (JSON v3 o v2/v1)")
        if not path: return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            message(self.win, Gtk.MessageType.ERROR, "Errore", f"File non valido: {e}")
            return

        imported = 0
        # Supporta v3, v2, v1 (dict piatto)
        profiles_data = {}
        if data.get("version") == 3 and isinstance(data.get("profiles"), dict):
            profiles_data = data["profiles"]
        elif isinstance(data.get("profili"), dict): # v1 export
            profiles_data = {uuid.uuid4().hex[:12]: {"name": k, "settings": v, "timer_enabled": False, "next_run_at": None, "sequence": []} for k, v in data["profili"].items()}
        elif isinstance(data.get("profiles"), dict): # v2
            profiles_data = {pid: {"name": p.get("name", pid), "settings": p.get("settings", {}), "timer_enabled": p.get("settings",{}).get("timer_enabled", False), "next_run_at": p.get("next_run_at"), "sequence": []} for pid, p in data["profiles"].items()}

        for pid, p in profiles_data.items():
            new_pid = pid if pid not in self.profiles else uuid.uuid4().hex[:12]
            # Evita duplicati nome
            base_name = p.get("name", "Importato")
            name = base_name
            i = 1
            while any(x.get("name") == name for x in self.profiles.values()):
                name = f"{base_name} ({i})"
                i += 1
            p["name"] = name
            p.setdefault("settings", self.get_default_settings())
            p.setdefault("timer_enabled", False)
            p.setdefault("next_run_at", None)
            p.setdefault("sequence", [])
            self.profiles[new_pid] = p
            imported += 1
        
        self.save_profiles()
        self.refresh_profile_combo()
        self.log(f"Importati {imported} profili da {path}")
        message(self.win, Gtk.MessageType.INFO, "Importazione", f"Importati {imported} profili.")

    # --- Sequence Store (Per Profilo) ---
    def refresh_sequence_store(self):
        self.seq_store.clear()
        if not self.active_profile_id: return
        seq = self.profiles[self.active_profile_id].get("sequence", [])
        # seq è lista di uuid
        for suid in seq:
            if suid in self.profiles:
                self.seq_store.append([True, suid, self.profiles[suid].get("name", suid)])
        # Aggiungi gli altri non in sequenza
        for pid, p in self.profiles.items():
            if pid not in seq:
                self.seq_store.append([False, pid, p.get("name", pid)])

    def on_seq_toggled(self, _cell, path):
        self.seq_store[path][0] = not self.seq_store[path][0]
        self.save_sequence_from_store()

    def seq_move(self, delta):
        model, it = self.seq_tree.get_selection().get_selected()
        if it is None: return
        idx = model.get_path(it).get_indices()[0]
        j = idx + delta
        if j < 0 or j >= len(model): return
        model.swap(it, model.get_iter(j))
        self.save_sequence_from_store()

    def save_sequence_from_store(self):
        if not self.active_profile_id: return
        seq = [row[1] for row in self.seq_store if row[0]]
        self.profiles[self.active_profile_id]["sequence"] = seq
        self.save_profiles()

    def start_sequence(self):
        if self.is_running or self.seq_active:
            self.log("Trasferimento o sequenza già in corso")
            return
        names = [row[1] for row in self.seq_store if row[0]]
        if not names:
            message(self.win, Gtk.MessageType.INFO, "Sequenza", "Spunta almeno un profilo.")
            return
        self.seq_active = True
        self.seq_queue = names
        self.seq_total = len(names)
        self.log("=" * 40)
        self.log(f"Sequenza manuale avviata: {' → '.join(self.get_profile_name(n) for n in names)}")
        self.seq_run_next()

    def seq_abort(self, msg):
        self.seq_active = False
        self.seq_queue = []
        self.log(msg)
        self.status_label.set_text("■ " + msg)

    def seq_run_next(self):
        if not self.seq_active: return False
        if not self.seq_queue:
            self.seq_active = False
            self.status_label.set_text("✔ Sequenza manuale terminata")
            self.log("Sequenza manuale terminata")
            return False
        pid = self.seq_queue.pop(0)
        pos = self.seq_total - len(self.seq_queue)
        if self.seq_confirm_check.get_active():
            d = Gtk.MessageDialog(transient_for=self.win, modal=True,
                                  message_type=Gtk.MessageType.QUESTION,
                                  text=f"Passo {pos}/{self.seq_total}: {self.get_profile_name(pid)}")
            d.format_secondary_text("Avviare questo passo?")
            d.add_buttons("Interrompi", Gtk.ResponseType.CANCEL, "Salta", Gtk.ResponseType.REJECT, "Avvia", Gtk.ResponseType.OK)
            r = d.run(); d.destroy()
            if r == Gtk.ResponseType.REJECT:
                self.log(f"Passo saltato: {self.get_profile_name(pid)}")
                return self.seq_run_next()
            if r != Gtk.ResponseType.OK:
                self.seq_abort("Sequenza interrotta")
                return False
        
        if pid not in self.profiles:
            self.seq_abort(f"Profilo {pid} non trovato")
            return False
            
        self.profile_combo.set_active_id(pid) # Questo triggera on_profile_changed -> apply_settings
        # Nota: on_profile_changed lancia save_profiles e logga. 
        # Dobbiamo aspettare che l'UI sia pronta e poi lanciare start_transfer.
        # Usiamo idle_add per dare tempo al combo di processare.
        GLib.idle_add(self._seq_launch_transfer, pid, pos)
        return False

    def _seq_launch_transfer(self, pid, pos):
        if not self.is_running:
            self.log(f"Sequenza {pos}/{self.seq_total}: {self.get_profile_name(pid)}")
            self.start_transfer()
            if not self.is_running:
                self.seq_abort(f"Sequenza interrotta al passo {self.get_profile_name(pid)}")
                return False
            self.status_label.set_text(f"Sequenza {pos}/{self.seq_total}: {self.get_profile_name(pid)} - in corso...")
        return False

    # ---------- SETTINGS COLLECT / APPLY ----------
    def operation(self):
        for name, rb in self.op_radios.items():
            if rb.get_active(): return name
        return "bisync"

    def chk(self, key):
        return self.checks[key].get_active()

    def get_sources(self):
        return [x.strip() for x in self.source_entry.get_text().split(";") if x.strip()]

    def get_dests(self):
        return [x.strip() for x in self.dest_entry.get_text().split(";") if x.strip()]

    def timer_unit(self):
        return self.timer_combo.get_active_id() or "minuti"

    def is_single_file_op(self):
        return self.operation() in ("copyto", "moveto")

    def collect_settings(self) -> Dict:
        return {
            "source": self.source_entry.get_text(), "dest": self.dest_entry.get_text(),
            "operation": self.operation(),
            "auto_folder": self.chk("auto_folder"), "verbose": self.chk("verbose"),
            "no_traverse": self.chk("no_traverse"), "resync": self.chk("resync"),
            "delete_after": self.chk("delete_after"), "notify": self.chk("notify"),
            "dry_run": self.chk("dry_run"), "skip_newer": self.chk("skip_newer"),
            "bandwidth": self.bandwidth_entry.get_text(),
            "transfers": str(self.transfers_spin.get_value_as_int()),
            "checkers": str(self.checkers_spin.get_value_as_int()),
            "buffer": self.buffer_entry.get_text(), "extra_args": self.extra_entry.get_text(),
            "timer_value": str(self.timer_spin.get_value_as_int()),
            "timer_unit": self.timer_unit(),
        }

    def apply_settings(self, data: Dict):
        entries = {"source": self.source_entry, "dest": self.dest_entry,
                   "bandwidth": self.bandwidth_entry, "buffer": self.buffer_entry,
                   "extra_args": self.extra_entry}
        for key, widget in entries.items():
            if isinstance(data.get(key), str):
                widget.set_text(data[key])
        if data.get("operation") in self.op_radios:
            self.op_radios[data["operation"]].set_active(True)
        for key in ("auto_folder", "verbose", "no_traverse", "resync", "delete_after", "notify", "dry_run"):
            if isinstance(data.get(key), bool):
                self.checks[key].set_active(data[key])
        # profili salvati prima di questa opzione: attiva
        self.checks["skip_newer"].set_active(data.get("skip_newer", True) is not False)
        spins = (("transfers", self.transfers_spin), ("checkers", self.checkers_spin),
                 ("timer_value", self.timer_spin))
        for key, spin in spins:
            v = data.get(key)
            if isinstance(v, (str, int)) and str(v).isdigit() and int(v) > 0:
                spin.set_value(int(v))
        if data.get("timer_unit") in ("minuti", "ore", "giorni"):
            self.timer_combo.set_active_id(data["timer_unit"])
        # Timer enabled viene gestito da on_timer_toggle / load

    # ---------- PERSISTENZA CONFIG GENERALE (Finestra chiusa) ----------
    def connect_persist_signals(self):
        for w in (self.source_entry, self.dest_entry, self.bandwidth_entry,
                  self.buffer_entry, self.extra_entry):
            w.connect("changed", self.schedule_save)
        for key in ("auto_folder", "verbose", "no_traverse", "resync", "delete_after", "notify", "dry_run", "skip_newer"):
            self.checks[key].connect("toggled", self.schedule_save)
        for spin in (self.transfers_spin, self.checkers_spin, self.timer_spin):
            spin.connect("value-changed", self.schedule_save)
        self.timer_combo.connect("changed", self.schedule_save)

    def schedule_save(self, *_):
        if self._save_source is not None:
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(500, self._save_cb)

    def _save_cb(self):
        self._save_source = None
        # Salva nel profilo attivo
        if self.active_profile_id and self.active_profile_id in self.profiles:
            self.profiles[self.active_profile_id]["settings"] = self.collect_settings()
        self.save_profiles()

    # ---------- CLOSE / FOCUS ----------
    def on_close(self, *_):
        if self.quitting: return False
        if self._save_source is not None:
            GLib.source_remove(self._save_source); self._save_source = None
        self._save_cb() # Forza salvataggio
        if not self.tray_icon or (os.environ.get("WAYLAND_DISPLAY") and not HAVE_APPINDICATOR):
            self.quitting = True; return False
        self.win.hide()
        return True

    def on_destroy(self, *_):
        if not self.quitting: self.win.hide(); return True
        Gtk.main_quit()

    def on_focus(self, *_):
        self.win.set_urgency_hint(False)
        return False

    # ---------- BROWSE / PATH HELPERS (Robusti da v1) ----------
    @staticmethod
    def is_remote(path: str) -> bool:
        p = (path or "").strip()
        if not p or p.startswith(("/", ".", "~")): return False
        return bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]*:", p))

    def source_basename(self, source: str) -> str:
        clean = (source or "").strip().rstrip("/")
        if self.is_remote(clean):
            clean = clean.split(":", 1)[1]
        return clean.rsplit("/", 1)[-1]

    def path_kind(self, path: str) -> Optional[str]:
        p = (path or "").strip()
        if not p: return None
        if p not in self._kind_cache:
            self._kind_cache[p] = self._probe_kind(p)
        return self._kind_cache[p]

    def _probe_kind(self, p: str) -> Optional[str]:
        if not self.is_remote(p):
            q = os.path.expanduser(p)
            if os.path.isdir(q): return "dir"
            if os.path.isfile(q): return "file"
            return None
        remote, _, sub = p.partition(":")
        sub = sub.strip("/")
        if not sub: return "dir"
        parent, _, name = sub.rpartition("/")
        try:
            r = subprocess.run(["rclone", "lsf", "--max-depth", "1", remote + ":" + parent],
                               capture_output=True, text=True, timeout=30)
        except Exception as e:
            self.log(f"Verifica percorso non riuscita ({p}): {e}")
            return None
        if r.returncode != 0: return None
        entries = r.stdout.splitlines()
        if name + "/" in entries: return "dir"
        if name in entries: return "file"
        return None

    def browse_source(self):
        if self.is_single_file_op():
            folder = choose_file(self.win, "Seleziona file sorgente")
        else:
            folder = choose_folder(self.win, "Seleziona sorgente")
        if folder:
            self.source_entry.set_text(folder)
            self.log(f"Sorgente: {folder}")

    def browse_dest(self):
        if self.is_single_file_op():
            srcs = self.get_sources()
            base = self.source_basename(srcs[0]) if srcs else ""
            path = choose_save(self.win, "Destinazione: cartella e nome file", base or "file")
            if path:
                self.dest_entry.set_text(path)
                self.checks["auto_folder"].set_active(False)
                self.log(f"Destinazione (file completo): {path}")
            return
        folder = choose_folder(self.win, "Seleziona destinazione root")
        if folder:
            self.dest_entry.set_text(folder)
            self.log(f"Destinazione: {folder}")

    def pick_remote(self, title, want_file=False):
        b = RemoteBrowser(self.win, title, self.log)
        b.file_mode = want_file
        if want_file:
            b.dialog.set_title(f"Cloud - {title}: clicca il FILE e premi Seleziona")
        return b.run()

    def browse_remote_into(self, entry, title):
        want_file = (entry is self.dest_entry and self.is_single_file_op())
        path = self.pick_remote(title, want_file=want_file)
        if not path: return
        if entry is self.dest_entry and self.is_single_file_op() and not want_file:
            self.checks["auto_folder"].set_active(True)
            self.log("Destinazione cloud = cartella: il nome del file sorgente verrà aggiunto automaticamente")
        entry.set_text(path)

    def add_source_menu(self, btn): self.popup_add_menu(btn, self.add_source)
    def add_dest_menu(self, btn): self.popup_add_menu(btn, self.add_dest)

    def popup_add_menu(self, btn, handler):
        menu = Gtk.Menu()
        is_single = self.is_single_file_op()
        if is_single:
            texts = (("File locale...", "local_file"), ("File cloud...", "cloud_file"))
        elif handler == self.add_source and self.operation() in ("copy", "move"):
            texts = (("Cartella locale...", "local_dir"), ("File locale...", "local_file"),
                     ("Cartella cloud...", "cloud_dir"), ("File cloud...", "cloud_file"))
        else:
            texts = (("Cartella locale...", "local_dir"), ("Cartella cloud...", "cloud_dir"))
        for text, kind in texts:
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _i, k=kind: handler(k))
            menu.append(item)
        menu.show_all()
        self._menu = menu
        menu.popup_at_widget(btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def add_source(self, kind):
        want_file = kind.endswith("_file") or self.is_single_file_op()
        if kind.startswith("local"):
            path = (choose_file(self.win, "Aggiungi file sorgente") if want_file
                    else choose_folder(self.win, "Aggiungi cartella sorgente"))
        else:
            path = self.pick_remote("Sorgente (aggiungi)", want_file=want_file)
        if not path: return
        cur = self.source_entry.get_text().strip()
        self.source_entry.set_text(f"{cur}; {path}" if cur else path)
        self.log(f"Sorgente aggiunta: {path}")

    def add_dest(self, kind):
        if self.is_single_file_op():
            if kind.startswith("local"): self.browse_dest()
            else: self.browse_remote_into(self.dest_entry, "Destinazione")
            return
        folder = (choose_folder(self.win, "Aggiungi destinazione") if kind.startswith("local")
                  else self.pick_remote("Destinazione (aggiungi)"))
        if not folder: return
        cur = self.dest_entry.get_text().strip()
        self.dest_entry.set_text(f"{cur}; {folder}" if cur else folder)
        self.log(f"Destinazione aggiunta: {folder}")

    def get_actual_dest(self, source=None, dest=None):
        if source is None:
            srcs = self.get_sources(); source = srcs[0] if srcs else ""
        if dest is None:
            dests = self.get_dests(); dest = dests[0] if dests else ""
        source, dest = source.strip(), dest.strip()
        if not source or not dest: return dest
        base = self.source_basename(source)

        if self.is_single_file_op():
            if not base: raise ValueError("Sorgente non valida: serve il percorso di un file")
            if dest.endswith("/") or self.chk("auto_folder"):
                if not dest.endswith("/") and self.source_basename(dest) == base: return dest
                new_dest = dest.rstrip("/") + "/" + base
                self.log(f"Destinazione file: {new_dest}"); return new_dest
            if self.path_kind(dest) == "dir":
                new_dest = dest.rstrip("/") + "/" + base
                self.log("Destinazione = cartella, aggiungo il nome del file: " + new_dest); return new_dest
            return dest

        if self.path_kind(source) == "file":
            self.log(f"File singolo -> {dest} (nessuna sottocartella)"); return dest.rstrip("/") or dest
        if self.chk("auto_folder") and base:
            new_dest = dest.rstrip("/") + "/" + base
            self.log(f"Destinazione automatica: {new_dest}"); return new_dest
        return dest

    def create_destination_folders(self, dest):
        if not dest: return True
        try:
            if self.is_remote(dest):
                cmd = ["rclone", "mkdir", dest]
                self.log(f"Creazione cartella remoto: {' '.join(cmd)}")
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if result.returncode == 0: self.log(f"Cartella remoto pronta: {dest}")
                else: self.log(f"Errore creazione cartella: {result.stderr}")
            else:
                self.log(f"Creazione cartella locale: {dest}")
                os.makedirs(os.path.expanduser(dest), exist_ok=True)
                self.log(f"Cartella locale pronta: {dest}")
        except Exception as e:
            self.log(f"Errore creazione cartelle: {e}")
        return True

    # ---------- OPERATION CHANGE ----------
    def on_radio_toggled(self, rb):
        if not rb.get_active(): return
        if self.is_single_file_op() and not self.chk("auto_folder"):
            self.checks["auto_folder"].set_active(True)
            self.log("copyto/moveto: destinazione = cartella + nome file. Togli spunta solo se scrivi percorso completo file.")
        self.on_operation_change()
        if self._persist_ready: self.schedule_save()

    def on_operation_change(self):
        op = self.operation()
        is_bisync = op == "bisync"
        is_single = self.is_single_file_op()
        is_move = op in ("move", "moveto")
        self.checks["resync"].set_sensitive(is_bisync)
        self.checks["delete_after"].set_sensitive(is_move)
        self.checks["skip_newer"].set_sensitive(op in ("copy", "copyto", "move", "moveto"))
        af = self.checks["auto_folder"]
        af.set_sensitive(not is_single)
        af.set_label("Destinazione = cartella (aggiungi nome file)" if is_single
                     else "Crea sottocartella con nome sorgente (solo cartelle)")
        if is_single: self.checks["delete_after"].set_active(False)
        if not is_bisync: self.checks["resync"].set_active(False)

    # ---------- TIMER / SCHEDULER (v2 Logic) ----------
    def on_timer_toggle(self, *_):
        on = self.timer_check.get_active()
        self.timer_spin.set_sensitive(on)
        self.timer_combo.set_sensitive(on)
        if self._loading_profile: return
        
        if self.active_profile_id and self.active_profile_id in self.profiles:
            prof = self.profiles[self.active_profile_id]
            prof["timer_enabled"] = on
            if on:
                prof["next_run_at"] = time.time() + self._interval_seconds(self.collect_settings())
                self.log("Scheduler abilitato per questo profilo")
            else:
                prof.pop("next_run_at", None)
                self.log("Scheduler disabilitato per questo profilo")
            self.save_profiles()
            self.update_profile_countdown()
            self.ensure_profile_scheduler()

    def _interval_seconds(self, settings: Dict) -> int:
        try: value = max(1, int(settings.get("timer_value", "30")))
        except: value = 30
        unit = settings.get("timer_unit", "minuti")
        return value * {"minuti": 60, "ore": 3600, "giorni": 86400}.get(unit, 60)

    def ensure_profile_scheduler(self):
        any_enabled = any(p.get("timer_enabled", False) for p in self.profiles.values())
        if any_enabled and self.profile_scheduler_source is None:
            self.profile_scheduler_source = GLib.timeout_add_seconds(5, self.profile_scheduler_tick)
        elif not any_enabled and self.profile_scheduler_source is not None:
            GLib.source_remove(self.profile_scheduler_source)
            self.profile_scheduler_source = None

    def profile_scheduler_tick(self):
        now = time.time()
        due = []
        for pid, profile in self.profiles.items():
            if not profile.get("timer_enabled", False): continue
            run_at = profile.get("next_run_at")
            if run_at is None:
                profile["next_run_at"] = now; run_at = now
            if float(run_at) <= now:
                due.append((float(run_at), pid))
        
        if due and not self.is_running and not self.seq_active:
            due.sort()
            _when, pid = due[0]
            profile = self.profiles[pid]
            interval = self._interval_seconds(profile.get("settings", {}))
            profile["next_run_at"] = now + interval # Aggiorna SUBITO per evitare race
            
            op = profile.get("settings", {}).get("operation", "copy")
            if op in ("sync", "move", "moveto"):
                self.log(f"Scheduler: '{profile.get('name', pid)}' ({op}) bloccato (operazione distruttiva). Eseguire manualmente.")
            else:
                self.log(f"Scheduler: Avvio automatico '{profile.get('name', pid)}'")
                if pid != self.active_profile_id:
                    self.profile_combo.set_active_id(pid) # Triggera cambio profilo + start_transfer via idle?
                    # Nota: on_profile_changed fa apply_settings. start_transfer va lanciato DOPO.
                    # Usiamo una flag o idle_add per lanciare start_transfer dopo lo switch.
                    self._pending_scheduler_start = pid
                else:
                    self.start_transfer()
            self.save_profiles()
        elif due and (self.is_running or self.seq_active):
            for _when, pid in due:
                self.profiles[pid]["next_run_at"] = now + 60 # Riprova tra 1 min
            self.save_profiles()
        
        self.update_profile_countdown()
        return True

    # Flag per gestire avvio post-switch profilo da scheduler
    _pending_scheduler_start = None

    def on_profile_changed(self, combo): # Override per gestire _pending_scheduler_start
        if self._loading_profile: return
        pid = combo.get_active_id()
        if not pid or pid not in self.profiles: return
        
        if self.active_profile_id and self.active_profile_id in self.profiles:
            self.profiles[self.active_profile_id]["settings"] = self.collect_settings()
        
        self.active_profile_id = pid
        self._loading_profile = True
        try:
            self.apply_settings(self.get_profile_settings(pid))
            self.refresh_sequence_store()
            self.on_operation_change()
            self.update_profile_countdown()
        finally:
            self._loading_profile = False
        
        self.save_profiles()
        self.log(f"Profilo caricato: {self.get_profile_name(pid)}")
        
        # Se lo switch era richiesto dallo scheduler
        if getattr(self, '_pending_scheduler_start', None) == pid:
            self._pending_scheduler_start = None
            GLib.idle_add(self.start_transfer)

    def update_profile_countdown(self):
        profile = self.profiles.get(self.active_profile_id) if self.active_profile_id else None
        if not profile or not profile.get("timer_enabled", False):
            self.next_run_time = None
            self.timer_countdown.set_text("Disabilitato")
            if self.timer_source:
                GLib.source_remove(self.timer_source)
                self.timer_source = None
            return
        self.next_run_time = profile.get("next_run_at", time.time())
        self.show_countdown()
        if self.timer_source is None:
            self.timer_source = GLib.timeout_add(1000, self.update_countdown)

    def update_countdown(self):
        self.update_profile_countdown()
        return self.timer_source is not None

    def show_countdown(self):
        remaining = max(0, (self.next_run_time or time.time()) - time.time())
        h, m, s = int(remaining // 3600), int((remaining % 3600) // 60), int(remaining % 60)
        if h > 0: text = f"{h}h {m}m {s}s"
        elif m > 0: text = f"{m}m {s}s"
        else: text = f"{s}s"
        self.timer_countdown.set_text("Prossimo avvio tra " + text)

    # ---------- RCLONE CMD / TEST ----------
    def open_config(self):
        for term, args in TERMINALS:
            exe = shutil.which(term)
            if not exe: continue
            try:
                subprocess.Popen([exe] + args, start_new_session=True)
                self.log(f"Terminale config: {term}"); return
            except Exception as e: self.log(f"{term} fallito: {e}")
        message(self.win, Gtk.MessageType.WARNING, "Errore", "Nessun terminale trovato.\nInstalla lxterminal, gnome-terminal, ecc.")

    def test_rclone(self):
        self.log("=" * 50); self.log("TEST RCLONE")
        def work():
            out = []; path = shutil.which("rclone")
            if not path: return out + ["✖ rclone NON trovato"], "rclone non installato"
            out.append(f"✔ rclone: {path}")
            out.append(f"✔ Arch: {platform.machine()} - Py {platform.python_version()}")
            try:
                r = subprocess.run(["rclone", "version"], capture_output=True, text=True, timeout=5)
                if r.returncode == 0: out.append(f"✔ Versione: {r.stdout.splitlines()[0]}")
            except Exception as e: out.append(f"✖ Errore versione: {e}")
            cfg = os.path.expanduser("~/.config/rclone/rclone.conf")
            out.append(f"✔ Config: {cfg}" if os.path.exists(cfg) else "⚠ Config non trovato")
            try:
                r = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=10)
                if r.returncode == 0 and r.stdout.strip(): out += [f"   • {x}" for x in r.stdout.strip().split("\n")]
                else: out.append("⚠ Nessun remoto")
            except Exception as e: out.append(f"✖ Errore: {e}")
            return out, None
        def done(res):
            if isinstance(res, Exception): self.log(f"Errore: {res}"); message(self.win, Gtk.MessageType.ERROR, "Errore", str(res)); return
            lines, err = res
            for ln in lines: self.log(ln)
            self.log("=" * 50)
            if err: message(self.win, Gtk.MessageType.ERROR, "Errore", err)
            else: message(self.win, Gtk.MessageType.INFO, "Test", "Test completato. Vedi log.")
        run_async(work, done)

    def log(self, msg):
        if threading.current_thread() is threading.main_thread(): self.log_window.log(msg)
        else: ui(self.log_window.log, msg)

    # ---------- COMMAND BUILD ----------
    def build_command(self, source, dest_root=None):
        op = self.operation()
        source = source.strip()
        dest = self.get_actual_dest(source, dest_root)
        if not source or not dest: raise ValueError("Sorgente e destinazione obbligatorie")
        is_file = self.path_kind(source) == "file"
        if is_file and op in ("sync", "bisync"): raise ValueError(f"'{source}' è un file: sync/bisync accettano solo cartelle")
        if (is_file and op in ("copy", "move") and not dest.endswith("/")
                and self.source_basename(dest) == self.source_basename(source)
                and self.path_kind(dest) != "dir"):
            op = "copyto" if op == "copy" else "moveto"
            self.log(f"Destinazione = percorso file: uso {op}")
        single = is_file or op in ("copyto", "moveto")

        cmd = ["rclone", op, source, dest]
        bw = self.bandwidth_entry.get_text().strip()
        if bw: cmd.extend(["--bwlimit", bw])
        if not single:
            cmd.extend(["--transfers", str(self.transfers_spin.get_value_as_int())])
            cmd.extend(["--checkers", str(self.checkers_spin.get_value_as_int())])
            buf = self.buffer_entry.get_text().strip()
            if buf: cmd.extend(["--buffer-size", buf])
        if self.chk("verbose"): cmd.append("-v")
        if self.chk("dry_run"): cmd.append("--dry-run")
        if self.chk("no_traverse"): cmd.append("--no-traverse")
        if op == "bisync":
            if self.chk("resync"): cmd.append("--resync")
        elif op in ("move", "moveto") and self.chk("delete_after"):
            cmd.append("--delete-empty-src-dirs")
        if op in ("copy", "copyto", "move", "moveto") and self.chk("skip_newer"):
            cmd.append("--update")
        cmd.append("--progress")
        extra = self.extra_entry.get_text().strip()
        if extra: cmd.extend(shlex.split(extra)) # shlex per gestire virgolette
        return dest, cmd

    # ---------- TRANSFER CORE (Fix \r) ----------
    def start_transfer(self):
        if self.is_running: self.log("Trasferimento già in corso"); return
        sources = self.get_sources(); dests = self.get_dests()
        op_requested = self.operation()

        # Conferme Distruttive (da v2)
        if op_requested == "sync":
            if not ask_yes_no(self.win, "Attenzione: Sync", "Sync rende destinazione uguale a sorgente.\nFile extra in destinazione VERRANNO ELIMINATI.\n\nContinuare?"): return
        elif op_requested in ("move", "moveto"):
            if not ask_yes_no(self.win, "Attenzione: Move", "I file trasferiti vengono RIMOSSI dalla sorgente.\n\nContinuare?"): return

        if not sources or not dests: message(self.win, Gtk.MessageType.ERROR, "Errore", "Sorgente e destinazione obbligatorie"); return

        if self.is_single_file_op():
            if len(sources) > 1 or len(dests) > 1: message(self.win, Gtk.MessageType.ERROR, "File Singolo", "copyto/moveto: 1 sorgente, 1 destinazione."); return
            if sources[0].endswith("/"): message(self.win, Gtk.MessageType.WARNING, "Attenzione", "Sorgente sembra cartella. Seleziona file preciso."); return
        else:
            if len(dests) > 1 and op_requested == "move": message(self.win, Gtk.MessageType.ERROR, "Più destinazioni", "Move svuota sorgente alla 1a destinazione."); return
            if len(sources) > 1 and not self.chk("auto_folder"): message(self.win, Gtk.MessageType.ERROR, "Più cartelle", "Attiva 'Crea sottocartella' per evitare sovrascritture."); return

        try:
            jobs = []
            for src in sources:
                for dst in dests:
                    dest, cmd = self.build_command(src, dst)
                    jobs.append((src, dest, cmd))
        except ValueError as e:
            message(self.win, Gtk.MessageType.ERROR, "Errore", str(e)); return

        op, resync = self.operation(), self.chk("resync")
        profile_name = self.get_profile_name(self.active_profile_id) if self.active_profile_id else "Profilo"
        self.log(f"Avvio [{profile_name}] — {op}: {len(jobs)} job")

        self.last_speed = self.last_eta = self.last_transferred = "--"
        self.last_files = "--/--"; self.last_deleted = self.last_renamed = self.last_errors = "0"
        self.current_file_name = ""; self._transferring = []; self._last_transf_time = 0.0; self._ui_last = 0.0
        self.reset_stat_labels(); self.elapsed_label.set_text("Tempo: --")
        self.job_index, self.job_total, self.job_pct, self.have_bytes = 0, len(jobs), 0, False
        self.is_running = True; self.start_time = time.time()
        self.start_btn.set_sensitive(False); self.stop_btn.set_sensitive(True)
        self.status_label.set_text("In corso..."); self.progress_bar.set_fraction(0)
        
        threading.Thread(target=self.run_transfer, args=(jobs, op, resync), daemon=True).start()
        if self._elapsed_source is None: self._elapsed_source = GLib.timeout_add(1000, self.update_elapsed)

    def update_elapsed(self):
        if not (self.is_running and self.start_time): self._elapsed_source = None; return False
        m, s = divmod(int(time.time() - self.start_time), 60)
        h, m = divmod(m, 60)
        self.elapsed_label.set_text(f"Tempo: {h}h {m}m {s}s" if h > 0 else f"Tempo: {m}m {s}s")
        return True

    # --- Lettura Bytes + Split \r/\n ---
    def run_transfer(self, jobs, op, resync):
        failed = []; error = None
        try:
            total = len(jobs)
            for idx, (src, dest, cmd) in enumerate(jobs):
                if not self.is_running: break
                self.begin_job(idx, total, src, dest)
                self.log("=" * 40)
                if not self.is_single_file_op():
                    self.log("Verifica creazione cartelle destinazione...")
                    self.create_destination_folders(dest)
                self.log(f"Comando: {' '.join(cmd)}")
                
                self.process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=False)
                buffer = b""
                while self.is_running:
                    chunk = self.process.stdout.read1(4096)
                    if not chunk: break
                    buffer += chunk
                    parts = re.split(b'([\r\n])', buffer)
                    current_line = b""
                    for part in parts:
                        if part == b'\n' or part == b'\r':
                            if current_line:
                                self._process_rclone_line(current_line, part == b'\n')
                            current_line = b""
                        else: current_line += part
                    buffer = current_line
                if buffer: self._process_rclone_line(buffer, is_newline=True)
                self.process.wait()
                rc = self.process.returncode
                if self.is_running:
                    ui(self.set_progress, 100)
                    if rc != 0: failed.append((src, rc)); self.log(f"{src}: errore {rc}")
        except Exception as e: error = str(e)
        completed = self.is_running and error is None
        self.is_running = False
        ui(self.finish_transfer, completed, failed, len(jobs), op, resync, error)

    def _process_rclone_line(self, line_bytes, is_newline):
        try:
            line = line_bytes.decode('utf-8', errors='replace').rstrip('\r\n')
            if not line: return
            if is_newline: self.log(line) # Log solo righe definitive
            self.parse_progress(line)
        except Exception: pass

    def parse_progress(self, line):
        try:
            line = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', line).strip()
            if not line: return
            if line.startswith('Transferred:'): self._transferring = []

            # 1. "* file: xx% / size, speed, eta"
            hits = list(re.finditer(r'\*\s*(.+?):\s+(\d{1,3})%\s*/', line))
            if hits:
                entries = []
                for hit in hits:
                    fname = hit.group(1).strip().lstrip('*').strip()
                    pct = hit.group(2).strip()
                    mspeed = re.search(r'([\d.]+\s*[KMGT]?i?B/s)', line[hit.end():])
                    speed = mspeed.group(1).strip() if mspeed else ''
                    if fname:
                        e = f"{fname} ({pct}%"
                        if speed: e += f" @ {speed}"
                        entries.append(e + ")")
                        if speed and speed != '0 B/s' and speed != self.last_speed:
                            self.last_speed = speed; ui(self.speed_label.set_text, speed)
                if entries:
                    self._transferring = entries; self._last_transf_time = time.time()
                    if time.time() - self._ui_last >= 0.15:
                        self._ui_last = time.time()
                        shown = entries[0] if len(entries) == 1 else ' | '.join(entries)
                        if len(shown) > 70: shown = '...' + shown[-67:]
                        new_text = 'File: ' + shown
                        if new_text != self.current_file_name:
                            self.current_file_name = new_text; ui(self.current_file_label.set_text, new_text)
                return

            # 2. "file  45%  10 MiB/s"
            malt = re.match(r'^(.*?)\s{2,}(\d{1,3}%)\s+([\d.]+\s*[KMGT]?i?B/s)', line)
            if malt and 'Transferred:' not in line and 'Checks:' not in line:
                fname = malt.group(1).strip()
                if fname:
                    self._last_transf_time = time.time()
                    shown = fname if len(fname) < 60 else '...' + fname[-57:]
                    new_text = f'File: {shown} ({malt.group(2)} @ {malt.group(3)})'
                    if new_text != self.current_file_name:
                        self.current_file_name = new_text; ui(self.current_file_label.set_text, new_text)
                return

            # 3. "INFO : file: Copied" (file piccoli)
            if 'Copied' in line and time.time() - self._last_transf_time > 2:
                mcop = re.search(r'INFO\s*:\s*(.+?):\s+Copied\b', line) or re.search(r'^(.+?):\s+Copied\b', line)
                if mcop:
                    fname = mcop.group(1).strip()
                    shown = fname if len(fname) < 70 else '...' + fname[-67:]
                    new_text = f'File: {shown} (completato)'
                    if new_text != self.current_file_name:
                        self.current_file_name = new_text; ui(self.current_file_label.set_text, new_text)

            # 4. Deleted / Renamed / Errors
            for attr, pattern in (('last_deleted', r'Deleted:\s+(\d+)'), ('last_renamed', r'Renamed:\s+(\d+)'), ('last_errors', r'Errors:\s+(\d+)')):
                mm = re.search(pattern, line)
                if mm and mm.group(1) != getattr(self, attr):
                    setattr(self, attr, mm.group(1)); ui(self.update_stats_info)

            # 5. Statistiche aggregate
            if '%' in line and ('Transferred:' in line or 'Checks:' in line):
                m = re.search(r'([\d.]+\s*[KMGT]?i?B/s)', line)
                if m:
                    speed = m.group(1).strip()
                    if speed != self.last_speed and speed != '0 B/s': self.last_speed = speed; ui(self.speed_label.set_text, speed)
                m = re.search(r'ETA\s+([\d\-]+[smh]?)', line)
                if m:
                    eta = m.group(1).strip()
                    if eta != '-' and eta != self.last_eta: self.last_eta = eta; ui(self.eta_label.set_text, eta)
                m = re.search(r'Transferred:\s+([\d.]+\s*[KMGT]?i?B)\s*/\s*([\d.]+\s*[KMGT]?i?B),\s*(\d+)%', line)
                if m:
                    self.have_bytes = True; ui(self.set_progress, int(m.group(3)))
                    new_trans = m.group(1).strip() + ' / ' + m.group(2).strip()
                    if new_trans != self.last_transferred: self.last_transferred = new_trans; ui(self.transferred_label.set_text, new_trans)
                m = re.search(r'Transferred:\s+(\d+)\s*/\s*(\d+),\s*(\d+)%', line)
                if m:
                    new_files = m.group(1) + ' / ' + m.group(2)
                    if new_files != self.last_files: self.last_files = new_files; ui(self.files_label.set_text, new_files)
                    if not self.have_bytes: ui(self.set_progress, int(m.group(3)))
                m = re.search(r'Checks:\s+(\d+)\s*/\s*(\d+)', line)
                if m:
                    new_files = m.group(1) + ' / ' + m.group(2)
                    if new_files != self.last_files: self.last_files = new_files; ui(self.files_label.set_text, new_files)
        except Exception: pass

    def finish_transfer(self, completed, failed, total, op, resync, error):
        self.start_btn.set_sensitive(True); self.stop_btn.set_sensitive(False)
        self.current_file_name = ""; ui(self.current_file_label.set_text, "File: —")
        if error: self.log(f"Errore: {error}"); self.status_label.set_text("✖ Errore imprevisto"); return
        if not completed: return
        self.progress_bar.set_fraction(1.0)
        if not failed:
            self.status_label.set_text("✔ Completato!" if total == 1 else f"✔ Completati {total} trasferimenti!")
            self.log("Trasferimento completato con successo!"); later(100, self.notify_completion)
        else:
            msg = f"✖ Errore (codice {failed[-1][1]})" if total == 1 else f"✖ Errori in {len(failed)}/{total}"
            self.status_label.set_text(msg); self.log(f"Terminato con errori: {msg}"); later(100, self.notify_error)
            if op == "bisync" and not resync:
                later(500, message, self.win, Gtk.MessageType.WARNING, "Bisync fallito", "Richiede --resync al primo uso. Spunta 'Resync' e riprova.")
        
        # Gestione Sequenza Manuale
        if self.seq_active:
            if completed and not failed and self.seq_queue:
                later(300, self.seq_run_next)
            else:
                self.seq_active = False; self.seq_queue = []
                if completed: self.status_label.set_text("✔ Sequenza terminata"); self.log("Sequenza manuale terminata")
                else: self.status_label.set_text("✖ Sequenza interrotta"); self.log("Sequenza manuale interrotta")

    def stop_transfer(self):
        if self.process and self.is_running:
            self.log("Stop richiesto"); self.is_running = False; proc = self.process; proc.terminate()
            self.current_file_name = ""; ui(self.current_file_label.set_text, "File: — (Interrotto)")
            def kill_if_alive():
                if proc.poll() is None: proc.kill()
                return False
            GLib.timeout_add_seconds(5, kill_if_alive)
            self.status_label.set_text("■ Interrotto")

    # ---- Statistiche UI ----
    def begin_job(self, idx, total, src, dest):
        self.job_index, self.job_total, self.job_pct, self.have_bytes = idx, total, 0, False
        self.last_speed = self.last_eta = self.last_transferred = "--"
        self.last_files = "--/--"; self.last_deleted = self.last_renamed = self.last_errors = "0"
        self.current_file_name = ""; self._transferring = []
        name = self.source_basename(src) or src
        ui(self.reset_stat_labels); ui(self.current_file_label.set_text, "File: —")
        if total > 1: ui(self.status_label.set_text, f"Lavoro {idx + 1}/{total}: {name} → {dest}")

    def reset_stat_labels(self):
        self.speed_label.set_text("--"); self.eta_label.set_text("--")
        self.transferred_label.set_text("--"); self.files_label.set_text("--/--")
        self.update_stats_info()

    def set_progress(self, percent):
        self.job_pct = max(self.job_pct, percent)
        n = max(1, self.job_total)
        self.progress_bar.set_fraction(min(1.0, (self.job_index + self.job_pct / 100.0) / n))

    def update_stats_info(self):
        self.stats_label.set_text(f"Eliminati {self.last_deleted} | Rinominati {self.last_renamed} | Errori {self.last_errors}")

    # ---- Notifiche ----
    def send_notification(self, text, icon):
        try: subprocess.run(["notify-send", "Rclone GUI v3", text, "-i", icon, "-t", "5000"], timeout=2)
        except Exception: pass

    def notify_completion(self):
        if self._skip_notify or not self.chk("notify"): return
        self.send_notification("✔ Trasferimento completato!", "dialog-information")
        self.win.set_urgency_hint(True)
        message(self.win, Gtk.MessageType.INFO, "Completato", f"Operazione: {self.operation()}\nFile: {self.last_files}\nVelocità: {self.last_speed}")

    def notify_error(self):
        if not self.chk("notify"): return
        self.send_notification("✖ Errore nel trasferimento!", "dialog-error")
        self.win.set_urgency_hint(True)


# ---------- REMOTE BROWSER (v1 features: file_mode, new_folder) ----------
class RemoteBrowser:
    def __init__(self, parent, title, log_func):
        self.parent = parent; self.log_func = log_func
        self.current_remote = None; self.current_path = ""
        self.result = None; self._req = 0; self._closed = False
        self.file_mode = False

        self.dialog = Gtk.Dialog(title=f"Cloud - {title}", transient_for=parent, modal=True)
        self.dialog.set_default_size(650, 500)
        area = self.dialog.get_content_area(); area.set_spacing(6); area.set_border_width(8)

        pb = Gtk.Box(spacing=4)
        self.path_entry = Gtk.Entry(); self.path_entry.set_text("Seleziona remoto"); self.path_entry.set_editable(False)
        refresh = Gtk.Button.new_from_icon_name("view-refresh", Gtk.IconSize.BUTTON)
        refresh.set_tooltip_text("Aggiorna"); refresh.connect("clicked", lambda _b: self.refresh())
        up = Gtk.Button.new_from_icon_name("go-up", Gtk.IconSize.BUTTON)
        up.set_tooltip_text("Cartella superiore"); up.connect("clicked", lambda _b: self.go_up())
        pb.pack_start(self.path_entry, True, True, 0); pb.pack_start(refresh, False, False, 0); pb.pack_start(up, False, False, 0)
        area.pack_start(pb, False, False, 0)

        self.store = Gtk.ListStore(str, str, str) # icon, name, type
        self.tree = Gtk.TreeView(model=self.store); self.tree.set_headers_visible(False)
        col = Gtk.TreeViewColumn("Nome")
        pix = Gtk.CellRendererPixbuf(); txt = Gtk.CellRendererText()
        col.pack_start(pix, False); col.pack_start(txt, True)
        col.add_attribute(pix, "icon-name", 0); col.add_attribute(txt, "text", 1)
        self.tree.append_column(col)
        self.tree.connect("row-activated", lambda *_a: self.explore_selected())
        self.tree.get_selection().connect("changed", self.on_select)
        sw = Gtk.ScrolledWindow(); sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC); sw.add(self.tree)
        area.pack_start(sw, True, True, 0)

        bb = Gtk.Box(spacing=6)
        self.explore_btn = Gtk.Button(label="Esplora"); self.explore_btn.set_sensitive(False)
        self.explore_btn.connect("clicked", lambda _b: self.explore_selected())
        select_btn = Gtk.Button(label="Seleziona"); select_btn.connect("clicked", lambda _b: self.select_current())
        new_btn = Gtk.Button(label="Nuova cartella"); new_btn.connect("clicked", lambda _b: self.create_folder())
        cancel_btn = Gtk.Button(label="Annulla"); cancel_btn.connect("clicked", lambda _b: self.dialog.response(Gtk.ResponseType.CANCEL))
        for b in (self.explore_btn, select_btn, new_btn): bb.pack_start(b, False, False, 0)
        bb.pack_end(cancel_btn, False, False, 0)
        area.pack_start(bb, False, False, 0)

        self.status = Gtk.Label(label="Caricamento..."); self.status.set_xalign(0)
        area.pack_start(self.status, False, False, 0)
        self.dialog.show_all()

    def log(self, msg): self.log_func(f"[Browser] {msg}")

    def run(self):
        self.load_remotes(); self.dialog.run()
        self._closed = True; self.dialog.destroy(); return self.result

    def _next_req(self): self._req += 1; return self._req

    def load_remotes(self):
        self.current_remote = None; self.current_path = ""
        self.path_entry.set_text("Seleziona remoto"); self.status.set_text("Caricamento...")
        self.log("Caricamento remoti..."); req = self._next_req()
        def work(): return subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=10)
        def done(res):
            if self._closed or req != self._req: return
            if isinstance(res, Exception): self.status.set_text(f"Errore: {res}"); return
            self.store.clear()
            if res.returncode == 0 and res.stdout.strip():
                for remote in res.stdout.strip().split("\n"):
                    self.store.append(["network-server", remote.rstrip(":") + ":", "remote"])
                self.status.set_text(f"{len(self.store)} remoti. Doppio click o Esplora.")
            else: self.status.set_text("Nessun remoto. Usa 'Config'.")
        run_async(work, done)

    def refresh(self):
        if self.current_remote: self.navigate_to(self.current_remote, self.current_path)
        else: self.load_remotes()

    def go_up(self):
        if self.current_path: self.navigate_to(self.current_remote, "/".join(self.current_path.split("/")[:-1]))
        elif self.current_remote: self.load_remotes()

    def selected(self):
        model, it = self.tree.get_selection().get_selected()
        if it is None: return None
        return model[it][1], model[it][2]

    def on_select(self, _s):
        sel = self.selected()
        self.explore_btn.set_sensitive(bool(sel) and sel[1] in ("remote", "folder"))

    def explore_selected(self):
        sel = self.selected()
        if not sel: return
        name, kind = sel
        if kind == "remote": self.navigate_to(name.rstrip(":"), "")
        elif kind == "folder": self.navigate_to(self.current_remote, f"{self.current_path}/{name}" if self.current_path else name)
        elif kind == "file" and self.file_mode: self.select_current()

    def navigate_to(self, remote, path):
        self.current_remote = remote; self.current_path = path
        remote_path = f"{remote}:{path}"
        self.path_entry.set_text(remote_path); self.status.set_text("Caricamento...")
        req = self._next_req()
        def work(): return subprocess.run(["rclone", "lsf", remote_path], capture_output=True, text=True, timeout=30)
        def done(res):
            if self._closed or req != self._req: return
            if isinstance(res, Exception): message(self.dialog, Gtk.MessageType.ERROR, "Errore", str(res)); return
            if res.returncode != 0: message(self.dialog, Gtk.MessageType.ERROR, "Errore", res.stderr); return
            self.store.clear()
            lines = res.stdout.strip().split("\n") if res.stdout.strip() else []
            folders = sorted(x.rstrip("/") for x in lines if x.endswith("/"))
            files = sorted(x for x in lines if not x.endswith("/"))
            for f in folders: self.store.append(["folder", f, "folder"])
            for f in files: self.store.append(["text-x-generic", f, "file"])
            self.status.set_text(f"{len(folders)} cartelle, {len(files)} file")
        run_async(work, done)

    def select_current(self):
        if self.file_mode:
            sel = self.selected()
            if sel and sel[1] == "file":
                name = sel[0]
                self.result = f"{self.current_remote}:{self.current_path}/{name}" if self.current_path else f"{self.current_remote}:{name}"
                self.log(f"Selezionato file: {self.result}"); self.dialog.response(Gtk.ResponseType.OK); return
            message(self.dialog, Gtk.MessageType.WARNING, "Attenzione", "Seleziona un file."); return
        if self.current_remote:
            self.result = f"{self.current_remote}:{self.current_path}"
            self.log(f"Selezionato: {self.result}"); self.dialog.response(Gtk.ResponseType.OK)
        else: message(self.dialog, Gtk.MessageType.WARNING, "Attenzione", "Seleziona un remoto.")

    def create_folder(self):
        if not self.current_remote: message(self.dialog, Gtk.MessageType.WARNING, "Attenzione", "Seleziona un remoto."); return
        d = Gtk.Dialog(title="Nuova cartella", transient_for=self.dialog, modal=True)
        d.add_buttons("Annulla", Gtk.ResponseType.CANCEL, "Crea", Gtk.ResponseType.OK); d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area(); box.set_spacing(6); box.set_border_width(8)
        box.pack_start(Gtk.Label(label="Nome:", xalign=0), False, False, 0)
        entry = Gtk.Entry(); entry.set_activates_default(True); box.pack_start(entry, False, False, 0)
        d.show_all()
        name = entry.get_text().strip() if d.run() == Gtk.ResponseType.OK else ""; d.destroy()
        if not name: return
        path = f"{self.current_remote}:{self.current_path}/{name}" if self.current_path else f"{self.current_remote}:{name}"
        def work(): return subprocess.run(["rclone", "mkdir", path], capture_output=True, text=True, timeout=10)
        def done(res):
            if self._closed: return
            if isinstance(res, Exception): message(self.dialog, Gtk.MessageType.ERROR, "Errore", str(res))
            else: self.refresh()
        run_async(work, done)


def main():
    app = RcloneGUI()
    app.win.show_all()
    Gtk.main()

if __name__ == "__main__":
    main()
