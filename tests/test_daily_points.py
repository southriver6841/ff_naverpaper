"""결과 화면 첫 탭: 하루에 한 줄(누적 포인트), 클릭하면 그날 상세."""
from datetime import datetime

import source_naverpaper as np


def _seed(db_path):
    db = np.Database(db_path)
    db.create_all()
    with db.get_session() as s:
        r1 = np.RunHistory(started_at=datetime(2026, 12, 6, 9, 0), finished_at=datetime(2026, 12, 6, 9, 5), status="completed", estimated_points=10, visited_url_count=3)
        r2 = np.RunHistory(started_at=datetime(2026, 12, 6, 21, 0), finished_at=datetime(2026, 12, 6, 21, 5), status="completed", estimated_points=5, visited_url_count=1)
        r3 = np.RunHistory(started_at=datetime(2026, 12, 7, 9, 0), finished_at=datetime(2026, 12, 7, 9, 1), status="completed", estimated_points=0)
        s.add_all([r1, r2, r3])
        s.flush()
        s.add_all([
            np.RunAccountSummary(run_id=r1.id, user_id="a", visited_url_count=2, estimated_points=7),
            np.RunAccountSummary(run_id=r1.id, user_id="b", visited_url_count=1, estimated_points=3),
            np.RunAccountSummary(run_id=r2.id, user_id="a", visited_url_count=1, estimated_points=5),
            np.RunAccountSummary(run_id=r3.id, user_id="a", estimated_points=0),
            np.RunDetail(run_id=r1.id, user_id="a", url="https://campaign2.naver.com/x", status="visited", message="ok"),
            np.RunDetail(run_id=r3.id, user_id="a", status="error", message="No module named 'playwright'"),
        ])


def test_one_row_per_day_with_total_points_newest_first(tmp_path):
    db_path = str(tmp_path / "np.db")
    _seed(db_path)
    days = np.daily_point_summary(db_path)
    assert [d["date"] for d in days] == ["2026-12-07", "2026-12-06"]
    assert days[1]["points"] == 15
    assert days[0]["points"] == 0
    assert days[0]["error_count"] == 1
    assert days[1]["error_count"] == 0


def test_day_details_lists_runs_by_account_and_items(tmp_path):
    db_path = str(tmp_path / "np.db")
    _seed(db_path)
    detail = np.day_point_details(db_path, "2026-12-06")
    assert detail["points"] == 15
    rows = [(r["started_at"][11:16], r["user_id"], r["estimated_points"]) for r in detail["accounts"]]
    assert rows == [("09:00", "a", 7), ("09:00", "b", 3), ("21:00", "a", 5)]
    assert [i["url"] for i in detail["items"]] == ["https://campaign2.naver.com/x"]


def test_day_details_rejects_bad_date(tmp_path):
    db_path = str(tmp_path / "np.db")
    _seed(db_path)
    assert np.day_point_details(db_path, "x'; drop")["accounts"] == []
