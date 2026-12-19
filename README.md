# Rclone GUI v3 — GTK3 + System Tray + Multi-Profilo + Scheduler

Interfaccia grafica per **rclone** scritta in Python 3 / GTK3, pensata per Raspberry Pi e desktop Linux.
Unisce le migliori funzionalità delle versioni precedenti (v1 "Claude" e v2 "Profili") in un unico strumento robusto.

---

## ✨ Caratteristiche Principali

| Area | Dettagli |
| :--- | :--- |
| **🖥 Interfaccia** | Layout a schede (Opzioni, Parametri, Timer, Sequenza), barra progresso dettagliata, *current file* live, log dockable. |
| **📦 Profili Multi-UUID** | Ogni profilo ha UUID univoco + nome modificabile. Impostazioni, timer e sequenza **salvati per-profilo**. |
| **🔄 Migrazione Automatica** | Al primo avvio importa da `config.json` (v1), `profiles.json` (v2) o crea profilo vuoto. |
| **⏰ Scheduler Indipendente** | Ogni profilo ha il proprio timer (minuti/ore/giorni). Il demone interno (tick 5s) scansiona **tutti** i profili e avvia quello scaduto (switch automatico), anche se la GUI è su un altro profilo o nascosta in tray. |
| **🔗 Sequenza Manuale** | Tab "Sequenza": ordina profili (drag via su/giù), spunta quali eseguire, opzione "chiedi conferma". Utile per backup concatenati *on-demand*. |
| **☁ Browser Cloud Completo** | Esplora remoti `rclone lsf`, crea cartelle (`mkdir`), **seleziona file singoli** per `copyto`/`moveto`, naviga su/giù, refresh. |
| **📥 Parsing Output `\r`/`\n`** | Lettura `stdout` in **bytes mode**, split corretto su carriage return (`\r`) e newline (`\n`). Il label "File corrente" si aggiorna in tempo reale durante il trasferimento. |
| **🛡 Sicurezza** | Conferma esplicita per `sync` (cancella destinazione) e `move`/`moveto` (cancella sorgente). Blocco avvio automatico scheduler per operazioni distruttive. |
| **🔔 Notifiche** | `notify-send` (libnotify) + urgency hint finestra + dialogo modale a fine job. |
| **💾 Export/Import JSON** | Backup/ripristino profili (v3, v2, v1) da file singolo portabile. |
| **🖱 System Tray** | AppIndicator3 (Ayatana/Ubuntu, KDE, XFCE) + fallback `Gtk.StatusIcon`. Nascondi/Mostra, Log, Esci. |

---

## 📋 Requisiti

| Componente | Note |
| :--- | :--- |
| **Python** | ≥ 3.7 |
| **GTK3** | `python3-gi`, `gir1.2-gtk-3.0` |
| **AppIndicator** | `gir1.2-appindicator3-0.1` **OPPURE** `gir1.2-ayatanaappindicator3-0.1` (consigliato su Ubuntu 22.04+/KDE) |
| **rclone** | ≥ 1.50 (nel `PATH`) |
| **notify-send** | `libnotify-bin` (per notifiche desktop) |
| **Terminale** | Uno tra: `lxterminal`, `gnome-terminal`, `xfce4-terminal`, `konsole`, `tilix`, `kitty`, `alacritty`, `xterm`... (per pulsante "Config") |

### Installazione dipendenze (Debian/Ubuntu/Raspberry Pi OS)
```bash
sudo apt update && sudo apt install \
  python3-gi gir1.2-gtk-3.0 \
  gir1.2-ayatanaappindicator3-0.1 \
  rclone libnotify-bin \
  lxterminal   # o il tuo terminale preferito
