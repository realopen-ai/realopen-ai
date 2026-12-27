"""A reply that only says what comes next is not a finished answer."""

import pytest

from app.agent.announced_steps import ends_with_a_step


@pytest.mark.parametrize(
    "reply",
    [
        "I'll search for information about the invoice's due date in the attached documents.",
        "I found two files. Now, let me query the table for the totals:",
        "Je vais d'abord lire les factures.Je vais extraire le total de chaque facture.",
        "Voici la requête :\n\n```sql\nSELECT 1;\n```\n\nExécutons cette requête pour le résultat.",
        "سأبحث في المستندات عن تاريخ الاستحقاق.",
    ],
)
def test_a_step_that_was_not_done(reply):
    assert ends_with_a_step(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "I'll search your files.The due date is 3 April 2025.",
        "The total is 40. Let me know if you need more.",
        "Send me the file. I'll read it once you attach it.",
        "Je vais chercher dès que le fichier est là.",
        "Would you like me to search? I'll look for it if you want.",
        "Shall I create it?",
        "I'll remember that.",
        "I'll be brief from now on.",
        "",
        "```\nI'll search the files now.\n```",
    ],
)
def test_finished_replies(reply):
    assert not ends_with_a_step(reply)
