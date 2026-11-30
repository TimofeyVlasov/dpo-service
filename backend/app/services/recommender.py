from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, Recommendation, RecommendationItem
from app.schemas.profile import Preferences, Profile
from app.services import dictionary_client
from app.services.course_provider import load_candidates
from app.services.matching import Weights, compute_gaps, pick_set
from app.services.rationale import explain

WEEKS_HORIZON = 12
MAX_COURSES = 3
GROWTH_STEPS = (40, 70, 90)


def build_growth_targets(
    levels: dict[str, int], targets: dict[str, int]
) -> dict[str, int]:
    """Находит следующую ступень по каждому учитываемому навыку."""
    result: dict[str, int] = {}

    for skill, level in levels.items():
        baseline = max(level, targets[skill])
        next_step = next((step for step in GROWTH_STEPS if step > baseline), None)

        if next_step is not None:
            result[skill] = next_step

    return result


def recommend(db: Session, profile: Profile, prefs: Preferences) -> Recommendation:
    """Выбирает режим, подбирает курсы и сохраняет рекомендацию."""
    dictionary = dictionary_client.get_dictionary()
    levels: dict[str, int] = {}
    targets: dict[str, int] = {}
    importance: dict[str, int] = {}

    for skill in profile.skills:
        info = dictionary.get(skill.skill)
        if info is None or info.direction != profile.direction:
            continue

        levels[skill.skill] = skill.level
        targets[skill.skill] = max(skill.target, info.target)
        importance[skill.skill] = info.importance

    mode = "gaps"
    weights = Weights()
    gaps = compute_gaps(levels, targets, importance, weights.min_gap)

    if not gaps:
        growth_targets = build_growth_targets(levels, targets)

        if growth_targets:
            mode = "growth"
            targets = growth_targets
            weights = Weights(min_gap=1)
            gaps = compute_gaps(levels, targets, importance, weights.min_gap)

    candidates = load_candidates(db, profile.direction, set(gaps), prefs) if gaps else []
    hours_limit = prefs.hours_per_week * WEEKS_HORIZON if prefs.hours_per_week else None

    picks = pick_set(
        candidates,
        levels,
        targets,
        importance,
        w=weights,
        max_courses=MAX_COURSES,
        hours_limit=hours_limit,
        require_coverage=mode == "growth",
    )

    ids = [int(pick.course.id) for pick in picks]
    titles = {
        str(course.id): course.title
        for course in db.scalars(select(Course).where(Course.id.in_(ids)))
    } if ids else {}

    texts = explain(
        picks,
        titles,
        gaps,
        known_skills=set(dictionary),
        growth=mode == "growth",
    )

    recommendation = Recommendation(
        user_id=profile.user_id,
        mode=mode,
        direction=profile.direction,
        profile_snapshot=profile.model_dump(),
        total_contribution=sum(pick.contribution for pick in picks),
        items=[
            RecommendationItem(
                course_id=int(pick.course.id),
                rank=rank,
                label="best" if rank == 1 else "extra",
                contribution=pick.contribution,
                score=pick.score,
                rationale=texts[rank - 1],
            )
            for rank, pick in enumerate(picks, start=1)
        ],
    )
    db.add(recommendation)
    db.commit()
    db.refresh(recommendation)
    return recommendation