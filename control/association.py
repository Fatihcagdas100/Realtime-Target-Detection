from functools import lru_cache
from typing import Iterable, List, Optional, Tuple

from vision.types import Detection

from .types import BalloonAssignment


DEFAULT_MAX_HORIZONTAL_FACTOR = 1.5
DEFAULT_MAX_VERTICAL_FACTOR = 5.0
DEFAULT_MAX_ASSIGNMENT_SCORE = 1.75
# Yarışma parkurunda en fazla üç fiziksel çift bekleniyor. Bunun çok üzeri
# model/tracker gürültüsüdür; üstel DP'yi çalıştırmak yerine güvenli biçimde
# eşleşme üretme. Aşama-3 böylece belirsiz karede ateş adayı çıkarmaz.
MAX_ASSOCIATION_CANDIDATES_PER_KIND = 8


def _detection_key(item: Detection) -> Tuple:
    """Tracker ID yokken de giriş sırasından bağımsız, kararlı sıralama anahtarı."""

    return (
        item.track_id is None,
        item.track_id if item.track_id is not None else 0,
        item.class_id,
        item.center[0],
        item.center[1],
        item.box,
        -float(item.confidence),
    )


def balloon_target_score(
    balloon: Detection,
    target: Detection,
    max_horizontal_factor=DEFAULT_MAX_HORIZONTAL_FACTOR,
    max_vertical_factor=DEFAULT_MAX_VERTICAL_FACTOR,
    max_assignment_score=DEFAULT_MAX_ASSIGNMENT_SCORE,
) -> Optional[float]:
    """Geometrik olarak geçerli bir balon-hedef çifti için düşük=iyi maliyet."""

    if not balloon.is_balloon or target.is_balloon:
        return None

    balloon_x, balloon_y = balloon.center
    target_x, target_y = target.center
    if target_y >= balloon_y:
        return None

    horizontal_distance = abs(balloon_x - target_x)
    horizontal_limit = max(
        target.width * max_horizontal_factor,
        balloon.width * 2.0,
        40,
    )
    if horizontal_distance > horizontal_limit:
        return None

    vertical_gap = max(0, balloon.box[1] - target.box[3])
    vertical_limit = max(target.height * max_vertical_factor, 80)
    if vertical_gap > vertical_limit:
        return None

    horizontal_score = horizontal_distance / horizontal_limit
    vertical_score = vertical_gap / vertical_limit
    score = (horizontal_score * 2.0) + vertical_score
    if score > max_assignment_score:
        # Geometrik kapılardan ancak sınırda geçen zayıf çiftleri zorla atama.
        return None
    return score


def associate_balloons_to_targets(
    detections: Iterable[Detection],
    max_horizontal_factor=DEFAULT_MAX_HORIZONTAL_FACTOR,
    max_vertical_factor=DEFAULT_MAX_VERTICAL_FACTOR,
    max_assignment_score=DEFAULT_MAX_ASSIGNMENT_SCORE,
) -> List[BalloonAssignment]:
    """Balon ve hedefleri global, deterministik ve gerçek bire-bir eşleştirir."""

    detections = list(detections)
    balloons = sorted(
        (item for item in detections if item.is_balloon),
        key=_detection_key,
    )
    targets = sorted(
        (item for item in detections if not item.is_balloon),
        key=_detection_key,
    )
    if not balloons or not targets:
        return []
    if (
        len(balloons) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
        or len(targets) > MAX_ASSOCIATION_CANDIDATES_PER_KIND
    ):
        return []

    edge_costs = {}
    for balloon_index, balloon in enumerate(balloons):
        for target_index, target in enumerate(targets):
            score = balloon_target_score(
                balloon,
                target,
                max_horizontal_factor=max_horizontal_factor,
                max_vertical_factor=max_vertical_factor,
                max_assignment_score=max_assignment_score,
            )
            if score is not None:
                edge_costs[(balloon_index, target_index)] = score

    @lru_cache(maxsize=None)
    def solve(balloon_index, used_targets):
        if balloon_index >= len(balloons):
            return 0, 0.0, ()

        # Zayıf/çakışan balonun eşleşmeden kalması geçerli ve güvenli bir sonuçtur.
        best = solve(balloon_index + 1, used_targets)
        used = set(used_targets)
        for target_index in range(len(targets)):
            score = edge_costs.get((balloon_index, target_index))
            if score is None or target_index in used:
                continue
            next_used = tuple(sorted((*used_targets, target_index)))
            count, total_cost, pairs = solve(balloon_index + 1, next_used)
            candidate = (
                count + 1,
                total_cost + score,
                ((balloon_index, target_index),) + pairs,
            )
            if _matching_rank(candidate) < _matching_rank(best):
                best = candidate
        return best

    _, _, pairs = solve(0, ())
    return [
        BalloonAssignment(
            balloon=balloons[balloon_index],
            owner=targets[target_index],
        )
        for balloon_index, target_index in pairs
    ]


def _matching_rank(result):
    count, total_cost, pairs = result
    # Önce güvenli kapılardan geçen eşleşme sayısı, sonra global toplam maliyet;
    # son öğe eşitliklerde tamamen deterministik bir seçim sağlar.
    return (-count, round(total_cost, 12), pairs)
