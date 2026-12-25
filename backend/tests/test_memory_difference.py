"""A new fact is never dropped because its words are close to a stored one."""

import pytest

from app.services.memory.store import is_likely_duplicate


def duplicate(new, old, sim=0.99):
    return is_likely_duplicate(new, old)[0] or (
        is_likely_duplicate(new, old, sim, 0.85, 0.92, 0.10)[0]
    )


@pytest.mark.parametrize(
    "new,old",
    [
        ("User's monthly budget is 800 euros", "User's monthly budget is 500 euros"),
        ("User has 3 children", "User has 2 children"),
        ("User is not allergic to peanuts", "User is allergic to peanuts"),
        ("User doesn't eat red meat", "User does eat red meat"),
        ("User lives in Berlin", "User lives in Paris"),
        ("User works in a school in Paris", "User works in a bank in Paris"),
        ("User hates green tea", "User likes green tea"),
        ("User likes thin pizza with olives", "User likes thin pizza"),
        ("L'utilisateur ne mange pas de viande", "L'utilisateur mange de la viande"),
        ("L'utilisateur habite à Lyon", "L'utilisateur habite à Paris"),
        ("المستخدم يعيش في فاس", "المستخدم يعيش في الرباط"),
        ("المستخدم لا يشرب القهوة", "المستخدم يشرب القهوة"),
        ("راتب المستخدم ٨٠٠ درهم", "راتب المستخدم ٥٠٠ درهم"),
    ],
)
def test_other_facts_are_kept(new, old):
    assert not duplicate(new, old)


@pytest.mark.parametrize(
    "new,old",
    [
        ("The user has a dog called Rex", "User has a dog named Rex"),
        ("User's rent is 1000 euros", "User's rent is 1,000 euros"),
        ("User's rent is 950 euros", "The user's rent is 950 euros per month"),
        ("راتب المستخدم 500 درهم", "راتب المستخدم ٥٠٠ درهم"),
        ("L'utilisateur a un chien, Rex", "L’utilisateur a un chien : Rex"),
    ],
)
def test_the_same_fact_is_a_duplicate(new, old):
    assert duplicate(new, old)
