# main.py
import multiprocessing
import sys
from PyQt5.QtWidgets import QApplication
from ui import HSSMainWindow
from styles import DARK_THEME

def main():
    # 1. Uygulamayı oluştur
    app = QApplication(sys.argv)
    
    # 2. Temayı (QSS) projeye uygula
    app.setStyleSheet(DARK_THEME)
    
    # 3. Ana pencereyi oluştur ve göster
    window = HSSMainWindow()
    window.show()
    
    # 4. Uygulama döngüsünü başlat
    sys.exit(app.exec_())

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
