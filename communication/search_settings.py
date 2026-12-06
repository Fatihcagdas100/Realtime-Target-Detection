"""Otonom tarama (SEARCH) ayarı: yatay aralık, hızlı taramanın dikey açısı, hızlar.

Varsayılanlar ve kabul sınırları HAVTEK-HSS ``config.h`` ile aynıdır
(SEARCH_AZ_MIN/MAX_DEG, EL_HOME_REF_DEG, SEARCH_AZ_FAST/SLOW_SPEED_DEG_S,
SEARCH_CFG_*). Arayüzdeki "84" ekranında değiştirilir, her bağlantıda
SEARCH_CONFIG ile MCU'ya gönderilir.
"""

from dataclasses import asdict, dataclass, fields

AZ_MIN_LIMIT_DEG = 0.0
AZ_MAX_LIMIT_DEG = 270.0
EL_MIN_LIMIT_DEG = 0.0
EL_MAX_LIMIT_DEG = 90.0
SEARCH_SPEED_MIN_DEG_S = 3.0
SEARCH_SPEED_MAX_DEG_S = 30.0
SEARCH_SPAN_MIN_DEG = 10.0


@dataclass(frozen=True)
class SearchSettings:
    az_min_deg: float = 105.0
    az_max_deg: float = 165.0
    el_deg: float = 35.0
    fast_deg_s: float = 13.0
    slow_deg_s: float = 7.5

    @property
    def span_deg(self):
        return self.az_max_deg - self.az_min_deg

    def sweep_seconds(self, slow=False):
        """Bir uçtan diğer uca tek geçiş süresi (ivme payı hariç)."""
        speed = self.slow_deg_s if slow else self.fast_deg_s
        return self.span_deg / speed if speed > 0 else float("inf")

    def problems(self):
        """Geçersizse kullanıcıya gösterilecek Türkçe açıklamalar."""
        issues = []
        if not AZ_MIN_LIMIT_DEG <= self.az_min_deg < self.az_max_deg <= AZ_MAX_LIMIT_DEG:
            issues.append("Yatay aralık 0–270° içinde ve başlangıç < bitiş olmalı.")
        elif self.span_deg < SEARCH_SPAN_MIN_DEG:
            issues.append(f"Tarama genişliği en az {SEARCH_SPAN_MIN_DEG:g}° olmalı.")
        if not EL_MIN_LIMIT_DEG <= self.el_deg <= EL_MAX_LIMIT_DEG:
            issues.append("Dikey açı 0–90° arasında olmalı.")
        if not SEARCH_SPEED_MIN_DEG_S <= self.fast_deg_s <= SEARCH_SPEED_MAX_DEG_S:
            issues.append(
                f"Hızlı tarama {SEARCH_SPEED_MIN_DEG_S:g}–{SEARCH_SPEED_MAX_DEG_S:g} °/s olmalı."
            )
        if not SEARCH_SPEED_MIN_DEG_S <= self.slow_deg_s <= self.fast_deg_s:
            issues.append(
                f"Aday (yavaş) tarama {SEARCH_SPEED_MIN_DEG_S:g} °/s ile hızlı tarama "
                "arasında olmalı."
            )
        return issues

    def validate(self):
        issues = self.problems()
        if issues:
            raise ValueError(" ".join(issues))
        return self

    def describe(self):
        return (
            f"yatay {self.az_min_deg:g}–{self.az_max_deg:g}°, dikey {self.el_deg:g}°, "
            f"hızlı {self.fast_deg_s:g} °/s, aday {self.slow_deg_s:g} °/s"
        )

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        """Kayıttan okur; alan eksik/bozuksa ya da değer geçersizse None."""
        if not isinstance(data, dict):
            return None
        try:
            values = {item.name: float(data[item.name]) for item in fields(cls)}
            return cls(**values).validate()
        except (KeyError, TypeError, ValueError):
            return None

    def frame_fields(self):
        """SEARCH_CONFIG paketi alanları (centi-derece, centi-derece/s)."""
        return dict(
            az_min_cdeg=round(self.az_min_deg * 100),
            az_max_cdeg=round(self.az_max_deg * 100),
            el_cdeg=round(self.el_deg * 100),
            fast_cdeg_s=round(self.fast_deg_s * 100),
            slow_cdeg_s=round(self.slow_deg_s * 100),
        )
