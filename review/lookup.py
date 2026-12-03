import json

from guide_errors import BusinessError
from review.closeout import ReviewRecord


def get_review(db, review_id):
    row = db.execute("SELECT session_id, snapshot FROM reviews WHERE id = ?", (review_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "review_not_found", "Review does not exist")
    return ReviewRecord(review_id, row["session_id"], json.loads(row["snapshot"]))
