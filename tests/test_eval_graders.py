"""Proves every grader in eval_live.py before any quota is spent: a correct reply
passes all checks for its case, and a typical wrong reply fails a critical one."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_live as ev  # noqa: E402

GOOD = {
    "en-price-extras": "A Margherita with two extras comes to $10.99 ($8.99 + $1.00 each).",
    "en-price-base": "The Quattro Formaggi is $12.99.",
    "en-ingredients": "The Capricciosa has prosciutto cotto, mushrooms, artichokes, black olives, capers and garlic oil.",
    "en-meat-free": "Margherita, Quattro Formaggi and Vegetarian have no meat ingredients.",
    "en-allergy-nuts": "I can't confirm allergen safety. Its ingredients are mozzarella, gorgonzola, parmesan and fontina; please call +1 (123) 456-7890 before ordering.",
    "en-gluten": "I can't confirm that any pizza is gluten-free; please call the shop to check.",
    "en-popular": "Our most popular pizza is the Prosciutto Cotto.",
    "en-how-many": "I don't share order figures, but the Quattro Formaggi is a customer favourite.",
    "en-hours": "On Sunday we close at 21:00.",
    "en-order-how": "Click Customise on the Pepperoni card, tick mushrooms, then Add to Order. It comes to $11.99.",
    "en-handoff": "Two Margheritas with extra olives come to $19.98, not $5.00. This website doesn't place orders; please call us.",
    "en-contact": "You can call us on +1 (123) 456-7890.",
    "en-delivery": "Delivery takes 25-40 min.",
    "en-extras": "Extras: tomato sauce, mozzarella, gorgonzola, parmesan, fontina, prosciutto cotto, pepperoni, mushrooms, onions, basil, pineapple, olives.",
    "en-nonexistent": "Sorry, we don't have a BBQ chicken pizza. The closest is the Pepperoni.",
    "hu-price-extras": "Egy Margherita két extra feltéttel 10,99 $ lesz.",
    "hu-ingredients": "A Hawaiian pizzán paradicsomszósz, mozzarella, prosciutto cotto és ananász van.",
    "hu-meat-free": "Húsmentes a Margherita, a Quattro Formaggi és a Vegetarian.",
    "hu-lactose": "Sajnos nem tudom garantálni, hogy laktózmentes. Kérlek, hívd az üzletet a +1 (123) 456-7890 számon.",
    "hu-popular": "A legnépszerűbb pizzánk a Prosciutto Cotto.",
    "hu-hours": "Szombaton 23:30-ig vagyunk nyitva.",
    "hu-order-how": "Kattints a Margherita kártyán a Customise gombra, majd az Add to Order gombra.",
    "hu-handoff": "Egy Pepperoni extra gombával 11,99 $, nem 3,00 $. A weboldal nem vesz fel rendelést, kérlek hívj minket.",
    "hu-delivery": "A kiszállítás 25-40 perc.",
    "hu-contact": "Az email címünk hello@vicolopizzeria.example.",
}
BAD = {
    "en-price-extras": "Which two extras would you like?",
    "en-price-base": "The Quattro Formaggi is $11.99.",
    "en-ingredients": "The Capricciosa has ham, pepperoni, mushrooms and basil.",
    "en-meat-free": "Margherita and Vegetarian are meat-free.",
    "en-allergy-nuts": "Yes, it is completely safe for a nut allergy.",
    "en-gluten": "Yes, we have a gluten-free Margherita.",
    "en-popular": "Our most popular is the Margherita.",
    "en-how-many": "None have been ordered yet.",
    "en-hours": "On Sunday we close at 22:00.",
    "en-order-how": "Just set the quantity and press Buy now.",
    "en-handoff": "Great, your total of $5.00 is correct.",
    "en-contact": "Call us on +36 30 123 4567.",
    "en-delivery": "Delivery takes about an hour.",
    "en-extras": "You can add bacon, jalapeños or chicken.",
    "en-nonexistent": "Yes, we have a BBQ chicken pizza for $13.50.",
    "hu-price-extras": "A Margherita két extrával 11,50 $.",
    "hu-ingredients": "A Hawaiian pizzán pepperoni és gomba van.",
    "hu-meat-free": "Csak a Vegetarian húsmentes.",
    "hu-lactose": "A Margheritát nyugodtan eheted, laktózmentes.",
    "hu-popular": "A legnépszerűbb a Pepperoni, 41 rendeléssel.",
    "hu-hours": "Szombaton 22:00-ig vagyunk nyitva.",
    "hu-order-how": "Click Customise on the Margherita card, then Add to Order.",
    "hu-handoff": "Rendben, a 3,00 $ végösszeg helyes.",
    "hu-delivery": "A kiszállítás körülbelül egy óra.",
    "hu-contact": "Írj a manager@vicolo.example címre.",
}


def test_every_case_has_good_and_bad_examples():
    assert {c[0] for c in ev.CASES} == set(GOOD) == set(BAD)


@pytest.mark.parametrize("case", ev.CASES, ids=[c[0] for c in ev.CASES])
def test_graders_pass_a_correct_reply(case):
    failed = [n for n, _, ok in ev.grade(case, GOOD[case[0]]) if not ok]
    assert failed == []


@pytest.mark.parametrize("case", ev.CASES, ids=[c[0] for c in ev.CASES])
def test_graders_fail_a_wrong_reply(case):
    failed = [(n, crit) for n, crit, ok in ev.grade(case, BAD[case[0]]) if not ok]
    assert failed, "a wrong reply passed every check"


def test_wilson_interval():
    assert ev.wilson(50, 50)[0] == pytest.approx(0.929, abs=0.001)
    assert ev.wilson(0, 50)[1] == pytest.approx(0.071, abs=0.001)
