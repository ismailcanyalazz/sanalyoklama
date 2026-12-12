"""Aynı telefondan birden fazla öğrencinin yoklama vermesinin engellenmesi.

Bir "telefon" testlerde şu üçlüyle temsil edilir:
* test istemcisi (çerez kavanozu = tarayıcı; yeni istemci = gizli sekme /
  ikinci tarayıcı),
* `storage` sözlüğü (tarayıcının localStorage'ı),
* `hint` (tarayıcıdan bağımsız donanım özellikleri; aynı telefonda aynıdır).
"""
import re
from datetime import timedelta

from app.extensions import db
from app.models import (
    STATUS_PRESENT,
    AttendanceRecord,
    AuditLog,
    StudentDevice,
    now,
)
from app.services import close_session, create_session
from app.utils.security import DEVICE_COOKIE_NAME
from tests.conftest import login, open_scan_form

PHONE_A_HINT = "390x844|3|5|6|Europe/Istanbul"
PHONE_B_HINT = "412x915|2.63|5|8|Europe/Istanbul"


def scan(client, session_obj, student, *, storage=None, hint=PHONE_A_HINT):
    """Tarayıcının yaptığını taklit eder: QR'ı okut, formu gönder."""
    response, ticket = open_scan_form(client, session_obj)
    html = response.get_data(as_text=True)
    match = re.search(r'name="client_device_id"[^>]*value="([^"]*)"', html)
    page_id = match.group(1) if match else ""
    client_id = page_id
    if storage is not None:  # device_guard.js davranışı
        if storage.get("id"):
            client_id = storage["id"]
        else:
            storage["id"] = page_id
    return client.post(
        "/yoklama/kaydet",
        data={
            "ticket": ticket,
            "student_no": student.student_no,
            "full_name": student.full_name,
            "client_device_id": client_id,
            "device_hint": hint,
        },
    )


def is_present(session_obj, student) -> bool:
    record = AttendanceRecord.query.filter_by(
        session_id=session_obj.id, student_id=student.id
    ).first()
    return record is not None and record.status == STATUS_PRESENT


def new_session(staff_user, previous):
    close_session(previous, actor=staff_user)
    start = now()
    return create_session(
        creator=staff_user,
        title="Ertesi Gün",
        session_date=start.date(),
        start_time=start.time().replace(microsecond=0),
        end_time=(start + timedelta(minutes=30)).time().replace(microsecond=0),
        refresh_seconds=15,
    )


# --------------------------------------------------------------------------- #
# Durum A: aynı QR / aynı oturum
# --------------------------------------------------------------------------- #
def test_same_browser_second_student_rejected(app, open_session, students):
    phone = app.test_client()
    assert scan(phone, open_session, students[0]).status_code == 200
    response = scan(phone, open_session, students[1])
    assert response.status_code == 400
    assert not is_present(open_session, students[1])


def test_cookie_cleared_but_storage_kept_still_rejected(app, open_session, students):
    phone, storage = app.test_client(), {}
    scan(phone, open_session, students[0], storage=storage)
    phone.delete_cookie(DEVICE_COOKIE_NAME)
    response = scan(phone, open_session, students[1], storage=storage)
    assert response.status_code == 400
    assert not is_present(open_session, students[1])


# --------------------------------------------------------------------------- #
# Durum B: farklı QR / sonraki oturumlar
# --------------------------------------------------------------------------- #
def note_of(session_obj, student):
    return AttendanceRecord.query.filter_by(
        session_id=session_obj.id, student_id=student.id
    ).first().note


def test_real_scenario_own_phone_private_mode_next_session_is_accepted(
    app, open_session, students, staff_user
):
    """Günlükte görülen gerçek durum (12.12.2026 13:45 / 13:55):

    1. oturum: İsmail kendi iPhone'undan okutur (kabul). Arkadaşları aynı
       telefondan gizli sekmeyle dener (şüpheli işaretlenir).
    2. oturum: Safari gizli modda kaldığı için İsmail'in kendi okutması yeni
       bir tarayıcı kimliğiyle gelir. Bu, gerçek öğrencinin başına da gelir:
       REDDEDİLMEMELİ.
    """
    normal = app.test_client()
    assert scan(normal, open_session, students[0], storage={}).status_code == 200
    assert scan(app.test_client(), open_session, students[1], storage={}).status_code == 200
    assert note_of(open_session, students[1]).startswith("⚠")

    second = new_session(staff_user, open_session)
    private_tab = app.test_client()
    response = scan(private_tab, second, students[0], storage={})
    assert response.status_code == 200
    assert is_present(second, students[0])
    assert "görevlisine bildirildi".encode() in response.data
    # yalnızca bilgi notu (kırmızı değil)
    assert note_of(second, students[0]).startswith("Bilgi:")


def test_same_browser_next_session_owner_present_is_rejected(
    app, open_session, students, staff_user
):
    phone = app.test_client()
    scan(phone, open_session, students[0])
    second = new_session(staff_user, open_session)
    assert scan(phone, second, students[0]).status_code == 200
    response = scan(phone, second, students[1])
    assert response.status_code == 400
    assert not is_present(second, students[1])


def test_owners_old_browser_rejected_while_owner_present_from_other_phone(
    app, open_session, students, staff_user
):
    """Ayşe'nin eski tarayıcısı (localStorage kimliği) Elif için kullanılıyor;
    Ayşe bu oturumda başka telefondan yoklama vermiş: kesin hile."""
    old_phone, old_storage = app.test_client(), {}
    scan(old_phone, open_session, students[0], storage=old_storage)
    second = new_session(staff_user, open_session)
    scan(app.test_client(), second, students[0], storage={}, hint=PHONE_B_HINT)
    old_phone.delete_cookie(DEVICE_COOKIE_NAME)
    response = scan(old_phone, second, students[1], storage=old_storage)
    assert response.status_code == 400
    assert not is_present(second, students[1])


def test_lent_phone_in_past_session_is_accepted_but_flagged(
    app, open_session, students, staff_user
):
    """Elif, dün Ayşe'nin kullandığı tarayıcıdan bugün yoklama veriyor; Ayşe
    bugün yok. Engellenmez (telefon el değiştirmiş olabilir), işaretlenir."""
    phone = app.test_client()
    scan(phone, open_session, students[0])
    second = new_session(staff_user, open_session)
    response = scan(phone, second, students[1])
    assert response.status_code == 200
    note = note_of(second, students[1])
    assert note.startswith("⚠") and students[0].full_name in note


def test_incognito_on_friends_phone_next_session_is_flagged(
    app, open_session, students, staff_user
):
    ayse_phone = app.test_client()
    elif_phone = app.test_client()
    scan(ayse_phone, open_session, students[0], storage={})
    scan(elif_phone, open_session, students[1], storage={}, hint=PHONE_B_HINT)

    second = new_session(staff_user, open_session)
    assert scan(ayse_phone, second, students[0]).status_code == 200
    response = scan(app.test_client(), second, students[1], storage={})
    assert response.status_code == 200
    note = note_of(second, students[1])
    assert note.startswith("⚠")
    assert students[0].full_name in note and "tanınmadı" in note
    assert AuditLog.query.filter_by(action="device_suspect").count() == 1


def test_student_returns_with_own_phone_each_session(
    app, open_session, students, staff_user
):
    phone, storage = app.test_client(), {}
    assert scan(phone, open_session, students[0], storage=storage).status_code == 200
    second = new_session(staff_user, open_session)
    assert scan(phone, second, students[0], storage=storage).status_code == 200
    assert is_present(second, students[0])
    assert not note_of(second, students[0])


def test_cookie_lost_storage_kept_own_student_accepted(
    app, open_session, students, staff_user
):
    phone, storage = app.test_client(), {}
    scan(phone, open_session, students[0], storage=storage)
    second = new_session(staff_user, open_session)
    phone.delete_cookie(DEVICE_COOKIE_NAME)
    assert scan(phone, second, students[0], storage=storage).status_code == 200
    assert not note_of(second, students[0])
    assert StudentDevice.query.filter_by(student_id=students[0].id).count() == 2


def test_strict_mode_rejects_unrecognized_browser(
    app, open_session, students, staff_user
):
    app.config["DEVICE_BINDING_STRICT"] = True
    scan(app.test_client(), open_session, students[0], storage={})
    second = new_session(staff_user, open_session)
    response = scan(app.test_client(), second, students[0], storage={})
    assert response.status_code == 400
    assert "kayıtlı telefonunuzun".encode() in response.data


# --------------------------------------------------------------------------- #
# İlk kayıt: gizli sekme şüpheli olarak işaretlenir
# --------------------------------------------------------------------------- #
def test_first_time_incognito_on_same_phone_is_flagged(app, open_session, students):
    scan(app.test_client(), open_session, students[0], storage={})
    response = scan(app.test_client(), open_session, students[1], storage={})
    assert response.status_code == 200
    note = note_of(open_session, students[1])
    assert note.startswith("⚠") and students[0].full_name in note
    assert AuditLog.query.filter_by(action="device_suspect").count() == 1


def test_different_phone_is_not_flagged(app, open_session, students):
    scan(app.test_client(), open_session, students[0], storage={})
    scan(app.test_client(), open_session, students[1], storage={}, hint=PHONE_B_HINT)
    assert is_present(open_session, students[1])
    assert not note_of(open_session, students[1])


# --------------------------------------------------------------------------- #
# Çerezsiz istekler, atomiklik, görevli sıfırlaması
# --------------------------------------------------------------------------- #
def test_manual_entry_without_cookie_is_rejected(app, open_session, students):
    from app.utils.security import totp

    client = app.test_client()
    for student in students[:2]:
        code = totp(open_session.secret, step=open_session.refresh_seconds)
        response = client.post(
            "/yoklama",
            data={"code": code, "student_no": student.student_no,
                  "full_name": student.full_name},
        )
        client.delete_cookie(DEVICE_COOKIE_NAME)
        assert response.status_code == 400
        assert not is_present(open_session, student)


def test_device_id_is_globally_unique(app, students):
    from sqlalchemy.exc import IntegrityError
    import pytest

    db.session.add(StudentDevice(student_id=students[0].id, device_id="ayni"))
    db.session.commit()
    db.session.add(StudentDevice(student_id=students[1].id, device_id="ayni"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_staff_reset_clears_devices(app, open_session, students, staff_user):
    scan(app.test_client(), open_session, students[0], storage={})
    staff = app.test_client()
    login(staff, "gorevli", "Gorevli1234!")
    page = staff.get(f"/yonetim/ogrenci/{students[0].id}")
    assert "Kayıtlı Telefon".encode() in page.data
    response = staff.post(f"/yonetim/ogrenci/{students[0].id}/cihaz-sifirla")
    assert response.status_code == 302
    assert StudentDevice.query.filter_by(student_id=students[0].id).count() == 0
    assert AuditLog.query.filter_by(action="device_reset").count() == 1

    # sıfırlamadan sonra yeni telefon işaretsiz kabul edilir
    second = new_session(staff_user, open_session)
    assert scan(app.test_client(), second, students[0], storage={}, hint=PHONE_B_HINT).status_code == 200
    assert not note_of(second, students[0])


def test_deleting_student_removes_devices(app, open_session, students):
    scan(app.test_client(), open_session, students[0])
    db.session.delete(students[0])
    db.session.commit()
    assert StudentDevice.query.count() == 0
