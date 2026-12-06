from ultralytics import YOLO
import torch

if __name__ == '__main__':
    # GPU kontrolü
    print(f"CUDA aktif mi?: {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        print(f"Kullanılan GPU: {torch.cuda.get_device_name(0)}")

    # Önceden eğitilmiş yolo26m modelini yükle
    model = YOLO("yolo26m.pt")

    # Modeli eğit
    results = model.train(
        data="data.yaml",
        epochs=150,
        imgsz=640,
        batch=16,
        workers=8,
        patience=30,     # 30 epoch boyunca iyileşme olmazsa durdur
        device=0,        # 0 Numaralı GPU'yu kullan
        cache=True,      # Verileri RAM'de tutarak eğitimi hızlandırır

        # Çıktı klasörleri (Önceki kayıtların silinmemesi için yeni isim verildi)
        project="runs/train_guncel",
        name="havtek_guncel",
        plots=True       # Eğitim sonu grafiklerini kaydet
    )

    print(f"Eğitim tamamlandı! En iyi model ağırlıkları şuraya kaydedildi: {results.save_dir}/weights/best.pt")
