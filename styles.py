# styles.py

DARK_THEME = """
QMainWindow {
    /* Arka planı derin ve lüks bir gradyana çevirdik */
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0f111a, stop:1 #1a1d24);
}
QWidget {
    font-family: 'Segoe UI', system-ui, sans-serif;
}
QLabel {
    color: #c9d1d9;
    font-size: 13px;
    font-weight: 500;
}
QGroupBox {
    /* Glassmorphism taklidi: Yarı saydam arka plan ve çok ince beyaz border */
    background-color: rgba(22, 27, 34, 0.4);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    margin-top: 14px;
    font-size: 12px;
    font-weight: bold;
    color: #8b949e;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #58a6ff;
}

/* Ana Aşama ve Mod Butonları (Yarı Saydam) */
QPushButton#phase_btn {
    background-color: rgba(33, 38, 45, 0.6);
    color: #c9d1d9;
    font-size: 13px;
    font-weight: bold;
    padding: 10px;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 6px;
}
QPushButton#phase_btn:hover { background-color: rgba(48, 54, 61, 0.8); border: 1px solid rgba(88, 166, 255, 0.5); }
QPushButton#phase_btn:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(31, 111, 235, 0.4), stop:1 rgba(31, 111, 235, 0.1));
    color: #58a6ff;
    border: 1px solid #1f6feb;
}
QPushButton#phase_btn:disabled {
    background-color: rgba(33, 38, 45, 0.2);
    color: rgba(139, 148, 158, 0.4);
    border: 1px dashed rgba(255, 255, 255, 0.02);
}

/* Moddan bağımsız, yan yana yetenek butonları */
QPushButton#ability_btn {
    background-color: rgba(24, 31, 42, 0.78);
    color: #79c0ff;
    font-size: 12px;
    font-weight: bold;
    padding: 8px 5px;
    border: 1px solid rgba(88, 166, 255, 0.28);
    border-radius: 6px;
}
QPushButton#ability_btn:hover {
    background-color: rgba(31, 111, 235, 0.22);
    border-color: #58a6ff;
}
QPushButton#ability_btn:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(35, 134, 54, 0.50), stop:1 rgba(35, 134, 54, 0.16));
    color: #7ee787;
    border: 1px solid #3fb950;
}
QPushButton#ability_btn:disabled {
    background-color: rgba(33, 38, 45, 0.20);
    color: rgba(139, 148, 158, 0.40);
    border: 1px dashed rgba(255, 255, 255, 0.03);
}

/* Mod Toggle (Manuel/Otonom) Butonları */
QPushButton#mode_toggle {
    background-color: rgba(22, 27, 34, 0.8);
    color: #8b949e;
    font-size: 11px;
    font-weight: bold;
    padding: 6px 10px;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 4px;
}
QPushButton#mode_toggle:hover {
    background-color: rgba(48, 54, 61, 0.9);
    color: #c9d1d9;
}
QPushButton#mode_toggle:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #d29922, stop:1 #e3b341);
    color: #0d1117;
    border: 1px solid #e3b341;
}

/* Modu Sıfırla Butonu */
QPushButton#reset_btn {
    background-color: rgba(186, 44, 44, 0.1);
    color: #ff7b72;
    font-size: 12px;
    font-weight: bold;
    padding: 8px;
    border: 1px solid rgba(186, 44, 44, 0.3);
    border-radius: 6px;
}
QPushButton#reset_btn:hover { background-color: rgba(186, 44, 44, 0.2); }

/* Yasaklama Butonu (Kırmızı/Bordo Gradient Glass) */
QPushButton#forbidden_btn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(185, 28, 28, 0.7), stop:1 rgba(153, 27, 27, 0.7));
    color: #fef2f2;
    font-size: 13px;
    font-weight: bold;
    padding: 8px;
    border: 1px solid #ef4444;
    border-radius: 6px;
}
QPushButton#forbidden_btn:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(220, 38, 38, 0.8), stop:1 rgba(185, 28, 28, 0.8)); }

/* Global Aşamayı Başlat Butonu (Turkuaz - Soft Gradient) */
QPushButton#op_start {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #115e59, stop:1 #0d9488);
    color: #ccfbf1;
    font-size: 15px;
    font-weight: bold;
    border: 1px solid #14b8a6;
    border-radius: 8px;
}
QPushButton#op_start:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0f766e, stop:1 #0fbdab); }
QPushButton#op_start:disabled {
    background-color: rgba(22, 27, 34, 0.6);
    color: #484f58;
    border: 1px solid rgba(255, 255, 255, 0.05);
}

/* Global Aşamayı Sonlandır Butonu (Pembe/Mor Gradient) */
QPushButton#op_stop {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #831843, stop:1 #be185d);
    color: #fbcfe8;
    font-size: 15px;
    font-weight: bold;
    border: 1px solid #f43f5e;
    border-radius: 8px;
}
QPushButton#op_stop:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9d174d, stop:1 #e11d48); }

/* Nişangah Butonu (Koyu Lacivert Gradient Glass) */
QPushButton#crosshair_btn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(26, 35, 126, 0.7), stop:1 rgba(13, 27, 42, 0.7));
    color: #e8eaf6;
    font-size: 13px;
    font-weight: bold;
    padding: 8px;
    border: 1px solid #283593;
    border-radius: 6px;
}
QPushButton#crosshair_btn:hover { background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(40, 53, 147, 0.8), stop:1 rgba(26, 35, 126, 0.8)); }

/* Son yazılım güvenlik kapısı: varsayılan kırmızı/kilitli, seçilince yeşil/yetkili */
QPushButton#laser_guard_btn {
    background-color: rgba(127, 29, 29, 0.28);
    color: #ff7b72;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid rgba(248, 81, 73, 0.75);
    border-radius: 8px;
}
QPushButton#laser_guard_btn:hover {
    background-color: rgba(185, 28, 28, 0.38);
    border-color: #ff7b72;
}
QPushButton#laser_guard_btn:checked {
    background-color: rgba(35, 134, 54, 0.30);
    color: #7ee787;
    border: 1px solid #3fb950;
}

/* XBee üzerinden ayrı motor kartına AÇ/KAPA komutu: varsayılan nötr gri, açıkken yeşil */
QPushButton#xbee_motor_btn {
    background-color: rgba(33, 38, 45, 0.6);
    color: #8b949e;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 8px;
}
QPushButton#xbee_motor_btn:hover {
    background-color: rgba(48, 54, 61, 0.7);
    border-color: rgba(255, 255, 255, 0.15);
}
QPushButton#xbee_motor_btn:checked {
    background-color: rgba(35, 134, 54, 0.30);
    color: #7ee787;
    border: 1px solid #3fb950;
}

/* Tarama konfigürasyonu (Y): turkuaz, operasyon sırasında kilitli */
QPushButton#scan_btn {
    background-color: rgba(17, 94, 89, 0.40);
    color: #5eead4;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid rgba(20, 184, 166, 0.55);
    border-radius: 8px;
}
QPushButton#scan_btn:hover {
    background-color: rgba(13, 148, 136, 0.45);
    border-color: #14b8a6;
}
QPushButton#scan_btn:disabled {
    color: #484f58;
    border-color: rgba(255, 255, 255, 0.05);
}

/* Yeniden homing: nötr, yalnız operasyon dışında ve onayla etkin */
QPushButton#rehome_btn {
    background-color: rgba(33, 38, 45, 0.6);
    color: #d29922;
    font-size: 12px;
    font-weight: bold;
    border: 1px solid rgba(210, 153, 34, 0.45);
    border-radius: 8px;
}
QPushButton#rehome_btn:hover {
    background-color: rgba(187, 128, 9, 0.22);
    border-color: #d29922;
}
QPushButton#rehome_btn:disabled {
    color: #484f58;
    border-color: rgba(255, 255, 255, 0.05);
}

/* Risk Profili Butonları (Buton Şeklinde) */
QPushButton#risk_safe, QPushButton#risk_std, QPushButton#risk_crit {
    background-color: rgba(33, 38, 45, 0.6);
    color: #8b949e;
    font-size: 12px;
    font-weight: bold;
    padding: 8px;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 6px;
}
QPushButton#risk_safe:hover, QPushButton#risk_std:hover, QPushButton#risk_crit:hover {
    background-color: rgba(48, 54, 61, 0.9);
}

/* Seçili (Checked) Durum Risk Profilleri */
QPushButton#risk_safe:checked {
    background-color: rgba(35, 134, 54, 0.2);
    color: #3fb950;  /* Yeşil */
    border: 1px solid #3fb950;
}
QPushButton#risk_std:checked {
    background-color: rgba(210, 153, 34, 0.2);
    color: #e3b341;  /* Sarı/Altın */
    border: 1px solid #e3b341;
}
QPushButton#risk_crit:checked {
    background-color: rgba(248, 81, 73, 0.2);
    color: #ff7b72;  /* Kırmızı */
    border: 1px solid #ff7b72;
}

/* Kuyruk Modülleri */
QPushButton#slot_btn {
    background-color: rgba(13, 17, 23, 0.6);
    border: 1px dashed rgba(88, 166, 255, 0.3);
    border-radius: 6px;
    color: #8b949e;
    font-size: 13px;
    font-weight: bold;
    padding: 8px;
    text-align: left;
}
QPushButton#slot_btn:hover { background-color: rgba(248, 81, 73, 0.1); border-color: #ff7b72; color: #ff7b72; }

QPushButton#compact_btn {
    background-color: rgba(33, 38, 45, 0.6);
    color: #c9d1d9;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 6px;
    padding: 6px;
    font-size: 12px;
}
QPushButton#compact_btn:hover { background-color: rgba(48, 54, 61, 0.8); border-color: #58a6ff; }

/* Dijital Sayaç & Kamera Label */
QLabel#timer_lbl {
    color: #58a6ff;
    font-size: 36px;
    font-weight: bold;
    font-family: 'Consolas', monospace;
    background-color: rgba(13, 17, 23, 0.6);
    border-radius: 8px;
    border: 1px inset rgba(255, 255, 255, 0.05);
    margin: 4px 0px;
    padding: 4px;
}
QLabel#camera_label {
    background-color: #010409; 
    color: rgba(255, 123, 114, 0.7); 
    border: 1px solid rgba(255, 255, 255, 0.08); 
    border-radius: 10px;
}

QTextEdit {
    background-color: rgba(13, 17, 23, 0.5);
    color: #8b949e;
    font-family: 'Consolas', monospace;
    font-size: 11px;
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 6px;
    padding: 6px;
}
"""
