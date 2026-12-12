"""Tests for store.py"""

from recursive_learner.store import (
    load_approach,
    save_approach,
    reset_approach,
    load_lessons,
    append_lesson,
    count_lessons,
    recent_scores,
    clear_lessons,
    DEFAULT_APPROACH,
)


def test_load_approach_default():
    assert load_approach() == DEFAULT_APPROACH


def test_save_and_load_approach():
    custom = "# My Approach\n\n1. do this\n2. do that\n"
    save_approach(custom)
    assert load_approach() == custom


def test_reset_approach():
    save_approach("# changed\n")
    reset_approach()
    assert load_approach() == DEFAULT_APPROACH


def test_empty_approach_rejected():
    try:
        save_approach("   \n\n  ")
        assert False, "should have raised"
    except ValueError:
        pass


def test_lesson_cycle():
    assert count_lessons() == 0

    lesson = {"task": "test", "score": 0.8, "notes": "worked"}
    append_lesson(lesson)
    assert count_lessons() == 1

    lessons = load_lessons()
    assert len(lessons) == 1
    assert lessons[0]["task"] == "test"
    assert lessons[0]["score"] == 0.8

    # limit
    for i in range(5):
        append_lesson({"task": f"t{i}", "score": i * 0.1})
    assert len(load_lessons(limit=2)) == 2

    # recent_scores
    scores = recent_scores(3)
    assert len(scores) == 3
    assert scores[-1] == 0.4  # last of the 5 added


def test_clear_lessons():
    append_lesson({"task": "x", "score": 0.1})
    assert count_lessons() == 1
    clear_lessons()
    assert count_lessons() == 0
    assert load_lessons() == []