"""Genel sayfalar ve rol bazlı yönlendirme."""
from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user

from ..services import get_open_session

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Karşılama sayfası.

    Yoklama açıkken, giriş yapmış görevli/yönetici bu sayfada doğrudan QR
    kodu görür; yurt bilgisayarı ana ekranı açık bırakıp yoklama aldırabilir.
    QR yalnızca giriş yapmış kullanıcıya gösterilir: herkese açık olsaydı,
    yurtta olmayan bir öğrenci de siteyi açıp kodu okutabilir ve sistemin
    "ekranın önünde bulunma" şartı anlamsızlaşırdı.
    """
    if current_user.is_authenticated and current_user.can_manage_attendance:
        open_session = get_open_session()
        if open_session is not None:
            return render_template("index.html", open_session=open_session)
        if current_user.is_admin:
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("staff.dashboard"))

    # Öğrenciler giriş yapmaz; karşılama sayfasından yoklama akışına geçerler.
    return render_template("index.html", open_session=None)


@main_bp.route("/hakkinda")
def about():
    return render_template("about.html")


@main_bp.route("/saglik")
def healthcheck():
    """Bulut servislerinin uygulamanın ayakta olup olmadığını kontrolü için."""
    return {"status": "ok"}
