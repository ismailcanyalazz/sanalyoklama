"""Yoklama iş kuralları: kayıt üretimi, QR ile işaretleme, güvenlik kontrolleri."""
from datetime import date, datetime, timedelta

import pytest

from app.extensions import db
from app.models import (
    PRESENT_LIKE,
    STATUS_ABSENT,
    STATUS_EXCUSED,
    STATUS_PRESENT,
    AttendanceRecord,
    AuditLog,
    Leave,
)
from app.services import (
    AttendanceError,
    autoclose_expired_sessions,
    close_session,
    create_session,
    mark_attendance_by_code,
    mark_attendance_with_identity,
    resolve_student_identity,
    update_record_manually,
)
from app.utils.security import totp
from app.utils.text import names_match, normalize_student_no


def test_session_creates_record_for_every_student(open_session, students):
    assert len(open_session.records) == len(students)
    assert all(record.status == STATUS_ABSENT for record in open_session.records)


def test_second_open_session_is_blocked(app, staff_user, open_session):
    with pytest.raises(AttendanceError):
        create_session(
            creator=staff_user,
            title="İkinci Oturum",
            session_date=date.today(),
            start_time=open_session.start_time,
            end_time=open_session.end_time,
        )


def test_valid_code_marks_student_present(open_session, students):
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    record = mark_attendance_by_code(
        student=students[0], session_id=open_session.id, code=code,
        device_id="cihaz-1",
    )
    assert record.status == STATUS_PRESENT
    assert record.method == "qr"
    assert record.status in PRESENT_LIKE


def test_invalid_code_is_rejected_and_logged(open_session, students):
    with pytest.raises(AttendanceError) as error:
        mark_attendance_by_code(
            student=students[0], session_id=open_session.id, code="000000",
            device_id="cihaz-1",
        )
    assert error.value.code == "invalid_code"
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_same_student_cannot_scan_twice(open_session, students):
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    mark_attendance_by_code(
        student=students[0], session_id=open_session.id, code=code,
        device_id="cihaz-1",
    )
    with pytest.raises(AttendanceError) as error:
        mark_attendance_by_code(
            student=students[0], session_id=open_session.id, code=code,
            device_id="cihaz-1",
        )
    assert error.value.code == "duplicate"


def test_same_device_cannot_mark_two_students(open_session, students):
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    mark_attendance_by_code(
        student=students[0], session_id=open_session.id, code=code,
        device_id="ortak-cihaz",
    )
    with pytest.raises(AttendanceError) as error:
        mark_attendance_by_code(
            student=students[1], session_id=open_session.id, code=code,
            device_id="ortak-cihaz",
        )
    assert error.value.code == "device_conflict"


def test_closed_session_rejects_scan(open_session, students, staff_user):
    close_session(open_session, actor=staff_user)
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    with pytest.raises(AttendanceError) as error:
        mark_attendance_by_code(
            student=students[0], session_id=open_session.id, code=code,
            device_id="cihaz-2",
        )
    assert error.value.code == "closed"


def test_expired_session_is_closed_automatically(open_session):
    open_session.closes_at = datetime.now() - timedelta(minutes=1)
    db.session.commit()
    assert autoclose_expired_sessions() == 1
    assert not open_session.is_open
    assert AuditLog.query.filter_by(action="session_autoclose").count() == 1


def test_manual_update_records_note_and_actor(open_session, students, staff_user):
    record = AttendanceRecord.query.filter_by(
        session_id=open_session.id, student_id=students[2].id
    ).first()
    update_record_manually(
        record=record, status=STATUS_EXCUSED, note="Ailesinin yanına gitti.",
        actor=staff_user,
    )
    assert record.status == STATUS_EXCUSED
    assert record.method == "manual"
    assert record.updated_by_id == staff_user.id
    assert AuditLog.query.filter_by(action="record_manual_update").count() == 1


# --------------------------------------------------------------------------- #
# Kimlik doğrulama (okul numarası + ad soyad)
# --------------------------------------------------------------------------- #
def test_identity_resolves_student(app, students):
    student = students[0]
    assert resolve_student_identity(student.student_no, student.full_name) is student


def test_identity_ignores_case_and_turkish_letters(app, students):
    student = students[0]  # "Ayşe Yılmaz"
    assert resolve_student_identity(student.student_no, "ayse yilmaz") is student
    assert resolve_student_identity(student.student_no, "AYŞE YILMAZ") is student
    # Ad-soyad sırası ve fazladan boşluk da tolere edilir
    assert resolve_student_identity(student.student_no, " yılmaz   ayşe ") is student


def test_identity_rejects_wrong_name(app, students):
    with pytest.raises(AttendanceError) as error:
        resolve_student_identity(students[0].student_no, "Başka Kişi")
    assert error.value.code == "identity_mismatch"
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_identity_rejects_unknown_number(app):
    with pytest.raises(AttendanceError) as error:
        resolve_student_identity("000000000", "Ayşe Yılmaz")
    assert error.value.code == "identity_mismatch"


def test_identity_requires_both_fields(app, students):
    with pytest.raises(AttendanceError) as error:
        resolve_student_identity(students[0].student_no, "   ")
    assert error.value.code == "missing_identity"


def test_identity_rejects_inactive_student(app, students):
    students[0].is_active_account = False
    db.session.commit()
    with pytest.raises(AttendanceError) as error:
        resolve_student_identity(students[0].student_no, students[0].full_name)
    assert error.value.code == "inactive"


def test_identity_scan_marks_student_present(open_session, students):
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    record = mark_attendance_with_identity(
        student_no=students[0].student_no,
        full_name=students[0].full_name,
        session_id=open_session.id,
        code=code,
        device_id="telefon-1",
    )
    assert record.status == STATUS_PRESENT
    assert record.student_id == students[0].id


def test_identity_scan_needs_valid_code_before_identity(open_session, students):
    """Geçersiz kodla gelen istek, kimlik doğru olsa da reddedilir."""
    with pytest.raises(AttendanceError) as error:
        mark_attendance_with_identity(
            student_no=students[0].student_no,
            full_name=students[0].full_name,
            session_id=open_session.id,
            code="000000",
            device_id="telefon-1",
        )
    assert error.value.code == "invalid_code"


def test_name_normalization_helpers():
    assert names_match("Ayşe Yılmaz", "ayse yilmaz")
    assert names_match("İrem Öztürk", "irem ozturk")
    assert names_match("Ayşe Yılmaz", "Yılmaz Ayşe")
    assert not names_match("Ayşe Yılmaz", "Ayşe Kaya")
    assert not names_match("Ayşe Yılmaz", "")
    assert normalize_student_no(" 2023-001 01 ") == "202300101"


def test_leave_marks_student_excused_on_new_session(app, staff_user, students):
    db.session.add(
        Leave(
            student_id=students[0].id,
            leave_type="izin",
            start_date=date.today(),
            end_date=date.today(),
            created_by_id=staff_user.id,
        )
    )
    db.session.commit()

    start = datetime.now()
    session_obj = create_session(
        creator=staff_user,
        title="İzinli Testi",
        session_date=date.today(),
        start_time=start.time().replace(microsecond=0),
        end_time=(start + timedelta(minutes=20)).time().replace(microsecond=0),
    )
    record = AttendanceRecord.query.filter_by(
        session_id=session_obj.id, student_id=students[0].id
    ).first()
    assert record.status == STATUS_EXCUSED


# --------------------------------------------------------------------------- #
# Cihaz kimliği (device_id) çerezi ve atomik tek-cihaz kilidi
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad_device_id", ["", "   ", None])
def test_empty_or_null_device_id_is_rejected_and_logged(
    open_session, students, bad_device_id
):
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    with pytest.raises(AttendanceError) as error:
        mark_attendance_by_code(
            student=students[0],
            session_id=open_session.id,
            code=code,
            device_id=bad_device_id,
        )
    assert error.value.code == "missing_device"
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_device_cookie_persists_across_qr_refresh(client, open_session):
    import re
    import time
    from app.utils.security import DEVICE_COOKIE_NAME

    now_ts = time.time()
    code_1 = totp(
        open_session.secret, step=open_session.refresh_seconds, timestamp=now_ts
    )
    resp_1 = client.get(f"/yoklama/{open_session.id}/{code_1}")
    assert resp_1.status_code == 200

    set_cookies = resp_1.headers.getlist("Set-Cookie")
    device_headers = [h for h in set_cookies if h.startswith(f"{DEVICE_COOKIE_NAME}=")]
    assert device_headers, "İlk istekte device_id çerezi oluşturulmalıdır."
    cookie_header = device_headers[0]
    assert "HttpOnly" in cookie_header
    assert "SameSite=Lax" in cookie_header
    assert "Max-Age=" in cookie_header

    first_device_id = re.search(
        rf"{DEVICE_COOKIE_NAME}=([^;]+)", cookie_header
    ).group(1)

    # QR yenilendiğinde (sonraki TOTP penceresi) yeni kodla istek atılır
    code_2 = totp(
        open_session.secret,
        step=open_session.refresh_seconds,
        timestamp=now_ts + open_session.refresh_seconds,
    )
    resp_2 = client.get(f"/yoklama/{open_session.id}/{code_2}")
    assert resp_2.status_code == 200
    cookie_header_2 = [
        h
        for h in resp_2.headers.getlist("Set-Cookie")
        if h.startswith(f"{DEVICE_COOKIE_NAME}=")
    ][0]
    second_device_id = re.search(
        rf"{DEVICE_COOKIE_NAME}=([^;]+)", cookie_header_2
    ).group(1)
    assert second_device_id == first_device_id


def test_same_device_cannot_submit_two_students_via_http(
    client, open_session, students
):
    import re
    import time
    from app.utils.security import DEVICE_COOKIE_NAME

    now_ts = time.time()
    code_1 = totp(
        open_session.secret, step=open_session.refresh_seconds, timestamp=now_ts
    )
    form_1 = client.get(f"/yoklama/{open_session.id}/{code_1}")
    ticket_1 = re.search(
        r'name="ticket"\s+value="([^"]+)"', form_1.get_data(as_text=True)
    ).group(1)
    device_cookie = client.get_cookie(DEVICE_COOKIE_NAME)
    assert device_cookie is not None

    resp_1 = client.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_1,
            "student_no": students[0].student_no,
            "full_name": students[0].full_name,
        },
    )
    assert resp_1.status_code == 200
    rec_1 = AttendanceRecord.query.filter_by(
        session_id=open_session.id, student_id=students[0].id
    ).first()
    assert rec_1.status == STATUS_PRESENT
    assert rec_1.device_id == device_cookie.value

    # Farklı (yenilenmiş) QR kodu ile aynı cihazdan ikinci öğrenci denemesi
    code_2 = totp(
        open_session.secret,
        step=open_session.refresh_seconds,
        timestamp=now_ts + open_session.refresh_seconds,
    )
    form_2 = client.get(f"/yoklama/{open_session.id}/{code_2}")
    ticket_2 = re.search(
        r'name="ticket"\s+value="([^"]+)"', form_2.get_data(as_text=True)
    ).group(1)

    resp_2 = client.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_2,
            "student_no": students[1].student_no,
            "full_name": students[1].full_name,
        },
    )
    assert resp_2.status_code == 400
    assert "bu cihazdan bu oturumda zaten yoklama verildi" in resp_2.get_data(
        as_text=True
    ).lower()

    rec_2 = AttendanceRecord.query.filter_by(
        session_id=open_session.id, student_id=students[1].id
    ).first()
    assert rec_2.status == STATUS_ABSENT
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_submit_without_device_cookie_is_rejected_and_logged(
    client, open_session, students
):
    resp = client.post(
        "/yoklama/kaydet",
        data={
            "ticket": "gecersiz-bilet",
            "student_no": students[0].student_no,
            "full_name": students[0].full_name,
        },
    )
    assert resp.status_code == 400
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_new_cookie_with_same_client_device_id_is_rejected(
    app, open_session, students
):
    """Çerez sıfırlansa bile localStorage (client_device_id) aynıysa ikinci öğrenci reddedilir."""
    import re

    c1 = app.test_client()
    code = totp(open_session.secret, step=open_session.refresh_seconds)
    form_1 = c1.get(f"/yoklama/{open_session.id}/{code}")
    html_1 = form_1.get_data(as_text=True)
    ticket_1 = re.search(r'name="ticket"\s+value="([^"]+)"', html_1).group(1)
    dev_1 = re.search(
        r'name="client_device_id"\s+id="client_device_id"\s+value="([^"]+)"',
        html_1,
    ).group(1)

    r1 = c1.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_1,
            "client_device_id": dev_1,
            "student_no": students[0].student_no,
            "full_name": students[0].full_name,
        },
    )
    assert r1.status_code == 200

    # Yeni tarayıcı çerezi (farklı test_client) ama aynı localStorage client_device_id
    c2 = app.test_client()
    form_2 = c2.get(f"/yoklama/{open_session.id}/{code}")
    ticket_2 = re.search(
        r'name="ticket"\s+value="([^"]+)"', form_2.get_data(as_text=True)
    ).group(1)

    r2 = c2.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_2,
            "client_device_id": dev_1,
            "student_no": students[1].student_no,
            "full_name": students[1].full_name,
        },
    )
    assert r2.status_code == 400
    assert "bu cihazdan bu oturumda zaten yoklama verildi" in r2.get_data(
        as_text=True
    ).lower()
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1


def test_private_browsing_same_fingerprint_is_rejected(
    app, open_session, students
):
    """Gizli sekme / farklı tarayıcıda çerez ve localStorage sıfırlansa bile
    aynı cihaz parmak izi (device_fp) ile ikinci öğrenci reddedilir.
    """
    import re

    fp = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    code = totp(open_session.secret, step=open_session.refresh_seconds)

    c1 = app.test_client()
    form_1 = c1.get(f"/yoklama/{open_session.id}/{code}")
    ticket_1 = re.search(
        r'name="ticket"\s+value="([^"]+)"', form_1.get_data(as_text=True)
    ).group(1)
    r1 = c1.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_1,
            "device_fp": fp,
            "student_no": students[0].student_no,
            "full_name": students[0].full_name,
        },
    )
    assert r1.status_code == 200

    # Gizli sekme: yeni çerez ve yeni client_device_id, ama aynı device_fp
    c2 = app.test_client()
    form_2 = c2.get(f"/yoklama/{open_session.id}/{code}")
    ticket_2 = re.search(
        r'name="ticket"\s+value="([^"]+)"', form_2.get_data(as_text=True)
    ).group(1)
    r2 = c2.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket_2,
            "client_device_id": "yeni-gizli-sekme-id",
            "device_fp": fp,
            "student_no": students[1].student_no,
            "full_name": students[1].full_name,
        },
    )
    assert r2.status_code == 400
    assert "bu cihazdan bu oturumda zaten yoklama verildi" in r2.get_data(
        as_text=True
    ).lower()
    assert AuditLog.query.filter_by(action="scan_rejected").count() == 1
