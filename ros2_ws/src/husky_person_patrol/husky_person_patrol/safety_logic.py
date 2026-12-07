"""Pure geometry and decision rules for the four safety classes."""


def area(box) -> float:
    return max(0.0, box[2]-box[0]) * max(0.0, box[3]-box[1])


def intersection(a, b) -> float:
    return max(0.0, min(a[2], b[2])-max(a[0], b[0])) * \
           max(0.0, min(a[3], b[3])-max(a[1], b[1]))


def same_person(a, b) -> bool:
    return intersection(a, b) / max(min(area(a), area(b)), 1.0) >= 0.45


def ppe_belongs_to(person_box, ppe_box, kind: str, min_containment: float) -> bool:
    containment = intersection(person_box, ppe_box) / max(area(ppe_box), 1.0)
    if containment < min_containment:
        return False
    person_height = max(person_box[3]-person_box[1], 1.0)
    ppe_cy = (ppe_box[1]+ppe_box[3]) / 2.0
    relative_y = (ppe_cy-person_box[1]) / person_height
    if kind == 'helmet':
        return -0.10 <= relative_y <= 0.45
    return 0.20 <= relative_y <= 0.85


def combine_safety(detections, min_containment: float = 0.50):
    """Return one semantic record per person, with fallen taking precedence."""
    fallen = [d.copy() for d in detections if d['semantic'] == 'fallen']
    standing = [d.copy() for d in detections if d['semantic'] == 'person']
    helmets = [d for d in detections if d['semantic'] == 'helmet']
    vests = [d for d in detections if d['semantic'] == 'vest']
    subjects = fallen + [p for p in standing if not any(same_person(p['box'], f['box']) for f in fallen)]
    for subject in subjects:
        is_fallen = subject['semantic'] == 'fallen'
        has_helmet = any(ppe_belongs_to(subject['box'], h['box'], 'helmet', min_containment)
                         for h in helmets)
        has_vest = any(ppe_belongs_to(subject['box'], v['box'], 'vest', min_containment)
                       for v in vests)
        if is_fallen:
            status, violations = 'fallen', ['person_fallen']
        elif not has_helmet and not has_vest:
            status, violations = 'missing_both', ['helmet_missing', 'vest_missing']
        elif not has_helmet:
            status, violations = 'missing_helmet', ['helmet_missing']
        elif not has_vest:
            status, violations = 'missing_vest', ['vest_missing']
        else:
            status, violations = 'compliant', []
        subject.update(is_fallen=is_fallen, has_helmet=has_helmet, has_vest=has_vest,
                       safety_status=status, violations=violations)
    return subjects

