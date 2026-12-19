~/.config/rclone_gui/
├── profiles_v3.json      # ← Unico file configurazione (v3)
├── profiles.json         # ← Legacy v2 (letto solo per migrazione)
├── config.json           # ← Legacy v1 (letto solo per migrazione)
└── rclone_log_*.txt      # ← Log salvati manualmente



{
  "version": 3,
  "active_profile": "a1b2c3d4e5f6",
  "profiles": {
    "a1b2c3d4e5f6": {
      "name": "Backup Foto",
      "settings": { "source": "/home/pi/Pictures", "dest": "gdrive:Backup/Pictures", ... },
      "timer_enabled": true,
      "next_run_at": 1725000000.123,
      "sequence": ["u2u2u2u2u2u2", "u3u3u3u3u3u3"]
    }
  }
}




UUID = chiave primaria (immutabile).
name = campo modificabile dall'utente (Rinomina).
settings = dizionario piatto con tutte le opzioni GUI.
timer_enabled / next_run_at = stato scheduler per-profilo.
sequence = lista UUID per tab "Sequenza".
🧭 Guida Uso
1. Barre Profili (Top)
ComboBox: Switch istantaneo tra profili (salva automaticamente quello precedente).
Nuovo: Crea profilo clonando impostazioni correnti.
Salva: Scrive modifiche correnti nel profilo attivo.
Rinomina: Cambia solo il nome visualizzato (UUID invariato).
Elimina: Rimuove profilo (vietato se è l'ultimo).
Esporta/Importa: Sposta configurazioni tra macchine (supporta JSON v1, v2, v3).
2. Sorgente / Destinazione
Locale: Apre file/folder picker nativo GTK.
Cloud: Apre Remote Browser (vedi sotto).
+ Altra: Aggiunge percorsi separati da ; (più sorgenti/destinazioni).
Auto Folder (Opzioni): Se attivo, per cartelle sorgente multiple crea sottocartelle dest/nome_sorgente/. Per copyto/moveto forza destinazione = cartella + nome file sorgente.
3. Operazioni
Op	Descrizione	Note
bisync	Sincronizzazione bidirezionale	Richiede --resync al primo run (checkbox Resync).
copy	Copia sorgente → destinazione	Non cancella nulla in destinazione.
sync	Rende destinazione = sorgente	⚠ Cancella file extra in destinazione! Chiede conferma.
move	Copia + cancella sorgente	⚠ Cancella file da sorgente! Chiede conferma.
copyto	Singolo file → percorso file	Obbliga 1 sorgente + 1 destinazione.
moveto	Singolo file → percorso file + delete	Come sopra, cancella sorgente.
4. Schede (Notebook)
Opzioni: Dry-run, Verbose (-v), No-traverse, Resync, Delete-after, Notify, Auto-folder.
Parametri: --bwlimit, --transfers, --checkers, --buffer-size, Extra args (es. --exclude "*.tmp" --drive-chunk-size 64M → parsato con shlex, supporta virgolette).
Timer: Attiva scheduler per questo profilo. Imposta intervallo (1–999) e unità (min/ore/giorni). Countdown live in basso a destra.
Sequenza: Lista tutti i profili. Spunta ➜ Ordina (Su/Giù) ➜ Avvia Sequenza. Opzione "Chiedi conferma prima di ogni passo".
5. Remote Browser (Pulsante "Cloud")
Naviga remoti rclone listremotes → rclone lsf.
Doppio click o Esplora su cartella/remoto.
Su / Refresh toolbar.
Nuova cartella → rclone mkdir.
Seleziona:
Modalità cartella (default): restituisce remote:path/.
Modalità file (copyto/moveto): mostra file, restituisce remote:path/file.ext.
6. Trasferimento & Log
Avvia → Valida input → Lancia thread rclone --progress.
Parsing Live: Intercetta \r (aggiornamento stessa riga) e \n (riga completa).
Label "File corrente" aggiornato su ogni \r.
Log scrive solo righe definitive (\n) → niente spam.
Barra progresso: Aggrega % su tutti i job (sorgenti × destinazioni).
Ferma → SIGTERM → dopo 5s SIGKILL.
Fine: Notifica + Dialogo + Urgency hint.
7. System Tray
Click sinistro → Mostra/Nascondi finestra.
Menu → Apri Log / Esci.
Chiudere finestra (X) → Minimizza in tray (non esce).
Esci dal menu tray → Chiude tutto (salva config).
⚙️ Scheduler vs Sequenza: Quale Usare?
Scheduler (Tab Timer)	Sequenza (Tab Sequenza)
Trigger	Automatico (tempo)	Manuale (pulsante "Avvia Sequenza")
Scope	Per-profilo (ognuno ha il suo timer)	Globale (lista profili spuntati)
Esecuzione	Background, anche se GUI nascosta/chiusa in tray	Foreground, GUI visibile, step-by-step
Operazioni Distruttive	Bloccate (sync, move, moveto loggano avviso e saltano)	Permesse (chiede conferma ad ogni step se spuntato)
Caso d'uso	"Backup Foto ogni 30 min", "Sync Doc ogni notte"	"Backup settimanale completo: Foto → Doc → Config"
🐛 Risoluzione Problemi
Sintomo	Causa / Soluzione
Icona tray non appare (Wayland)	Manca gir1.2-ayatanaappindicator3-0.1. Installa e riavvia sessione.
"Nessun terminale trovato" al click Config	Installa lxterminal o gnome-terminal ecc.
Errore "rclone not found"	sudo apt install rclone o scarica binary in /usr/local/bin.
Progresso file non si muove / "File: —"	rclone non emette --progress (vecchia versione?). Aggiorna rclone (rclone selfupdate).
Extra args con spazi non funzionano	v3 usa shlex.split(): scrivi --exclude "*.log" (con virgolette), non --exclude *.log.
Scheduler non parte	1. Profilo ha timer_enabled: true? 2. Operazione è copy/bisync/copyto? (sync/move bloccati). 3. Nessun altro transfer in corso (is_running).
Profilo non salva	Controlla permessi ~/.config/rclone_gui/. Log mostra "Impossibile salvare profili v3: ...".
📝 Changelog v3 (Unificata)
Core: Merge v1 (robustezza path, browser file, sequenza, export/import) + v2 (UUID, scheduler per-profilo, migrazione, conferme distruttive).
Parsing: Rewrite loop lettura stdout bytes + regex \r/\n unificata e ottimizzata.
Profili: Struttura v3 unica, migrazione automatica v1/v2 → v3, UUID keys, sequence per-profilo.
Scheduler: GLib.timeout_add_seconds(5, tick) scansiona tutti i profili, next_run_at assoluto, switch automatico profilo attivo + avvio post-switch via idle_add.
UI: Barra profili compatta (Nuovo/Salva/Rinomina/Elimina/Export/Import), countdown timer per profilo attivo.
Sicurezza: Dialoghi ask_yes_no per sync/move/moveto prima di start_transfer(). Blocco scheduler per stesse.
Extra Args: shlex.split() per supportare virgolette/spazi.
Dry-run: Checkbox persistita in profilo (mancava in v2).
Log: Finestra 800x500, timestamp [HH:MM:SS], rotazione 5000 righe, salvataggio con timestamp nome file.
📄 Licenza
MIT License — Usa, modifica, distribuisci liberamente.

Disclaimer: sync e move cancellano dati. Testa sempre con Dry-run attivo. L'autore non è responsabile per perdite di dati.


