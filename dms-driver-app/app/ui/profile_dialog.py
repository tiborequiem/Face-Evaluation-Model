"""Employee Profile & Employer Affiliations dialog for the Driver Client."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QLocale, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.ui.avatar_utils import apply_avatar_to_label
from app.workers import ApiCallWorker, ProfilePhotoCaptureWorker, retire_qthread


class ProfileDialog(QDialog):
    """Displays & edits driver profile, live portrait capture, and employer affiliations."""

    driver_updated = Signal(dict)

    def __init__(
        self,
        api_client: DriverApiClient,
        driver: dict[str, Any],
        camera_index: int = 0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._driver: dict[str, Any] = dict(driver)
        self._camera_index = int(camera_index)
        self._closed = False
        self._photo_worker: Optional[ProfilePhotoCaptureWorker] = None
        self._api_workers: list[ApiCallWorker] = []
        self._init_timer = QTimer(self)
        self._init_timer.setSingleShot(True)
        self._init_timer.timeout.connect(self._init_async_loads)

        self.setWindowTitle("Employee Profile & Employers")
        self.setMinimumWidth(680)
        self.setMinimumHeight(600)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QLabel("EMPLOYEE PROFILE // FACE & EMPLOYERS")
        header.setObjectName("BrandTitle")
        root.addWidget(header)

        self.status_banner = QLabel()
        self.status_banner.setObjectName("InlineError")
        self.status_banner.setWordWrap(True)
        self.status_banner.hide()
        root.addWidget(self.status_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("ScrollContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 4, 0)
        body.setSpacing(12)

        # Profile Card: Face Photo + Editable Details
        profile_card = QFrame()
        profile_card.setObjectName("Card")
        prof_layout = QHBoxLayout(profile_card)
        prof_layout.setContentsMargins(16, 16, 16, 16)
        prof_layout.setSpacing(16)

        avatar_col = QVBoxLayout()
        avatar_col.setSpacing(8)
        avatar_col.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.avatar_label = QLabel("--")
        self.avatar_label.setObjectName("ProfileAvatar")
        self.avatar_label.setFixedSize(116, 116)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar_col.addWidget(self.avatar_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.photo_preview = QLabel("Live preview")
        self.photo_preview.setObjectName("CameraPreview")
        self.photo_preview.setFixedSize(160, 120)
        self.photo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_preview.hide()
        avatar_col.addWidget(self.photo_preview, alignment=Qt.AlignmentFlag.AlignCenter)

        photo_btns = QHBoxLayout()
        photo_btns.setSpacing(6)
        self.capture_photo_btn = QPushButton("Update Photo")
        self.capture_photo_btn.clicked.connect(self._toggle_photo_camera)
        self.snap_btn = QPushButton("Snap")
        self.snap_btn.setObjectName("PrimaryBtn")
        self.snap_btn.hide()
        self.snap_btn.clicked.connect(self._request_snap)
        photo_btns.addWidget(self.capture_photo_btn)
        photo_btns.addWidget(self.snap_btn)
        avatar_col.addLayout(photo_btns)
        prof_layout.addLayout(avatar_col)

        info_col = QVBoxLayout()
        info_col.setSpacing(8)
        self.email_label = QLabel("--")
        self.email_label.setObjectName("MonoSmall")
        self.face_badge = QLabel("--")
        self.face_badge.setObjectName("StatusBadgeOk")

        form_grid = QGridLayout()
        form_grid.setHorizontalSpacing(10)
        form_grid.setVerticalSpacing(6)

        lbl_name = QLabel("FULL NAME")
        lbl_name.setObjectName("FieldLabel")
        self.name_edit = QLineEdit()

        lbl_lic = QLabel("LICENSE ID")
        lbl_lic.setObjectName("FieldLabel")
        self.license_edit = QLineEdit()

        lbl_exp = QLabel("EXPERIENCE (YRS)")
        lbl_exp.setObjectName("FieldLabel")
        self.exp_spin = QSpinBox()
        self.exp_spin.setLocale(QLocale.c())
        self.exp_spin.setRange(0, 70)

        form_grid.addWidget(lbl_name, 0, 0, 1, 2)
        form_grid.addWidget(self.name_edit, 1, 0, 1, 2)
        form_grid.addWidget(lbl_lic, 2, 0)
        form_grid.addWidget(lbl_exp, 2, 1)
        form_grid.addWidget(self.license_edit, 3, 0)
        form_grid.addWidget(self.exp_spin, 3, 1)

        save_row = QHBoxLayout()
        save_row.addWidget(self.face_badge)
        save_row.addStretch(1)
        self.save_profile_btn = QPushButton("Save Profile")
        self.save_profile_btn.setObjectName("PrimaryBtn")
        self.save_profile_btn.clicked.connect(self._handle_save_profile)
        save_row.addWidget(self.save_profile_btn)

        info_col.addWidget(self.email_label)
        info_col.addLayout(form_grid)
        info_col.addLayout(save_row)
        prof_layout.addLayout(info_col, stretch=1)
        body.addWidget(profile_card)

        # Employer Affiliations Card
        emp_card = QFrame()
        emp_card.setObjectName("Card")
        emp_layout = QVBoxLayout(emp_card)
        emp_layout.setContentsMargins(16, 14, 16, 16)
        emp_layout.setSpacing(10)

        emp_title = QLabel("EMPLOYER AFFILIATIONS")
        emp_title.setObjectName("SectionHeading")
        emp_layout.addWidget(emp_title)

        self.affiliations_container = QVBoxLayout()
        self.affiliations_container.setSpacing(6)
        emp_layout.addLayout(self.affiliations_container)

        join_lbl = QLabel("JOIN OR SWITCH TO ANOTHER EMPLOYER")
        join_lbl.setObjectName("FieldLabel")
        emp_layout.addWidget(join_lbl)

        join_row = QHBoxLayout()
        join_row.setSpacing(8)
        self.employer_combo = QComboBox()
        self.employer_combo.addItem("Loading employers...", None)
        self.primary_chk = QCheckBox("Primary")
        self.primary_chk.setChecked(True)
        self.join_btn = QPushButton("Join Employer")
        self.join_btn.setObjectName("PrimaryBtn")
        self.join_btn.setEnabled(False)
        self.join_btn.clicked.connect(self._handle_join_employer)
        join_row.addWidget(self.employer_combo, stretch=1)
        join_row.addWidget(self.primary_chk)
        join_row.addWidget(self.join_btn)
        emp_layout.addLayout(join_row)

        body.addWidget(emp_card)

        # Medical Profile & Fitness Certificate Card
        med_card = QFrame()
        med_card.setObjectName("Card")
        med_layout = QVBoxLayout(med_card)
        med_layout.setContentsMargins(16, 14, 16, 16)
        med_layout.setSpacing(10)

        med_hdr = QHBoxLayout()
        med_title = QLabel("MEDICAL EVALUATION & FITNESS CERTIFICATE")
        med_title.setObjectName("SectionHeading")
        self.med_status_badge = QLabel("UNRECORDED")
        self.med_status_badge.setObjectName("StatusBadgeWarn")
        med_hdr.addWidget(med_title)
        med_hdr.addStretch(1)
        med_hdr.addWidget(self.med_status_badge)
        med_layout.addLayout(med_hdr)

        cond_grid = QGridLayout()
        cond_grid.setHorizontalSpacing(10)
        cond_grid.setVerticalSpacing(6)
        self.chk_hypertension = QCheckBox("Hypertension (High BP)")
        self.chk_diabetes = QCheckBox("Diabetes (Type 1 / Type 2)")
        self.chk_sleep_apnea = QCheckBox("Sleep Apnea")
        self.chk_vision = QCheckBox("Corrective Lenses Required")
        self.chk_sedating = QCheckBox("Drowsiness-Risk Medication")
        cond_grid.addWidget(self.chk_hypertension, 0, 0)
        cond_grid.addWidget(self.chk_diabetes, 0, 1)
        cond_grid.addWidget(self.chk_sleep_apnea, 1, 0)
        cond_grid.addWidget(self.chk_vision, 1, 1)
        cond_grid.addWidget(self.chk_sedating, 2, 0, 1, 2)
        med_layout.addLayout(cond_grid)

        med_fields = QGridLayout()
        med_fields.setHorizontalSpacing(8)
        med_fields.setVerticalSpacing(6)
        c_locale = QLocale.c()

        lbl_cert = QLabel("CERT EXPIRY (YYYY-MM-DD)")
        lbl_cert.setObjectName("FieldLabel")
        self.med_cert_edit = QLineEdit()
        self.med_cert_edit.setPlaceholderText("2027-06-30")

        lbl_rbp = QLabel("RESTING BP (SYS / DIA)")
        lbl_rbp.setObjectName("FieldLabel")
        bp_row = QHBoxLayout()
        bp_row.setSpacing(6)
        self.med_sys_spin = QSpinBox()
        self.med_sys_spin.setLocale(c_locale)
        self.med_sys_spin.setRange(0, 260)
        self.med_sys_spin.setSpecialValueText("--")
        self.med_dia_spin = QSpinBox()
        self.med_dia_spin.setLocale(c_locale)
        self.med_dia_spin.setRange(0, 160)
        self.med_dia_spin.setSpecialValueText("--")
        bp_row.addWidget(self.med_sys_spin)
        bp_row.addWidget(QLabel("/"))
        bp_row.addWidget(self.med_dia_spin)

        lbl_bglu = QLabel("GLUCOSE (mg/dL)")
        lbl_bglu.setObjectName("FieldLabel")
        self.med_glu_spin = QDoubleSpinBox()
        self.med_glu_spin.setLocale(c_locale)
        self.med_glu_spin.setRange(0.0, 600.0)
        self.med_glu_spin.setDecimals(0)
        self.med_glu_spin.setSpecialValueText("--")
        self.med_sys_spin.setMinimumWidth(78)
        self.med_dia_spin.setMinimumWidth(78)
        self.med_glu_spin.setMinimumWidth(84)
        self.med_cert_edit.setMinimumWidth(120)

        lbl_mnotes = QLabel("PRIVATE DRIVER MEDICAL NOTES (NOT SHARED WITH EMPLOYER)")
        lbl_mnotes.setObjectName("FieldLabel")
        self.med_notes_edit = QLineEdit()
        self.med_notes_edit.setPlaceholderText("Medication timing, doctor notes, etc.")

        med_fields.addWidget(lbl_cert, 0, 0)
        med_fields.addWidget(lbl_rbp, 0, 1)
        med_fields.addWidget(lbl_bglu, 0, 2)
        med_fields.addWidget(self.med_cert_edit, 1, 0)
        med_fields.addLayout(bp_row, 1, 1)
        med_fields.addWidget(self.med_glu_spin, 1, 2)
        med_fields.addWidget(lbl_mnotes, 2, 0, 1, 3)
        med_fields.addWidget(self.med_notes_edit, 3, 0, 1, 3)
        med_layout.addLayout(med_fields)

        med_btn_row = QHBoxLayout()
        med_btn_row.addStretch(1)
        self.save_med_btn = QPushButton("Save Medical Profile")
        self.save_med_btn.setObjectName("PrimaryBtn")
        self.save_med_btn.clicked.connect(self._handle_save_medical)
        med_btn_row.addWidget(self.save_med_btn)
        med_layout.addLayout(med_btn_row)

        body.addWidget(med_card)
        body.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self._render_driver()
        self._init_timer.start(0)

    def _init_async_loads(self) -> None:
        if self._closed:
            return
        self._refresh_from_backend()
        self._load_employers()
        self._load_medical_profile()

    def _run_api(self, fn, callback) -> None:
        if self._closed:
            return
        worker = ApiCallWorker(fn, parent=None)

        def _done(res: Any) -> None:
            if worker in self._api_workers:
                self._api_workers.remove(worker)
            if self._closed:
                return
            callback(res)

        worker.completed.connect(_done)
        self._api_workers.append(worker)
        worker.start()

    def _show_banner(self, msg: str, level: str = "error") -> None:
        obj = "InlineInfo" if level == "info" else "InlineError"
        self.status_banner.setObjectName(obj)
        self.status_banner.style().unpolish(self.status_banner)
        self.status_banner.style().polish(self.status_banner)
        self.status_banner.setText(msg)
        self.status_banner.show()

    def _clear_error(self) -> None:
        self.status_banner.clear()
        self.status_banner.hide()

    def _refresh_from_backend(self) -> None:
        uid = self._driver.get("id")
        if uid is None:
            return
        self._run_api(
            lambda: self.api_client.get_user_profile(int(uid)),
            self._on_profile_refreshed,
        )

    def _on_profile_refreshed(self, res: dict[str, Any]) -> None:
        if res.get("ok") and isinstance(res.get("data"), dict):
            self._driver = res["data"]
            self.driver_updated.emit(self._driver)
            self._render_driver()

    def _load_employers(self) -> None:
        self._run_api(self.api_client.list_employers, self._on_employers_loaded)

    def _load_medical_profile(self) -> None:
        uid = self._driver.get("id")
        if uid is None:
            return
        self._run_api(
            lambda: self.api_client.get_medical_profile(int(uid)),
            self._on_medical_loaded,
        )

    def _apply_medical_badge(self, status_str: str, days_rem: Optional[int]) -> None:
        badge_map = {
            "FIT": "StatusBadgeOk",
            "CAUTION": "StatusBadgeWarn",
            "HOLD": "StatusBadgeAlert",
            "EXPIRED": "StatusBadgeAlert",
            "UNRECORDED": "StatusBadgeWarn",
        }
        txt = status_str
        if days_rem is not None:
            txt = f"{status_str} (Cert: {days_rem}d)" if days_rem >= 0 else f"{status_str} (Cert Expired)"
        self.med_status_badge.setObjectName(badge_map.get(status_str, "StatusBadgeWarn"))
        self.med_status_badge.style().unpolish(self.med_status_badge)
        self.med_status_badge.style().polish(self.med_status_badge)
        self.med_status_badge.setText(txt)

    def _on_medical_loaded(self, res: dict[str, Any]) -> None:
        if not res.get("ok") or not isinstance(res.get("data"), dict):
            return
        m = res["data"]
        self.chk_hypertension.setChecked(bool(m.get("has_hypertension")))
        self.chk_diabetes.setChecked(bool(m.get("has_diabetes")))
        self.chk_sleep_apnea.setChecked(bool(m.get("has_sleep_apnea")))
        self.chk_vision.setChecked(bool(m.get("has_vision_correction")))
        self.chk_sedating.setChecked(bool(m.get("sedating_medication")))
        self.med_cert_edit.setText(str(m.get("medical_cert_expiry") or ""))
        self.med_sys_spin.setValue(int(m.get("resting_systolic") or 0))
        self.med_dia_spin.setValue(int(m.get("resting_diastolic") or 0))
        self.med_glu_spin.setValue(float(m.get("baseline_glucose_mgdl") or 0.0))
        self.med_notes_edit.setText(str(m.get("driver_notes") or ""))
        self._apply_medical_badge(
            str(m.get("medical_status") or "UNRECORDED"),
            m.get("medical_cert_days_remaining"),
        )

    def _handle_save_medical(self) -> None:
        self._clear_error()
        uid = int(self._driver["id"])
        sys_v = int(self.med_sys_spin.value())
        dia_v = int(self.med_dia_spin.value())
        glu_v = float(self.med_glu_spin.value())
        if sys_v > 0 and dia_v > 0 and dia_v >= sys_v:
            self._show_banner("Resting diastolic BP must be lower than systolic BP.")
            return
        self.save_med_btn.setEnabled(False)
        self.save_med_btn.setText("Saving...")
        self._run_api(
            lambda: self.api_client.update_medical_profile(
                uid,
                has_hypertension=self.chk_hypertension.isChecked(),
                has_diabetes=self.chk_diabetes.isChecked(),
                has_sleep_apnea=self.chk_sleep_apnea.isChecked(),
                has_vision_correction=self.chk_vision.isChecked(),
                sedating_medication=self.chk_sedating.isChecked(),
                medical_cert_expiry=self.med_cert_edit.text().strip() or None,
                resting_systolic=sys_v if sys_v >= 60 else None,
                resting_diastolic=dia_v if dia_v >= 40 else None,
                baseline_glucose_mgdl=glu_v if glu_v >= 20 else None,
                driver_notes=self.med_notes_edit.text().strip() or None,
            ),
            self._on_medical_saved,
        )

    def _on_medical_saved(self, res: dict[str, Any]) -> None:
        self.save_med_btn.setEnabled(True)
        self.save_med_btn.setText("Save Medical Profile")
        if not res.get("ok") or not isinstance(res.get("data"), dict):
            self._show_banner(res.get("message") or "Could not save medical profile.")
            return
        self._on_medical_loaded(res)
        self._show_banner("Medical profile & certificate saved.", level="info")

    def _on_employers_loaded(self, res: dict[str, Any]) -> None:
        self.employer_combo.clear()
        has_items = False
        if res.get("ok") and isinstance(res.get("data"), list):
            for emp in res["data"]:
                company = (emp.get("company_name") or "").strip()
                name = (emp.get("full_name") or "").strip()
                email = emp.get("email") or ""
                label = f"{company or name} ({email})"
                if company and name and company.lower() != name.lower():
                    label = f"{company} - {name}"
                self.employer_combo.addItem(label, int(emp["id"]))
                has_items = True
        if not has_items:
            self.employer_combo.addItem(
                "No employers found" if res.get("ok") else "Employers unavailable (API offline)",
                None,
            )
        self.join_btn.setEnabled(has_items)

    def _render_driver(self) -> None:
        d = self._driver
        full_name = str(d.get("full_name") or "--")
        apply_avatar_to_label(self.avatar_label, d.get("profile_image"), full_name)

        self.email_label.setText(str(d.get("email") or "--"))
        self.name_edit.setText(full_name)
        self.license_edit.setText(str(d.get("license_number") or ""))
        self.exp_spin.setValue(int(d.get("years_experience") or 0))

        if d.get("has_face_enrolled"):
            self.face_badge.setObjectName("StatusBadgeOk")
            self.face_badge.setText("128-D SFACE ENROLLED")
        else:
            self.face_badge.setObjectName("StatusBadgeWarn")
            self.face_badge.setText("FACE TEMPLATE MISSING")
        self.face_badge.style().unpolish(self.face_badge)
        self.face_badge.style().polish(self.face_badge)

        if self._photo_worker is None:
            self.capture_photo_btn.setText(
                "Retake Photo" if d.get("profile_image") else "Capture Photo"
            )

        self._render_affiliations()

    def _render_affiliations(self) -> None:
        while self.affiliations_container.count():
            item = self.affiliations_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        employers = self._driver.get("employers") or []
        if not employers:
            empty_lbl = QLabel("Currently in Open Pool (not assigned to any employer).")
            empty_lbl.setObjectName("MonoSmall")
            self.affiliations_container.addWidget(empty_lbl)
            return

        for emp in employers:
            row_frame = QFrame()
            row_frame.setObjectName("SubtleSurface")
            row_layout = QHBoxLayout(row_frame)
            row_layout.setContentsMargins(10, 8, 10, 8)
            row_layout.setSpacing(8)

            comp = (emp.get("company_name") or "").strip()
            name = (emp.get("full_name") or "").strip()
            title = comp or name or f"Employer #{emp.get('id')}"
            if comp and name and comp.lower() != name.lower():
                title = f"{comp} ({name})"

            lbl = QLabel(title)
            lbl.setObjectName("EmployerPill")
            row_layout.addWidget(lbl)

            if emp.get("is_primary"):
                prim = QLabel("PRIMARY")
                prim.setObjectName("StatusBadgeOk")
                row_layout.addWidget(prim)

            row_layout.addStretch(1)

            emp_id = int(emp["id"])
            if not emp.get("is_primary"):
                prim_btn = QPushButton("Set Primary")
                prim_btn.clicked.connect(
                    lambda _checked=False, eid=emp_id: self._set_primary_employer(eid)
                )
                row_layout.addWidget(prim_btn)

            leave_btn = QPushButton("Leave")
            leave_btn.clicked.connect(
                lambda _checked=False, eid=emp_id: self._leave_employer(eid)
            )
            row_layout.addWidget(leave_btn)

            self.affiliations_container.addWidget(row_frame)

    def _handle_save_profile(self) -> None:
        self._clear_error()
        name = self.name_edit.text().strip()
        if not name:
            self._show_banner("Full Name cannot be empty.")
            return
        lic = self.license_edit.text().strip()
        exp = int(self.exp_spin.value())
        uid = int(self._driver["id"])
        self.save_profile_btn.setEnabled(False)
        self.save_profile_btn.setText("Saving...")
        self._run_api(
            lambda: self.api_client.update_driver_profile(
                uid,
                full_name=name,
                license_number=lic,
                years_experience=exp,
            ),
            self._on_profile_saved,
        )

    def _on_profile_saved(self, res: dict[str, Any]) -> None:
        self.save_profile_btn.setEnabled(True)
        self.save_profile_btn.setText("Save Profile")
        if not res.get("ok") or not res.get("data"):
            self._show_banner(res.get("message") or "Could not save profile changes.")
            return
        self._driver = res["data"]
        self.driver_updated.emit(self._driver)
        self._render_driver()
        self._show_banner("Profile details updated.", level="info")

    def _set_primary_employer(self, employer_id: int) -> None:
        self._clear_error()
        uid = int(self._driver["id"])
        self._run_api(
            lambda: self.api_client.add_driver_employer(uid, employer_id, make_primary=True),
            lambda r: self._on_employer_action_done(r, "Could not update primary employer."),
        )

    def _handle_join_employer(self) -> None:
        self._clear_error()
        employer_id = self.employer_combo.currentData()
        if employer_id is None:
            return
        uid = int(self._driver["id"])
        is_primary = self.primary_chk.isChecked()
        self.join_btn.setEnabled(False)
        self._run_api(
            lambda: self.api_client.add_driver_employer(uid, int(employer_id), make_primary=is_primary),
            lambda r: self._on_employer_action_done(r, "Could not join employer."),
        )

    def _leave_employer(self, employer_id: int) -> None:
        self._clear_error()
        uid = int(self._driver["id"])
        self._run_api(
            lambda: self.api_client.remove_driver_employer(uid, employer_id),
            lambda r: self._on_employer_action_done(r, "Could not remove employer."),
        )

    def _on_employer_action_done(self, res: dict[str, Any], err_fallback: str) -> None:
        self.join_btn.setEnabled(self.employer_combo.count() > 0)
        if not res.get("ok") or not res.get("data"):
            self._show_banner(res.get("message") or err_fallback)
            return
        self._driver = res["data"]
        self.driver_updated.emit(self._driver)
        self._render_driver()

    def _toggle_photo_camera(self) -> None:
        self._clear_error()
        if self._photo_worker is not None:
            self._stop_photo_worker()
            self._render_driver()
            return

        self.photo_preview.show()
        self.photo_preview.setText("Opening camera...")
        self.snap_btn.show()
        self.snap_btn.setEnabled(True)
        self.capture_photo_btn.setText("Cancel")

        worker = ProfilePhotoCaptureWorker(camera_index=self._camera_index, parent=self)
        worker.frame_ready.connect(self._on_photo_frame)
        worker.portrait_captured.connect(self._on_photo_captured)
        worker.error_occurred.connect(self._on_photo_error)
        self._photo_worker = worker
        worker.start()

    def _request_snap(self) -> None:
        if self._photo_worker is not None:
            self.snap_btn.setEnabled(False)
            self.snap_btn.setText("Capturing...")
            self._photo_worker.request_capture()

    def _on_photo_frame(self, img: QImage) -> None:
        pix = QPixmap.fromImage(img).scaled(
            self.photo_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.photo_preview.setPixmap(pix)

    def _on_photo_captured(self, data_uri: str) -> None:
        self._stop_photo_worker()
        uid = int(self._driver["id"])
        self._run_api(
            lambda: self.api_client.update_driver_profile(uid, profile_image=data_uri),
            self._on_photo_saved,
        )

    def _on_photo_saved(self, res: dict[str, Any]) -> None:
        if not res.get("ok") or not res.get("data"):
            self._show_banner(res.get("message") or "Failed to save profile photo.")
            self._render_driver()
            return
        self._driver = res["data"]
        self.driver_updated.emit(self._driver)
        self._render_driver()
        self._show_banner("Profile portrait saved.", level="info")

    def _on_photo_error(self, msg: str) -> None:
        self._stop_photo_worker()
        self._render_driver()
        self._show_banner(msg)

    def _stop_photo_worker(self) -> None:
        if self._photo_worker is not None:
            retire_qthread(self._photo_worker, 2500)
            self._photo_worker = None
        self.photo_preview.hide()
        self.snap_btn.hide()
        self.snap_btn.setText("Snap")

    def stop_workers(self) -> None:
        self._closed = True
        self._init_timer.stop()
        self._stop_photo_worker()
        for w in list(self._api_workers):
            retire_qthread(w, 1200)
        self._api_workers.clear()

    def done(self, result: int) -> None:
        self.stop_workers()
        super().done(result)

    def closeEvent(self, event: Any) -> None:
        self.stop_workers()
        super().closeEvent(event)
