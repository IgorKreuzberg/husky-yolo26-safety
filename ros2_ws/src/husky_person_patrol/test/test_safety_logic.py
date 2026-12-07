from husky_person_patrol.safety_logic import combine_safety


PERSON = {'box': [0, 0, 100, 200], 'semantic': 'person'}
HELMET = {'box': [25, 5, 75, 45], 'semantic': 'helmet'}
VEST = {'box': [20, 60, 80, 150], 'semantic': 'vest'}


def status(*detections):
    return combine_safety(list(detections))[0]['safety_status']


def test_compliant_person():
    assert status(PERSON, HELMET, VEST) == 'compliant'


def test_missing_helmet():
    assert status(PERSON, VEST) == 'missing_helmet'


def test_missing_vest():
    assert status(PERSON, HELMET) == 'missing_vest'


def test_missing_both():
    assert status(PERSON) == 'missing_both'


def test_fallen_has_priority_over_person_and_ppe():
    fallen = {'box': [0, 0, 100, 200], 'semantic': 'fallen'}
    result = combine_safety([PERSON, fallen, HELMET, VEST])
    assert len(result) == 1
    assert result[0]['safety_status'] == 'fallen'


def test_ppe_from_neighbour_is_not_associated():
    other_helmet = {'box': [125, 5, 175, 45], 'semantic': 'helmet'}
    assert status(PERSON, other_helmet, VEST) == 'missing_helmet'
