"""Hygiène de la base de connaissance : péremption, tri, file de revue, revue en un geste."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from paddock.core import db
from paddock.knowledge import hygiene, model
from tests.support import DbTestCase

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class HygieneTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_id = self.add_account("autre")
        self.addCleanup(hygiene.set_cm_end_loader, hygiene.cm_end_loader())

    def note(self, level="fact", status="document", days=0, links=(), account_id=None, state="validated",
             author="player") -> int:
        with db.transaction(self.db_path) as conn:
            note_id = model.create_note(conn, level=level, account_id=account_id or self.account_id,
                                        body=f"note {level} {status} {days}", source_label="Essai", status=status,
                                        author=author, state=state, links=links)
            conn.execute("UPDATE knowledge_notes SET reviewed_at = ?, created_at = ? WHERE id = ?",
                         (model.iso(NOW - timedelta(days=days)),) * 2 + (note_id,))
        return note_id

    def queue(self, context=None) -> list[dict]:
        with db.transaction(self.db_path, write=False) as conn:
            return hygiene.review_queue(conn, self.account_id, context, now=NOW)

    def ids(self, notes) -> list[int]:
        return [n["id"] for n in notes]

    def test_rule_never_expires(self) -> None:
        self.note(level="rule", status="heuristic", days=2000, links=[("cm", "cm1")])
        self.assertEqual(self.queue(), [])

    def test_document_fact_expires_after_six_months(self) -> None:
        fresh = self.note(status="guide", days=150)
        old = self.note(status="document", days=200)
        queue = self.queue()
        self.assertEqual(self.ids(queue), [old])
        self.assertIn("six mois", queue[0]["due_reasons"][0])
        self.assertNotIn(fresh, self.ids(queue))

    def test_verified_fact_does_not_expire_with_age(self) -> None:
        self.note(status="verified_in_game", days=1000)
        self.assertEqual(self.queue(), [])

    def test_meta_expires_after_two_months_or_end_of_cm(self) -> None:
        old_meta = self.note(status="verified_in_game", days=70, links=[("cm", "cm-old")])
        ended = self.note(status="guide", days=5, links=[("cm", "cm-ended")])
        self.note(status="guide", days=5, links=[("cm", "cm-running")])
        hygiene.set_cm_end_loader(lambda conn, keys: {"cm-ended": "2026-12-01", "cm-running": "2026-12-20"})
        self.assertEqual(sorted(self.ids(self.queue())), sorted([old_meta, ended]))

    def test_flag_after_reference_change(self) -> None:
        verified = self.note(status="verified_in_game", links=[("skill", "200")])
        document = self.note(status="document", links=[("uma", 1001)])
        rule = self.note(level="rule", status="heuristic", links=[("skill", "200")])
        untouched = self.note(status="verified_in_game", links=[("skill", "201")])
        with db.transaction(self.db_path) as conn:
            count = hygiene.flag_after_reference_change(conn, {"skill": [200], "uma": ["1001"]})
        self.assertEqual(count, 2)
        queue = self.queue()
        self.assertEqual(sorted(self.ids(queue)), sorted([verified, document]))
        self.assertNotIn(rule, self.ids(queue))
        self.assertNotIn(untouched, self.ids(queue))

    def test_queue_puts_context_first_and_ignores_other_accounts(self) -> None:
        unrelated = self.note(status="document", days=300, links=[("skill", "1")])
        related = self.note(status="document", days=200, links=[("track", "10101")])
        proposed = self.note(author="claude", state="to_validate", links=[("cm", "cm9")])
        self.note(status="document", days=300, account_id=self.other_id)
        queue = self.queue({"cm": "cm9", "objects": [{"type": "track", "key": "10101"}]})
        self.assertEqual(self.ids(queue)[:2], [proposed, related] if self.ids(queue)[0] == proposed
                         else [related, proposed])
        self.assertEqual(self.ids(queue)[2:], [unrelated])
        self.assertTrue(queue[0]["in_context"])
        with db.transaction(self.db_path, write=False) as conn:
            self.assertEqual(hygiene.count_due(conn, self.account_id, now=NOW), 3)

    def test_review_still_true(self) -> None:
        note_id = self.note(status="document", days=300, links=[("skill", "5")])
        with db.transaction(self.db_path) as conn:
            hygiene.flag_after_reference_change(conn, {"skill": ["5"]})
            result = hygiene.review_note(conn, self.account_id, note_id, "still_true", now=NOW)
        self.assertEqual(result["state"], "validated")
        self.assertEqual(result["age_days"], 0)
        self.assertIsNone(result["review_reason"])
        self.assertEqual(self.queue(), [])

    def test_review_validates_a_proposal_and_marks_stale_or_to_fix(self) -> None:
        proposed = self.note(author="claude", state="to_validate")
        wrong = self.note()
        stale = self.note()
        with db.transaction(self.db_path) as conn:
            self.assertEqual(hygiene.review_note(conn, self.account_id, proposed, "still_true")["state"],
                             "validated")
            self.assertEqual(hygiene.review_note(conn, self.account_id, wrong, "to_fix")["state"], "to_fix")
            self.assertEqual(hygiene.review_note(conn, self.account_id, stale, "stale")["state"], "stale")
        self.assertEqual(self.ids(self.queue()), [wrong])

    def test_review_refuses_other_account_common_and_unknown_verdict(self) -> None:
        theirs = self.note(account_id=self.other_id)
        mine = self.note()
        with db.transaction(self.db_path) as conn:
            common = model.create_note(conn, level="fact", account_id=None, body="commun", source_label="x",
                                       status="document", author="import")
            for note_id in (theirs, common):
                with self.assertRaises(LookupError):
                    hygiene.review_note(conn, self.account_id, note_id, "still_true")
            with self.assertRaises(ValueError):
                hygiene.review_note(conn, self.account_id, mine, "maybe")

    def test_order_status_before_age(self) -> None:
        old_verified = self.note(status="verified_in_game", days=400)
        new_heuristic = self.note(status="heuristic", days=1)
        new_guide = self.note(status="guide", days=1)
        old_guide = self.note(status="guide", days=100)
        stale = self.note(status="verified_in_game", state="stale")
        proposed = self.note(status="verified_in_game", state="to_validate", author="claude")
        with db.transaction(self.db_path, write=False) as conn:
            notes = [model.get_note(conn, i, self.account_id, NOW) for i in
                     (stale, new_heuristic, old_guide, proposed, new_guide, old_verified)]
            ordered = hygiene.order_notes(conn, notes, now=NOW)
        self.assertEqual(self.ids(ordered), [old_verified, new_guide, old_guide, new_heuristic, proposed, stale])
        self.assertEqual(ordered[0]["age_days"], 400)
